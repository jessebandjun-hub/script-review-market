# -*- coding: utf-8 -*-
"""v2.4.18 回归：流程注册表 16 个 model 字段统一为 gpt-6.1-terra。

来源：2026-12-04 用户质疑「200 集流程用 gpt-6-luna，我没有让你用这个」。
核对结论：model 字段是 1.x 时代的官方兜底值，实际调用全走
SUPPLIER_DEFAULT（tuantuan / openai 均写死 gpt-6.1-terra），字段本身不生效；
但源码里 luna / astra 两个历史值并存，会误导阅读、也会被误当成
「按难度分级挑了便宜模型」。用户要求全部改成统一型号。

边界：
- 只改 FLOWS 里的 model 字段与其过时注释，不动 SUPPLIER_DEFAULT、
  OFFICIAL_MODEL、resolve_model、PRICES（历史价目表要给老报告算费用）。
- 改完实际发送模型不变，计费不变，审核口径不变。
"""
import os
import sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))

import review as R  # noqa: E402
import flows as F  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


TARGET = "gpt-6.1-terra"

print("== TC-MDL-A 字段统一 ==")
models = {k: f.get("model") for k, f in F.FLOWS.items()}
ok(len(models) == 16, "TC-MDL-A1 流程总数 16（老八关 + 200集八关）", len(models))
bad = {k: v for k, v in models.items() if v != TARGET}
ok(not bad, "TC-MDL-A2 16 个流程 model 字段全部为统一型号", bad)
joined = str(models)
ok("gpt-6-luna" not in joined and "gpt-6-astra" not in joined,
   "TC-MDL-A3 注册表不再残留历史型号名")
ok(all(isinstance(v, str) and v.strip() == TARGET for v in models.values()),
   "TC-MDL-A4 字段非空且无多余空白")

print("== TC-MDL-B 三家供应商都不换尺子 ==")
for prov in ("tuantuan", "openai", "unknown-provider"):
    wrong = {k: F.model_for(f, prov) for k, f in F.FLOWS.items()
             if F.model_for(f, prov) != TARGET}
    ok(not wrong, f"TC-MDL-B model_for({prov}) 16 流程全为统一型号", wrong)

# 模拟原注释描述的场景：SUPPLIER_DEFAULT 缺这家供应商时掉回 flow["model"]。
# 掉回后也必须是同一个型号，不能出现「换供应商就换尺子」。
_saved = F.SUPPLIER_DEFAULT.pop("openai", None)
try:
    wrong = {k: F.model_for(f, "openai") for k, f in F.FLOWS.items()
             if F.model_for(f, "openai") != TARGET}
    ok(not wrong, "TC-MDL-C1 全局默认缺项时回退到流程字段也不换尺子", wrong)
finally:
    if _saved is not None:
        F.SUPPLIER_DEFAULT["openai"] = _saved

print("== TC-MDL-D 全局口径与计费不受影响 ==")
ok(F.SUPPLIER_DEFAULT.get("tuantuan") == TARGET
   and F.SUPPLIER_DEFAULT.get("openai") == TARGET,
   "TC-MDL-D1 SUPPLIER_DEFAULT 两家仍统一", F.SUPPLIER_DEFAULT)
ok(getattr(R, "OFFICIAL_MODEL", "") == TARGET,
   "TC-MDL-D2 OFFICIAL_MODEL 未变", getattr(R, "OFFICIAL_MODEL", ""))
ok(set(F.known_models()) == {TARGET, "deepseek-v4-pro"},
   "TC-MDL-D3 known_models 仅含主线统一型号与 DeepSeek 备用型号", F.known_models())
ok(all(F.model_for(f, "deepseek") == "deepseek-v4-pro" for f in F.FLOWS.values()),
   "TC-MDL-D3b DeepSeek 备用 16 流程统一 deepseek-v4-pro")
ok("deepseek-v4-pro" in R.PRICES and "deepseek-flash" in R.PRICES,
   "TC-MDL-D3c DeepSeek 价目已入 PRICES")
