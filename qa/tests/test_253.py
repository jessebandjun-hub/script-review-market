# -*- coding: utf-8 -*-
"""v2.5.3 回归：复查「## 复查对照」/「【复查对照】」不污染评分区间，上次扣分不误当维度分。"""
import os
import sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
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


# TC-253-01: 复现 2026-12-18《魅魔宿主演技过人》161-200集 真实形态（## 二、整体结论 后紧跟无编号 ## 复查对照）
rep_unnumbered_h2 = """# 海外200集161-200集报告（复查）

## 一、审核范围
第161—200集，40集正文完整通读

## 二、整体结论（评分汇总）
【161-200集总分】96／100分
【主线方向与最终收束】29／30分
【人物选择、代价与前后连续性】24／25分
【大结局与核心看点兑现】34／35分
【海外本土化一致性】9／10分
报告结论：通过
- 最终审核结论：直接通过

## 复查对照
复查①
上次问题：问题01，献祭缺少因果；上次定性：必须修改；上次扣分：10分。
本次结论：已修复
扣分变化：上次该项合计扣10分 → 本次该项扣0分。
复查②
上次问题：问题02，记忆解释冲突；上次定性：必须修改；上次扣分：4分。
本次结论：已修复
复查清单 2 条｜已修复 2｜部分修复 0｜未修改 0｜无法核实 0｜上次问题 2 条
"""
m1 = R.check_report_math(rep_unnumbered_h2)
ok(
    m1["ok"] and m1["total"] == 96.0 and m1["sum"] == 96.0 and m1["dims"] == 4,
    "TC-253-01 ## 复查对照 即时截断评分区间，上次扣分10分/4分不误当维度分",
    m1,
)

# TC-253-02: 方括号 【复查对照】 同样截断评分区间
rep_bracket = rep_unnumbered_h2.replace("## 复查对照", "【复查对照】")
m2 = R.check_report_math(rep_bracket)
ok(
    m2["ok"] and m2["total"] == 96.0 and m2["sum"] == 96.0 and m2["dims"] == 4,
    "TC-253-02 【复查对照】 即时截断评分区间，4 维度精确合计 96/100",
    m2,
)

# TC-253-03: 即使缺少「二、整体结论」标题回退全文扫描，_META_DIM_STRICT 也兜底过滤「上次定性：必须修改；上次扣分」
rep_no_sec = rep_unnumbered_h2.replace("## 二、整体结论（评分汇总）", "## 评分汇总")
m3 = R.check_report_math(rep_no_sec)
ok(
    m3["ok"] and m3["total"] == 96.0 and m3["sum"] == 96.0 and m3["dims"] == 4,
    "TC-253-03 缺二节标题回退全文扫描时，上次扣分/必须修改仍被 _META_DIM_STRICT 过滤",
    m3,
)

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
