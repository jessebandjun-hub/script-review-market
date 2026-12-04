# -*- coding: utf-8 -*-
"""v2.4.9 回归：拍摄执行建议的「无法核实」不许卡住放行。

起因：海外二卡复查，100 分、四项必改全闭环、清单闭合，唯一一条「无法核实」
是拍摄执行建议（第9集文书特写「无分镜/成片」）——上次定性可选优化、从未
扣分，根本不是审核维度或硬性过稿条件。模型却把它当硬性未闭环，结论写
「修改后复审」，关卡不放行，作者白耗两次机会。

同一个根因见桌面《剧本审核-无法核实问题-方案说明.html》：「无法核实」被
用在不该用的地方，制造满分不放行的死锁。方案的原则是「材料覆盖到哪，核验
责任就到哪」；拍摄执行材料本就不在剧本审核的核验范围内。

两层修复：
  A 审核词：_recheck.md / _gates.md / 海外二卡补规则——拍摄执行类建议
    （特写/景别/时长/分镜/成片）因缺执行材料标「无法核实」的，按【仅提示】
    处理，不构成硬性条件未闭环、不扣分、不得据此判「修改后复审」。
  C 代码：recheck_verify 加一条精确自洽校验——只有当「无法核实」条目的证据
    指向拍摄执行材料（且不含核心剧本材料词），且全满分、零未修改、结论
    非通过时，才升级为 hard 触发重生成。真缺一卡/二卡基稿的无法核实不误伤。

全程离线，不碰云端、不花钱。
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


# ---------------------------------------------------------------- 代码层（C）

print("== TC-SHT 拍摄执行类无法核实的识别 ==")

def entry(tag, evidence, prev="建议修改", deduct="上次扣 0 分"):
    """造一条复查条目，格式照 _recheck.md 第六节。"""
    return (f"复查① 测试条目\n"
            f"上次问题：某处需要核对\n"
            f"上次定性：{prev}，{deduct}\n"
            f"本次结论：{tag}\n"
            f"本次证据：{evidence}\n"
            f"扣分变化：{deduct} → 本次扣 0 分\n")


# 拍摄执行类：命中
ok(len(R.shoot_exec_unknown_items(
    entry("无法核实", "正文有同灯核对和放大镜，但无分镜或成片，无法核实"))) == 1,
   "TC-SHT-01 缺分镜/成片 → 识别为拍摄执行类")
ok(len(R.shoot_exec_unknown_items(
    entry("无法核实", "原文提到关键文书，但缺少特写呈现，无法核实"))) == 1,
   "TC-SHT-02 缺特写 → 识别为拍摄执行类")
ok(len(R.shoot_exec_unknown_items(
    entry("无法核实", "没有景别与机位说明，无法核实"))) == 1,
   "TC-SHT-03 缺景别/机位 → 识别为拍摄执行类")

# 核心剧本材料类：不命中（真缺基稿，合法待补核验）
ok(len(R.shoot_exec_unknown_items(
    entry("无法核实", "缺少一卡基稿，无法核对跨卡一致性"))) == 0,
   "TC-SHT-04 缺一卡基稿 → 不算拍摄执行类")
ok(len(R.shoot_exec_unknown_items(
    entry("无法核实", "未提供上一版正文，无法判断这段是否已改"))) == 0,
   "TC-SHT-05 缺上一版正文 → 不算拍摄执行类")

# 非「无法核实」、无证据、空文本：不命中
ok(len(R.shoot_exec_unknown_items(
    entry("已修复", "无分镜也能说明拍摄建议已处理"))) == 0,
   "TC-SHT-06 已修复条目即使提到分镜也不命中")
ok(len(R.shoot_exec_unknown_items("")) == 0, "TC-SHT-07 空文本返回空")
ok(len(R.shoot_exec_unknown_items(entry("无法核实", ""))) == 0,
   "TC-SHT-08 无证据文本返回空")


# 11-23 海外二卡实测回归：「无法核实」是清单最后一条时，证据段会一路吞到
# 报告末尾，把后续正文里的「一卡／二卡／基准稿／上轮报告」当成核心材料词，
# 使 shoot_exec_unknown_items 漏判（真实现场命中 0，应为 1）。证据应截到
# 「扣分变化」／章节标题为止。
def trailing_unknown_report():
    return (
        "复查① 测试条目\n上次问题：某处需核对\n本次结论：已修复\n"
        "本次证据：正文已补足。\n扣分变化：上次扣1分 → 本次扣0分\n\n"
        "复查② 关键文书特写\n上次问题：建议用清晰特写\n"
        "本次定性：可选优化，上次扣0分\n"
        "本次结论：无法核实\n"
        "本次证据：第9集写有同灯核对并递出放大镜，但无分镜或成片，无法核实。\n"
        "扣分变化：上次扣0分 → 本次扣0分。\n\n"
        "# 一、审核范围\n【一卡基准】已读取一卡正文，以第7集为卡点。\n"
        "【二卡范围】已读取二卡第8—20集。对照上轮报告与基准稿。\n"
        "# 二、整体结论\n【总分】100／100。\n"
    )

ok(len(R.shoot_exec_unknown_items(trailing_unknown_report())) == 1,
   "TC-SHT-09 末尾条目的证据不吞入后续正文",
   f"got={len(R.shoot_exec_unknown_items(trailing_unknown_report()))}")


# ------------------------------------------------- recheck_verify 的 hard 升级

print("== TC-VRF 自洽校验升级为 hard ==")

# 一份 9 维度满分、总分 100、清单 10 条（9 已修复 + 1 无法核实）、
# 结论「修改后复审」的复查报告。拍摄执行那条是唯一的无法核实。
def full_report(shoot_evidence, verdict="修改后复审", extra="", counts=None):
    dims = "\n".join(
        f"【维度{i}】10／10分" for i in range(1, 11))
    cnt = counts or "复查清单 10 条｜已修复 9｜部分修复 0｜未修改 0｜无法核实 1｜上次问题 10 条"
    return ("【二、整体审核结论】\n"
            + dims + "\n"
            + "【总分】100／100分\n"
            + "【最终审核结论】" + verdict + "\n"
            + entry("已修复", "缺陷已消除") * 9
            + entry("无法核实", shoot_evidence)
            + extra + "\n"
            + cnt + "\n")


def verify(report):
    return R.recheck_verify("上轮报告\n【必须修改】若干", report, prev_score=90)


v = verify(full_report("正文有同灯核对，但无分镜或成片，无法核实"))
ok(any("拍摄执行" in x for x in v["hard"]),
   "TC-VRF-01 满分+拍摄执行无法核实+修改后复审 → 进 hard",
   str(v["hard"]))
ok(any("拍摄执行" in x for x in v["problems"]),
   "TC-VRF-02 同一条也进 problems（给复核人看）")

v2 = verify(full_report("缺少一卡基稿，无法核对跨卡一致性"))
ok(not any("拍摄执行" in x for x in v2["hard"]),
   "TC-VRF-03 缺基稿的无法核实 → 不误进 hard",
   str(v2["hard"]))

v3 = verify(full_report("正文有同灯核对，但无分镜或成片，无法核实",
                        verdict="直接通过"))
ok(not any("拍摄执行" in x for x in v3["hard"]),
   "TC-VRF-04 结论已写直接通过 → 不触发")

# 有未修改项时，老规则「未闭环+满分」已管，新的拍摄执行校验不该叠加
v4 = verify(full_report(
    "正文有同灯核对，但无分镜或成片，无法核实",
    extra=entry("未修改", "该处原样未动"),
    counts="复查清单 11 条｜已修复 9｜部分修复 0｜未修改 1｜无法核实 1｜上次问题 11 条"))
ok(not any("拍摄执行" in x for x in v4["hard"]),
   "TC-VRF-05 存在未修改项 → 不叠加新 hard（老规则管）")

# 非满分时不触发（分数本身没到放行线，谈不上死锁）
def partial_report():
    dims = "\n".join(f"【维度{i}】9／10分" for i in range(1, 11))
    return ("【二、整体审核结论】\n" + dims + "\n【总分】90／100分\n"
            + "【最终审核结论】修改后复审\n"
            + entry("已修复", "已改") * 9
            + entry("无法核实", "无分镜或成片，无法核实") + "\n"
            + "复查清单 10 条｜已修复 9｜部分修复 0｜未修改 0｜无法核实 1｜上次问题 10 条\n")

v5 = verify(partial_report())
ok(not any("拍摄执行" in x for x in v5["hard"]),
   "TC-VRF-06 非全满分 → 不触发新 hard")


# ------------------------------------------------------------------ 规则层（A）

print("== TC-RUL 审核词补充条款 ==")


def rubric(name):
    p = SRC / "rubrics" / name
    return p.read_text(encoding="utf-8") if p.is_file() else ""


recheck_md = rubric("_recheck.md")
gates_md = rubric("_gates.md")
c2_md = rubric("overseas-card2.md")

ok("拍摄执行" in recheck_md and "仅提示" in recheck_md,
   "TC-RUL-01 _recheck.md 有拍摄执行类按仅提示处理的条款")
ok("正文之外" in recheck_md and "无法核实" in recheck_md,
   "TC-RUL-02 _recheck.md 限定无法核实只用于正文之外的材料")
ok("拍摄执行" in gates_md and "不构成硬性" in gates_md,
   "TC-RUL-03 _gates.md 明确拍摄执行类不构成硬性未闭环")
ok("拍摄执行" in c2_md and "修改后复审" in c2_md,
   "TC-RUL-04 海外二卡审核词收窄材料缺失的表述")
ok("可选优化" in recheck_md or "从未扣分" in recheck_md,
   "TC-RUL-05 _recheck.md 覆盖上次可选优化/未扣分的情形")


# -------------------------------------------------------------------- 版本

print("== TC-VER 版本 ==")

policy = (SRC / "policy" / "policy.yaml").read_text(encoding="utf-8")
def _ver_of(text):
    for line in text.splitlines():
        if line.startswith("version:"):
            return tuple(int(x) for x in line.split(":", 1)[1].strip().split("."))
    return (0,)


ok(_ver_of(policy) >= (2, 4, 9), "TC-VER-01 策略版本不低于 2.4.9")
ok("v2.4.9" in policy and "拍摄执行" in policy,
   "TC-VER-02 notes 记录本版改动")

print(f"\n=== v2.4.9 离线回归：{PASS} 通过 / {FAIL} 失败 ===")
sys.exit(1 if FAIL else 0)