ok(R.verify_record_row({"agent版本": "v2.5.3", "模型": "deepseek-v4-pro"})["status"] == "有效"
   and R.verify_record_row({"agent版本": "v2.5.3", "模型": "gpt-6-luna"})["status"] == "无效",
   "TC-MDL-D3d 成绩核验认可 deepseek-v4-pro、仍拒绝未授权型号")
ok(TARGET in R.PRICES, "TC-MDL-D4 统一型号在价目表里能查到单价")
ok("gpt-6-luna" in R.PRICES and "gpt-6-astra" in R.PRICES,
   "TC-MDL-D5 历史价目条目保留（老报告计费要用）")
ok(R.cost_cny(TARGET, 10000, 0, 0) > R.cost_cny("gpt-6-luna", 10000, 0, 0),
   "TC-MDL-D6 计费按统一型号档位，不会误按便宜的 luna 档",
   (R.cost_cny(TARGET, 10000, 0, 0), R.cost_cny("gpt-6-luna", 10000, 0, 0)))
ok(all(F.has_mapping(f, "tuantuan") and F.has_mapping(f, "openai")
       for f in F.FLOWS.values()),
   "TC-MDL-D7 doctor 的 has_mapping 全部为真")

# =====================================================================
# v2.4.18 第二项：200集八关的总分写法机器读不出来（TC-SCO-01…28）
#
# 2026-12-04《顶不住》海外200集一卡首审：报告正文写「总分86/100，未达到90分」，
# 九项逐项给分、结论「修改后复审」，报告头却被脚本注入「本次未出分」→ 不计成绩、
# 不占名额、不写账本。根因是 v2.4.17 接入 8 个新流程时只给老 8 关配了
# SCORE_TOKENS，extract_score 只认【XX总分】/行首「总分：」两种老写法。
#
# 修法选「放宽识别」而不是「给新流程补 token 注入老格式硬约束」：新 8 份审核词
# 的报告结构是「第一屏评分汇总 + 总分 XX/100」，没有「二、整体结论」章节、
# 没有【评分等级】，套老 format_verify 会把合规报告全判结构不合格；审核词原文
# 也明确不动。所以只让机器认新词自己的总分写法，老流程逐字不变。
# =====================================================================
S200 = sorted(k for k in F.FLOWS if k.startswith("s200_"))
print("== TC-SCO-A 真实报告《顶不住》首审 ==")
REAL_200 = (
    "# 海外200集一卡审核报告《顶不住！黑化大佬他又疯又撩人》\n\n"
    "- 剧本文件：顶不住-一卡.md\n"
    "- 审核时间：2026-12-04 10:49:00\n\n"
    "评分汇总：开篇13/15；框架与推进12/15；人物13/15；内部逻辑7/10；"
    "本土化与对白10/10；集尾8/10；正式卡点9/10；承接9/10；可拍性等5/5；"
    "**总分86/100，未达到90分**。\n\n"
    "通过标准：总分≥90；开篇≥10；人物≥10；正式卡点≥8；承接≥8；无阻断项。\n\n"
    "修改后复审。**总分86/100，未达到90分**；开篇、人物均达单项门槛。\n\n"
    + "问题清单正文，逐集逐项核对。\n" * 200
)
ok(len(S200) == 8, "TC-SCO-01 200集专线 8 个流程", S200)
ok(R.extract_score(REAL_200) == 86, "TC-SCO-02 真实报告能读出 86 分",
   R.extract_score(REAL_200))
ok(R._report_total(REAL_200) == 86.0, "TC-SCO-03 加总校验/基线也能读出同一总分",
   R._report_total(REAL_200))
ok(R.refusal_signal(REAL_200) is None, "TC-SCO-04 出了分就不算拒评")
_m = R.check_report_math(REAL_200)
ok(not (_m["dims"] >= 3 and _m["total"] is not None and not _m["ok"]),
   "TC-SCO-05 放宽识别后不会把自洽报告判分数不自洽", _m)

