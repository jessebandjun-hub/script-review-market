# -*- coding: utf-8 -*-
"""v2.1.18 回归：安装目录里 review.py 与 policy_guard.py 版本不齐时先自愈、再报人话。

覆盖 TC-GRD-01..05。全程离线，不碰真实安装目录（把 SKILL_DIR 指到临时目录）。
"""
import os
import sys
import io
import types
import tempfile
import contextlib
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
import review as R

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


tmp = Path(tempfile.mkdtemp(prefix="sr-2118-"))
_orig_guard = R.policy_guard
_orig_dir = R.SKILL_DIR
_orig_import = __import__("importlib").import_module


class OldGuard:
    """旧版 policy_guard：有 load_and_verify，没有 enforce。"""
    __file__ = "C:/Users/x/plugin/skills/script-review/scripts/policy_guard.py"

    @staticmethod
    def load_and_verify(d):
        return "ok", {}, "ok"


print("== 1. TC-GRD-01 正常情况直接返回，不折腾 ==")
good = types.SimpleNamespace(enforce=lambda cfg: {"version": "2.1.18"},
                             __file__="good.py")
R.policy_guard = good
ok(R.guard_module() is good, "有 enforce 时原样返回")

print("== 2. TC-GRD-02 缺 enforce → 清缓存重载一次自愈 ==")
fake_scripts = tmp / "fake-skill" / "scripts"
(fake_scripts / "__pycache__").mkdir(parents=True)
(fake_scripts / "__pycache__" / "policy_guard.cpython-311.pyc").write_bytes(b"old")
R.SKILL_DIR = tmp / "fake-skill"
R.policy_guard = OldGuard()
reloaded = types.SimpleNamespace(enforce=lambda cfg: {"version": "2.1.18"},
                                 __file__="reloaded.py")
import importlib as _il
calls = []


def fake_import(name):
    calls.append(name)
    return reloaded


_il.import_module = fake_import
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    got = R.guard_module()
ok(got is reloaded, "自愈后拿到可用模块")
ok(calls == ["policy_guard"], f"重新导入了 policy_guard -> {calls}")
ok(not (fake_scripts / "__pycache__").exists(), "旧的 __pycache__ 被清掉")
ok("重新加载" in buf.getvalue(), f"提示已自愈 -> {buf.getvalue()[:50]}")

print("== 3. TC-GRD-03 自愈也失败 → 说人话 + 退出码 1 ==")
R.policy_guard = OldGuard()
_il.import_module = lambda name: OldGuard()      # 重新导入还是旧版
buf = io.StringIO()
code = None
try:
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(io.StringIO()):
        R.guard_module()
except SystemExit as e:
    code = e.code
msg = buf.getvalue()
ok(code == 1, f"退出码 1 -> {code}")
ok("安装不完整" in msg, f"标题说清是安装问题 -> {msg[:40]}")
ok("不是同一个版本" in msg, "指出两个文件版本不齐")
ok("policy_guard.py" in msg, "指出是哪个文件（含路径）")
ok("__pycache__" in msg and "update" in msg, "给出删缓存与重装两步")

print("== 4. TC-GRD-04 导入直接抛异常也不崩栈 ==")
R.policy_guard = OldGuard()


def boom(name):
    raise ImportError("no module")


_il.import_module = boom
buf = io.StringIO()
code = None
try:
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(io.StringIO()):
        R.guard_module()
except SystemExit as e:
    code = e.code
ok(code == 1 and "安装不完整" in buf.getvalue(), f"导入失败也给人话 -> {buf.getvalue()[:40]}")

print("== 5. TC-GRD-05 主流程走的是 guard_module（不再是裸 policy_guard）==")
src = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")
ok("guard_module().enforce(" in src, "main 里调用 guard_module()")
ok("global policy_guard" in src, "自愈时会替换全局引用")

_il.import_module = _orig_import
R.policy_guard = _orig_guard
R.SKILL_DIR = _orig_dir

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(0 if FAIL == 0 else 1)
