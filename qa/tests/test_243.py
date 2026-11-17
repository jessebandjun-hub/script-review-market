# -*- coding: utf-8 -*-
"""v2.4.3 回归：日期文件夹造重复 + 样本稿只进中间站不归档。

起因（2026-11-17 实测，资料库「剧本审核记录」空间根目录）：
  1. 同一天冒出 **3 个**「2026-11-17」。本机 08:55 建的那个装着当天 30 份报告；
     另一台机器 09:52:58 建一个、09:54:02 又建一个，各只装一份《破笼》二卡
     （首审 91 / 复审 100）。连自己 64 秒前刚建的都没复用。
     根因是 `date_folder()` 里 `except SpaceError: pass` —— 列表失败被当成
     「确实没有」，于是每次调用都建一个新的。「没查到」和「没有」必须分开。
  2. 样本收集中间站（「使用问题汇总」）堆了 26 份送审原稿、跨 11-16 到 11-17，
     归档空间最后一批停在 11-16 15:01。因为归档只靠 `sample --watch` 常驻轮询，
     没人开守护就永远不挪。

本版两件事：
  1. `date_folder()` 拆出 `_date_folder_hits()`（列不到返回 None，不是空列表）；
     同名多个统一用 createdAt 最早的那个；新建后再核一次同名，发现重复就把刚建的
     空壳改名让位（不改名的话下次查重还会命中空壳，报告继续分裂）。
  2. `audit()` 收完样本顺手调一次 `sample_watch_once(quiet=True)`，归档失败静默
     兜住，不影响审核结果。

覆盖 TC-DFD-01..14、TC-SMP-01..09。离线执行，不调模型、不碰云端。
"""
import io
import os
import re
import sys
from contextlib import redirect_stdout
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))

import review as R  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


REVIEW_TEXT = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")
SPACE = "SP_test"
DAY = "2026-11-17"

# 这两处是 v2.4.3 才有的实现。目标版本还没有的话整卷 SKIP——不能拿 2.4.3 的
# 用例去判 2.4.2 的红，也不能让 AttributeError 把整轮回归打断。
if not hasattr(R, "_date_folder_hits"):
    print("SKIP  目标版本还没有 v2.4.3 的日期文件夹自愈实现，本卷跳过")
    sys.exit(0)


def folder(fid, title=DAY, created=0):
    return {"id": fid, "title": title, "kind": "folder", "createdAt": created}


def make_stub(list_result=None, create_result=None, rename_result=None):
    """替掉 space_call。每个 api 的返回值可以是值、异常或「按调用次序消费的列表」。"""
    calls = []
    queues = {
        "space.workspace.list-nodes": list_result,
        "space.importer.create-doc": create_result,
        "space.workspace.rename-node": rename_result,
    }

    def stub(api_name, body, timeout=90, cfg=None, tries=3):
        calls.append((api_name, body))
        r = queues.get(api_name)
        if isinstance(r, list):
            r = r.pop(0) if r else {}
        if isinstance(r, Exception):
            raise r
        return r if r is not None else {}

    return stub, calls


def run(func, *a, **kw):
    """跑一次并吞掉 say() 的输出，返回 (结果, 打印文本)。"""
    buf = io.StringIO()
    with redirect_stdout(buf):
        res = func(*a, **kw)
    return res, buf.getvalue()


def api_names(calls):
    return [c[0] for c in calls]


_real_space_call = R.space_call


def with_stub(stub, fn):
    R.space_call = stub
    try:
        return fn()
    finally:
        R.space_call = _real_space_call


print("== TC-DFD 日期文件夹：查重与自愈 ==")

# 01 只有一个同名 → 复用，不建新的
stub, calls = make_stub(list_result={"nodes": [folder("F1", created=100)]})
fid, _ = run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, DAY)))
ok(fid == "F1", "TC-DFD-01 同名只有一个时直接复用", fid)
ok("space.importer.create-doc" not in api_names(calls),
   "TC-DFD-01b 复用时没有再建文件夹", api_names(calls))

# 02 三个同名（乱序）→ 取 createdAt 最早的那个
stub, calls = make_stub(list_result={"nodes": [
    folder("F_late", created=300),
    folder("F_first", created=100),
    folder("F_mid", created=200)]})
fid, txt = run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, DAY)))
ok(fid == "F_first", "TC-DFD-02 多个同名时用最早创建的", fid)
ok("3 个" in txt or "有 3" in txt, "TC-DFD-02b 重复时给出提示", txt.strip()[:60])