print("== TC-SCO-B 8 份新审核词规定的总分写法 ==")
FORMS = (
    ("s200_apply", "本轮总分：91／100分；过关线：90分（含）。", 91),
    ("s200_card1", "评分汇总：开篇13/15；…；总分86/100。", 86),
    ("s200_30", "评分汇总 起步与吸引力 13/15，…。总分 88/100", 88),
    ("s200_60", "评分汇总 主线方向 30/35，…。总分 92/100", 92),
    ("s200_90", "评分汇总 中段重复 30/35，…。总分 79/100。", 79),
    ("s200_120", "评分汇总 核心看点 35/40，…。总分 90/100。", 90),
    ("s200_160", "评分汇总 主线方向 31/35，…。总分 87/100。", 87),
    ("s200_200", "评分汇总 大结局 33/35，…。总分 95/100。", 95),
)
for i, (k, line, want) in enumerate(FORMS, start=6):
    ok(k in S200 and R.extract_score(line) == want,
       f"TC-SCO-{i:02d} {k} 的「总分 XX/100」读得到", R.extract_score(line))

print("== TC-SCO-C 放宽不等于乱认（v2.1.3 教训） ==")
BAD = (
    ("本次暂缓审核……上次正式结果 78／100分，总分暂不形成", "裸的往次分不认"),
    ("上次总分82/100，本轮不形成总分", "往次总分标签不认"),
    ("总分暂不形成，分项待核", "待核不认"),
    ("通过标准：总分≥90；无阻断项", "通过线不认"),
    ("评分汇总 开篇X/15；…；总分 XX/100。", "审核词模板占位符不认"),
    ("开篇13/15；正式卡点9/10", "维度分不认"),
    ("总分86分，未达90分", "无分母的老式裸写法保持不认"),
)
for i, (text, name) in enumerate(BAD, start=14):
    ok(R.extract_score(text) is None, f"TC-SCO-{i:02d} {name}",
       R.extract_score(text))
ok(R.extract_score("上次总分82/100，本次总分86/100") == 86,
   "TC-SCO-21 同一行里往次分与本次分只取本次", R.extract_score("上次总分82/100，本次总分86/100"))
ok(R.extract_score("评分汇总：…；总分86/100（较上次 +7）") == 86,
   "TC-SCO-22 本次总分带往次对比仍要收")
ok(R.extract_score("【一卡总分】85／100分") == 85,
   "TC-SCO-23 老流程方括号写法不变")
ok(R.extract_score("总分：78\n【评分等级】B") == 78,
   "TC-SCO-24 老流程行首总分写法不变")
ok(R.extract_score("【选题总分】85／100分（较上次 +7）") == 85,
   "TC-SCO-25 老流程带往次括号的写法不变")

print("== TC-SCO-C2 复查对比句：往次分不伪造、本次分不漏读 ==")
ok(R.extract_score("较上次 +7，总分86/100，未达到90分") == 86,
   "TC-SCO-29 「较上次 +7」之后的本次总分要认", R.extract_score("较上次 +7，总分86/100"))
ok(R.extract_score("相比上轮提升，总分86/100") == 86,
   "TC-SCO-30 「相比上轮提升」之后的本次总分要认")
ok(R.extract_score("上轮正式结果（总分82/100），本轮总分暂不形成") is None,
   "TC-SCO-31 括号里的往次总分不读成本次")
ok(R.extract_score("上一轮完整审核的正式结果（总分82/100），本轮不作总分") is None,
   "TC-SCO-32 往次词离得远的引述句也不读成本次")
ok(R.extract_score("上次总分82/100，总分86/100") == 86,
   "TC-SCO-33 同行先引述后给本次分，只认本次")

print("== TC-SCO-D 老结构校验不套到新流程 ==")
ok(all(R.format_rule_text(k) == "" for k in S200),
   "TC-SCO-26 新流程不注入老八关的总分格式硬约束")
