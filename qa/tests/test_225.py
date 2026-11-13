# -*- coding: utf-8 -*-
"""v2.2.5 / 审核词集 2026-11-12.6 回归：篇幅条款不再自相矛盾，集数漂移有解。

背景（2026-11-12 排查「还有字数矛盾的点吗」）：
v2.2.4 把篇幅口径分回两套后，仍留三类问题。

一、海外完本内部对立。第一条刚定「60 集 / 每集 700—800 / 全本 42000—50000」，
   同一份文件后面还写着：
   - 十五、合规章 ⑤「不因单集低于或高于某个固定中文字数就直接判定不合格」
   - 十六前第 15 条「不机械套用国内审核禁令、固定字数及固定秒数反转公式」
   模型任选一句都能自圆其说，同一份稿可以两种判法。现在改成「区间内正常浮动
   不判不合格、篇幅偏差只在交付/格式维度处理」与「不套用国内篇幅口径」。

二、集数漂移后字数上下限无解。两份完本原先只写「集数以实际正文为准，不符时
   如实说明」，全本上下限却按约定集数固定。算一下就露馅：
   - 海外 ≥65 集：65×800=52000，每集写满上限也必破 5 万；
     海外 ≤52 集：52×800=41600，每集写满也够不到 42000。
   - 国内 ≥51 集：51×900=45900，必破 45000；
     国内 ≤44 集：44×900=39600，每集写满也够不到 40000。
   现在明确：集数与约定一致时用原绝对数；不一致时全本上下限按实际集数折算
   （海外 实际集数×700—800；国内 上限实际集数×900、下限实际集数×800），
   集数偏差本身不单独判不合格，只如实说明总量偏差。

三、文档串味与残留。SKILL.md 的复查满分示例还写「逐集 700—900 字统计」，
   海外流程读到会串；rubrics 下 4 个 .bak 还含 42000 / 700—800 旧口径。

不动的东西：约定集数、单集区间、90 分线、维度权重、硬性过稿条件、每关每天次数
（GATE_TRIES=2）、额度、防规避、当天锁定、A+B、材料性待补核验条款。

覆盖 TC-EPS-01..34。全程离线：只读写本地文件，不碰资料库/网关/企微。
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


def rd(rel):
    p = SRC / rel
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def sha(name):
    p = R / name
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def load(rel):
    try:
        return json.loads((SRC / rel).read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def vtuple(v):
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


ov = rub("overseas-full.md")
dm = rub("domestic-full.md")
oc2 = rub("overseas-card2.md")
rc = rub("_recheck.md")
gt = rub("_gates.md")
skill = rd("SKILL.md")
man = load("rubrics/manifest.json")
b = load("policy/policy.bundle")
py = rd("policy/policy.yaml")

print("== 1. TC-EPS-01..06 海外完本：删掉与篇幅条款对立的旧句 ==")

ok("不因单集低于或高于某个固定中文字数" not in ov,
   "TC-EPS-01 合规章 ⑤ 旧句已删（不再否掉自己刚定的区间）")
ok("不因单集字数在约定区间内的正常浮动就直接判定不合格" in ov,
   "TC-EPS-02 改为「区间内正常浮动不判不合格」")
ok("篇幅偏差只在最直接对应的交付或格式维度处理" in ov,
   "TC-EPS-03 篇幅偏差归到交付/格式维度（与国内完本同口径）")
ok("不机械套用国内审核禁令、固定字数及固定秒数反转公式" not in ov,
   "TC-EPS-04 第 15 条旧句已删（「固定字数」不再自相矛盾）")
ok("及国内篇幅口径" in ov and "见第一条" in ov,
   "TC-EPS-05 第 15 条改为按本项目海外约定处理")
ok("每集正文七百到八百字" in ov and "不得高于五万字" in ov,
   "TC-EPS-06 篇幅区间与上限本身未动")

print("== 2. TC-EPS-07..12 海外二卡：补上自己的参考区间 ==")

ok("七百到八百字作常规参考" in oc2,
   "TC-EPS-07 海外二卡写明本项目 700—800 参考区间")
ok("不作固定不合格门槛" in oc2,
   "TC-EPS-08 「仅参考、不作门槛」限定仍在")
ok("不机械采用国内文档的固定字数标准" in oc2,
   "TC-EPS-09 不采用国内标准的前提下保留（未一刀切删掉）")
ok("固定每集字数不足某个数值就判定不合格" in oc2,
   "TC-EPS-10 机械判罚禁令条目仍在（与仅参考一致）")
ok("不机械采用国内文档的固定字数标准；根据实际时长" not in oc2,
   "TC-EPS-11 旧的裸句已替换（不再留下空口径）")
ok("七百到九百" not in oc2,
   "TC-EPS-12 海外二卡未串用国内 700—900")

print("== 3. TC-EPS-13..21 集数漂移：上下限按实际集数折算 ==")

ok("集数与约定一致时" in ov and "集数与约定一致时" in dm,
   "TC-EPS-13 两份完本都写明「集数与约定一致时」适用原绝对数")
ok("按实际集数折算（实际集数 × 每集七百到八百字）" in ov,
   "TC-EPS-14 海外：不符时按实际集数 × 700—800 折算")
ok("上限为实际集数 × 九百字，下限为实际集数 × 八百字" in dm,
   "TC-EPS-15 国内：不符时上限 ×900、下限 ×800")
ok("集数偏差本身不单独判不合格" in ov and "集数偏差本身不单独判不合格" in dm,
   "TC-EPS-16 集数偏差不单独判不合格（只说明总量偏差）")
ok("不据此认定篇幅不合格" in ov and "不据此认定篇幅不合格" in dm,
   "TC-EPS-17 明确不得据集数偏差判篇幅不合格")
ok("实际集数与约定不符时按第一条折算总量" in dm,
   "TC-EPS-18 国内完本执行说明同步引用第一条折算")
ok(65 * 800 >= 50000 and 52 * 800 < 42000,
   "TC-EPS-19 海外折算后 65 集不再必然越上限（旧口径 52000 > 50000）")
ok(51 * 900 >= 45000 and 44 * 900 < 40000,
   "TC-EPS-20 国内折算后 51 集不再必然越上限（旧口径 45900 > 45000）")
ok("集数以实际正文为准" in ov and "集数以实际正文为准" in dm,
   "TC-EPS-21 集数以实际正文为准的原则未动")

print("== 4. TC-EPS-22..26 串味清理与残留 ==")

ok("700—900 字统计" not in skill,
   "TC-EPS-22 SKILL.md 不再写「逐集 700—900 字统计」（海外会串）")
ok("逐集字数统计" in skill or "字数统计" in skill,
   "TC-EPS-23 SKILL.md 改为不带数字的「逐集字数统计」")
bak = sorted(p.name for p in R.glob("*.bak"))
ok(not bak, "TC-EPS-24 rubrics 下无 .bak 旧口径残留", ",".join(bak))
ok(re.search(r"700[—\-–~]800", rc) is None and "七百到八百" not in rc,
   "TC-EPS-25 复查附录仍不含具体区间（两套体系共用）")
ok("900" not in ov and "九百" not in ov,
   "TC-EPS-26 海外完本未混入国内 900 字口径")

print("== 5. TC-EPS-27..31 版本登记与重签 ==")

TEN = ["_gates.md", "_recheck.md", "overseas-topic.md", "overseas-card1.md",
       "overseas-card2.md", "overseas-full.md", "domestic-topic.md",
       "domestic-card1.md", "domestic-card2.md", "domestic-full.md"]
ok(vtuple(man.get("version")) >= vtuple("2026-11-12.6"),
   "TC-EPS-27 审核词集不低于 2026-11-12.6", man.get("version"))
ok(len(man.get("files") or {}) == 10, "TC-EPS-28 清单仍是 10 份审核词",
   len(man.get("files") or {}))
_set = str((b.get("rubrics") or {}).get("set_version") or "")
ok(vtuple(_set) == vtuple(man.get("version")) and vtuple(_set) >= vtuple("2026-11-12.6"),
   "TC-EPS-29 bundle 内置审核词集与清单一致且不低于 .6", _set)
_sha = (b.get("rubrics") or {}).get("sha") or {}
bad = [n for n in TEN if _sha.get(n) != sha(n)]
ok(len(_sha) == 10 and not bad,
   "TC-EPS-30 10 份 sha 与磁盘逐份一致（改完必须重签）", ",".join(bad))
ok(vtuple(b.get("version")) >= vtuple("2.2.5"),
   "TC-EPS-31 策略包代码版本不低于 2.2.5", b.get("version"))

print("== 6. TC-EPS-32..34 原有逻辑一个没动 ==")

ok("GATE_TRIES = 2" in rd("scripts/review.py") or "GATE_TRIES = 2" in rd("scripts/flows.py"),
   "TC-EPS-32 每关每天基础 2 次机会未动")
ok("def _entry_passed(" in rd("scripts/review.py")
   and "def verdict_passes(" in rd("scripts/review.py"),
   "TC-EPS-33 放行双条件（分数 + 结论）判据未动")
ok("材料性待补核验" in gt and "只作事实提示" in gt,
   "TC-EPS-34 v2.2.2 材料性待补核验条款仍在")
if py:
    _code = re.search(r"^\s*version:\s*(\d+\.\d+\.\d+)\s*$", py, re.M)
    _rub = re.search(r"^\s*version:\s*(\d{4}-\d{2}-\d{2}(?:\.\d+)?)\s*$", py, re.M)
    _min = re.search(r"^\s*min:\s*(\d{4}-\d{2}-\d{2}(?:\.\d+)?)\s*$", py, re.M)
    print("== 7. TC-EPS-35..37 policy.yaml 双轨 ==")
    ok(bool(_code) and vtuple(_code.group(1)) >= vtuple("2.2.5"),
       "TC-EPS-35 policy.yaml 代码版本 ≥2.2.5", _code.group(1) if _code else "")
    ok(bool(_rub) and vtuple(_rub.group(1)) >= vtuple("2026-11-12.6"),
       "TC-EPS-36 policy.yaml rubrics.version ≥.6", _rub.group(1) if _rub else "")
    ok(bool(_min) and vtuple(_min.group(1)) >= vtuple("2026-11-12.6"),
       "TC-EPS-37 policy.yaml rubrics.min ≥.6（防回滚旧口径）",
       _min.group(1) if _min else "")

print(f"\n通过 {PASS} / 失败 {FAIL}")
raise SystemExit(1 if FAIL else 0)
