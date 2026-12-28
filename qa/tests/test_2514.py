# -*- coding: utf-8 -*-
"""复查基线「必须修改」漏计 + 部分修复缺逐条扣分数字。

来源：2026-12-28 伍六七（b5171b）海外三卡 10:16 复查（报告 20261228-102051，
跑在 v2.5.12 上，仍 60 分、十维 13/6/2/7/6/7/7/6/1/5 与上一轮一字不差）。

1) 报告末尾机器校验写「上次点名必须修改：0 处」「结论：清单闭环、分数自洽」，
   但基线（01:28 那份）16 条里绝大多数写的是「上次定性：必须修改」——不带方括号。
   `count_prev_issues()` 只认字面 `【必须修改】`，于是数出 0；
   `recheck_verify()` 里唯一的必须修改兜底是 `if prev_n and cnt["m"] < prev_n`，
   prev_n=0 直接短路 → 「上次必须修改未认全」这道检查等于没跑。

2) 16 条里只有 ⑮ 给了数字（上次扣4分→本次扣4分），其余 15 条全写
   「上次相关扣分继续保留→本次继续扣相应分数」。_recheck.md 四、3 要求
   「部分修复只按残留缺陷扣分、分数变动必须有逐条扣分增减对应」，
   但机器层没有任何校验，模型不知道上次每条扣了几分，只能全额沿用。

只告警、不判 hard：写不出数字可能是模型换了写法，机器不替它下结论
（v2.1.21 的教训：别把「我没认出来」变成「你不合格」）。

全程离线，不碰云端、不花钱、不推群。
"""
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


CN = R._CN_NUM


def mk_plain_baseline(n=3, tail=True):
    """v2.5.x 复查基线的真实写法：定性不带方括号，本轮结论用冒号。"""
    body = ["# 国外三卡报告（复查）", "## 复查对照", "### 逐条清单"]
    for i in range(n):
        body.append(f"复查{CN[i]}")
        body.append(f"上次问题：第{i + 1}处问题；上次定性：必须修改；上次扣0分。")
        body.append("本次结论：部分修复。")
        body.append("本次证据：略。")
        body.append("扣分变化：上次相关扣分继续保留→本次继续扣相应分数。")
    if tail:
        body.append("## 十七、修改优先级")
        body.append("【必须修改】")
        body.append("１．第４５集补明原因。")
        body.append("２．第４７集补足后续核查处理。")
        body.append("【建议修改】")
        body.append("无。")
    body.append(f"复查清单{n}条｜已修复0｜部分修复{n}｜未修改0｜无法核实0｜上次问题{n}条")
    return "\n".join(body)


print("== TC-MUST-A 基线「上次定性：必须修改」无方括号写法 ==")
# 3 条全部是无方括号定性；十七、修改优先级又重列 2 条【必须修改】。
base = mk_plain_baseline(3)
got = R.count_prev_issues(base)
ok(got == 3,
   "TC-MUST-A1 无方括号定性按条目计 3 条（不含十七重列的 2 条）", got)

# 方括号写法不能因此回归：老基线写「上次定性为【必须修改】」仍要认。
BRACKET = base.replace("上次定性：必须修改", "上次定性为【必须修改】")
ok(R.count_prev_issues(BRACKET) == 3,
   "TC-MUST-A2 方括号写法仍计 3 条", R.count_prev_issues(BRACKET))

# 建议修改不算。
SUGGEST = base.replace("第3处问题；上次定性：必须修改",
                       "第3处问题；上次定性：建议修改；仅提示，不列【必须修改】")
ok(R.count_prev_issues(SUGGEST) == 2,
   "TC-MUST-A3 建议修改／明示不列不算必须修改", R.count_prev_issues(SUGGEST))

# 上轮已判「已修复」的条目不再带入本轮待改基线（v2.4.19 消误报的口径不能破）。
FIXED = base.replace("本次结论：部分修复。", "本次结论：已修复。", 1)
ok(R.count_prev_issues(FIXED) == 2,
   "TC-MUST-A4 上轮已修复条目不计入", R.count_prev_issues(FIXED))

# 真实基线写过复合定性：「上次定性：重复铺垫为必须修改，不适照看及因果边界为建议修改」
# ——「定性」与「必须修改」之间隔了一小段限定语，仍要认。
COMPOUND = base.replace(
    "第2处问题；上次定性：必须修改",
    "第2处问题；上次定性：重复铺垫为必须修改，不适照看及因果边界为建议修改")