ok(all(R.format_verify(REAL_200, k) == [] for k in S200),
   "TC-SCO-27 新流程不套「二、整体结论/【评分等级】」老结构校验")
ok(all(k not in R.SCORE_TOKENS for k in S200)
   and len(R.SCORE_TOKENS) == 8,
   "TC-SCO-28 SCORE_TOKENS 仍只服务老八关", sorted(R.SCORE_TOKENS))

print("== TC-SCO-E 报告头：86 分不再印「本次未出分」 ==")
_sline, _sgate = R.gate_of("s200_card1")
_kw = dict(project="《顶不住》", line=_sline, gate=_sgate, attempt_no=1,
           cap=2, attempts_after=1)
_fixed = R.gate_status_line(score=R.extract_score(REAL_200), **_kw)
_before = R.gate_status_line(score=None, **_kw)
ok("本次 86 分" in _fixed and "未出分" not in _fixed,
   "TC-SCO-34 真实报告取到分后，关卡状态写「本次 86 分」", _fixed)
ok("本次未出分" in _before,
   "TC-SCO-35 对照：分数为 None 时才写「本次未出分」", _before)

# =====================================================================
# P0：200集新格式的结论链路整体失效（TC-P0-01…21）
# 新 8 份词用「报告结论／本轮结论／最终结论／本关结论」字段，没有
# 【最终审核结论】；report_verdict 恒 unknown → verdict_passes(unknown)=True
# → 93 分写着「修改后再审」也被判「本关通过」。这是误放行，比①严重。
# =====================================================================
import re as _re  # noqa: E402

print("== TC-P0-A 新格式顶部字段要能判出放行档位 ==")


def _p0_report(concl, score=93):
    return ("《X》—第1—10集—20261204\n"
            "海外200集第二关·单套一卡审核报告（初审）\n"
            "剧本文件：x.md\n审核时间：2026-12-04 10:49:00\n"
            "基稿：本项目申报表\n本轮性质：初审\n"
            "评分汇总：开篇14/15；框架与推进14/15；人物14/15；内部逻辑9/10；"
            "本土化与对白10/10；集尾9/10；正式卡点9/10；承接9/10；可拍性等5/5；"
            f"总分{score}/100。\n"
            "通过标准：总分≥90；开篇≥10；人物≥10；正式卡点≥8；承接≥8；无阻断项。\n"
            f"报告结论：{concl}\n"
            f"关卡状态：项目《X》·海外200集·第二关·一卡01·本次{score}分。\n"
            + "问题清单正文，逐集逐项核对。\n" * 60)


for _i, (_concl, _want) in enumerate([
        ("通过", True), ("修改后再审", False), ("待核", False),
        ("修改后复审", False), ("材料不足", False)], start=1):
    _v = R.report_verdict(_p0_report(_concl))
    ok(R.verdict_passes(_v) == _want,
       f"TC-P0-{_i:02d} 报告结论「{_concl}」→ {'放行' if _want else '不放行'}", _v)

print("== TC-P0-B 结论字段的其他写法 ==")
_P0_FIELDS = [
    ("报告结论 通过", True), ("报告结论：通过", True),
    ("本轮结论：通过", True), ("本轮结论：修改后重新送审", False),
    ("最终结论：通过", True), ("本关结论 通过", True),
    ("报告结论：通过；承接状态：通过", True),
]
for _i, (_field, _want) in enumerate(_P0_FIELDS, start=6):
    _txt = ("《X》海外200集第一关申报方案审核报告（初审）\n"
            "本轮总分：91／100分；过关线：90分（含）。\n"
            f"{_field}\n关卡状态：项目《X》；海外200集；第一关；初审。\n")
    _v = R.report_verdict(_txt)
    ok(R.verdict_passes(_v) == _want, f"TC-P0-{_i:02d} 「{_field}」判档", _v)

