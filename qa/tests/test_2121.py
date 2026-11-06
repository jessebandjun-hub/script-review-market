# -*- coding: utf-8 -*-
"""v2.1.21 回归：逐条对账不再把「条数闭合但标签分类不同」的报告判死。

覆盖 TC-LBL-01..12。全程离线。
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


CN = ("①②③④⑤⑥⑦⑧⑨⑩⑪⑫⑬⑭⑮⑯⑰⑱⑲⑳"
      + "".join(chr(0x3251 + i) for i in range(15))
      + "".join(chr(0x32B1 + i) for i in range(15)))
DIMS = ("【三卡总分】92／100分\n【题材合规】20／20分\n【结构节奏】20／20分\n"
        "【人物动机】20／20分\n【台词质量】18／20分\n【爽感密度】14／20分\n")
PREV = "## 二、整体结论\n【三卡总分】80／100分\n上次报告的问题清单。\n"


def make(labels, summary=None, style="cn", n_line=None):
    """labels 是每条自己的「本次结论」；summary 是核对行里写的四类汇总。"""
    rows = []
    for i, lab in enumerate(labels):
        if style == "table":
            rows.append(f"| {i + 1} | 第{i + 1}条问题 | 本次结论：{lab} |")
        else:
            head = f"复查{CN[i]} 第{i + 1}条问题"
            rows.append(f"### {head}\n- 本次结论：{lab}\n- 说明：已按要求修改。\n")
    n = n_line if n_line is not None else len(labels)
    a, b, c, d = summary if summary else (
        labels.count("已修复"), labels.count("部分修复"),
        labels.count("未修改"), labels.count("无法核实"))
    cnt = (f"复查清单 {n} 条｜已修复 {a}｜部分修复 {b}｜未修改 {c}｜"
           f"无法核实 {d}｜上次问题 3 条")
    return ("## 二、整体审核结论\n" + DIMS + "\n## 三、复查对照\n"
            + "\n".join(rows) + "\n" + cnt)


def label_hard(v):
    return [p for p in v["hard"] if "逐条条目统计不一致" in p]


def mark_hard(v):
    return [p for p in v["hard"] if "正文只数到" in p]


print("== 1. TC-LBL-01/02 真实事故 A：22 条，汇总 11/4/5/2、逐条 14/6/2/0 ==")
labels_a = ["已修复"] * 14 + ["部分修复"] * 6 + ["未修改"] * 2
rep_a = make(labels_a, summary=(11, 4, 5, 2))
v = R.recheck_verify(PREV, rep_a, prev_score=80)
ok(v["marks"] == 22, f"条目数读到 22 -> {v['marks']}")
ok(v["count"]["n"] == 22, "核对行 22 条", v["count"])
ok(all(isinstance(v["count"].get(k), int)
       for k in ("fixed", "partial", "unfixed", "unknown")), "四类汇总都读到了")
ok(len(label_hard(v)) == 0, "标签分类不同不再判结构不合格", v["hard"])
ok(any("逐条条目统计不一致" in p and "人工核对" in p for p in v["problems"]),
   "差异仍写进报告供人工核对", v["problems"])

print("== 2. TC-LBL-03/04 真实事故 B：20 条，汇总 14/4/2/0、逐条 13/5/2/0 ==")
labels_b = ["已修复"] * 13 + ["部分修复"] * 5 + ["未修改"] * 2
rep_b = make(labels_b, summary=(14, 4, 2, 0))
v = R.recheck_verify(PREV, rep_b, prev_score=80)
ok(v["marks"] == 20, f"条目数读到 20 -> {v['marks']}")
ok(len(label_hard(v)) == 0, "标签分布不一致不判死", v["hard"])
ok(any("逐条条目统计不一致" in p for p in v["problems"]), "保留差异提示")

print("== 3. TC-LBL-05/06 正文条目一个都数不到：可能是换了编号写法，不该判死 ==")
rep_c = make(["已修复"] * 22, summary=(11, 4, 5, 2), style="table")
v = R.recheck_verify(PREV, rep_c, prev_score=80)
ok(v["marks"] == 0, f"确实一个都没数到 -> {v['marks']}")
ok(len(mark_hard(v)) == 0, "数不到 ≠ 没写：不判结构不合格", v["hard"])
ok(any("正文只数到" in p and "人工核对" in p for p in v["problems"]),
   "仍提示人工核对条目数", v["problems"])

print("== 4. TC-LBL-07 真漏条目（只写了 10 条却报 22 条）仍然判死 ==")
rep_d = make(["已修复"] * 10, summary=(22, 0, 0, 0), n_line=22)
v = R.recheck_verify(PREV, rep_d, prev_score=80)
ok(len(mark_hard(v)) == 1, "条数确实不够仍判 hard", v["hard"])

print("== 5. TC-LBL-08..10 其它硬校验没被一起放水 ==")
rep_e = make(["已修复"] * 22, summary=(11, 4, 5, 2))  # 11+4+5+2=22 不矛盾
rep_e_bad = rep_e.replace("复查清单 22 条", "复查清单 21 条")
v = R.recheck_verify(PREV, rep_e_bad, prev_score=80)
ok(any("核对行自相矛盾" in p for p in v["hard"]), "核对行自己加错仍判 hard", v["hard"])
v = R.recheck_verify(PREV, make(["已修复"] * 22).replace("92／100分", "80／100分", 1),
                     prev_score=80)
ok(any("维度分加起来" in p for p in v["hard"]), "维度分 ≠ 总分仍判 hard", v["hard"])
two = make(["已修复"] * 22) + "\n复查清单 20 条｜已修复 20｜部分修复 0｜未修改 0｜无法核实 0｜上次问题 3 条"
v = R.recheck_verify(PREV, two, prev_score=80)
ok(any("互相矛盾" in p for p in v["hard"]), "两版核对行矛盾仍判 hard", v["hard"])

print("== 6. TC-LBL-11/12 防压分校准与缺章节仍是提示，不是 hard ==")
low = (make(["已修复"] * 22, summary=(22, 0, 0, 0))
       .replace("【台词质量】18／20分", "【台词质量】14／20分")
       .replace("【三卡总分】92／100分", "【三卡总分】88／100分"))
v = R.recheck_verify(PREV, low, prev_score=87)
ok(any("防压分校准" in p for p in v["problems"]), "防压分提示仍在", v["problems"])
ok(not any("防压分校准" in p for p in v["hard"]), "防压分不判 hard")
v = R.recheck_verify(PREV, make(["已修复"] * 22).replace("复查对照", "对照说明"),
                     prev_score=80)
ok(any("缺【复查对照】章节" in p for p in v["problems"]), "缺章节提示仍在")

print("== 7. TC-LBL-13/14 文档与判定口径同步，不再教人「对不上就判死」 ==")
skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("对不上直接判不计成绩" not in skill, "删掉「逐条对不上直接判不计成绩」的旧说明")
ok("不再据此否决成绩" in skill and "v2.1.21 起只提示" in skill,
   "新说明写明只提示、不否决成绩")

print()
print(f"test_2121: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
