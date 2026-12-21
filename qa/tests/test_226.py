# -*- coding: utf-8 -*-
"""v2.2.6 回归：篇幅数字由脚本统计并注入；全满分不得另拦结论。

11-12 国内一卡实测：8 维度满分、总分 100、3 条【必须修改】全判已修复、
零新发现，结论却写「修改后复审」，唯一理由是「逐集字符数尚未可靠统计，
100 分为暂计结果」——语言模型没有字符计数器，这活本来就不该它干。

覆盖 TC-LENF-01..18（字数事实注入）、TC-CONF-01..12（分数与结论同口径）。全程离线。
"""
import os
import re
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


def body_of(n, chars=80, fmt="第%d集"):
    """造 n 集正文；chars 是每集重复次数（每次 9 字），fmt 是集标写法。"""
    return "\n".join(fmt % i + "\n" + "他推开门走了进去。" * chars
                     for i in range(1, n + 1))


# ---------------------------------------------------------- 字数事实注入
print("\n[字数事实注入]")

_full60 = body_of(60, 80)                      # 60 集 × 720 字 = 43200
txt = R.length_facts_text(_full60, "full")
ok("篇幅｜脚本已核验的事实" in txt, "TC-LENF-01 海外完本注入事实段落")
ok(f"{R._nonspace_len(_full60):,}" in txt, "TC-LENF-02 全本字数精确到个位", txt[:300])
ok("平均每集：720 字" in txt, "TC-LENF-03 均值正确")
ok("识别到集标：60 集" in txt, "TC-LENF-04 识别出 60 集")
ok("单集最少：720 字" in txt and "单集最多：720 字" in txt, "TC-LENF-05 极值正确")

txt_low = R.length_facts_text(body_of(60, 60), "full")
txt_high = R.length_facts_text(body_of(60, 120), "full")
ok("540 字" in txt_low and "下限" not in txt_low, "TC-LENF-06 短稿只报事实")
ok("1,080 字" in txt_high and "上限" not in txt_high, "TC-LENF-07 长稿只报事实")
txt_drift = R.length_facts_text(body_of(50, 80), "full")
ok("识别到集标：50 集" in txt_drift, "TC-LENF-08 按识别集数统计")
ok("35,000" not in txt_drift and "40,000" not in txt_drift, "TC-LENF-09 不折算门槛")
ok(all(w not in s for s in [txt, txt_low, txt_high, txt_drift]
       for w in ("约定", "扣分", "判定", "合格", "偏差", "参考")), "TC-LENF-10 不追加判分口径")
mixed = R.length_facts_text("第1集\n" + "甲"*300 + "\n第2集\n" + "乙"*600, "full")
ok(all(w in mixed for w in ("最少：300", "最多：600", "平均每集：450")), "TC-LENF-11 分集长短不同")

txt_noep = R.length_facts_text("他推开门走了进去。" * 500, "full_cn")
ok("未识别到可用集标" in txt_noep, "TC-LENF-12 无集标时说明统计范围")
ok("单集" not in txt_noep and "平均" not in txt_noep, "TC-LENF-13 不推测分集数据")
ok("4,500 字" in txt_noep and "合格" not in txt_noep, "TC-LENF-14 只报总数")

# 目录/分集清单（50 行纯标题）不能当正文逐集
toc = "\n".join("第%d集" % i for i in range(1, 51)) + "\n" + "他推开门走了进去。" * 900
ok("未识别到可用集标" in R.length_facts_text(toc, "full"),
   "TC-LENF-15 纯目录被中位长度过滤挡下")

# 无篇幅约定的流程与非正文
ok(R.length_facts_text("正文" * 100, "topic") == "", "TC-LENF-16 选题流程不注入（prompt 一字不变）")
ok(R.length_facts_text("", "full") == "", "TC-LENF-17 空正文不注入")

ok(all(R.length_facts_text(_full60, k) == txt for k in ("card1_cn", "card2_cn", "full_cn", "card2")),
   "TC-LENF-18 五个流程统计口径一致")
ok(all(not R.length_facts_text(_full60, k) for k in R.flows_mod.FLOWS
       if k not in {"card1_cn", "card2_cn", "full_cn", "card2", "full"}),
   "TC-LENF-19 其余流程含200集不注入")

# 行内引用不当集标：「承接第3集结尾」出现在第 5 集里
ref = "\n".join("第%d集\n" % i + "承接第3集结尾，他推开门。" * 40 for i in range(1, 6))
ok("识别到集标：5 集" in R.length_facts_text(ref, "card1_cn"),
   "TC-LENF-20 行内引用的集号不被当成新一集")

# 中文集标
cn = "\n".join("第%s集\n" % ("一二三四五六七八九十"[i - 1] if i <= 10 else "十" + "一二三"[i - 11])
               + "他推开门走了进去。" * 90 for i in range(1, 14))
ok("识别到集标：13 集" in R.length_facts_text(cn, "full_cn"),
   "TC-LENF-21 中文集标可识别（第十一／十二／十三不丢）")

ok(R._cn_num("十二") == 12 and R._cn_num("二十") == 20 and R._cn_num("一百零二") == 102,
   "TC-LENF-22 中文数字转换")