print("== TC-P0-C 真实散文写法 + 识别不到结论时不许放行 ==")
_P0_PROSE = (
    "# 海外200集一卡审核报告《顶不住》\n"
    "- 剧本文件：顶不住-一卡.md\n- 审核时间：2026-12-04 10:49:00\n"
    "评分汇总：开篇14/15；…；**总分93/100**。\n"
    "通过标准：总分≥90；无阻断项。\n"
    "**修改后复审。总分93/100**；本套暂不放行，不允许进入下一关。\n"
    "关卡状态：项目《顶不住》·海外200集·第二关·一卡01·本次93分。本套暂不放行。\n"
    + "问题清单正文。\n" * 60)
_v = R.report_verdict(_P0_PROSE)
ok(not R.verdict_passes(_v),
   "TC-P0-13 散文「修改后复审／本套暂不放行」不许放行", _v)
_v = R.report_verdict(_p0_report("通过").replace("报告结论：通过\n", ""))
ok(not R.verdict_passes(_v),
   "TC-P0-14 新格式没写结论时不许静默按 unknown 放行", _v)

print("== TC-P0-D 端到端：93 分 + 修改后再审 ==")
_p0_rep = _p0_report("修改后再审")
_v = R.report_verdict(_p0_rep)
_p0_line, _p0_gate = R.gate_of("s200_card1")
_p0_kw = dict(project="《X》", line=_p0_line, gate=_p0_gate,
              attempt_no=1, cap=2, attempts_after=1)
_p0_status = R.gate_status_line(
    score=93, blocked=not R.verdict_passes(_v), verdict=_v, **_p0_kw)
ok("不放行" in _p0_status and "本关通过" not in _p0_status,
   "TC-P0-15 报告头写不放行，不写「本关通过」", _p0_status)
ok(not R._entry_passed({"score": 93, "verdict": _v["verdict"],
                        "allow_blocked": _v.get("allow_blocked", False)}),
   "TC-P0-16 账本记录不算过关，下一关前置不放行")
ok(R.extract_verdict(_p0_rep).strip() != "",
   "TC-P0-17 群消息能读到结论文字", R.extract_verdict(_p0_rep))

print("== TC-P0-E 老八关逐字不变 ==")
_OLD_PASS = ("## 二、整体结论\n【一卡总分】93／100分\n【评分等级】A\n"
             "【最终审核结论】直接通过\n")
_OLD_RE = _OLD_PASS.replace("直接通过", "修改后复审")
ok(R.verdict_passes(R.report_verdict(_OLD_PASS)) is True,
   "TC-P0-18 老格式「直接通过」仍放行")
ok(not R.verdict_passes(R.report_verdict(_OLD_RE)),
   "TC-P0-19 老格式「修改后复审」仍不放行")
ok(not R.verdict_passes(R.report_verdict(_OLD_RE + "\n报告结论 通过\n")),
   "TC-P0-20 老报告里出现新字段不覆盖【最终审核结论】")
ok(R.extract_verdict(_OLD_RE) == "修改后复审",
   "TC-P0-21 老格式 extract_verdict 不变")

# =====================================================================
# P1：新格式的机器校验空转（TC-P1-01…16）
# =====================================================================
print("== TC-P1-A 新格式维度分读得到，加总校验真正生效 ==")
_m = R.check_report_math(REAL_200)
ok(_m["dims"] >= 3 and _m["total"] == 86 and _m["ok"],
   "TC-P1-01 真实《顶不住》九项加总 86 = 总分 86",
   (_m["dims"], _m["sum"], _m["total"], _m["ok"]))
for _i, (_line, _want) in enumerate([
    ("评分汇总 起步与吸引力 13/15，主线推进 18/20，人物 14/15，逻辑 14/15，"
     "阶段回报 14/15，持续追看 9/10，本土化 9/10。总分 91/100", 91),
    ("评分汇总 核心看点与阶段兑现 36/40，剩余悬念 27/30，关键因果 18/20，"
     "海外本土化一致性 9/10。总分 90/100。", 90),
], start=2):
    _m = R.check_report_math("《X》—第11—30集—20261204\n" + _line + "\n报告结论 通过\n")
    ok(_m["dims"] >= 4 and _m["total"] == _want and _m["ok"],
       f"TC-P1-{_i:02d} 分段评分汇总加总 {_want}",
       (_m["dims"], _m["sum"], _m["total"], _m["ok"]))