ok(R.count_prev_issues(COMPOUND) == 3,
   "TC-MUST-A7 复合定性「…为必须修改」仍算", R.count_prev_issues(COMPOUND))

# 限定语里带否定词的一律不认。
for _tag, _txt in (("非", "第2处问题；上次定性：非必须修改"),
                   ("不属于", "第2处问题；上次定性：不属于必须修改"),
                   ("不列", "第2处问题；上次定性：建议修改，不列必须修改")):
    _n = base.replace("第2处问题；上次定性：必须修改", _txt)
    ok(R.count_prev_issues(_n) == 2,
       f"TC-MUST-A8 限定语带否定词（{_tag}）不算", R.count_prev_issues(_n))

# 兜底恢复：基线 3 条必须修改、本次只认 1 条 → 必须告警。
FEWER = base.replace(
    "复查清单3条｜已修复0｜部分修复3｜未修改0｜无法核实0｜上次问题3条",
    "复查清单1条｜已修复1｜部分修复0｜未修改0｜无法核实0｜上次问题1条")
FEWER = FEWER.replace("复查②\n上次问题：第2处问题；上次定性：必须修改；上次扣0分。\n"
                      "本次结论：部分修复。\n本次证据：略。\n"
                      "扣分变化：上次相关扣分继续保留→本次继续扣相应分数。\n", "")
FEWER = FEWER.replace("复查③\n上次问题：第3处问题；上次定性：必须修改；上次扣0分。\n"
                      "本次结论：部分修复。\n本次证据：略。\n"
                      "扣分变化：上次相关扣分继续保留→本次继续扣相应分数。\n", "")
v = R.recheck_verify(base, FEWER, prev_score=60.0)
_bad = [p for p in v["problems"] if "处必须修改，本次只认了" in p]
ok(bool(_bad), "TC-MUST-A5 prev_n 不再为 0，少认必须修改时恢复告警", v["problems"])
ok(v["prev_items"] == 3, "TC-MUST-A6 机器块「上次点名必须修改」= 3", v["prev_items"])


print("== TC-DELTA-B 部分修复／未修改缺逐条扣分数字 ==")
VAGUE = mk_plain_baseline(3, tail=False)
hits = R.vague_delta_items(VAGUE)
ok(len(hits) == 3,
   "TC-DELTA-B1 3 条「继续保留」写法全部判为缺数字", hits)
# 条目头要能认出来（头部正则会把上一行空行的换行一起吃进来）。
ok(all(h and h.startswith("复查") for h, _ in hits),
   "TC-DELTA-B1b 条目标签非空且形如「复查①」", hits)
ok(all(not t.startswith("：") for _, t in hits),
   "TC-DELTA-B1c 扣分变化片段不带前导冒号", hits)

# 给了具体数字的条目不该被点名。
NUM = VAGUE.replace(
    "扣分变化：上次相关扣分继续保留→本次继续扣相应分数。",
    "扣分变化：上次扣4分→本次扣2分。")
ok(len(R.vague_delta_items(NUM)) == 0,
   "TC-DELTA-B2 上次→本次都有数字则不点名", R.vague_delta_items(NUM))

# 两种标签写法都要认（方括号 / 冒号）。
BRACKET_RES = VAGUE.replace("本次结论：部分修复。", "【本次结论】部分修复。")
ok(len(R.vague_delta_items(BRACKET_RES)) == 3,
   "TC-DELTA-B3 方括号结论写法同样识别", R.vague_delta_items(BRACKET_RES))

# 已修复条目不在检查范围（它们写「上次扣0分→本次扣0分」不是必须）。
ALLFIXED = VAGUE.replace("本次结论：部分修复。", "本次结论：已修复。")
ok(len(R.vague_delta_items(ALLFIXED)) == 0,
   "TC-DELTA-B4 已修复条目不点名", R.vague_delta_items(ALLFIXED))

# 报告压根没写「扣分变化」字段时不点名：机器不替它下结论。
NOFIELD = VAGUE.replace("扣分变化：上次相关扣分继续保留→本次继续扣相应分数。\n", "")
ok(len(R.vague_delta_items(NOFIELD)) == 0,
   "TC-DELTA-B5 没有扣分变化字段时不点名", R.vague_delta_items(NOFIELD))

# 未修改条目同样要查（⑮ 那条给了 4→4，有数字则放行）。
UNFIXED = VAGUE.replace("本次结论：部分修复。", "本次结论：未修改。")
ok(len(R.vague_delta_items(UNFIXED)) == 3,
   "TC-DELTA-B6 未修改条目同样检查", R.vague_delta_items(UNFIXED))

