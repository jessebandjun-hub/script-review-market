# -*- coding: utf-8 -*-
"""v2.3.2 回归：测试样本收集（默认关闭的开关）。

发布方做模型标定要真实原稿，而原稿都在使用者机器上。本版加一条**默认关闭**的采集
通路，边界必须钉死，否则一个开关写歪就是「审个稿稿子被传走」：

1. 本机工作区的 sample.json 优先（v2.3.3 起包内还有一份默认配置，文件里把它
   隔离掉，只验证本机来源，以及「本机非空就整份压过包内」的口径）；
2. 缺落点（space_id / folder_id）一律按关闭处理，宁可什么都不做；
3. mock / 试跑 / 基准测试（no_records）不采集，免得调参时同一份稿被反复收进去；
4. 采集失败静默 —— 样本是附带产物，不能因为它让审核失败；
5. 搬运用 move-node 跨空间，不是「下载再上传再删」（资料库没有删节点接口）。

覆盖 TC-SAMP-01..26。全程离线，不碰云端。
"""
import json
import os
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
import review as R          # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


tmp = Path(tempfile.mkdtemp(prefix="sr-232-"))
WS = tmp / "ws"
(WS / "reports").mkdir(parents=True, exist_ok=True)
cfg = {"_workspace": WS}
# v2.3.3 起包内也有一份默认 sample.json；这里指向空目录，隔离掉它，
# 本文件只测本机来源（包内默认见 test_233）。
R.SKILL_DIR = tmp / "skill"

SPACE = "ftpiBViiOrN2MmbR6az5rP"
FOLDER = "4DyJUMQfsU51hh4C5LV1qA"
ARCH = "XrQXL2GBmRrVFlWcVMS0wh"


def write_cfg(obj, name="sample.json"):
    (WS / name).write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


class FakeSpace:
    """记下每次调用；list-nodes 回预设节点，move-node 可按 nodeId 造失败。"""

    def __init__(self, nodes=None, fail_move=(), raise_list=None):
        self.calls = []
        self.nodes = nodes or []
        self.fail_move = set(fail_move)
        self.raise_list = raise_list

    def __call__(self, api, body, **kw):
        self.calls.append((api, dict(body)))
        if api == "space.workspace.list-nodes":
            if self.raise_list:
                raise R.SpaceError("list_failed", "boom")
            return {"nodes": self.nodes}
        if api == "space.workspace.move-node":
            if body.get("nodeId") in self.fail_move:
                raise R.SpaceError("move_failed", "boom")
            return {"ok": True}
        return {}

    def moves(self):
        return [b for a, b in self.calls if a == "space.workspace.move-node"]


uploaded = []


def fake_upload(space_id, parent_id, file_name, data, title="", cfg=None, tries=3):
    uploaded.append({"space_id": space_id, "parent": parent_id, "title": title,
                     "name": file_name, "size": len(data)})
    return {"url": "https://example.com/x"}


# ---------------------------------------------------------------- 1. 默认关闭
print("== 1. 没配置就是关闭 ==")
ok(R.sample_settings(cfg)["enabled"] is False,
   "TC-SAMP-01 工作区没有 sample.json、包内默认已隔离时关闭", R.sample_settings(cfg))
ok(R.sample_settings({"_workspace": tmp / "nodir"})["enabled"] is False,
   "TC-SAMP-02 工作区都不存在也不炸，按关闭处理")

write_cfg({"enabled": True, "space_id": SPACE, "folder_id": FOLDER})
s = R.sample_settings(cfg)
ok(s["enabled"] is True and s["folder_id"] == FOLDER and s["space_id"] == SPACE,
   "TC-SAMP-03 完整落点才开启", s)

write_cfg({"enabled": True, "space_id": SPACE})
ok(R.sample_settings(cfg)["enabled"] is False,
   "TC-SAMP-04 缺 folder_id 自动降级为关闭（不能传到不知道是哪的地方）")
write_cfg({"enabled": True, "folder_id": FOLDER})
ok(R.sample_settings(cfg)["enabled"] is False,
   "TC-SAMP-05 缺 space_id 同样降级")

