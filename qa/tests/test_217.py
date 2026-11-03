# -*- coding: utf-8 -*-
"""v2.1.7 离线回归：结构校验三连 + 缓存预检。"""
import os, sys
from pathlib import Path
SRC = Path(os.environ.get('SR_TARGET') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / 'scripts'))
sys.path.insert(0, str(SRC / 'gateway'))
import review as R
import server as S

ok = True
def chk(label, cond, extra=""):
    global ok
    print(("  OK  " if cond else "  FAIL") + " | " + label + (" -> " + str(extra) if extra else ""))
    if not cond: ok = False

print("=== 1. 二卡标题：纯文本 / markdown 都合规，缺标题仍拦 ===")
base = """一、审核范围与基准稿
正文若干。

{TITLE}

【二卡总分】86／100分
【评分等级】修改后复审
【一卡与二卡跨卡一致性】18／20分

三、二卡亮点
若干。
"""
for flow in ("card2_cn", "card2"):
    for title in ("二、整体审核结论", "## 二、整体审核结论", "### 二、整体审核结论"):
        p = R.format_verify(base.format(TITLE=title), flow)
        chk(f"{flow} / {title!r}", p == [], p)
    p = R.format_verify(base.format(TITLE="二、随便写点别的"), flow)
    chk(f"{flow} / 缺标题仍拦截", any("未找到" in x for x in p), p)

print("=== 2. 其它六个流程没被放宽过头 ===")
for flow, tok in (("topic", "选题总分"), ("card1", "一卡总分"), ("full", "完本总分"),
                  ("topic_cn", "选题总分"), ("card1_cn", "一卡总分"), ("full_cn", "完本总分")):
    rep = f"## 二、整体结论\n【{tok}】90／100分\n【评分等级】优秀\n【核心创意】20／20分\n\n三、亮点\n正文"
    chk(f"{flow} 正常报告合规", R.format_verify(rep, flow) == [], R.format_verify(rep, flow))
    bad = f"## 二、整体结论\n【评分等级】优秀\n\n三、亮点\n【{tok}】90／100分\n【核心创意】20／20分"
    chk(f"{flow} 评分块挪位仍拦", any("没有放在" in x for x in R.format_verify(bad, flow)),
        R.format_verify(bad, flow))

print("=== 3. _score_section 对纯文本二卡报告能切出章节 ===")
rep2 = ("一、审核范围与基准稿\n正文\n\n二、整体审核结论\n"
        "【二卡总分】86／100分\n【核心创意】20／20分\n\n"
        "三、二卡亮点\n【卡点得分】20／20分\n")
sec = R._score_section(rep2)
chk("章节内含【核心创意】", "【核心创意】" in sec)
chk("章节不含第十节复述的【卡点得分】", "【卡点得分】" not in sec)

print("=== 4. 圈号 ㉑–㉟ 不再被数丢 ===")
marks_text = "".join("复查" + ch + " 内容；\n" for ch in R._CN_NUM[:24])
marks = sum(1 for ch in R._CN_NUM if ("复查" + ch) in marks_text)
chk("24 条清单数出 24", marks == 24, marks)
chk("㉑ 在 _CN_NUM", "㉑" in R._CN_NUM and "㉟" in R._CN_NUM)
prev = "上次必须修改的若干问题"
new = ("复查对照\n" + marks_text
       + "复查清单 24 条｜已修复 20｜部分修复 4｜未修改 0｜无法核实 0｜上次问题 0 条\n"
       + "## 二、整体结论\n【选题总分】96／100分\n【评分等级】优秀\n")
probs = R.recheck_verify(prev, new)["problems"]
chk("复查校验不再报『正文只有 20 个』", not any("正文只有" in x for x in probs), probs)

print("=== 5. 维度分写法兼容 + 97≠96 能报出来 ===")
math_rep = ("## 二、整体结论\n"
            "【选题总分】96／100分\n【评分等级】优秀\n"
            "【核心创意】5／5分\n【差异化与记忆点】：22/22分\n"
            "【创新机制】26分\n【爽感潜力】19／20分\n"
            "【人物设定】10/10分\n【核心设定逻辑】10／10分\n【平台适配】5／5分\n"
            "\n三、亮点\n【核心创意与实质升级合计】50／50分\n")
m = R.check_report_math(math_rep)
chk("读到 7 个维度", m["dims"] == 7, m)
chk("维度合计 97", m["sum"] == 97, m)
chk("总分 96 判为不自洽", m["ok"] is False, m)
pv = R.recheck_verify("上次报告", "复查对照\n" + math_rep + "复查清单 7 条｜已修复 7｜部分修复 0｜未修改 0｜无法核实 0｜上次问题 0 条\n")
probs2 = pv["problems"]
chk("复查校验报出 97≠96", any("97" in x and "96" in x for x in probs2), probs2)

print("=== 6. 网关缓存预检 ===")
chk("缺章节标题 -> 不缓存", S._report_has_score_section("随便一段正文，没有结论章节") is False)
chk("纯文本二卡标题 -> 缓存", S._report_has_score_section("一、范围\n二、整体审核结论\n【二卡总分】86／100分") is True)
chk("markdown 标题 -> 缓存", S._report_has_score_section("## 二、整体结论\n【选题总分】90／100分") is True)

print("\n=== 总结果:", "全部通过" if ok else "有失败", "===")
sys.exit(0 if ok else 1)
