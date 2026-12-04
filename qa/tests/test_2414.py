# -*- coding: utf-8 -*-
"""v2.4.14 回归：复查清单计数去重 + 逐条标签括号写法 + 篇幅数字口径归一。

来源：2026-11-26 Andy（eb5b07）09:21 上报，国内三卡复查 20261126-092027（v2.4.11）：
1) 「上次报告里有 11 处必须修改，本次只认了 9 条」——基线 150909 的【必须修改】
   共 9 条清单项，另有「十七、修改优先级」把其中 2 条重复列一次，`count_prev_issues`
   数【必须修改】字面出现次数（11）导致虚高；应按清单条目去重后计。
2) 「正文有 1 条复查条目没写本次结论」——9 条复查①②…⑨逐条写
   `【本次结论】已修复`（方括号写法，无冒号），`_ITEM_RESULT_RE` 只认「本次结论：」，
   落回 `_seen` 单标签兜底；第 9 条段落吞进后续章节里的「部分修复」叙述，两个标签
   同时出现 → 认不出 → 8/9。应让 `_ITEM_RESULT_RE` 认「【本次结论】已修复」。
3) 【篇幅】写全本正文 33,064 字，脚本注入的事实写 35,124 字——模型没照抄脚本数字。
   报告落盘前用脚本精确统计归一篇幅数字（与「字数不交给模型数」设计一致）。

全程离线，不碰云端、不花钱、不推群。
"""
import importlib.util
import os
import sys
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


print("== TC-CNT-A 基线清单条目去重（11 vs 9）==")
# 基线 150909 的【必须修改】实际挂在复查对照的 9 条「本次结论：部分修复/已修复」上；
# 「十七、修改优先级」把其中 2 条又列一遍。字面 count 得 11，去重后应为 9。
BASE_TAIL = """## 十七、修改优先级
【必须修改】
１．第４５集补明周海事后砍碎、焚烧断缆的原因。
２．第４７集补足滩涂租约争议的后续核查处理。
【建议修改】
无。
"""

def mk_baseline(n=9):
    """造基线报告：n 条【上次问题】各带一次定性为【必须修改】，末尾重复列 2 条。"""
    cn = R._CN_NUM
    body = ["# 国内完本复查报告", "## 复查对照"]
    for i in range(n):
        body.append(f"复查{cn[i]}")
        body.append(f"【上次问题】第{i+1}处，上次定性为【必须修改】；扣分。")
        body.append("【本次结论】部分修复。")
        body.append("【本次证据】略。")
    body.append(BASE_TAIL)
    body.append("复查清单9条｜已修复7｜部分修复2｜未修改0｜无法核实0｜上次问题9条")
    return "\n".join(body)


base = mk_baseline(9)
# 字面计数确实是 11（9 条正文 + 优先级标题 1 + 放行叙述里可能还有）；核心是去重后为 9。
got = R.count_prev_issues(base)
ok(got == 9, "TC-CNT-A1 基线 9 条 + 优先级重复 2 条 → 去重后 9", got)

# 一份复查报告：核对行写「上次问题9条」，正文认 9 条；不应再报 11 vs 9 的告警。
NEW_RECHECK = mk_baseline(9).replace("部分修复。", "已修复。")
v = R.recheck_verify(base, NEW_RECHECK, prev_score=99.0)
_bad = [p for p in v["problems"] if "处必须修改，本次只认了" in p]
ok(not _bad, "TC-CNT-A2 去重后不再误报 11 vs 9", _bad)
ok(v["prev_items"] == 9, "TC-CNT-A3 machine block 上次条数 = 9", v["prev_items"])

# 真漏项仍要报：基线 9 条、本次核对行只认 5 条 → 保留告警。
FEWER = mk_baseline(9).replace("复查清单9条｜已修复7｜部分修复2｜未修改0｜无法核实0｜上次问题9条",
                                "复查清单5条｜已修复5｜部分修复0｜未修改0｜无法核实0｜上次问题5条")
v2 = R.recheck_verify(base, FEWER, prev_score=99.0)
_bad2 = [p for p in v2["problems"] if "处必须修改，本次只认了" in p]
ok(bool(_bad2), "TC-CNT-A4 真少认（9→5）仍告警", v2["problems"])

# 真实基线的第 9 条写「定性为【建议修改】」+「不列【必须修改】」，末尾还有
# 修改优先级重列章节——两者都不该把这一条算成必须修改。
MIXED = mk_baseline(9).replace(
    "【上次问题】第9处，上次定性为【必须修改】；扣分。",
    "【上次问题】第9处，上次定性为【建议修改】；仅提示，不列【必须修改】。")
ok(R.count_prev_issues(MIXED) == 8,
   "TC-CNT-A5 建议修改/不列/重列章节都不算必须修改", R.count_prev_issues(MIXED))