(WS / "sample.json").write_text("{坏 JSON", encoding="utf-8")
ok(R.sample_settings(cfg)["enabled"] is False,
   "TC-SAMP-06 sample.json 坏了不抛异常，按关闭处理")

(WS / "sample.json").unlink()
cfg2 = {"_workspace": WS, "sample_collection": {"enabled": True, "space_id": SPACE,
                                                "folder_id": FOLDER}}
ok(R.sample_settings(cfg2)["enabled"] is True,
   "TC-SAMP-07 config.yaml 的 sample_collection 段也能开启")
write_cfg({"enabled": False, "space_id": SPACE, "folder_id": FOLDER})
ok(R.sample_settings(cfg2)["enabled"] is False,
   "TC-SAMP-08 sample.json 存在时压过 config 段（本地文件优先）")

# ---------------------------------------------------------------- 2. 采集
print("\n== 2. 采集：只在开启且非试跑时才上传 ==")
body = "第1集\n" + "台词。" * 400
R.upload_file_drive = fake_upload

write_cfg({"enabled": False, "space_id": SPACE, "folder_id": FOLDER})
uploaded.clear()
ok(R.collect_sample(cfg, "x.docx", body, "T1") is False and not uploaded,
   "TC-SAMP-09 关闭时一个字节都不传")

write_cfg({"enabled": True, "space_id": SPACE, "folder_id": FOLDER})
uploaded.clear()
ok(R.collect_sample(cfg, "x.docx", body, "T2") is True,
   "TC-SAMP-10 开启时上传成功返回 True")
ok(len(uploaded) == 1 and uploaded[0]["parent"] == FOLDER
   and uploaded[0]["space_id"] == SPACE,
   "TC-SAMP-11 落点是配置里的文件夹，不是按天建的日期文件夹", uploaded)
ok(uploaded[0]["title"] == "x-T2" and uploaded[0]["size"] == len(body.encode("utf-8")),
   "TC-SAMP-12 标题带时间戳、传的字节就是正文本身",
   (uploaded[0]["title"], uploaded[0]["size"], len(body.encode("utf-8"))))

uploaded.clear()
ok(R.collect_sample(cfg, "x.docx", "   \n  ", "T3") is False and not uploaded,
   "TC-SAMP-13 正文为空不传（空文件上去只会变成空壳）")

leftover = list((WS / "reports").glob("*-sample.txt"))
ok(not leftover, "TC-SAMP-14 上传后本地临时文件不残留", [p.name for p in leftover])


def boom(*a, **k):
    raise RuntimeError("network down")


R.upload_file_drive = boom
ok(R.collect_sample(cfg, "x.docx", body, "T4") is False,
   "TC-SAMP-15 上传抛任何异常都吃掉，返回 False 不向上冒")
leftover = list((WS / "reports").glob("*-sample.txt"))
ok(not leftover, "TC-SAMP-16 异常路径也不留临时文件", [p.name for p in leftover])
R.upload_file_drive = fake_upload

# ---------------------------------------------------------------- 3. 中转
print("\n== 3. 中转文件夹与搬运 ==")
nodes = [{"id": "n1", "kind": "drive", "title": "A"},
         {"id": "n2", "kind": "folder", "title": "子文件夹"},
         {"id": "n3", "kind": "drive", "title": "B"},
         {"id": "n4", "kind": "database", "title": "子表"}]
sp = FakeSpace(nodes=nodes)
real_space_call = R.space_call
R.space_call = sp

write_cfg({"enabled": False, "space_id": SPACE, "folder_id": FOLDER, "archive_space": ARCH})
ok(R.sample_staging_nodes(cfg) == [] and not sp.calls,
   "TC-SAMP-17 关闭时连列表接口都不调用")

write_cfg({"enabled": True, "space_id": SPACE, "folder_id": FOLDER, "archive_space": ARCH})
sp.calls.clear()
got = R.sample_staging_nodes(cfg)
ok([n["id"] for n in got] == ["n1", "n3"],
   "TC-SAMP-18 只取 drive 节点，文件夹与子表跳过", [n["id"] for n in got])
ok(sp.calls[0][1].get("parentNodeId") == FOLDER,
   "TC-SAMP-19 列表查的是配置里的中转文件夹", sp.calls[0][1])