print("== TC-P1-A2 放宽不等于乱认 ==")
_P1_NOISE = (
    "通过标准 总分≥90；开篇≥10；人物≥10；正式卡点≥8；承接≥8；无阻断项\n",
    "第1—10集完整分场正文\n",
    "审核次数 2 次；今日剩余 1 次\n",
    "评分汇总 起步与吸引力 X/15，主线推进 X/20。总分 XX/100\n",
)
for _i, _extra in enumerate(_P1_NOISE, start=4):
    _m = R.check_report_math(
        "《X》\n评分汇总 开篇13/15；框架12/15；人物13/15。总分38/100\n" + _extra)
    ok(_m["dims"] == 3 and _m["sum"] == 38,
       f"TC-P1-{_i:02d} 噪音行不被当成维度",
       (_m["dims"], _m["sum"], _m["detail"]))
_m = R.check_report_math("评分汇总 开篇13/15；框架12/15；人物13/15。总分50/100\n")
ok(_m["dims"] >= 3 and _m["total"] == 50 and not _m["ok"],
   "TC-P1-08 维度加总 38 ≠ 总分 50 时能判出自洽失败",
   (_m["dims"], _m["sum"], _m["total"], _m["ok"]))
_m = R.check_report_math(
    "## 二、整体结论\n【一卡总分】90／100分\n"
    "【开篇】20／20分\n【人物】20／20分\n【逻辑】20／20分\n"
    "【卡点】30／30分\n【评分等级】A\n")
ok(_m["dims"] == 4 and _m["sum"] == 90 and _m["ok"],
   "TC-P1-09 老格式维度分不受影响", (_m["dims"], _m["sum"], _m["ok"]))

print("== TC-P1-B 复查校验降噪 ==")
_P1_PREV = ("《X》—第1—10集—20261204\n"
            "评分汇总 开篇13/15；框架12/15；人物13/15。总分38/100\n"
            "报告结论 修改后再审\n必须修改\t按问题编号汇总\n" + "正文。\n" * 60)
_P1_NEW = ("《X》—第1—10集—20261204（复查）\n"
           "评分汇总 开篇14/15；框架14/15；人物14/15。总分42/100\n"
           "报告结论 通过\n" + "正文。\n" * 60)
_ver = R.recheck_verify(_P1_PREV, _P1_NEW, prev_score=38)
_noise = ("没读到各维度得分", "缺【复查对照】", "缺结尾核对行")
ok(not any(any(n in p for n in _noise) for p in _ver["problems"]),
   "TC-P1-10 不再报三条老结构噪音", _ver["problems"])
ok(_ver["hard"] == [], "TC-P1-11 降噪不误判 hard", _ver["hard"])
ok(R.count_prev_issues(_P1_PREV) == 0,
   "TC-P1-12 新格式修改清单表格不虚报为逐条问题",
   R.count_prev_issues(_P1_PREV))

print("== TC-P1-C mock 报告标签 ==")
for _i, _k in enumerate(["s200_card1", "s200_apply", "card1"], start=13):
    _txt = R.mock_report(F.FLOWS[_k], "x.md", 1000, 0, [], key=_k)
    _tag = _re.search(r"【[^】]*总分】", _txt)
    ok(_tag is not None and R.extract_score(_txt) == 0,
       f"TC-P1-{_i:02d} {_k} mock 总分标签可读",
       _tag.group(0) if _tag else None)
ok("【海外总分】" not in R.mock_report(
    F.FLOWS["s200_card1"], "x.md", 1000, 0, [], key="s200_card1"),
   "TC-P1-16 s200 不再生成【海外总分】")