print("== TC-CNT-B 逐条结论括号写法（8/9）==")
# 真实报告 092027：9 条「复查①…⑨」，每条写【本次结论】已修复（方括号、无冒号）。
# 第 9 条后接「第三块：仍未解决 / 部分修复问题本次均已完成闭环」，旧逻辑把两个标签都看到。
def mk_bracket_items(n=9):
    cn = R._CN_NUM
    body = ["## 复查对照"]
    for i in range(n):
        body.append(f"#### 复查{cn[i]}")
        body.append(f"【上次问题】第{i+1}处问题。")
        body.append("【本次结论】已修复。")
        body.append("【本次证据】略。")
        body.append("【扣分变化】上次扣1分→本次扣0分。")
    body.append("### 第三块：仍未解决")
    body.append("无。上次两项部分修复问题本次均已完成闭环。")
    body.append("### 第四块：本次新发现")
    body.append("无。")
    body.append("复查清单9条｜已修复9｜部分修复0｜未修改0｜无法核实0｜上次问题9条")
    return "\n".join(body)


br = mk_bracket_items(9)
c = R.count_item_labels(br)
ok(c is not None and c["n"] == 9, "TC-CNT-B1 括号写法认出 9 条", c)
ok(c is not None and c["labeled"] == 9, "TC-CNT-B2 括号写法 9 条全认标签", c)
ok(c is not None and c["fixed"] == 9 and c["partial"] == 0,
   "TC-CNT-B3 9 条全判已修复，不被后续章节的「部分修复」污染", c)

v3 = R.recheck_verify(base, br, prev_score=99.0)
_unread = [p for p in v3["problems"] if "没写「本次结论" in p]
ok(not _unread, "TC-CNT-B4 不再误报「1 条没写本次结论」", v3["problems"])

# 冒号写法仍需兼容（旧测试口径）
COLON = """复查对照
复查①
本次结论：已修复。
复查②
本次结论：已修复。
复查③
本次结论：部分修复。
复查清单3条｜已修复2｜部分修复1｜未修改0｜无法核实0｜上次问题3条
"""
c2 = R.count_item_labels(COLON)
ok(c2 is not None and c2["fixed"] == 2 and c2["partial"] == 1,
   "TC-CNT-B5 冒号写法仍兼容", c2)


print("== TC-CNT-C 篇幅数字归一 ==")
# 脚本注入 35124，模型报告正文写 33064 → 落盘前归一为脚本数。
BODY = "第1集\n" + "甲" * 35118 + "\n第2集\n" + "乙" * 100
total = R._nonspace_len(BODY)
REPORT_BAD = """# 国内三卡报告
## 一、审核范围
【篇幅】全本正文33,064字，实际2集，均值16559字，处于约定区间内。
## 二、整体结论
【三卡总分】99／100分
"""
if hasattr(R, "reconcile_length_facts"):
    fixed, note = R.reconcile_length_facts(REPORT_BAD, BODY, "full_cn")
    ok(f"{total:,}" in fixed and "33,064" not in fixed,
       "TC-CNT-C1 篇幅数字归一为脚本统计值", (total, note))
    ok(bool(note), "TC-CNT-C2 归一后给出说明", note)
    # 数字全对时不改、不给说明（总字数 35,224 / 两集均值 17,609）。
    REPORT_OK = REPORT_BAD.replace("33,064", f"{total:,}").replace("16559", "17609")
    fixed2, note2 = R.reconcile_length_facts(REPORT_OK, BODY, "full_cn")
    ok(fixed2 == REPORT_OK and not note2, "TC-CNT-C3 数字一致时不改正文")
    # 真实报告里均值和逐集范围也常跟总字数一起错，必须一起归一，
    # 否则改完总字数反而造出「35,224 字 / 均值 8,222」这种新矛盾。
    REPORT_SPAN = REPORT_OK.replace(
        "处于约定区间内。", "处于约定区间内。单集字数为651—1,191字。")
    bad_span = REPORT_SPAN.replace(f"{total:,}", "33,064").replace("17609", "822")
    fixed4, _ = R.reconcile_length_facts(bad_span, BODY, "full_cn")
    ok(f"单集字数为100—{35118:,}字" in fixed4,
       "TC-CNT-C5 逐集范围一并归一", fixed4)
    # 不认得的流程原样返回
    fixed3, note3 = R.reconcile_length_facts(REPORT_BAD, BODY, "topic_cn")
    ok(fixed3 == REPORT_BAD and not note3, "TC-CNT-C4 非篇幅流程不动")
else:
    ok(False, "TC-CNT-C1 reconcile_length_facts 未实现")
    ok(False, "TC-CNT-C2 归一说明未实现")
    ok(False, "TC-CNT-C3 数字一致时不改正文")
    ok(False, "TC-CNT-C4 非篇幅流程不动")

print(f"\n结果：PASS={PASS} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