# recheck_verify 要把它变成一条告警，且只告警、不进 hard。
v2 = R.recheck_verify(mk_plain_baseline(3), VAGUE, prev_score=60.0)
_warn = [p for p in v2["problems"] if "没给出具体数字" in p]
ok(bool(_warn), "TC-DELTA-B7 recheck_verify 产出缺数字告警", v2["problems"])
ok(not [p for p in v2["hard"] if "没给出具体数字" in p],
   "TC-DELTA-B8 只告警不判 hard", v2["hard"])

# 不能只检查「两边都出现一个数字」：顺序反了仍应点名。
REVERSED = VAGUE.replace(
    "扣分变化：上次相关扣分继续保留→本次继续扣相应分数。",
    "扣分变化：本次扣2分←上次扣4分。")
ok(len(R.vague_delta_items(REVERSED)) == 3,
   "TC-DELTA-B10 数字顺序反了仍点名", R.vague_delta_items(REVERSED))

# 不能把「本次扣2分」里的「扣2分」误认成「上次扣X分」；旧实现的宽松正则会跨过箭头。
MISSING_PREV = VAGUE.replace(
    "扣分变化：上次相关扣分继续保留→本次继续扣相应分数。",
    "扣分变化：上次相关扣分继续保留→本次扣2分。")
ok(len(R.vague_delta_items(MISSING_PREV)) == 3,
   "TC-DELTA-B11 上次无数字、本次有数字仍点名", R.vague_delta_items(MISSING_PREV))

# 报告写成「上次扣0分→本次扣0分」时，合法保留零扣分，不要求按非零问题处理。
ZERO = VAGUE.replace(
    "扣分变化：上次相关扣分继续保留→本次继续扣相应分数。",
    "扣分变化：上次扣0分→本次扣0分。")
ok(len(R.vague_delta_items(ZERO)) == 0,
   "TC-DELTA-B12 两侧明确为0分是有效数字", R.vague_delta_items(ZERO))

# 分数说法常见的「由4分降至2分」用“至”连接，配对器应认。
TO = VAGUE.replace(
    "扣分变化：上次相关扣分继续保留→本次继续扣相应分数。",
    "扣分变化：上次扣4分至本次扣2分。")
ok(len(R.vague_delta_items(TO)) == 0,
   "TC-DELTA-B13 中文‘至’表示有序变化", R.vague_delta_items(TO))

# 单维度数字若两侧同时存在，主扣分对也必须完整且有序。
MIXED_ORDER = VAGUE.replace(
    "扣分变化：上次相关扣分继续保留→本次继续扣相应分数。",
    "扣分变化：上次扣4分→本次扣2分；另一维度本次扣1分←上次扣3分。")
ok(len(R.vague_delta_items(MIXED_ORDER)) == 0,
   "TC-DELTA-B14 主扣分变化完整时不被后续说明误伤", R.vague_delta_items(MIXED_ORDER))

# 全部给了数字时不得误报。
v3 = R.recheck_verify(mk_plain_baseline(3), NUM, prev_score=60.0)
ok(not [p for p in v3["problems"] if "没给出具体数字" in p],
   "TC-DELTA-B9 数字齐全时不误报", v3["problems"])

# 10:43 的真实报告：第58集、第69集的结构性意见已有改动，但完整复查清单仍含②/⑫/⑯
# 等条目，而正文证据仍取旧位置。复核输入必须要求输出本轮正文证据和错误引用清单。
BODY = """第21集
克拉丽萨（扬声）：坐我左手。
第38集
克拉丽萨（扬声）：坐我这边。
第48集
△ 克拉丽萨把补给壶放到路边石上。
第58集
克拉丽萨（扬声）：一人一张，接了就算应了。
新生甲（小声）：几张？
克拉丽萨（扬声）：三十六。
第65集
新生乙（好奇）：四十个，办四桌？
克拉丽萨（扬声）：四桌，加酒。
第69集
贝丽尔（低声）：这件是借的，租期三日。
第71集
克拉丽萨（扬声）：三块牌，第一排正中一块。
克拉丽萨（扬声）：少的在我袖里。
第77集
克拉丽萨（扬声）：第三下了。
"""

