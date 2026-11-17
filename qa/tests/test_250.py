# -*- coding: utf-8 -*-
"""v2.5.0 回归：打分从「档内自由落点」改成「只认格点」，总分改由脚本加总。

起因（核账）：同一份稿重跑，维度分能在档内漂 2 分；而报告里的总分是模型自己
加的，脚本只做事后核对，核对不上就整份作废——精度是假的，代价是真的。

本版三条，边界都很硬：
  1. 刻度表 `SCORE_LADDER` 在脚本侧，审核前注入 prompt；档位数与档位语义
     和审核词原文一致，只把区间换固定格点。审核词正文一个字没动。
  2. `ladder_snap()` 按格点解析各维度并求和，作为记账分与放行依据。
     **解析不全就退回报告自写的总分**——机器没认出来，不等于稿子不合格。
  3. 格点外的值只记 `off_ladder` 提示，**绝不吸附改分**：吸附加分可能把
     84 分的稿凭空抬过线。

外加：维度正则放宽（认 `① **维度名：13／15分**`），普通集尾钩子补 6/10 门槛
（八项维度里唯一没有文字条款兜底的那一项）。

覆盖 TC-LAD-01..33。离线执行，不调模型、不碰云端。
"""
import os
import re
import sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))

import review  # noqa: E402

# v2.5.0 的刻度表只在 2.5 线上才有。回归要能对 2.4.x 的解压包 / 安装位跑，
# 那种目标上这条尺度不存在，整卷跳过（记 SKIP，不记 PASS/FAIL）。
if not hasattr(review, "SCORE_LADDER"):
    print("  SKIP  v2.5.0 刻度表（目标版本不是 2.5 线，本卷不适用）")
    raise SystemExit(0)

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
SKILL_TEXT = (SRC / "SKILL.md").read_text(encoding="utf-8")
POLICY_TEXT = (SRC / "policy" / "policy.yaml").read_text(encoding="utf-8")
RUB = SRC / "rubrics"

# 一份结构贴近真实报告的国内一卡样本（八项维度齐全，全部落在格点上）
REPORT_OK = """# 《测试剧本》国内一卡 审核报告

## 一、材料与范围
正文 50 集，基稿 1 份。

## 二、整体结论

【国内一卡总分】85／100分

【黄金开篇】13／15分
【整体节奏与逐集推进】13／15分
【主角主动性与核心人物人设】13／15分
【剧情逻辑、伏笔及连续性】8／10分
【时代、地域与题材语言语境适配及人物台词】9／10分
【普通集尾钩子】8／10分
【正式付费卡点】16／20分
【平台合规、拍摄可行性及格式】5／5分

【最终审核结论】修改后复审
"""

# 同一份稿换一种写法：序号 + 加粗，没有【】（v2.1.21 起反复踩的那类漏认）
REPORT_LOOSE = """## 二、整体结论

国内一卡总分：85／100分

① **黄金开篇：13／15分**
② **整体节奏与逐集推进：13／15分**
③ **主角主动性与核心人物人设：13／15分**
④ **剧情逻辑、伏笔及连续性：8／10分**
⑤ **时代、地域与题材语言语境适配及人物台词：9／10分**
⑥ **普通集尾钩子：8／10分**
⑦ **正式付费卡点：16／20分**
⑧ **平台合规、拍摄可行性及格式：5／5分**
"""

print("== 1. TC-LAD-01..08 刻度表结构：项数、满分、格点单调 ==")

LAD = review.SCORE_LADDER
ok(set(LAD) == {"topic", "card1", "card2", "full"},
   "TC-LAD-01 四个流程各有一张刻度表", sorted(LAD))

WANT_N = {"topic": 7, "card1": 8, "card2": 9, "full": 10}
for k, n in WANT_N.items():
    ok(len(LAD[k]) == n, f"TC-LAD-02 项数与审核词一致（{k} 共 {n} 项）", len(LAD[k]))

ok(all(sum(f for f, _ in LAD[k]) == 100 for k in LAD),
   "TC-LAD-03 每张表满分合计仍是 100（权重一分没动）",
   {k: sum(f for f, _ in LAD[k]) for k in LAD})

bad_top = [(k, i) for k in LAD for i, (f, p) in enumerate(LAD[k]) if p[0] != f]
ok(not bad_top, "TC-LAD-04 每组格点首值等于该维度满分", bad_top[:3])

bad_desc = [(k, i) for k in LAD for i, (_, p) in enumerate(LAD[k])
            if any(p[j] <= p[j + 1] for j in range(len(p) - 1))]
ok(not bad_desc, "TC-LAD-05 格点严格递减（同档必同分的前提）", bad_desc[:3])

bad_neg = [(k, i, v) for k in LAD for i, (_, p) in enumerate(LAD[k])
           for v in p if v < 0 or v > 100]
ok(not bad_neg, "TC-LAD-06 格点都在 0—100 内", bad_neg[:3])

