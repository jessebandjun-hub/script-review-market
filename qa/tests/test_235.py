# -*- coding: utf-8 -*-
"""v2.3.5 回归：审核与更新互斥 + 审核前先报版本、不是最新就自动更新再跑。

起因（2026-11-16 编剧反馈）：审核跑到一半 agent 顺手 update，技能目录被整体
换掉、网关被停，这轮审核废掉；重跑时又丢了 --recheck，复查被当成首审重跑。
另外「更新有没有提示」一直靠 agent 转述，脚本自己不说版本。

三件事：
1. 审核期间写 audit.lock，update 看到活的锁就拒绝（本地判定，不先跑远端）；
2. run/audit 开跑前一律打出「当前 vX　最新 vY」；
3. 不是最新 → 脚本自己 update → 用新代码原参数重跑（--recheck 不会丢），
   更新失败就停，不用旧版出报告；已自动更新过一次还对不上则停（不死循环）。

覆盖 TC-UPD-01..22。全程离线，不碰云端、不碰真实 home 下的锁。
"""
import json
import os
import sys
import tempfile
import time
from pathlib import Path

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


tmp = Path(tempfile.mkdtemp(prefix="sr-235-"))
OUT = []

_orig_say = R.say
R.say = lambda m: OUT.append(str(m))          # 收输出，不打印
R.AUDIT_LOCK = tmp / "audit.lock"             # 别碰真实 home 下的锁
R.UPDATE_CACHE = tmp / "update-check.json"
R._version_issue = lambda *a: None
R._wait_update_idle = lambda limit=90.0: True  # 本机没更新在跑，直接过


class A:
    """最小 args。"""
    mock = False
    dry_run = False
    offline = False
    allow_outdated = False


def fresh():
    OUT.clear()


# ------------------------------------------------- 1. 报版本
print("== 1. 开跑前先报「当前 / 最新」 ==")
R.agent_version = lambda: "2.3.5"
R.check_latest_code = lambda: ("current", "v2.3.5")
fresh()
ok(R.version_gate(A()) == "ok", "TC-UPD-01 已最新：照常跑")
ok(any("当前 v2.3.5" in m and "最新 v2.3.5" in m for m in OUT),
   "TC-UPD-02 打出当前版本与最新版本", OUT)
ok(any("已是最新" in m for m in OUT), "TC-UPD-03 明确说已是最新", OUT)

R.check_latest_code = lambda: ("current", "v2.3.4")   # 发布方本机领先远端
fresh()
ok(R.version_gate(A()) == "ok", "TC-UPD-36 本机比远端新：照常跑，不降级")
ok(any("远端最新 v2.3.4" in m and "尚未发布" in m for m in OUT),
   "TC-UPD-37 文案不自相矛盾（不写「当前 v2.3.5 最新 v2.3.4」）", OUT)

R.check_latest_code = lambda: ("unknown", "")
fresh()
ok(R.version_gate(A()) == "ok", "TC-UPD-04 查不到远端：不拦，照常跑")
ok(any("当前 v2.3.5" in m for m in OUT), "TC-UPD-05 查不到也要报当前版本", OUT)
ok(any("照常审核" in m for m in OUT), "TC-UPD-06 说明为什么照常", OUT)

# ------------------------------------------------- 2. 有新版本 → 自动更新 → 重跑
print("\n== 2. 不是最新：自动更新后原参数重跑 ==")
R.check_latest_code = lambda: ("newer", "v2.3.6")
_calls = {"update": 0}
R._auto_update = lambda args: _calls.__setitem__("update", _calls["update"] + 1) or 0
os.environ.pop("SR_AUTO_UPDATED", None)
fresh()
ok(R.version_gate(A()) == "restart", "TC-UPD-07 更新成功返回 restart（要换新代码重跑）")
ok(_calls["update"] == 1, "TC-UPD-08 自动调了一次 update", _calls)
ok(any("当前 v2.3.5" in m and "最新 v2.3.6" in m for m in OUT),
   "TC-UPD-09 先报清当前与最新再动手", OUT)

# ------------------------------------------------- 3. 更新失败就停
print("\n== 3. 自动更新失败：不出报告，别交废成绩 ==")
R._auto_update = lambda args: 1
fresh()
_code = None
try:
    R.version_gate(A())
except SystemExit as e:
    _code = e.code
ok(_code == 1, "TC-UPD-10 更新失败以退出码 1 停下", _code)

# ------------------------------------------------- 4. 只自动更新一次
print("\n== 4. 已自动更新过一次还对不上：停，不死循环 ==")
_calls2 = {"n": 0}
R._auto_update = lambda args: _calls2.__setitem__("n", _calls2["n"] + 1) or 0
os.environ["SR_AUTO_UPDATED"] = "1"
_code = None
try:
    R.version_gate(A())
except SystemExit as e:
    _code = e.code
finally:
    os.environ.pop("SR_AUTO_UPDATED", None)
ok(_code == 1, "TC-UPD-11 版本对不上时停下", _code)
ok(_calls2["n"] == 0, "TC-UPD-12 不再二次更新（防死循环）", _calls2)

