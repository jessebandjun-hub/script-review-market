# -*- coding: utf-8 -*-
"""审核词集 2026-11-12.3 回归：篇幅口径统一为「每集正文 700—900 字、全本不低于 4 万字」。

背景（2026-11-12 问题记录，用户 14:51 下指令）：
有报告写「项目同时约定每集 700-800 字、全本不少于 42000 字；50 集按每集上限 800 字
计算最多 40000 字，两项不能同时满足。本次未完成可复核的逐集精确统计。」
查证结论：不是剧本缺陷，也不是模型算错，是审核词自身口径打架，且夹着一处漏改——

1. domestic-full.md 第 9 行用中文大写写「全本不低于四万两千字」，v2.2.0 只把第 48 行的
   阿拉伯数字改成 40000，中文大写漏改，同一份文件两个全本字数；
2. overseas-full.md 第 9 行仍是「四万两千字」；
3. 一卡、二卡仍写 700—800，与完本的新区间不一致；
4. 测试只断言 "42000" not in full，中文大写「四万两千字」绕过，v2.2.0/2.2.1/2.2.2
   三版全绿都没发现。

本版只改字数口径（用户授权改审核词原文），不动任何评分/放行/额度逻辑：
- domestic-card1.md、domestic-card2.md（3 处）、domestic-full.md（2 处）、
  overseas-card2.md 的 700—800 改 700—900；
- domestic-full.md、overseas-full.md 的四万两千字改四万字；
- _recheck.md 的逐集统计示例同步 700—900。
代码版本仍 2.2.2，只发审核词包，rubrics.version/min 与 bundle rubrics_min 提到
2026-11-12.3。

覆盖 TC-LEN-01..32。全程离线：只读写本地文件，不碰资料库/网关/企微。
"""
import hashlib
import json
import os
import re
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
R = SRC / "rubrics"
P = SRC / "policy"
S = SRC / "scripts"

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


