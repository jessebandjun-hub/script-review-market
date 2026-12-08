# -*- coding: utf-8 -*-
"""发布方运维归档脚本 build/ops_archive.py 纯离线单测（不进分发包）。"""
import contextlib
import importlib.util
import io
import os
import sys
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

OPS_PATH = Path(__file__).resolve().parents[1] / "ops_archive.py"
if not OPS_PATH.is_file():
    print(f"  SKIP  无 ops_archive.py（分发端目录无需测试发布方运维脚本）：{OPS_PATH}")
    sys.exit(0)

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(SRC / "scripts"))

_spec = importlib.util.spec_from_file_location("ops_archive_mod", str(OPS_PATH))
ops = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ops)

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


# TC-OPS-01 时间闸精确边界（北京时间 UTC+8）
tz8 = timezone(timedelta(hours=8))
ok((not ops.is_night_window(datetime(2026, 12, 8, 21, 59, 59, tzinfo=tz8)))
   and ops.is_night_window(datetime(2026, 12, 8, 22, 0, 0, tzinfo=tz8))
   and ops.is_night_window(datetime(2026, 12, 8, 5, 59, 59, tzinfo=tz8))
   and (not ops.is_night_window(datetime(2026, 12, 8, 6, 0, 0, tzinfo=tz8))),
   "TC-OPS-01 北京时间 22:00–06:00 时间闸边界精确")

# TC-OPS-02 script_name 提取与 pen-slip ALIAS
ok(ops.script_name("【海外一卡】《星光陨落》v2.txt") == "星光陨落"
   and ops.script_name("《证据那卷胶片》-1119.txt") == "那卷证据胶片"
   and ops.script_name("无书名号散稿.txt") == "",
   "TC-OPS-02 script_name 正确提取第一个《…》并归并 ALIAS、无书名号返回空")

# TC-OPS-03 organize 只动 kind=drive，无书名号进 待人工处理/
orig_sc = ops.review.space_call
orig_df = ops.review.date_folder
calls = []


def _mock_sc(api_name, body, timeout=60, cfg=None):
    calls.append((api_name, dict(body)))
    if api_name == "space.workspace.list-nodes" and body.get("spaceId") == ops.ARCHIVE_SPACE:
        return {"nodes": [
            {"id": "d1", "kind": "drive", "title": "【一卡】《测试剧》.txt"},
            {"id": "d2", "kind": "drive", "title": "未命名散文件.txt"},
            {"id": "doc1", "kind": "doc", "title": "《剧本审核流程》"},
            {"id": "f1", "kind": "folder", "title": "老文件夹"},
            {"id": "t1", "kind": "table", "title": "某表"},
        ]}
    return {}


try:
    ops.review.space_call = _mock_sc
    ops.review.date_folder = lambda cfg, sid, name: f"fld-{name}"
    m, f = ops.organize(cfg={})
    moves = [b for api, b in calls if api == "space.workspace.move-node"]
    ok(m == 2 and f == 0 and len(moves) == 2
       and {"nodeId": "d1", "targetSpaceId": ops.ARCHIVE_SPACE, "targetParentId": "fld-测试剧"} in moves
       and {"nodeId": "d2", "targetSpaceId": ops.ARCHIVE_SPACE, "targetParentId": "fld-待人工处理"} in moves,
       "TC-OPS-03 organize 仅搬 drive 节点且无书名号归入 待人工处理/", (m, f, moves))

    # TC-OPS-04 列目录失败不动任何文件
    calls.clear()
    def _fail_list(api_name, body, timeout=60, cfg=None):
        calls.append(api_name)
        raise ops.review.SpaceError("net", "timeout")

    ops.review.space_call = _fail_list
    m2, f2 = ops.organize(cfg={})
    ok(m2 == 0 and f2 == 1 and calls == ["space.workspace.list-nodes"],
       "TC-OPS-04 列目录失败返回 (0, 1) 且零次 move-node", (m2, f2, calls))

    # TC-OPS-05 archive_expired 严格早于 today - 7 天
    calls.clear()
    def _mock_exp(api_name, body, timeout=60, cfg=None):
        calls.append((api_name, dict(body)))
        if api_name == "space.workspace.list-nodes" and body.get("spaceId") == ops.SOURCE_SPACE:
            return {"nodes": [
                {"id": "f22", "kind": "folder", "title": "2026-11-22"},
                {"id": "f23", "kind": "folder", "title": "2026-11-23"},
                {"id": "fiss", "kind": "folder", "title": "使用问题汇总"},
                {"id": "doc_old", "kind": "doc", "title": "2026-11-01"},
            ]}
        return {}

    ops.review.space_call = _mock_exp
    em, ef = ops.archive_expired(cfg={}, today=date(2026, 11, 30))
    exp_moves = [b for api, b in calls if api == "space.workspace.move-node"]
    ok(em == 1 and ef == 0 and len(exp_moves) == 1 and exp_moves[0]["nodeId"] == "f22"
       and exp_moves[0]["targetParentId"] == f"fld-{ops.EXPIRED_FOLDER}",
       "TC-OPS-05 archive_expired 仅搬早于 today-7 的日期夹（11-22 搬走、11-23 保留）", exp_moves)
finally:
    ops.review.space_call = orig_sc
    ops.review.date_folder = orig_df

# TC-OPS-06 --daytime-only 夜间静默零调用
orig_load = ops.review.load_config
load_hit = []
try:
    ops.review.load_config = lambda *a, **k: load_hit.append(1) or {}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = ops.run_once(daytime_only=True, quiet_idle=True, now=datetime(2026, 12, 8, 23, 0, tzinfo=tz8))
    ok(rc == 0 and buf.getvalue().strip() == "本轮无新稿" and not load_hit,
       "TC-OPS-06 夜间时间闸零配置加载/零 API 调用，只回「本轮无新稿」", (rc, buf.getvalue()))
finally:
    ops.review.load_config = orig_load

# TC-OPS-07 --quiet-idle 三步全 0 时只输出一行 本轮无新稿
orig_sw = ops.review.sample_watch_once
orig_sc = ops.review.space_call
try:
    ops.review.load_config = lambda *a, **k: {}
    ops.review.sample_watch_once = lambda cfg, quiet=False: (0, 0)
    ops.review.space_call = lambda api, body, timeout=60, cfg=None: {"nodes": []}
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        rc2 = ops.run_once(daytime_only=False, quiet_idle=True)
    ok(rc2 == 0 and buf2.getvalue().strip() == "本轮无新稿",
       "TC-OPS-07 quiet-idle 三步全空时只回「本轮无新稿」", (rc2, buf2.getvalue()))
finally:
    ops.review.load_config = orig_load
    ops.review.sample_watch_once = orig_sw
    ops.review.space_call = orig_sc

# TC-OPS-08 确认 ops_archive.py 绝对不进分发包与受签列表
build_dir = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(build_dir))
import policy_tool  # noqa: E402
import release_pipeline  # noqa: E402

ok(all("ops_archive" not in s for s in policy_tool.SIGNED_FILES)
   and "build" not in release_pipeline.PACK_ITEMS,
   "TC-OPS-08 ops_archive.py 不在受签清单与打包目录中（零侵入分发包）")

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