bad_dup = [(k, i) for k in LAD for i, (_, p) in enumerate(LAD[k])
           if len(set(p)) != len(p)]
ok(not bad_dup, "TC-LAD-07 同一维度内格点无重复", bad_dup[:3])

ok(review._ladder_of("card1_cn") == LAD["card1"]
   and review._ladder_of("overseas") is None,
   "TC-LAD-08 国内/海外共用一张表（剥 _cn），不认得的流程返回空")

print("== 2. TC-LAD-09..13 注入：只给本流程那张表，且不许模型自己算总分 ==")

t1 = review.score_ladder_text("card1")
ok("【评分刻度｜脚本已固定】" in t1 and "只能取" in t1,
   "TC-LAD-09 card1 注入带标题与「只能取格点」的硬约束")
ok(all(x in t1 for x in ("①", "⑧")) and "⑨" not in t1,
   "TC-LAD-10 只列本流程 8 项，不多给小流程的维度")
ok("脚本做" in t1 and "不要自己算" in t1,
   "TC-LAD-11 明说总分由脚本加总、模型不要自己凑")
ok("照审核词原文" in t1,
   "TC-LAD-12 要求维度名照抄审核词，不许改写")
ok(review.score_ladder_text("unknown-flow") == ""
   and review.score_ladder_text(None) == "",
   "TC-LAD-13 不认得的流程不注入任何东西（其它流程 prompt 不变）")

ok("system_prompt += score_ladder_text(key)" in REVIEW_TEXT,
   "TC-LAD-14 注入点接在送审 prompt 上")
_lines = REVIEW_TEXT.splitlines()
_i_lad = next(i for i, ln in enumerate(_lines) if "system_prompt += score_ladder_text(key)" in ln)
_i_call = next(i for i, ln in enumerate(_lines)
               if "call_gateway(" in ln and i > _i_lad)
ok(_i_call > _i_lad, "TC-LAD-15 注入发生在调用模型之前")

print("== 3. TC-LAD-16..22 解析：两种写法都认，缺项不硬算 ==")

r = review.ladder_snap(REPORT_OK, "card1")
ok(r["complete"] and r["dims"] == 8, "TC-LAD-16 【】写法八项全部解析到",
   (r["dims"], r["missing"]))
ok(abs(r["total"] - 85) < 0.01, "TC-LAD-17 加总等于各维度之和", r["total"])
ok(r["off_ladder"] == [], "TC-LAD-18 全在格点上时不报 off_ladder", r["off_ladder"])

r2 = review.ladder_snap(REPORT_LOOSE, "card1")
ok(r2["complete"] and abs(r2["total"] - 85) < 0.01,
   "TC-LAD-19 序号+加粗写法同样能解析并加总（老漏认已修）", (r2["dims"], r2["total"]))

OFF = REPORT_OK.replace("【黄金开篇】13／15分", "【黄金开篇】13.5／15分")
r3 = review.ladder_snap(OFF, "card1")
ok(abs(r3["total"] - 85.5) < 0.01,
   "TC-LAD-20 格点外的值按原值计入，不吸附抬分也不降分", r3["total"])
ok(len(r3["off_ladder"]) == 1 and r3["off_ladder"][0][2] == 13.5,
   "TC-LAD-21 格点外只记进 off_ladder 供提示", r3["off_ladder"])

MISS = REPORT_OK.replace("【普通集尾钩子】8／10分\n", "")
r4 = review.ladder_snap(MISS, "card1")
ok((not r4["complete"]) and r4["dims"] == 7,
   "TC-LAD-22 少一维时 complete=False（调用方退回报告自写总分）", r4["dims"])

r5 = review.ladder_snap("## 二、整体结论\n本次不形成正式总分。\n", "card1")
ok(r5["dims"] == 0 and r5["total"] is None,
   "TC-LAD-23 完全解析不到维度时不编造总分")

print("== 4. TC-LAD-24..27 记账：脚本加总说了算，但是「认不全就退回」 ==")

ok(review.extract_score(REPORT_OK, "card1") == 85,
   "TC-LAD-24 给了 flow_key 时用各维度之和", review.extract_score(REPORT_OK, "card1"))

WRONG = REPORT_OK.replace("【国内一卡总分】85／100分", "【国内一卡总分】91／100分")
ok(review.extract_score(WRONG, "card1") == 85,
   "TC-LAD-25 报告自己写错总分时，按维度之和记账（不再整份作废）",
   review.extract_score(WRONG, "card1"))
ok(review.extract_score(WRONG) == 91,
   "TC-LAD-26 不给 flow_key 时行为不变（仍读标签总分）",
   review.extract_score(WRONG))
ok(review.extract_score(MISS, "card1") == 85,
   "TC-LAD-27 维度不全时退回报告写的总分，不硬算")