# ==========================================================================
# TC-BAS：② 第二关申报表基稿 + ③ 资料库流程选项（v2.4.18 待发内容）
# 用户口径 2026-12-04：「带上基稿，你找不到的情况下 明确要求使用者传」；
# 「主表「流程」select 补 8 个选项 → 补齐选项」。
# ==========================================================================
import tempfile  # noqa: E402


def _mk(d, name, size=200):
    p = Path(d) / name
    p.write_bytes(("申报表正文 " * max(1, size // 6)).encode("utf-8")[:size])
    return p


print("== TC-BAS-A 第二关基稿声明 ==")
ok(F.FLOWS["s200_card1"]["bases"] == [("s200_apply", "申报表")],
   "TC-BAS-01 s200_card1 声明申报表基稿", F.FLOWS["s200_card1"]["bases"])
_REST7 = [k for k in F.FLOWS if k.startswith("s200_") and k != "s200_card1"]
ok(len(_REST7) == 7 and all(F.FLOWS[k]["bases"] == [] for k in _REST7),
   "TC-BAS-02 其余七关仍不要求前关正文", [k for k in _REST7 if F.FLOWS[k]["bases"]])
_OLDKEYS = [k for k in F.FLOWS if not k.startswith("s200_")]
ok(len(_OLDKEYS) == 8
   and all("申报表" not in lab for k in _OLDKEYS for _, lab in F.FLOWS[k]["bases"]),
   "TC-BAS-03 老八关不掺申报表基稿")
ok(F.FLOWS["full"]["bases"] == [("card1", "一卡正文"), ("card2", "二卡正文")],
   "TC-BAS-04 老完本基稿链逐字不变", F.FLOWS["full"]["bases"])

print("== TC-BAS-B 申报表自动定位（只在能确定归属时才带） ==")
_aab = getattr(R, "auto_apply_base", None)
ok(callable(_aab), "TC-BAS-05 auto_apply_base 已实现")


def _a(script, cfg):
    return _aab(script, cfg) if callable(_aab) else None


with tempfile.TemporaryDirectory() as _td:
    _root = Path(_td)
    (_root / "inbox").mkdir()
    _cfg = {"_workspace": _root}
    _s = _mk(_root, "顶不住-一卡.md")

    ok(_a(_s, _cfg) is None, "TC-BAS-06 没有申报表时不自动带（交还给 --base）")
    _p1 = _mk(_root, "顶不住-申报表.docx")
    _g1 = _a(_s, _cfg)
    ok(_g1 is not None and Path(_g1).name == _p1.name,
       "TC-BAS-07 同目录唯一且剧名匹配的申报表自动带", _g1)
    _mk(_root, "某剧-申报表.docx")
    _g2 = _a(_s, _cfg)
    ok(_g2 is not None and Path(_g2).name == _p1.name,
       "TC-BAS-08 多份申报表时按剧名收敛到本项目那份", _g2)
    _mk(_root, "顶不住-申报表-旧版.docx")
    ok(_a(_s, _cfg) is None,
       "TC-BAS-09 多份都像本项目时不猜（明确要求 --base）")
    for _f in _root.glob("*申报表*"):
        _f.unlink()
    _mk(_root, "某剧-申报表.docx")
    ok(_a(_s, _cfg) is None, "TC-BAS-10 唯一候选是别部剧时不带（防串稿）")
    for _f in _root.glob("*申报表*"):
        _f.unlink()
    _gen = _mk(_root, "申报表.docx")
    _g3 = _a(_s, _cfg)
    ok(_g3 is not None and Path(_g3).name == _gen.name,
       "TC-BAS-11 通用名「申报表.docx」唯一时自动带", _g3)
    _gen.unlink()
    _mk(_root, "顶不住-申报表.pdf")
    ok(_a(_s, _cfg) is None, "TC-BAS-12 不支持的格式不算候选")
    _mk(_root, "顶不住-申报表.md", size=5)
    ok(_a(_s, _cfg) is None, "TC-BAS-13 空壳文件不算候选")
    _inbox = _mk(_root / "inbox", "顶不住-申报表.txt")
    _g4 = _a(_s, _cfg)
    ok(_g4 is not None and Path(_g4).name == _inbox.name,
       "TC-BAS-14 inbox 里的申报表也能自动带", _g4)
    ok(not callable(_aab) or _a(_s, {"_workspace": _root}) is not None,
       "TC-BAS-15 同一文件被两个目录收进候选时去重不误判")

print("== TC-BAS-C 缺基稿提示 / 不误拦 / 文件名 ==")
_LONG = "正文内容与人物行动描写。" * 400  # > _MIN_BODY_CHARS(1500)
_ms = R.material_sanity(_LONG, F.FLOWS["s200_card1"], ["申报表"])
ok(_ms is not None and "--base" in _ms and "申报表" in _ms
   and "没有调用审核" in _ms and "同目录" in _ms,
   "TC-BAS-16 缺申报表明确要求传 --base 并说明找过哪里", repr(_ms)[:150])
_ms_old = R.material_sanity(_LONG, F.FLOWS["card2"], ["一卡正文"])
ok(_ms_old is not None and _ms_old.startswith("缺基稿：")
   and "申报表" not in _ms_old,
   "TC-BAS-17 老流程缺基稿提示逐字不变", repr(_ms_old)[:120])

# _ep_spans 要求行首集标 + 每集 ≥200 字，构造能被解析的真集号区间。
_EP = "剧情正文内容与人物行动描写，逐场推进并留下待看问题。" * 14
_BODY_TXT = "\n".join(["第1集", _EP, "第10集", _EP, "第11集", _EP])
_APPLY_TXT = "本项目申报表：十套一卡入口与第11—200集共用剧情说明。\n" + _BODY_TXT
ok(len(R._ep_spans(_BODY_TXT)) >= 2, "TC-BAS-C0 用例集标能被解析（防假绿）",
   R._ep_spans(_BODY_TXT))
ok(R.base_scope_mismatch(_BODY_TXT, [("申报表（X.docx）", _APPLY_TXT)]) is None,
   "TC-BAS-18 申报表不作集号范围体检（不误拦）")
ok(R.base_scope_mismatch(_BODY_TXT, [("一卡正文", _BODY_TXT)]) is not None,
   "TC-BAS-19 老流程同范围重叠仍照常拦截")

_bl = getattr(R, "base_label", None)
if callable(_bl):
    ok(_bl([("s200_apply", "申报表")], 0, Path("《顶不住》申报表.docx")) == "申报表（《顶不住》申报表.docx）",
       "TC-BAS-20 申报表标签带实际文件名（审核词要求报告写明）")
    ok(_bl([("card1", "一卡正文")], 0, Path("一卡.docx")) == "一卡正文",
       "TC-BAS-21 老流程基稿标签一字不变")
else:
    ok(False, "TC-BAS-20 base_label 已实现")
    ok(False, "TC-BAS-21 老流程基稿标签一字不变（base_label 缺失）")

print("== TC-BAS-D ③ 资料库流程选项 ==")
_NEWLAB = [F.db_label(F.FLOWS[k]) for k in F.FLOWS if k.startswith("s200_")]
_OLDLAB = [F.db_label(F.FLOWS[k]) for k in _OLDKEYS]
ok(len(_NEWLAB) == 8 and len(set(_NEWLAB)) == 8,
   "TC-BAS-22 新线 8 个流程标签互异", _NEWLAB)
ok(all(x.startswith("海外200集") for x in _NEWLAB),
   "TC-BAS-23 新标签统一「海外200集」前缀", _NEWLAB)
ok(not (set(_NEWLAB) & set(_OLDLAB)),
   "TC-BAS-24 新标签与老 8 个选项零重叠")
ok(len(set(_NEWLAB) | set(_OLDLAB)) == 16,
   "TC-BAS-25 补齐后选项总数 16")

print()
print(f"结果：PASS={PASS} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