# 03 没有同名 → 建一个，返回新建的 id
stub, calls = make_stub(
    list_result=[{"nodes": []}, {"nodes": [folder("F_new", created=500)]}],
    create_result={"nodeBlockId": "F_new"})
fid, _ = run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, DAY)))
ok(fid == "F_new", "TC-DFD-03 没有同名时新建", fid)

# 04 列表失败 → 不抛错，仍然建（不能因为一次抖动就阻断报告推送）
stub, calls = make_stub(
    list_result=[R.SpaceError("timeout_local", "超时"), {"nodes": []}],
    create_result={"nodeBlockId": "F_new"})
fid, txt = run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, DAY)))
ok(fid == "F_new", "TC-DFD-04 列表失败仍能建出文件夹", fid)
ok("列目录失败" in txt, "TC-DFD-04b 列表失败时不再静默", txt.strip()[:60])

# 05 列表失败后又发现同名 → 并入最早那个，新建的改名让位
stub, calls = make_stub(
    list_result=[R.SpaceError("timeout_local", "超时"),
                 {"nodes": [folder("F_old", created=100),
                            folder("F_new", created=500)]}],
    create_result={"nodeBlockId": "F_new"},
    rename_result={"status": "success"})
fid, txt = run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, DAY)))
ok(fid == "F_old", "TC-DFD-05 建完发现已有同名时并入最早那个", fid)
ren = [c[1] for c in calls if c[0] == "space.workspace.rename-node"]
ok(ren and ren[0].get("nodeId") == "F_new" and "空重复" in str(ren[0].get("title")),
   "TC-DFD-05b 把本次多建的空壳改名标注", ren[0] if ren else "没调用改名")
ok(len(ren) == 1, "TC-DFD-05c 只改名一次（不碰主文件夹）", len(ren))

# 06 建完自检只有自己 → 不改名，返回自己
stub, calls = make_stub(
    list_result=[{"nodes": []}, {"nodes": [folder("F_new", created=500)]}],
    create_result={"nodeBlockId": "F_new"})
fid, _ = run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, DAY)))
ok(fid == "F_new" and "space.workspace.rename-node" not in api_names(calls),
   "TC-DFD-06 自检不重复时不改名", api_names(calls))

# 07 建文件夹没返回 id → 抛 SpaceError
stub, _ = make_stub(list_result=[[{"nodes": []}] * 1][0],
                    create_result={"status": "success"})
try:
    run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, DAY)))
    ok(False, "TC-DFD-07 建文件夹没返回 id 时应抛错")
except R.SpaceError as e:
    ok(getattr(e, "code", "") == "no_folder", "TC-DFD-07 建文件夹没返回 id 时抛 no_folder",
       str(e)[:60])

# 08/09/10 _date_folder_hits 的三种返回：None / [] / 升序
stub, _ = make_stub(list_result=R.SpaceError("api_error", "boom"))
ok(with_stub(stub, lambda: R._date_folder_hits(None, SPACE, DAY)) is None,
   "TC-DFD-08 列失败返回 None（不是空列表）")

stub, _ = make_stub(list_result={"nodes": [folder("X", title="2026-11-16", created=1)]})
ok(with_stub(stub, lambda: R._date_folder_hits(None, SPACE, DAY)) == [],
   "TC-DFD-09 没有同名时返回空列表")

stub, _ = make_stub(list_result={"nodes": [
    folder("C", created=300), folder("A", created=100), folder("B", created=200)]})
got = with_stub(stub, lambda: R._date_folder_hits(None, SPACE, DAY))
ok([n["id"] for n in got] == ["A", "B", "C"], "TC-DFD-10 结果按 createdAt 升序",
   [n["id"] for n in got])

# 11 标题前后空格容错
stub, _ = make_stub(list_result={"nodes": [folder("F_sp", title=" 2026-11-17 ", created=100)]})
fid, _ = run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, " 2026-11-17 ")))
ok(fid == "F_sp", "TC-DFD-11 标题带空格也能匹配上", fid)

# 12 源码不再有「列表失败也照样往下建」的静默分支
ok("pass  # 列表失败不拦着建" not in REVIEW_TEXT,
   "TC-DFD-12 删掉了 except SpaceError: pass 的静默分支")

# 13 改名失败也不影响：仍返回最早那个，上传落到主文件夹
stub, calls = make_stub(
    list_result=[R.SpaceError("timeout_local", "超时"),
                 {"nodes": [folder("F_old", created=100), folder("F_new", created=500)]}],
    create_result={"nodeBlockId": "F_new"},
    rename_result=R.SpaceError("api_error", "没有权限"))