ok("[刻度]" in REVIEW_TEXT and "不判不合格" in REVIEW_TEXT,
   "TC-LAD-28 不一致与格点外都只提示，措辞写明不判不合格")

print("== 5. TC-LAD-29..33 钩子门槛与「判据没动」 ==")

d1 = (RUB / "domestic-card1.md").read_text(encoding="utf-8")
o1 = (RUB / "overseas-card1.md").read_text(encoding="utf-8")
gates = (RUB / "_gates.md").read_text(encoding="utf-8")
ok("⑩ 普通集尾钩子得分不低于6分，满分10分。" in d1,
   "TC-LAD-29 国内一卡：钩子 6/10 门槛已写入硬性条件")
ok("⑩ 普通集尾钩子得分不低于6分，满分10分。" in o1,
   "TC-LAD-30 海外一卡：同一门槛同步写入")
ok("评分刻度与维度名" in gates and "格点" in gates,
   "TC-LAD-31 关卡规则里写明刻度与维度名的写法要求")

for doc, label in ((RUB / "domestic-full.md", "国内完本"), (RUB / "overseas-full.md", "海外完本")):
    txt = doc.read_text(encoding="utf-8")
    ok("90分是唯一过本线" in txt and "80—89分统一判定为修改后复审" in txt,
       f"TC-LAD-32 {label}：90 分线与 80—89 判修改后复审原文未动")

ok(re.search(r"^version: 2\.5\.\d+$", POLICY_TEXT, re.M) is not None,
   "TC-LAD-33 策略包版本已升到 2.5.x")
ok(re.search(r"^  version: (\d{4}-\d{2}-\d{2}(?:\.\d+)?)$", POLICY_TEXT, re.M) is not None,
   "TC-LAD-34 审核词集版本可解析")
_min = re.search(r"^  min: (\S+)$", POLICY_TEXT, re.M)
_setv = re.search(r"^  version: (\S+)$", POLICY_TEXT, re.M)
ok(bool(_min) and bool(_setv) and _min.group(1) == _setv.group(1),
   "TC-LAD-35 rubrics.min 与当前审核词集同步（口径变了必须一起提）",
   (_setv.group(1) if _setv else "", _min.group(1) if _min else ""))

print("== 6. TC-LAD-36..39 硬门槛必须落在格点上（否则门槛变成橡皮筋） ==")

# 门槛值在审核词里是硬性条件，模型只能选格点；格点里没有这个数，门槛就失去意义。
# 这张表是「审核词句子 → 分数线」的对照：改了门槛或改了格点，两边都要一起动。
THRESHOLDS = [
    ("domestic-topic.md", "本项不低于3分", 0, 3),
    ("domestic-topic.md", "本项不低于18分", 1, 18),
    ("domestic-topic.md", "本项不低于21分", 2, 21),
    ("domestic-topic.md", "本项不低于14分", 3, 14),
    ("domestic-card1.md", "第一集黄金开篇得分不低于10分", 0, 10),
    ("domestic-card1.md", "主角主动性与核心人物人设得分不低于10分", 2, 10),
    ("domestic-card1.md", "正式付费卡点得分不低于16分", 6, 16),
    ("domestic-card1.md", "普通集尾钩子得分不低于6分", 5, 6),
    ("overseas-card1.md", "第一集黄金开篇得分不低于10分", 0, 10),
    ("overseas-card1.md", "普通集尾钩子得分不低于6分", 5, 6),
    ("domestic-card2.md", "本项不低于16分", 0, 16),
    ("domestic-card2.md", "本项不低于12分", 1, 12),
    ("domestic-card2.md", "本项不低于10分", 2, 10),
    ("domestic-card2.md", "本项不低于7分", 3, 7),
]
_missing_txt, _off_grid = [], []
for fname, sent, idx, val in THRESHOLDS:
    txt = (RUB / fname).read_text(encoding="utf-8")
    key = "card1" if "card1" in fname else ("card2" if "card2" in fname else "topic")
    if sent not in txt:
        _missing_txt.append((fname, sent))
    if val not in review.SCORE_LADDER[key][idx][1]:
        _off_grid.append((fname, sent, val, review.SCORE_LADDER[key][idx][1]))
ok(not _missing_txt, "TC-LAD-36 门槛原句仍在审核词里（防口径被悄悄改）", _missing_txt[:3])
ok(not _off_grid, "TC-LAD-37 每条硬门槛的分数线都在本维度格点上", _off_grid[:3])
ok("不在本次格点上" in REVIEW_TEXT and "不改分数" in REVIEW_TEXT,
   "TC-LAD-38 格点外只提示、不改分（吸附抬分会把 84 分的稿送过线）", )
ok("complete" in REVIEW_TEXT and "ladder_snap" in REVIEW_TEXT,
   "TC-LAD-39 解析不全时退回报告总分，不硬算")

print()
print(f"合计 {PASS + FAIL} 项：通过 {PASS}，未通过 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