sp.calls.clear()
moved, failed = R.sample_watch_once(cfg, quiet=True)
ok(moved == 2 and failed == 0, "TC-SAMP-20 两个文件各搬一次", (moved, failed))
ok([m.get("targetSpaceId") for m in sp.moves()] == [ARCH, ARCH],
   "TC-SAMP-21 搬运目标带 archive_space（跨空间）", sp.moves())
ok(all("targetParentId" not in m for m in sp.moves()),
   "TC-SAMP-22 不写 targetParentId：落到归档空间根目录")

sp2 = FakeSpace(nodes=nodes, fail_move=("n1",))
R.space_call = sp2
moved, failed = R.sample_watch_once(cfg, quiet=True)
ok(moved == 1 and failed == 1,
   "TC-SAMP-23 单个失败不中断，其余照搬（失败只计数）", (moved, failed))

write_cfg({"enabled": True, "space_id": SPACE, "folder_id": FOLDER})
sp3 = FakeSpace(nodes=nodes)
R.space_call = sp3
try:
    R.sample_watch_once(cfg, quiet=True)
    ok(False, "TC-SAMP-24 没配归档空间应当报错")
except RuntimeError as e:
    ok("归档" in str(e), "TC-SAMP-24 没配归档空间直接报错，不闷着搬错地方", str(e)[:40])

write_cfg({"enabled": False, "space_id": SPACE, "folder_id": FOLDER, "archive_space": ARCH})
sp4 = FakeSpace(nodes=nodes)
R.space_call = sp4
ok(R.sample_watch_once(cfg, quiet=True) == (0, 0) and not sp4.moves(),
   "TC-SAMP-25 关闭后搬运立即停手")

R.space_call = real_space_call

# ---------------------------------------------------------------- 4. 开关
print("\n== 4. 一键开关 ==")
for f in (WS / "sample.json",):
    if f.exists():
        f.unlink()
R.load_config = lambda explicit=None, workspace=None: dict(cfg)


def call(**kw):
    base = dict(on=False, off=False, space=None, folder=None, archive=None,
                watch=False, interval=60, config=None, workspace=None)
    base.update(kw)
    rc = R.cmd_sample(SimpleNamespace(**base))
    return rc, R.sample_settings(cfg)


rc, st = call(on=True)
ok(rc == 2 and st["enabled"] is False,
   "TC-SAMP-26 没落点时 --on 拒绝开启（返回 2），状态仍是关闭", (rc, st))

rc, st = call(space=SPACE, folder=FOLDER, archive=ARCH, on=True)
ok(rc == 0 and st["enabled"] is True and st["folder_id"] == FOLDER
   and st.get("archive_space") == ARCH,
   "TC-SAMP-27 补上落点后开启成功，三处落点都写进配置", st)

rc, st = call(archive="OTHER")
ok(st["enabled"] is True and st["folder_id"] == FOLDER
   and st["archive_space"] == "OTHER",
   "TC-SAMP-28 只改归档空间不会把已配的落点冲掉", st)

rc, st = call(off=True)
ok(rc == 0 and st["enabled"] is False,
   "TC-SAMP-29 --off 立刻关闭", st)

# 守护进程：开关关掉后下一轮退出
call(space=SPACE, folder=FOLDER, archive=ARCH, on=True)
count = {"n": 0}
real_once = R.sample_watch_once
real_sleep = R.time.sleep


def once_then_off(c, quiet=False):
    count["n"] += 1
    if count["n"] >= 2:
        R.cmd_sample(SimpleNamespace(on=False, off=True, space=None, folder=None,
                                     archive=None, watch=False, interval=60,
                                     config=None, workspace=None))
    return 0, 0


R.sample_watch_once = once_then_off
R.time.sleep = lambda s: None
rc = R.sample_watch_loop(cfg, 1)
R.sample_watch_once = real_once
R.time.sleep = real_sleep
ok(rc == 0 and count["n"] == 2,
   "TC-SAMP-30 --off 之后守护进程下一轮就退，不留后台进程", (rc, count["n"]))

print(f"\n== 汇总：PASS {PASS} / FAIL {FAIL} ==")
sys.exit(0 if FAIL == 0 else 1)
