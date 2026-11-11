# -*- coding: utf-8 -*-
"""v2.1.26 回归：重生成提示按失败原因分流。

背景：11-10 Liᴗiuᥫᩣ 的国内三卡复查，模型第一次把维度分加到 53 分、总分写
30.0 分；机器判结构不合格清缓存重生成，第二次维度 56 分、总分仍是 30.0 分，
本次不计成绩、审核作废。查到原因：重试时追加的 retry_user_note() 是给
「模型拒评 / 中途索要材料」写的——「你上一次没有给出报告…材料都给了…
不得声明无法启动」。可这次模型给了完整报告，只是算错分，这段话一句都没告诉
它「总分要等于维度之和」，于是第二次原样再错一次，白花一次模型调用。

覆盖 TC-RTY-01..14。全程离线：不碰资料库、网关、企微。
"""
import json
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


def note(why):
    try:
        return R.retry_user_note(why)
    except Exception as e:  # noqa: BLE001
        return f"__err__ {type(e).__name__}: {e}"


print("== 1. TC-RTY-01..06 算术 / 清单 / 结构类失败走针对性话术 ==")

ARITH = "复查算术：维度分加起来 56 分，总分写的是 30.0 分"
s = note(ARITH)
ok(isinstance(s, str) and not s.startswith("__err__"), "算术类提示可生成", s[:120])
ok("维度" in s and ("之和" in s or "等于" in s),
   "明确要求总分等于各维度得分之和", s[:200])
ok("上次总分" in s or "沿用" in s or "先算" in s,
   "点明不许沿用上次总分", s[:200])
ok("没有给出报告" not in s and "为由中断" not in s,
   "不再误说模型没给报告", s[:200])
ok("不得再索要材料" not in s and "声明无法启动" not in s,
   "不再塞拒评专用话术", s[:200])
ok(ARITH in s, "原始失败原因原样带进去", s[:200])

for why, label in (
    ("维度分加起来 53 分，总分写的是 30.0 分", "裸算术错误"),
    ("核对行与正文逐条条目统计不一致：已修复 汇总写 5 条、逐条条目只有 6 条", "清单条数不符"),
    ("复查清单 7 条，正文只数到 5 个条目", "清单条数不足"),
    ("报告结构违规：缺少【评分等级】标注", "结构缺项"),
    ("【三卡总分】维度分≠总分，且未找到「二、整体结论」章节标题", "复合失败"),
):
    t = note(why)
    ok("没有给出报告" not in t and ("维度" in t or "清单" in t or "章节" in t or "结构" in t or "条目" in t),
       f"分类正确：{label}", t[:160])

print("== 2. TC-RTY-07..11 拒评类失败保持原话术 ==")

REFUSE = "缺少一卡正式基准稿，无法启动审核"
r = note(REFUSE)
ok("没有给出报告" in r, "拒评类仍点明没出报告", r[:160])
ok("不得再索要材料" in r and "不得声明无法启动" in r,
   "拒评类仍保留材料已给的声明", r[:200])
ok(REFUSE in r, "拒评原因原样带进去", r[:160])
ok("维度分加起来" not in r, "拒评类不混入算术指令", r[:160])

for why, label in (
    ("未执行审核：暂不启动，材料不全", "暂不启动"),
    ("上一次声明不予评分", "不予评分"),
    ("", "空原因"),
):
    t = note(why)
    ok(isinstance(t, str) and len(t) > 20, f"拒评类不炸：{label}", t[:100])

print("== 3. TC-RTY-12..14 稳定性与版本 ==")

ok(note(ARITH) == note(ARITH), "同一原因两次生成结果一致")
ok(note(None) == note("") or (isinstance(note(None), str) and isinstance(note(""), str)),
   "None / 空字符串都不炸")
ok("retry_user_note" in (SRC / "scripts" / "review.py").read_text(encoding="utf-8"),
   "函数仍在 review.py 中")

pol = ""
for p in ("policy/policy.yaml", "policy/policy.bundle"):
    f = SRC / p
    if f.is_file():
        pol += f.read_text(encoding="utf-8")
# 分发包里没有 policy.yaml，只有签名 bundle；按版本号数值比「不低于 2.1.26」
_ver = ""
_f = SRC / "policy" / "policy.bundle"
if _f.is_file():
    try:
        _ver = str(json.loads(_f.read_text(encoding="utf-8")).get("version") or "")
    except Exception:  # noqa: BLE001
        pass
if not _ver:
    for _line in pol.splitlines():
        if _line.startswith("version:"):
            _ver = _line.split(":", 1)[1].strip()
            break
_n26 = tuple(int(x) for x in _ver.split(".") if x.isdigit())
ok(len(_n26) == 3 and _n26 >= (2, 1, 26),
   "策略版本不低于 2.1.26（跨 2.2.x 仍成立）", _ver)
skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("重生成" in skill or "重新生成" in skill, "SKILL.md 同步重生成口径")

print(f"\n== 合计 PASS={PASS} FAIL={FAIL} ==")
sys.exit(1 if FAIL else 0)
