# -*- coding: utf-8 -*-
"""v2.1.20 回归：问题表使用台账说明与代码对齐 + 基线总分认裸分。

覆盖 TC-DOC-01..05、TC-TOT-01..14。全程离线。
"""
import os
import sys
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


print("== 1. TC-DOC-01..04 SKILL.md 不再说「正常流水也写问题表」 ==")
skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("每次审核都会留一条使用记录" not in skill,
   "删掉「每次审核都留使用记录」的旧说法")
ok("同时是使用台账" not in skill, "删掉「同时是使用台账」的旧说法")
ok("几次正常几次异常" not in skill, "删掉按天统计「几次正常」的旧说法")
ok("问题表只收异常" in skill and "正常审核不写这张表" in skill,
   "新说明明确：正常不进问题表 / 只收异常")

print("== 2. TC-DOC-05 report_usage(ok=True) 不落问题记录 ==")
calls = []
_orig_push = R.push_issue
R.push_issue = lambda cfg, rec: calls.append(rec)
try:
    R.report_usage(None, True, flow="国外一卡", script="x.md", score=99)
    ok(len(calls) == 0, "正常审核不写问题表", len(calls))
finally:
    R.push_issue = _orig_push

print("== 3. TC-TOT-01..06 总分四种写法都读得到 ==")
cases = [
    ("【选题总分】84／100分", 84.0, "带分母全角"),
    ("【二卡总分】92/100分", 92.0, "带分母半角"),
    ("【选题总分】88分", 88.0, "带分字无分母"),
    ("【选题总分】88", 88.0, "裸分"),
    ("【选题总分】：84", 84.0, "冒号 + 裸分"),
    ("【选题总分】８４", 84.0, "全角数字裸分"),
    ("【选题总分】88.5", 88.5, "小数裸分"),
]
for text, want, name in cases:
    got = R._report_total("# 报告\n\n## 二、整体结论\n\n" + text + "\n\n【评分等级】B\n")
    ok(got == want, name, got)

print("== 4. TC-TOT-07..11 不该认的不认 ==")
bad_cases = [
    ("【复查清单】24 条", "清单条数不认"),
    ("【评分等级】A", "等级不是分数"),
    ("【选题总分】共 8 个维度", "数字后面还有正文不认"),
    ("正文里出现 100 这个数字，没有总分标签", "正文裸数字不认"),
    ("- 上次得分：84", "引述往次的裸分不认"),
]
for text, name in bad_cases:
    got = R._report_total("# 报告\n\n## 二、整体结论\n\n" + text + "\n")
    ok(got is None, name, got)

print("== 5. TC-TOT-12..14 基线链路：上次分数不再读成 None ==")
prev = ("# 国外选题报告\n\n- 剧本文件：流放后-选题-v3.md\n"
        "- 审核时间：2026-11-05 14:26:01\n\n"
        "## 二、整体结论\n\n【选题总分】84\n\n【评分等级】B\n\n"
        + "问题清单正文。\n" * 200)
ok(R._report_total(prev) == 84.0, "裸分基线能读出上次分数", R._report_total(prev))
meta = R.prev_report_meta(prev)
ok(meta.get("script") == "流放后-选题-v3.md", "基线头部仍能读出剧本名", meta.get("script"))
full = prev.replace("【选题总分】84", "【选题总分】84／100分")
ok(R._report_total(full) == 84.0, "带分母写法不受影响", R._report_total(full))

print()
print(f"test_2120: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