# 口径与禁止话术
ok("非空白字符" in txt, "TC-LENF-23 写明统计口径（非空白字符含标点）")
ok(len(txt) < 120 and len(txt.strip().splitlines()) == 6, "TC-LENF-24 仅标题及五项事实")

# 注入点：material_rule_text 之后紧跟 length_facts_text
src = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")
ok("user += length_facts_text(body, key)" in src,
   "TC-LENF-25 篇幅事实追加到用户材料末尾")
ok(src.find("material_rule_text(len(bases), key)")
   < src.find("length_facts_text(body, key)"),
   "TC-LENF-26 接入位置在两处事实注入的合理顺序内")


# ---------------------------------------------------------- 分数与结论同口径
print("\n[分数与结论同口径]")

CN = "①②③④⑤⑥⑦⑧⑨⑩"
DIMS_FULL = ("【题材合规】20／20分\n【结构节奏】20／20分\n【人物动机】20／20分\n"
             "【台词质量】20／20分\n【爽感密度】20／20分\n")
DIMS_90 = ("【题材合规】20／20分\n【结构节奏】20／20分\n【人物动机】18／20分\n"
           "【台词质量】18／20分\n【爽感密度】14／20分\n")
PREV = ("## 二、整体结论\n总分：78分\n"
        "【必须修改】第 1 条：开篇冲突不成立\n"
        "【必须修改】第 2 条：主角动机缺因果\n"
        "【必须修改】第 3 条：卡点无新增信息\n")


def recheck_report(verdict, labels=("已修复", "已修复", "已修复"), dims=DIMS_FULL):
    rows = []
    for i, lab in enumerate(labels):
        rows.append(f"### 复查{CN[i]} 第{i + 1}条问题\n- 本次结论：{lab}\n"
                    "- 说明：已按要求修改。\n")
    cnt = (f"复查清单 {len(labels)} 条｜已修复 {labels.count('已修复')}｜"
           f"部分修复 {labels.count('部分修复')}｜未修改 {labels.count('未修改')}｜"
           f"无法核实 {labels.count('无法核实')}｜上次问题 {len(labels)} 条")
    return ("## 二、整体审核结论\n" + dims
            + f"\n【最终审核结论】{verdict}\n\n## 三、复查对照\n"
            + "\n".join(rows) + "\n" + cnt)


def _hit(v):
    return [p for p in v["problems"] if "分数与结论自相矛盾" in p]


v_bad = R.recheck_verify(PREV, recheck_report("修改后复审"))
ok(len(_hit(v_bad)) == 1, "TC-CONF-01 全满分 + 修改后复审 → 报分数结论矛盾", v_bad["problems"])
ok(not any("分数与结论自相矛盾" in p for p in v_bad["hard"]),
   "TC-CONF-02 该矛盾只进 problems、不判 hard（守 v2.1.21）")
ok("直接通过" in _hit(v_bad)[0] if _hit(v_bad) else False,
   "TC-CONF-03 提示里给出正确写法（直接通过）")
ok("脚本精确统计" in _hit(v_bad)[0] if _hit(v_bad) else False,
   "TC-CONF-04 提示里说明字数不构成未完成事项")

v_ok = R.recheck_verify(PREV, recheck_report("直接通过"))
ok(len(_hit(v_ok)) == 0, "TC-CONF-05 全满分 + 直接通过 → 不误报")

v_90 = R.recheck_verify(PREV, recheck_report("修改后复审", dims=DIMS_90))
ok(len(_hit(v_90)) == 0,
   "TC-CONF-06 90 分 + 修改后复审 → 不是全满分，不套这条（分数低本就该拦）")

v_mix = R.recheck_verify(PREV, recheck_report(
    "修改后复审", labels=("已修复", "部分修复", "未修改")))
ok(len(_hit(v_mix)) == 0,
   "TC-CONF-07 有未闭环条目时给满分 → 走另一条提示，不重复报两条")

v_unknown = R.recheck_verify(PREV, recheck_report("整体还行"))
ok(len(_hit(v_unknown)) == 0, "TC-CONF-08 没写结论（unknown）时不套这条，避免误伤")

# 审核词文案
rec = (SRC / "rubrics" / "_recheck.md").read_text(encoding="utf-8")
gat = (SRC / "rubrics" / "_gates.md").read_text(encoding="utf-8")
ok("分数与结论只能有一个口径" in rec, "TC-CONF-09 复查附录补「分数与结论同口径」")
ok("不得再以「字数尚未可靠统计」" in rec, "TC-CONF-10 复查附录封死「字数未统计」话术")
ok("例如逐集字数统计、跨卡比对" not in rec,
   "TC-CONF-11 复查附录不再把「逐集字数统计」列为模型该做的检查")
ok("分数与结论必须同口径" in gat, "TC-CONF-12 关卡附录新增同口径条款")
ok("另找理由卡分或卡结论" in gat, "TC-CONF-13 关卡附录把禁则从「卡分」扩到「卡结论」")

print(f"\n{'=' * 46}\n通过 {PASS} 项，失败 {FAIL} 项\n{'=' * 46}")
sys.exit(1 if FAIL else 0)