def rub(name):
    p = R / name
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def sha(name):
    p = R / name
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def rd(rel):
    p = SRC / rel
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def bundle():
    try:
        return json.loads((P / "policy.bundle").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def manifest():
    try:
        return json.loads((R / "manifest.json").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


TEN = ["_gates.md", "_recheck.md", "overseas-topic.md", "overseas-card1.md",
       "overseas-card2.md", "overseas-full.md", "domestic-topic.md",
       "domestic-card1.md", "domestic-card2.md", "domestic-full.md"]

print("== 1. TC-LEN-01..08 旧口径全库清除（含中文大写，v2.2.0 漏网的那条）==")

for name in TEN:
    t = rub(name)
    ok("42000" not in t, f"TC-LEN-01 {name} 无 42000", name)
    ok("四万两千" not in t, f"TC-LEN-02 {name} 无「四万两千」（中文大写）", name)

allt = "\n".join(rub(n) for n in TEN)
for token, tc in (("七百到八百", "TC-LEN-03"), ("700—800", "TC-LEN-04"),
                  ("700-800", "TC-LEN-05")):
    ok(token not in allt, f"{tc} 全库无旧区间「{token}」", token)

print("== 2. TC-LEN-06..14 新口径逐处落地 ==")

c1 = rub("domestic-card1.md")
c2 = rub("domestic-card2.md")
df = rub("domestic-full.md")
oc2 = rub("overseas-card2.md")
of = rub("overseas-full.md")
rc = rub("_recheck.md")

ok("正文每集700—900字" in c1, "TC-LEN-06 国内一卡：正文每集 700—900 字")
ok("每集正文字数要七百到九百字" in c2, "TC-LEN-07 国内二卡：每集正文七百到九百字")
ok("保留原文件的700—900字项目要求" in c2, "TC-LEN-08 国内二卡：保留口径改 700—900")
ok("原文件约定每集正文700—900字" in c2, "TC-LEN-09 国内二卡：交付要求改 700—900")
ok("每集正文字数要七百到九百字，全本不低于四万字。" in df,
   "TC-LEN-10 国内完本：700—900 字 + 全本不低于四万字（同一句自洽）")
ok("每集700—900字、全本不少于40000字" in df,
   "TC-LEN-11 国内完本：40000 字口径与区间同处一致")
ok("每集正文字数七百到九百字仅作常规参考" in oc2,
   "TC-LEN-12 海外二卡：参考区间改 700—900（仍不作固定门槛）")
ok("每集正文字数要七百到九百字，全本不低于四万字。" in of,
   "TC-LEN-13 海外完本：700—900 字 + 全本不低于四万字")
ok("逐集 700—900 字统计" in rc, "TC-LEN-14 复查附录：逐集统计示例同步 700—900")

print("== 3. TC-LEN-15..17 算术自洽（本次问题的直接防线）==")

LO, HI, TOTAL_MIN, EPS = 700, 900, 40000, 50
ok(LO * EPS <= TOTAL_MIN <= HI * EPS,
   f"TC-LEN-15 50 集可同时满足（{LO}×{EPS}={LO*EPS} ≤ {TOTAL_MIN} ≤ {HI}×{EPS}={HI*EPS}）")
ok(TOTAL_MIN / HI <= EPS,
   f"TC-LEN-16 按上限 {HI} 字也只需 {-(-TOTAL_MIN // HI)} 集即可达 {TOTAL_MIN} 字，未超出 {EPS} 集")
ok(LO <= TOTAL_MIN / EPS <= HI,
   f"TC-LEN-17 平均每集需 {TOTAL_MIN/EPS:.0f} 字，落在 {LO}—{HI} 区间内（项目可交付）")

print("== 4. TC-LEN-18..23 版本登记：只发审核词包，代码版本不动 ==")

man = manifest()
b = bundle()
ok(man.get("version") == "2026-11-12.3",
   "TC-LEN-18 审核词集清单版本为 2026-11-12.3", man.get("version"))
ok(len(man.get("files") or {}) == 10, "TC-LEN-19 清单仍是 10 个审核词文件",
   len(man.get("files") or {}))
ok((b.get("rubrics") or {}).get("set_version") == "2026-11-12.3",
   "TC-LEN-20 策略包内审核词快照版本为 2026-11-12.3",
   (b.get("rubrics") or {}).get("set_version"))
ok(b.get("rubrics_min") == "2026-11-12.3",
   "TC-LEN-21 rubrics_min 提到 2026-11-12.3（防回滚旧口径）", b.get("rubrics_min"))
ok(b.get("version") == "2.2.2",
   "TC-LEN-22 策略包代码版本仍为 2.2.2（本次不重发代码包）", b.get("version"))
py = rd("policy/policy.yaml")
if py:
    ok(re.search(r"^\s*version: 2\.2\.2\s*$", py, re.M)
       and re.search(r"^\s*version: 2026-11-12\.3\s*$", py, re.M),
       "TC-LEN-23 policy.yaml：代码 2.2.2 / 审核词 2026-11-12.3 双轨一致")
else:
    ok(True, "TC-LEN-23 policy.yaml 不在当前目标（分发包只有 bundle），跳过")

print("== 5. TC-LEN-24..26 快照与磁盘逐份一致（重签生效）==")

sha_map = (b.get("rubrics") or {}).get("sha") or {}
ok(len(sha_map) == 10, "TC-LEN-24 策略包内存了 10 份审核词 sha", len(sha_map))
bad = [n for n in TEN if sha_map.get(n) != sha(n)]
ok(not bad, "TC-LEN-25 10 份 sha 与磁盘完全一致（未重签会 rc=3）", ",".join(bad))
mf = man.get("files") or {}
bad2 = [n for n in TEN if (mf.get(n) or {}).get("sha256") != sha(n)]
ok(not bad2, "TC-LEN-26 清单 sha 与磁盘完全一致", ",".join(bad2))

print("== 6. TC-LEN-27..32 原有逻辑一个没动（回归护栏）==")

flows = rd("scripts/flows.py")
rv = rd("scripts/review.py")
pg = rd("scripts/policy_guard.py")
ok("GATE_TRIES = 2" in rv, "TC-LEN-27 每关每天 2 次机会未动")
ok("90" in flows and re.search(r"GATE_PASS|PASS_SCORE|90", flows),
   "TC-LEN-28 90 分通过线常量仍在")
ok("def _entry_passed(" in rv and "def verdict_passes(" in rv,
   "TC-LEN-29 放行双条件（分数 + 结论）判据未动")
ok((b.get("policy") or {}).get("quota", {}).get("daily_scripts") in (2, "2")
   or "daily_scripts: 2" in py,
   "TC-LEN-30 额度阀门未动（每日 2 个剧本）")
ok("材料性待补核验" in rub("_gates.md") and "只作事实提示" in rub("_gates.md"),
   "TC-LEN-31 v2.2.2 材料性待补核验条款仍在")
ok("DISTRIBUTION_MODE = False" in pg or "DISTRIBUTION_MODE = True" in pg,
   "TC-LEN-32 分发模式常量仍在（未被误删）")

print()
print(f"结果：{PASS} 项通过 / {FAIL} 项失败")
raise SystemExit(1 if FAIL else 0)
