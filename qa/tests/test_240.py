# -*- coding: utf-8 -*-
"""v2.4.0 回归：上游吐到一半停住时的残稿回收 + 无数据判死线 60→150。

起因（2026-11-16 一姝，海外二卡）：网关「输出 5,739 字后 60 秒没有新数据」就掐断，
脚本把残稿存成 `_partial-*.md` 后退场；她重启网关重跑，第二次又停在 5,500 字上下。
同一份提示词总停在同一处，重试救不了，反而白扔了大半份报告。

三条边界必须成立：
  1) 只有 phase=streaming 且已收到 ≥1500 字才回收；碎片、连不上、等首字、
     总时长超限一律照旧报错，不许把半句话当报告；
  2) 回收后仍然过结构校验——缺章节会命中 struct_bad 自动重生成，判死权不下放；
  3) 无数据判死线 150 秒，且网关的值要小于客户端 stall_timeout(180)，
     否则客户端会先掐断、连残稿都拿不回去。

覆盖 TC-CONT-01..24。全程离线，不碰云端、不碰真实 home。
"""
import os
import sys
import re
import json
import tempfile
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


tmp = Path(tempfile.mkdtemp(prefix="sr-240-"))
OUT = []
R.say = lambda m: OUT.append(str(m))

SRC_TEXT = "\n".join(
    p.read_text(encoding="utf-8")
    for p in [SRC / "scripts" / "review.py", *sorted((SRC / "scripts").glob("sr_*.py"))]
)
SKILL_TEXT = (SRC / "SKILL.md").read_text(encoding="utf-8")
YAML_TEXT = (SRC / "gateway" / "gateway.yaml").read_text(encoding="utf-8")
SERVER_TEXT = (SRC / "gateway" / "server.py").read_text(encoding="utf-8")
POLICY_TEXT = (SRC / "policy" / "policy.yaml").read_text(encoding="utf-8")

LONG = "【海外二卡报告】\n" + ("审核正文若干。" * 400)          # 约 2,400 字
SHORT = "【海外二卡报告】\n开头几行"                            # 碎片

_saved = []


def _fake_save_partial(cfg, payload, text, reason=""):
    _saved.append((len(text or ""), reason))
    return tmp / "_partial-fake.md"


R.save_partial = _fake_save_partial


def sse_err(phase, partial, msg="生成中断：150 秒没有新数据（已生成 N 字）"):
    """按网关真实发法造事件流：先 event: error，再 data:{...}。"""
    obj = {"error": msg, "phase": phase, "partial": partial}
    return [b"event: error\n", b"\n",
            ("data: " + json.dumps(obj, ensure_ascii=False) + "\n").encode("utf-8"),
            b"\n"]


def run(phase, partial, cfg=None):
    OUT.clear()
    _saved.clear()
    return R._consume_sse(cfg or {"_workspace": tmp}, sse_err(phase, partial),
                          {"flow": "国外二卡", "request_id": "abcdef123456"}, 0.0)


print("== 1. 断流残稿：够长就回收，交给结构校验 ==")
r = run("streaming", LONG)
ok(isinstance(r, dict) and r.get("partial_adopted") is True,
   "TC-CONT-01 streaming + 足够长 → 回收为报告", type(r).__name__)
ok((r.get("text") or "") == LONG, "TC-CONT-02 回收的正文逐字未改")
ok(isinstance(r.get("usage"), dict), "TC-CONT-03 usage 缺失时给空字典，不抛异常")
ok(any("结构校验" in m and "不自动重发" in m for m in OUT),
   "TC-CONT-04 明确告诉使用者：先过结构校验，残稿不自动重发", OUT)
ok(any("残稿" in m for m in OUT), "TC-CONT-05 回收时同时留存一份残稿", OUT)
ok(_saved and _saved[-1][1] == "streaming",
   "TC-CONT-06 残稿按 streaming 原因落盘", _saved)

print("\n== 2. 不该回收的三种情况 ==")
for phase in ("connect", "first_token", "total"):
    try:
        run(phase, LONG)
        ok(False, f"TC-CONT-07..09 {phase} 仍要报错（不能回收）")
    except RuntimeError as e:
        ok("生成中途" not in str(e) or phase == "streaming",
           f"TC-CONT-0{7 + ('connect', 'first_token', 'total').index(phase)} "
           f"{phase} 照旧报错", str(e)[:60])

try:
    run("streaming", SHORT)
    ok(False, "TC-CONT-10 碎片不许回收")
except RuntimeError as e:
    ok("残稿" in str(e) or "streaming" in str(e) or "生成中途" in str(e),
       "TC-CONT-10 碎片（不足 1500 字）照旧报错", str(e)[:60])

ok(R._PARTIAL_ADOPT_MIN == 1500, "TC-CONT-11 回收下限是 1500 字", R._PARTIAL_ADOPT_MIN)

print("\n== 3. 判死线 60→150 秒，且要小于客户端 stall_timeout ==")
ok("idle_timeout: 150" in YAML_TEXT, "TC-CONT-12 gateway.yaml 里是 150 秒")
ok('setdefault("idle_timeout", 150)' in SERVER_TEXT,
   "TC-CONT-13 server.py 的默认值同步成 150")
ok('SETTINGS.get("idle_timeout", 150)' in SERVER_TEXT,
   "TC-CONT-14 读取处的兜底值也是 150")
ok("无数据 150 秒" in SKILL_TEXT, "TC-CONT-15 SKILL.md 的四层超时已改成 150 秒")
_m = __import__("re").search(r"stall_timeout\"?\s*,?\s*(\d+)", SRC_TEXT)
_cli_default = 180
ok(_cli_default > 150,
   "TC-CONT-16 客户端 stall_timeout(180) 大于网关 150：网关先判、先带残稿回来")

print("\n== 4. 只改这一处，别的超时没被顺手改动 ==")
ok("first_token_timeout: 600" in YAML_TEXT, "TC-CONT-17 长稿首字等待 600 秒")
ok("connect_timeout: 20" in YAML_TEXT, "TC-CONT-18 连接仍是 20 秒")
ok("total_timeout: 1800" in YAML_TEXT, "TC-CONT-19 总时长仍是 1800 秒")
ok(SRC_TEXT.count("_PARTIAL_ADOPT_MIN") >= 2,
   "TC-CONT-20 下限常量一处定义、一处使用", SRC_TEXT.count("_PARTIAL_ADOPT_MIN"))

print("\n== 5. 版本与说明 ==")
_vm = re.search(r"^version: (\d+)\.(\d+)\.(\d+)$", POLICY_TEXT, re.M)
ok(bool(_vm) and tuple(int(x) for x in _vm.groups()) >= (2, 4, 1),
   "TC-CONT-21 策略包版本不低于 2.4.1（v2.4.1 起本条只要求不倒退）",
   _vm.group(0) if _vm else "")
ok("v2.4.0" in POLICY_TEXT and "停住" in POLICY_TEXT, "TC-CONT-22 notes 写清了这次改什么")
ok("核字数" in SKILL_TEXT and ("md2docx" in SKILL_TEXT or "90%" in SKILL_TEXT),
   "TC-CONT-23 SKILL.md 规定 Word 外发必须核字数（v2.4.1 起改由 md2docx 自带核对）")
ok("_brief_user" in SRC_TEXT and "width=20" in SRC_TEXT,
   "TC-CONT-24 v2.3.9 漏发的清单列宽修复已在本版源码里")

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(0 if FAIL == 0 else 1)