fid, _ = run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, DAY)))
ok(fid == "F_old", "TC-DFD-13 改名失败也照样并入主文件夹", fid)

# 14 只有一个同名时不打印「有 N 个」的噪音
stub, _ = make_stub(list_result={"nodes": [folder("F1", created=100)]})
_, txt = run(lambda: with_stub(stub, lambda: R.date_folder(None, SPACE, DAY)))
ok("有 1 个" not in txt and "统一用最早" not in txt,
   "TC-DFD-14 只有一个同名时不打提示", txt.strip()[:60])


print("== TC-SMP 样本稿自动归档 ==")

# 01/02/03 audit 收尾调用顺序与兜底
m_collect = re.search(r"collect_sample\(cfg, script_path, body, _stamp\)", REVIEW_TEXT)
m_watch = re.search(r"sample_watch_once\(cfg, quiet=True\)", REVIEW_TEXT)
ok(bool(m_watch), "TC-SMP-01 audit 收尾调用了 sample_watch_once")
ok(bool(m_collect) and bool(m_watch) and m_collect.start() < m_watch.start(),
   "TC-SMP-02 归档排在样本收集之后")
seg = REVIEW_TEXT[m_collect.start():m_collect.start() + 700] if m_collect else ""
ok("try:" in seg and "except Exception" in seg,
   "TC-SMP-03 归档失败被兜住，不影响审核结果")
ok("_mv" in seg and "已归档" in seg, "TC-SMP-04 归档成功时打印份数")

# 05 归档与收集同一个条件分支（mock / no_records / dry_run 都不归档）
block = REVIEW_TEXT[max(0, m_collect.start() - 500):m_collect.start()] if m_collect else ""
ok('getattr(args, "mock", False)' in block and 'getattr(args, "no_records", False)' in block
   and 'getattr(args, "dry_run", False)' in block,
   "TC-SMP-05 归档与收集共用 mock/no_records/dry_run 三道闸")

# 06/07 sample_watch_once 的开关语义
_real_settings = R.sample_settings
try:
    R.sample_settings = lambda cfg: {"enabled": False}
    ok(R.sample_watch_once(None, quiet=True) == (0, 0),
       "TC-SMP-06 开关关闭时不挪任何东西")

    R.sample_settings = lambda cfg: {"enabled": True, "space_id": SPACE, "folder_id": "DIR"}
    raised = ""
    try:
        R.sample_watch_once(None, quiet=True)
    except RuntimeError as e:
        raised = str(e)
    ok("归档空间" in raised, "TC-SMP-07 没配归档空间时明确报错", raised[:60])

    # 08 只搬 drive，文件夹和子表不碰
    stub, calls = make_stub(list_result={"nodes": [
        {"id": "D1", "kind": "drive", "title": "a.txt"},
        {"id": "N1", "kind": "folder", "title": "子文件夹"},
        {"id": "T1", "kind": "database", "title": "子表"}]})
    R.sample_settings = lambda cfg: {"enabled": True, "space_id": SPACE,
                                     "folder_id": "DIR", "archive_space": "ARCH"}
    moved, failed = with_stub(stub, lambda: R.sample_watch_once(None, quiet=True))
    ok((moved, failed) == (1, 0), "TC-SMP-08 只搬 drive 节点", (moved, failed))
    mv = [c[1] for c in calls if c[0] == "space.workspace.move-node"]
    ok(bool(mv) and mv[0].get("targetSpaceId") == "ARCH",
       "TC-SMP-08b move-node 带的是 targetSpaceId（跨空间搬运）", mv[:1])

    # 09 单个文件搬失败不影响其余，失败数如实返回
    stub, calls = make_stub(list_result={"nodes": [
        {"id": "D1", "kind": "drive", "title": "a.txt"},
        {"id": "D2", "kind": "drive", "title": "b.txt"}]})
    real_move_seq = {"n": 0}

    def stub2(api_name, body, timeout=90, cfg=None, tries=3):
        if api_name == "space.workspace.list-nodes":
            return {"nodes": [{"id": "D1", "kind": "drive", "title": "a.txt"},
                              {"id": "D2", "kind": "drive", "title": "b.txt"}]}
        real_move_seq["n"] += 1
        if body.get("nodeId") == "D1":
            raise R.SpaceError("api_error", "权限不足")
        return {"status": "success"}

    moved, failed = with_stub(stub2, lambda: R.sample_watch_once(None, quiet=True))
    ok((moved, failed) == (1, 1), "TC-SMP-09 单个失败不影响其余，失败数如实返回",
       (moved, failed))
finally:
    R.sample_settings = _real_settings


print(f"\n结果：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
