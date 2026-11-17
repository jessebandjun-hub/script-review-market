# -*- coding: utf-8 -*-
"""v2.4.2 回归：报告头「关卡状态」把「未出分」当成「未达 90」，还把这次算进今日机会。

起因（2026-11-17 一张截图，《未婚夫被假千金撬走后…》国外选题复查）：
报告头写着「第 2 次 · 本次未出分，未达 90（唯一通过线）→ 不放行，不得进入下一关；
本关卡今日 2 次机会已用完，今日不得再次审核」，而同一轮脚本在终端打的是
「[关卡] 今日剩余 1 次」。同一次审核两套口径，作者按报告头那句就不敢再送了。

根因是一句话里混了两套数法：
  - `gate_attempt_no`（8422 行）= 已出分次数 + 1，是「今天第几次送审」；
  - 账本的 `gate_state()`（7648 行）= 只有出了分的记录才算一次机会。
本次未出分 → 账本有效次数仍是 1 → 今日还剩 1 次；报告头却拿「第几次送审」去比上限，
2 >= 2 就印「已用完」。

本版两件事：
  1. 把那段拼字符串抽成纯函数 `gate_status_line()`，输入换成**本次跑完之后**的有效
     出分次数（`attempts + 本次是否计分`），未出分单独一套话术（不计成绩、不占机会、
     还剩几次）。抽出来是为了能测——之前内联在 `audit()` 里，一行都测不到。
  2. 「按报告修改后用第 2 次机会复查」原先写死「第 2 次」，改按实际序号算，
     免得追加额度下第三、四次机会也被写成「第 2 次」。

覆盖 TC-GST-01..16。离线执行，不调模型、不碰云端。
"""
import os
import re
import sys
from datetime import datetime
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
LINE = "国外"
GATE = "topic"
PROJ = "《测试剧》"


def line(**kw):
    args = dict(project=PROJ, line=LINE, gate=GATE, attempt_no=1, score=None,
                cap=2, attempts_after=0, blocked=False, verdict={})
    args.update(kw)
    return R.gate_status_line(**args)


# ── 函数存在性（这一条在未修的版本上必红，是「先落用例」的那条）────────────
ok(hasattr(R, "gate_status_line"), "TC-GST-01 gate_status_line() 已抽出为纯函数")

if not hasattr(R, "gate_status_line"):
    print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
    sys.exit(1)

# ── 未出分：不算「未达 90」，不占机会，还剩几次要说清 ────────────────────
s = line(attempt_no=2, score=None, attempts_after=1, cap=2)
ok("未出分" in s, "TC-GST-02 未出分如实写「未出分」", s)
ok("未达" not in s, "TC-GST-03 未出分不再写成「未达 90」", s)
ok("不占今日机会" in s, "TC-GST-04 未出分写明不占今日机会", s)
ok("还剩 1 次" in s, "TC-GST-05 未出分写明今日还剩 1 次", s)
ok("机会已用完" not in s, "TC-GST-06 截图那一轮不再印「机会已用完」", s)
ok("第 2 次" in s, "TC-GST-07 送审序号照旧（第 2 次送审）", s)

# 真的用完了才说用完
s = line(attempt_no=3, score=None, attempts_after=2, cap=2)
ok("机会已用完" in s and "明天" in s, "TC-GST-08 真的用完才印「已用完、明天重新计算」", s)
ok("还剩" not in s, "TC-GST-09 用完时不再说还剩几次", s)

# ── 出了分但未达线：旧文案原样保留（只把判断换成跑完之后的次数）─────────
s = line(attempt_no=2, score=70, attempts_after=2, cap=2)
ok("本次 70 分" in s and "未达 90" in s, "TC-GST-10 未达线照旧写「本次 70 分，未达 90」", s)
ok("机会已用完" in s, "TC-GST-11 未达线且用完 → 提示今日不得再次审核", s)
s = line(attempt_no=1, score=70, attempts_after=1, cap=2)
ok("机会已用完" not in s, "TC-GST-12 未达线但还有机会 → 不印「已用完」", s)

# ── 通过 / 分数够但结论不放行 两档不许被改坏 ───────────────────────────
s = line(attempt_no=1, score=95, attempts_after=1, cap=2, verdict={"verdict": "pass"})
ok("本关通过" in s and "允许进入下一关" in s, "TC-GST-13 95 分 + 直接通过 → 本关通过", s)
ok("未出分" not in s, "TC-GST-14 通过档不出现「未出分」", s)
s = line(attempt_no=2, score=95, attempts_after=2, cap=3,
         blocked=True, verdict={"verdict": "recheck"})
ok("不放行" in s and "修改后复审" in s, "TC-GST-15 95 分但结论不放行 → 不放行", s)
ok("第 3 次机会复查" in s, "TC-GST-16 复查序号按实际算（追加额度下不再写死第 2 次）", s)

# ── 口径一致：账本 / 终端 / 报告头三处必须同一个数 ──────────────────────
day = datetime.now().strftime("%Y-%m-%d")
data = {"projects": {PROJ: [
    {"line": LINE, "gate": GATE, "day": day, "ts": day + " 10:00:00",
     "attempt": 1, "score": 70, "void": False, "recheck": False},
    {"line": LINE, "gate": GATE, "day": day, "ts": day + " 10:20:00",
     "attempt": 2, "score": None, "void": False, "recheck": True},
]}}
st = R.gate_state(data, PROJ, LINE, GATE, day)
ok(st["attempts"] == 1, "TC-GST-17 账本仍只把出了分的算一次机会",
   f"attempts={st['attempts']}")

# 报告头调用点：必须传「跑完之后的有效次数」，不许再用送审序号
_call = re.search(r"append\(\s*gate_status_line\((?:[^()]|\([^()]*\))*\)", REVIEW_TEXT)
ok(bool(_call), "TC-GST-18 audit() 里调用了 gate_status_line")
src = _call.group(0) if _call else ""
ok("attempts_after" in src, "TC-GST-19 调用点传的是 attempts_after", src)
_flat = re.sub(r"\s+", " ", REVIEW_TEXT)
m = re.search(r"_attempts_after = _gst\[\"attempts\"\] \+ \( ([^)]*)\)", _flat)
ok(bool(m) and "score is not None" in m.group(1) and "struct_bad" in m.group(1),
   "TC-GST-20 attempts_after 只在本次确实计分时才 +1", m.group(1) if m else _flat[:0])
ok("gate_attempt_no >= _cap" not in REVIEW_TEXT,
   "TC-GST-21 报告头不再拿送审序号判「机会已用完」")

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