AUDIT_REPORT = """复查②
本次结论：部分修复。
本次证据：第58集58-1仍写“四桌，坐满。”第69集69-1仍写“坐我。”
扣分变化：上次相关扣分继续保留→本次扣相应分数。
复查④
本次结论：部分修复。
本次证据：第48集48-1原文“克拉丽萨把补给壶放到路边石上。”
扣分变化：上次相关扣分继续保留→本次扣相应分数。
复查⑤
本次结论：部分修复。
本次证据：第77集77-1原文“第三下了。”
扣分变化：上次相关扣分继续保留→本次扣相应分数。
复查⑫
本次结论：部分修复。
本次证据：第77集77-1原文“第一排正中一块。”
扣分变化：上次相关扣分继续保留→本次扣相应分数。
复查⑯
本次结论：部分修复。
本次证据：第71集71-2原文“少的在我袖里。”
扣分变化：上次相关扣分继续保留→本次扣相应分数。
"""


print("== TC-EVIDENCE-C 本轮正文证据核验 ==")
# 任意位置命中不等于报告引文位置正确：
#   ②「四桌，坐满。」本轮正文任何一集都没有 → 旧稿引文（stale）
#   ②「坐我。」归一化仅 2 字 → 过短，不自动判断（uncertain）
#   ⑫「第一排正中一块。」标第77集，实际在第71集 → 集数错位（misplaced）
#   ④⑤⑯ 三条在声明集内命中 → matched
result = R.verify_recheck_evidence(BODY, AUDIT_REPORT)
ok(result["stale"] == 1 and result["misplaced"] == 1,
   "TC-EVIDENCE-C1 旧稿引文与集数错位分别检出", result)
ok(result["matched"] == 3,
   "TC-EVIDENCE-C2 本轮正文中仍命中的3条可核实引文被识别", result)
ok(result["uncertain"] == 1,
   "TC-EVIDENCE-C2b 过短引文只标不确定、不硬判错", result)
ok(any("四桌" in x and "旧稿" in x for x in result["warnings"]),
   "TC-EVIDENCE-C3 全篇未命中的引文须提示疑似旧稿", result["warnings"])
ok(any("第一排正中一块" in x and "第71集" in x for x in result["warnings"]),
   "TC-EVIDENCE-C3b 跨集命中须提示实际位置", result["warnings"])

# 标点/空格差异容忍：第65集「四十个，办四桌」归一化后可在同集命中。
PUNCT_REPORT = """复查②
本次结论：部分修复。
本次证据：第65集“四十个，办四桌”。
扣分变化：上次扣4分→本次扣2分。
"""
result2 = R.verify_recheck_evidence(BODY, PUNCT_REPORT)
ok(result2["matched"] == 1 and result2["uncertain"] == 0,
   "TC-EVIDENCE-C4 标点归一后可命中当前集原句", result2)

# 单独用极短引文时不宣称可靠命中，保持不确定状态。
SHORT_REPORT = """复查②
本次结论：部分修复。
本次证据：第65集“四桌”。
扣分变化：上次扣4分→本次扣2分。
"""
short_result = R.verify_recheck_evidence(BODY, SHORT_REPORT)
ok(short_result["matched"] == 0 and short_result["uncertain"] == 1,
   "TC-EVIDENCE-C4 过短引文标不确定而非硬判错", short_result)

# 正文没有分集结构时明确报告不可用，不假装核验过。
ok(R.verify_recheck_evidence("全文没有任何分集标题", AUDIT_REPORT)["status"] == "unavailable",
   "TC-EVIDENCE-C5 无分集结构时报告不可用")

# 机器提示只增加 warnings，不进入 hard；其余评分和历史报告不被改写。
ver = R.recheck_verify_with_body("基线", AUDIT_REPORT, body_text=BODY)
ok(any("本轮正文" in w for w in ver.get("warnings", [])),
   "TC-EVIDENCE-C6 recheck_verify 暴露证据错位提示", ver.get("warnings"))
ok(not any("本轮正文" in h for h in ver.get("hard", [])),
   "TC-EVIDENCE-C7 证据错位先软提示、不硬拦", ver.get("hard"))
ok(not any("本轮正文" in x for x in ver.get("problems", [])),
   "TC-EVIDENCE-C7b 证据提示不进 problems（不污染清单/分数判据）", ver.get("problems"))
ok(R.recheck_verify("基线", AUDIT_REPORT).get("warnings") == [],
   "TC-EVIDENCE-C7c 三参数 recheck_verify 不做证据核验、签名基线不变")

# 未提供本轮正文时不得静默跳过，要明说没核验。
ver_nb = R.recheck_verify_with_body("基线", AUDIT_REPORT)
ok(any("未执行引文定位核验" in w for w in ver_nb.get("warnings", [])),
   "TC-EVIDENCE-C8 未提供正文时明确说明未核验", ver_nb.get("warnings"))

print(f"\n结果：PASS={PASS} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
