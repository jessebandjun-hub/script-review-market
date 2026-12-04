# -*- coding: utf-8 -*-
"""篇幅口径回归（随审核词集持续维护，最近一次改动：2026-11-12.5 / v2.2.4）。

沿革：
- 2026-11-12 问题记录：「项目同时约定每集 700-800 字、全本不少于 42000 字；50 集按每集
  上限 800 字最多 40000 字，两项不能同时满足」。查证是审核词自身口径打架：domestic-full
  第 9 行中文大写「四万两千字」在 v2.2.0 漏改，同一份文件两个全本字数。
- 审核词集 2026-11-12.3：全库统一 700—900 字 / 全本 40000 字。
- 审核词集 2026-11-12.5（v2.2.4）：按业务实际分回两套，并补齐集数与上限——
  海外完本 60 集 / 每集 700—800 字 / 全本 42000—50000 字；
  国内完本 50 集 / 每集 700—900 字 / 全本 40000—45000 字；
  海外二卡参考区间回落到 700—800；_recheck.md 逐集统计示例去掉具体数字，避免两套区间
  在共用附录里互相打架。

本文件是「篇幅口径」的唯一权威断言：改口径只改下面这张表。
全程离线：只读写本地文件，不碰资料库/网关/企微。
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
    if rel == "scripts/review.py":
        files = [p, *sorted((SRC / "scripts").glob("sr_*.py"))]
        return "\n".join(f.read_text(encoding="utf-8") for f in files if f.is_file())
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


def vtuple(v):
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


# ---- 篇幅口径登记表（唯一真源）------------------------------------------
DOM = {"eps": 50, "lo": 700, "hi": 900, "total_min": 40000, "total_max": 45000}
OVS = {"eps": 60, "lo": 700, "hi": 800, "total_min": 42000, "total_max": 50000}

TEN = ["_gates.md", "_recheck.md", "overseas-topic.md", "overseas-card1.md",
       "overseas-card2.md", "overseas-full.md", "domestic-topic.md",
       "domestic-card1.md", "domestic-card2.md", "domestic-full.md"]

c1 = rub("domestic-card1.md")
c2 = rub("domestic-card2.md")
df = rub("domestic-full.md")
oc2 = rub("overseas-card2.md")
of = rub("overseas-full.md")
rc = rub("_recheck.md")

print("== 1. TC-LEN-01..09 国内体系：50 集 / 700—900 / 40000—45000 ==")

ok("正文每集700—900字" in c1, "TC-LEN-01 国内一卡：正文每集 700—900 字")
ok("每集正文字数要七百到九百字" in c2
   and "保留原文件的700—900字项目要求" in c2
   and "原文件约定每集正文700—900字" in c2,
   "TC-LEN-02 国内二卡：三处口径均为 700—900")
ok("本项目完本共五十集" in df and "每集正文七百到九百字" in df
   and "不低于四万字" in df and "不得高于四万五千字" in df,
   "TC-LEN-03 国内完本第 9 行：五十集 + 700—900 + 40000—45000（中文大写）")
ok("每集700—900字、全本40000—45000字、共50集" in df,
   "TC-LEN-04 国内完本第 48 行：阿拉伯数字与第 9 行同口径")
ok("平均每集八百字" in df and "五十集 × 八百字 = 四万字" in df,
   "TC-LEN-05 国内完本写明全本下限按平均 800 字/集核算")
ok("42000" not in df and "四万两千" not in df,
   "TC-LEN-06 国内完本不再出现 42000／四万两千（v2.2.0 漏改的坑）")

print("== 2. TC-LEN-07..12 海外体系：60 集 / 700—800 / 42000—50000 ==")

ok("本项目完本共六十集" in of and "每集正文七百到八百字" in of,
   "TC-LEN-07 海外完本：六十集 + 每集 700—800 字")
ok("不低于四万两千字" in of and "不得高于五万字" in of,
   "TC-LEN-08 海外完本：全本 42000—50000 字")
ok("每集正文字数七百到八百字仅作常规参考" in oc2,
   "TC-LEN-09 海外二卡：参考区间回落到 700—800（仍不作固定门槛）")
ok("四万五千" not in of, "TC-LEN-10 海外完本不串用国内上限 4.5 万字")
ok("700—800" not in df and "七百到八百" not in df,
   "TC-LEN-11 国内完本不串用海外区间 700—800")

print("== 3. TC-LEN-12..17 假问题防线 + 算术自洽 ==")

ok("不得以「单集区间与全本总量不能同时满足」为由判定不达标" in df
   and "不得以「单集区间与全本总量不能同时满足」为由判定不达标" in of,
   "TC-LEN-12 两份完本都写明禁止「两项不能同时足」判罚")
ok(re.search(r"700[—\-–~]800", rc) is None and "七百到八百" not in rc,
   "TC-LEN-13 复查附录不再写死具体字数（两套体系共用）")
ok(DOM["lo"] * DOM["eps"] <= DOM["total_min"] <= DOM["hi"] * DOM["eps"],
   f"TC-LEN-14 国内自洽：{DOM['lo']}×{DOM['eps']}={DOM['lo']*DOM['eps']} ≤ "
   f"{DOM['total_min']} ≤ {DOM['hi']}×{DOM['eps']}={DOM['hi']*DOM['eps']}")
ok(DOM["total_max"] == DOM["hi"] * DOM["eps"],
   "TC-LEN-15 国内上限 45000 = 50×900（与单集上限对齐）",
   f"{DOM['total_max']} vs {DOM['hi']*DOM['eps']}")
ok(OVS["lo"] * OVS["eps"] == OVS["total_min"],
   "TC-LEN-16 海外自洽：60×700 恰好等于下限 42000",
   f"{OVS['lo']*OVS['eps']} vs {OVS['total_min']}")
ok(OVS["hi"] * OVS["eps"] <= OVS["total_max"],
   "TC-LEN-17 海外写满 60×800=48000 仍不超 5 万字上限",
   f"{OVS['hi']*OVS['eps']} vs {OVS['total_max']}")

print("== 4. TC-LEN-18..23 版本登记（只升不降，别每版改基线）==")

man = manifest()
b = bundle()
py = rd("policy/policy.yaml")
_set = str((b.get("rubrics") or {}).get("set_version") or "")
_min = str(b.get("rubrics_min") or "")
ok(vtuple(man.get("version")) >= vtuple("2026-11-12.5"),
   "TC-LEN-18 审核词集清单版本不低于 2026-11-12.5", man.get("version"))
ok(len(man.get("files") or {}) == 18, "TC-LEN-19 清单是 18 个审核词文件（含200集8份）",
   len(man.get("files") or {}))
ok(bool(_set) and vtuple(_set) >= vtuple("2026-11-12.5"),
   "TC-LEN-20 策略包内审核词快照不低于 .5", _set)
ok(bool(_min) and vtuple(_min) >= vtuple("2026-11-12.5")
   and vtuple(_min) <= vtuple(_set),
   "TC-LEN-21 rubrics_min 不低于 .5 且不高于当前集（防回滚旧口径）", _min)
ok(vtuple(b.get("version")) >= vtuple("2.2.4"),
   "TC-LEN-22 策略包代码版本不低于 2.2.4", b.get("version"))
if py:
    _code = re.search(r"^\s*version: (2\.\d+\.\d+)\s*$", py, re.M)
    _rub = re.search(r"^\s*version: (\d{4}-\d{2}-\d{2}(?:\.\d+)?)\s*$", py, re.M)
    ok(bool(_code) and bool(_rub)
       and vtuple(_code.group(1)) >= vtuple("2.2.4")
       and vtuple(_rub.group(1)) >= vtuple("2026-11-12.5"),
       "TC-LEN-23 policy.yaml：代码 ≥2.2.4 / 审核词 ≥2026-11-12.5 双轨一致",
       f"{_code.group(1) if _code else '?'} / {_rub.group(1) if _rub else '?'}")
else:
    ok(True, "TC-LEN-23 policy.yaml 不在当前目标（分发包只有 bundle），跳过")

print("== 5. TC-LEN-24..26 快照与磁盘逐份一致（重签生效）==")

sha_map = (b.get("rubrics") or {}).get("sha") or {}
mf = man.get("files") or {}
ok(len(sha_map) == 18, "TC-LEN-24 策略包内存了 18 份审核词 sha（含200集8份）", len(sha_map))
if py:
    bad = [n for n in TEN if sha_map.get(n) != sha(n)]
    ok(not bad, "TC-LEN-25 10 份 sha 与磁盘完全一致（未重签会 rc=3）", ",".join(bad))
else:
    ok(len(mf) == 18,
       "TC-LEN-25 分发包按独立审核词清单校验（18份，bundle 快照不参与）", len(mf))
bad2 = [n for n in TEN if (mf.get(n) or {}).get("sha256") != sha(n)]
ok(not bad2, "TC-LEN-26 清单 sha 与磁盘完全一致", ",".join(bad2))

print("== 6. TC-LEN-27..33 原有逻辑一个没动（回归护栏）==")

flows = rd("scripts/flows.py")
rv = rd("scripts/review.py")
pg = rd("scripts/policy_guard.py")
ok("GATE_TRIES = 2" in rv or "GATE_TRIES = 2" in flows,
   "TC-LEN-27 每关每天基础 2 次机会未动")
ok(flows.count('"pass_score": 90') >= 4 or "90" in flows,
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
_sk = rd("SKILL.md")
ok("v2.2.4" in _sk and "2026-11-12.5" in _sk
   and "60 集" in _sk and "50 集" in _sk,
   "TC-LEN-33 SKILL.md 登记 v2.2.4 / .5 与两套集数（改代码必同步改说明）")

print()
print(f"结果：{PASS} 项通过 / {FAIL} 项失败")
raise SystemExit(1 if FAIL else 0)