# ------------------------------------------------- 5. 例外开关
print("\n== 5. 例外开关照旧放行 ==")
for name, attr in (("--mock", "mock"), ("--dry-run", "dry_run"),
                   ("--offline", "offline"), ("--allow-outdated", "allow_outdated")):
    a = A()
    setattr(a, attr, True)
    fresh()
    ok(R.version_gate(a) == "ok", f"TC-UPD-13 {name} 直接放行")
ok(any("--allow-outdated" in m for m in OUT), "TC-UPD-14 放行时说清是按哪个开关", OUT)

# ------------------------------------------------- 6. 审核锁
print("\n== 6. audit.lock：审核进行中不许更新 ==")
rows = R._lock_read(tmp / "nope.lock")
ok(rows == {}, "TC-UPD-15 锁文件不存在时返回空 dict", rows)

R._audit_lock_acquire(flow="海外一卡", project="证据那卷胶片",
                      label="海外一卡 · 证据那卷胶片")
held = R._audit_running()
ok(bool(held), "TC-UPD-16 取锁后能查到「正在审核」", held)
ok(held and held[0] == os.getpid(), "TC-UPD-17 报出的是本进程 PID", held)
ok(held and "证据那卷胶片" in held[1], "TC-UPD-18 报出剧名，让用户知道在等什么", held)
ok(R.AUDIT_LOCK.is_file(), "TC-UPD-19 锁落到 ~/.script-review/audit.lock")

_saved = R._audit_running
_say_keep = R.say
R.say = lambda m: OUT.append(str(m))
fresh()
import argparse  # noqa: E402
rc = R.cmd_update(argparse.Namespace(force=False, check=False, config=None, workspace=None))
ok(rc == 1, "TC-UPD-20 有审核在跑时 update 直接拒绝（不做任何改动）", rc)
ok(any("审核正在进行中" in m for m in OUT), "TC-UPD-21 说清为什么现在不能更新", OUT)
ok(any("等它出完报告" in m for m in OUT), "TC-UPD-22 给出什么时候能更新", OUT)
R._audit_running = _saved
R.say = _say_keep

R._audit_lock_release()
ok(R._audit_running() is None, "TC-UPD-23 审完锁被清掉，不挡后面的更新")

# ------------------------------------------------- 7. 残留锁当「上次没审完」
print("\n== 7. 上次被 kill 留下的锁：当证据用，不永久挡路 ==")
R.AUDIT_LOCK.write_text(json.dumps({
    "pid": 999999, "ts": time.time() - 600,
    "flow": "国内一卡", "project": "破笼", "label": "国内一卡 · 破笼",
}), encoding="utf-8")
ok(R._audit_running() is None, "TC-UPD-24 PID 已不在的锁不算「正在审核」")
stale = R._audit_lock_acquire(flow="国内一卡", project="破笼", label="国内一卡 · 破笼")
ok(bool(stale), "TC-UPD-25 acquire 时能认出上次没跑完", stale)
ok(stale and stale.get("project") == "破笼", "TC-UPD-26 残留里带着剧名", stale)
R._audit_lock_release()

# ------------------------------------------------- 8. 重跑要用新代码、参数原样
print("\n== 8. 重跑：新进程 + 同一套参数 ==")
_got = {}


def _fake_call(argv, env=None, **kw):
    _got["argv"] = list(argv)
    _got["env"] = dict(env or {})
    return 0


_orig_call = R.subprocess.call
R.subprocess.call = _fake_call
_saved_argv = list(sys.argv)
sys.argv = ["review.py", "audit", "--flow", "国外一卡", "--script", "x.docx",
            "--recheck", "--prev-report", "old.md"]
_code = None
try:
    R._restart_self()
except SystemExit as e:
    _code = e.code
finally:
    R.subprocess.call = _orig_call
    sys.argv = _saved_argv
ok(_code == 0, "TC-UPD-27 透传子进程退出码", _code)
ok("--recheck" in _got.get("argv", []), "TC-UPD-28 重跑带着 --recheck（不再变首审）", _got.get("argv"))
ok("--prev-report" in _got.get("argv", []), "TC-UPD-29 基线参数也原样带走", _got.get("argv"))
ok(_got.get("env", {}).get("SR_AUTO_UPDATED") == "1",
   "TC-UPD-30 打上「已自动更新」标记，防二次更新", _got.get("env"))

# ------------------------------------------------- 9. 源码哨兵
print("\n== 9. 哨兵：旧行为不许回来 ==")
src = "\n".join(
    p.read_text(encoding="utf-8")
    for p in [SRC / "scripts" / "review.py", *sorted((SRC / "scripts").glob("sr_*.py"))]
)
ok("不是最新版本，拒绝运行" not in src,
   "TC-UPD-31 不再「拒绝运行、让人自己 update」")
ok('== "restart"' in src and "_restart_self()" in src,
   "TC-UPD-32 main 里接上了 restart 分支")
ok("_audit_lock_acquire(" in src and "_audit_running()" in src,
   "TC-UPD-33 audit 与 update 两边都用同一把锁")

skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("审核进行中" in skill and "不要更新" in skill,
   "TC-UPD-34 SKILL 写明审核进行中不要更新")
ok("自动更新" in skill, "TC-UPD-35 SKILL 写明开跑前会自动更新再跑")

print(f"\n== 汇总：PASS {PASS} / FAIL {FAIL} ==")
sys.exit(0 if FAIL == 0 else 1)
