# -*- coding: utf-8 -*-
"""v2.2.2 回归：材料性待补核验不再构成永远无法闭环的硬性条件。

背景（2026-11-12 HUAWEI 机器《困于血月誓约》海外三卡复查实证）：
送审 = --script 三卡 21-60 集 + --base 一卡 1-7 集、二卡 8-20 集（已过审
基准稿）。overseas-full.md / domestic-full.md 硬性过稿条件 ⑭ 要求「完成一卡、
二卡已过审基准版本核对」，模型据此要求一份「完本稿自己的第 1-20 集」用于
逐字比对；可待审正文本来就只有 21-60 集，这个比对对象在送审结构里不存在，
于是永远写「无法完成版本差异核验」→ 100 分、两条全修复、零新发现，结论仍是
「修改后复审」，当天 2 次机会用完锁定。

本版**只新增限定条款，不删改任何既有逻辑**：
- 两份完本审核词：核心材料不足节追加第 6 条、硬性条件 ⑮ 后追加 ⑭ 适用范围、
  ⑨ 节追加一条；原有 1-5 条、①-⑮、⑨ 的六条 bullet 逐字保留。
- _gates.md 二追加一条同口径说明，原有放行判据逐字保留。
- review.py 新增 material_rule_text()，仅在完本流程 system prompt 尾部追加
  一句客观事实；不改任何既有分支、校验、放行逻辑。

**守护断言（本用例的重点）**：把 v2.2.1 的 7 份未改审核词 sha 钉成绝对基线，
并逐条断言 90 分线 / GATE_TRIES=2 / 额度 / 防规避 / A+B 新问题分级 / 8 份
模板一次列全 / 11-10 满分收紧 / 40000 字口径 / coverage_verify 不进
format_verify 等老口径全部原样存在，确保「不修改之前的逻辑」。

覆盖 TC-MAT-01..58。全程离线：只读写本地文件，不碰资料库、网关、企微。
"""
import hashlib
import json
import os
import re
import sys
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


def rd(rel):
    p = SRC / rel
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def rub(name):
    return (R / name).read_text(encoding="utf-8")


def vtuple(v):
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


def sha256(rel):
    p = SRC / rel
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def func_body(src, name):
    """取出顶层函数源码（到下一个顶层 def 为止），纯文本、不 import 模块。"""
    m = re.search(r"^def " + re.escape(name) + r"\(", src, re.M)
    if not m:
        return ""
    nxt = re.search(r"^\ndef ", src[m.end():], re.M)
    return src[m.start(): m.end() + nxt.start()] if nxt else src[m.start():]


b = json.loads((P / "policy.bundle").read_text(encoding="utf-8"))
man = json.loads((R / "manifest.json").read_text(encoding="utf-8"))
py = rd("policy/policy.yaml")
rv = rd("scripts/review.py")
fl = rd("scripts/flows.py")
pg = rd("scripts/policy_guard.py")
ov = rub("overseas-full.md")
dm = rub("domestic-full.md")
gt = rub("_gates.md")
rc = rub("_recheck.md")
skill = rd("SKILL.md")

# v2.2.1 / 审核词集 2026-11-12 的绝对 sha 基线（历史值，不随后续版本更新）。
# 累计已变更：v2.2.2 改 _gates.md / overseas-full.md / domestic-full.md；
# 2026-11-12.3 篇幅口径统一又改 _recheck.md / overseas-card2.md /
# domestic-card1.md / domestic-card2.md。
# 2026-11-12.5（v2.2.4）口径分回两套：overseas-card2.md 的 900 回落到 800，
# 一度与 v2.2.1 基线逐字节相同，当时从「已改」移回「未改」。
# 2026-11-12.6（v2.2.5）给海外二卡补上本项目自身的 700—800 参考区间，
# 它重新进入「已改」；同时 overseas-full.md / domestic-full.md 增加集数折算条款。
# 其余 3 份必须仍与 v2.2.1 逐字节一致。
PREV_SHA = {
    "_recheck.md": "68faf8cacc6ce98a3b23d27dc219ef24e01ca502df41dcf6e5a3d1bb4b8b6083",
    "_gates.md": "d5127a537117b649cbfb9ccb64a00445d3c6c080f32cb8d6f9bfb11c03d2a59b",
    "overseas-topic.md": "90a5aa26eaabb5f9450eda14f2de87bf94fc9a0595b9aa4affc54f70299e9765",
    "overseas-card1.md": "d376c94259aaca286a2b2c4aa18bc15fbb86ec0ae9e1955754ac067071850226",
    "overseas-card2.md": "eff8bf5707de98f8ae617a4e6a99e19a44b710f085d9e2d6f9859b56b622a7b0",
    "overseas-full.md": "f11e55bf4d6f0e6f3fd44c3262b19bd28c655cc3f66654d6af931233921ff7f6",
    "domestic-topic.md": "752b7d46cbf309bc4e94667cb6478a2e0a352afbb8261f47d91b1577e43a5148",
    "domestic-card1.md": "6683e6ca97961913e5b5cdb4507dad514bca0f3cf0a28f24c9bbdead2168ca65",
    "domestic-card2.md": "b7ff138ce247e5bb980285a1b95434722d67f28dac1eb18443a243676dd52cfe",
    "domestic-full.md": "872b8279d6bc3542f22771dfa0c3af1eea8c679d7084b18afe35906d55c7df15",
}
CHANGED = {"_gates.md", "overseas-full.md", "domestic-full.md",
           "_recheck.md", "domestic-card1.md", "domestic-card2.md",
           "overseas-card2.md", "overseas-card1.md"}

print("== 1. TC-MAT-01..16 新增限定条款（只新增，不删改原文） ==")

for i, (label, txt) in enumerate((("海外完本", ov), ("国内完本", dm)), start=1):
    base = 1 + (i - 1) * 5
    ok("送审正文只含二卡之后集数" in txt,
       f"TC-MAT-{base:02d} {label}：核心材料不足节追加第 6 条")
    ok("基准版本核对」视为完成" in txt or "基准版本核对" in txt and "视为完成" in txt,
       f"TC-MAT-{base+1:02d} {label}：明确 ⑭ 视为完成")
    ok("不存在一个独立的「完本稿第 1—20 集」" in txt,
       f"TC-MAT-{base+2:02d} {label}：点明比对对象不存在")
    ok("不影响是否直接通过" in txt and "不构成【必须修改】" in txt,
       f"TC-MAT-{base+3:02d} {label}：待补核验只提示、不拦人")
    ok("仍按第 ⑭ 条逐字核对" in txt or "第 ⑭ 条照原文执行" in txt,
       f"TC-MAT-{base+4:02d} {label}：含完整前文时原条款仍照常执行")

ok("⑭ 适用范围" in ov and "⑭ 适用范围" in dm,
   "TC-MAT-11 两份完本硬性条件节都追加 ⑭ 适用范围")
ok("不属于「缺少已过审基准稿」" in ov and "不属于「缺少已过审基准稿」" in dm,
   "TC-MAT-12 两份完本 ⑨ 节追加基准稿已提供时的处理")
ok("材料性待补核验不算硬性条件未闭环" in gt,
   "TC-MAT-13 _gates.md 二同步追加放行口径")
ok("不改动上面的条件本身" in ov or "不改动上面的放行判据" in gt,
   "TC-MAT-14 明确写出「不改原条款」的限定声明")
ok("def material_rule_text(" in rv,
   "TC-MAT-15 review.py 新增 material_rule_text()")
ok("system_prompt += material_rule_text(" in rv,
   "TC-MAT-16 送审 system prompt 注入该客观事实")

print("== 2. TC-MAT-17..23 版本登记与签名 ==")

ok(vtuple(b.get("version")) >= vtuple("2.2.2"),
   "TC-MAT-17 策略包版本不低于 2.2.2（升版不必改基线）", b.get("version"))
ok(vtuple(man.get("version")) >= vtuple("2026-11-12.3"),
   "TC-MAT-18 审核词集不低于 2026-11-12.3（升版不必改基线）",
   man.get("version"))
ok(vtuple(b.get("rubrics_min")) >= vtuple("2026-11-12.2"),
   "TC-MAT-19 rubrics_min 不低于 .2（防回滚）", b.get("rubrics_min"))
ok(str((b.get("rubrics") or {}).get("set_version")) == str(man.get("version")),
   "TC-MAT-20 bundle 内置审核词集版本与清单一致")
ok(vtuple(man.get("version")) > vtuple("2026-11-12"),
   ".3 后缀严格大于 2026-11-12（防旧包被当最新）")
if py:
    _vm = re.search(r"^\s*version:\s*(\d+\.\d+\.\d+)\s*$", py, re.M)
    ok(bool(_vm) and vtuple(_vm.group(1)) >= vtuple("2.2.2"),
       "TC-MAT-22 policy.yaml 代码版本不低于 2.2.2", _vm.group(1) if _vm else "")
    _rmin = re.search(r"^\s*min:\s*(\d{4}-\d{2}-\d{2}(?:\.\d+)?)\s*$", py, re.M)
    ok(bool(_rmin) and vtuple(_rmin.group(1)) >= vtuple("2026-11-12.3"),
       "TC-MAT-23 policy.yaml rubrics.min 不低于 .3（随口径收紧同步提高）",
       _rmin.group(1) if _rmin else "")
else:
    ok(True, "TC-MAT-22 分发包不含 policy.yaml（以 bundle 为准）")
    ok(True, "TC-MAT-23 分发包不含 policy.yaml（以 bundle 为准）")

print("== 3. TC-MAT-24..33 审核词 sha 基线：只许改累计 7 份 ==")

files = man.get("files") or {}
unchanged = [(n, w) for n, w in PREV_SHA.items() if n not in CHANGED]
for i, (name, want) in enumerate(unchanged, start=24):
    got = sha256(f"rubrics/{name}")
    ok(got == want, f"TC-MAT-{i:02d} {name} 与 v2.2.1 基线逐字节一致", got[:16])
# v2.5.0 线（审核词集 2026-11-16.1）在这三份上又各加了一段：_gates.md 补「评分刻度
# 与维度名」，一卡两份补「普通集尾钩子不低于 6 分」。2.4.x 目标上这三份本就该等于
# v2.2.1 基线——按目标审核词集版本分档，别把 2.5 的账记到 2.4 头上（回归要能对
# v2.4.x 解压包和安装位跑）。
_RUB_VER = str(man.get("version") or "")
_LAD_RUB = {"_gates.md", "domestic-card1.md", "overseas-card1.md"}
_EXPECT_CHANGED = CHANGED if _RUB_VER >= "2026-11-16" else (CHANGED - _LAD_RUB)
_TAG = " / 2.5.0" if _RUB_VER >= "2026-11-16" else ""
ok(all(bool((files.get(n) or {}).get("sha256"))
       and (files.get(n) or {}).get("sha256") != PREV_SHA[n] for n in _EXPECT_CHANGED),
   f"TC-MAT-28 累计 {len(_EXPECT_CHANGED)} 份确为有意改写"
   f"（v2.2.2 / .3 / .5 / .6{_TAG}）")
ok(len(CHANGED) == 8 and "overseas-card2.md" in CHANGED
   and sha256("rubrics/overseas-card2.md") != PREV_SHA["overseas-card2.md"],
   "TC-MAT-29 海外二卡 v2.2.5 补回本项目 700—800 参考区间（有意改写）")
ok(len(unchanged) == 2,
   "TC-MAT-30 未改动的 2 份清单与断言数量一致", len(unchanged))

print("== 4. TC-MAT-34..44 守护：原有条款逐字保留 ==")

OLD_RULE_5 = "90分是唯一过本线；总分达到90分仍必须满足全部硬性过稿条件。材料未齐可影响是否直接通过，但不能影响出分。80—89分统一判定为修改后复审。"
OLD_14 = "⑭ 已完整审核提交的全剧实际正文，并完成一卡、二卡已过审基准版本核对。"
ok(OLD_RULE_5 in ov and OLD_RULE_5 in dm,
   "TC-MAT-34 两份完本「核心材料不足」第 5 条原文逐字未动")
ok(OLD_14 in ov and OLD_14 in dm,
   "TC-MAT-35 两份完本硬性条件 ⑭ 原文逐字未动")
ok(ov.count("不得编造版本差异核验结果") == 1 and dm.count("不得编造版本差异核验结果") == 1,
   "TC-MAT-36 ⑨ 节原有禁令未被删除或改写")
ok("必须列明待补充核验材料" in ov and "必须列明待补充核验材料" in dm,
   "TC-MAT-37 ⑨ 节「必须列明待补充核验材料」仍在（提示义务不取消）")
ok("以上任何一项不符合要求，均不能判定【直接通过】" in ov
   and "以上任何一项不符合要求，均不能判定【直接通过】" in dm,
   "TC-MAT-38 硬性条件总判据原文仍在")
ok("90 分是放行线的必要条件，不是充分条件" in gt
   and "任一硬性条件未达标，一律判「修改后复审」" in gt,
   "TC-MAT-39 _gates.md 二原放行判据逐字未动")
ok("归为「仅提示」的新问题" in gt and "九、首次审核必须一次列全" in gt,
   "TC-MAT-40 A+B 的两处放行口径仍在 _gates.md")
ok("防规避" in gt and "当天锁定" in gt and "每关每天只有两次机会" in gt,
   "TC-MAT-41 防规避 / 当天锁定 / 每关 2 次原文仍在")
ok("新问题分级" in rc and "不得给出全部维度满分" in rc
   and "未闭环" in rc,
   "TC-MAT-42 _recheck.md 新问题分级与 11-10 满分收紧仍在")
_tpl = [rub(n) for n in ("domestic-topic.md", "domestic-card1.md",
                         "domestic-card2.md", "domestic-full.md",
                         "overseas-topic.md", "overseas-card1.md",
                         "overseas-card2.md", "overseas-full.md")]
ok(all("全部不达标事项" in t and "不得留待下轮再提" in t for t in _tpl),
   "TC-MAT-43 8 份审核词「一次列全」模板仍在")
ok(all("简要列出" not in t for t in _tpl),
   "TC-MAT-44 8 份审核词旧的「简要列出」抽样口径未回潮")

print("== 5. TC-MAT-45..54 守护：代码常量与校验口径未动 ==")

ok("GATE_PASS = 90" in rv, "TC-MAT-45 唯一通过线仍是 90")
ok("GATE_TRIES = 2" in rv, "TC-MAT-46 每关每天仍是 2 次机会")
if py:
    ok("daily_scripts: 2" in py and "total: 0" in py
       and "count_mode: script" in py,
       "TC-MAT-47 额度三阀门常量未动")
else:
    q = b.get("policy", {}).get("quota", {})
    # total=0 表示「不限」，不能写成 q.get("total") or -1（0 会被当成假值变成 -1）
    _ds = q.get("daily_scripts")
    _tt = q.get("total")
    ok(int(_ds) == 2 and (_tt is not None and int(_tt) == 0),
       "TC-MAT-47 额度三阀门常量未动（分发包从 bundle 读）", str(q)[:80])
ok(("全本40000—45000字" in dm or "不低于四万字" in dm)
   and "42000" not in dm and "四万两千" not in dm,
   "TC-MAT-48 国内完本 40000—45000 字口径（42000 未回魂）")
ok("四万两千字" in ov and "五万字" in ov and "四万五千" not in ov,
   "TC-MAT-49 海外完本 42000—50000 字口径（不串用国内 4.5 万）")
ok("DISTRIBUTION_MODE" in pg and "OFFICIAL_MODEL = \"gpt-6.1-terra\"" in rv,
   "TC-MAT-50 分发模式与官方模型锁仍在")
ok("def resolve_model(" in rv and "def scrub_external(" in rv,
   "TC-MAT-51 模型覆盖限制与对外脱敏仍在")
ok("def day_database(" in rv and "def quota_key(" in rv,
   "TC-MAT-52 按天表自愈与「同一部剧」额度主键仍在")
ok("def recheck_rule_line(" in rv and "def retry_user_note(" in rv
   and "_REFUSAL_PATS" in rv,
   "TC-MAT-53 复查校准行 / 重生成话术分流 / 拒评识别仍在")
_fv = func_body(rv, "format_verify")
ok(bool(_fv) and "coverage_verify" not in _fv,
   "TC-MAT-54 format_verify 不调用 coverage_verify（v2.1.21 口径未破）")

print("== 6. TC-MAT-55..58 送审硬事实与 SKILL.md ==")

_mr = func_body(rv, "material_rule_text")
ok(bool(_mr) and '"full"' in _mr and '"full_cn"' in _mr,
   "TC-MAT-55 新增口径只在完本两流程注入，不影响其他六流程")
ok(bool(_mr) and "base_count" in _mr and "return \"\"" in _mr,
   "TC-MAT-56 没有基稿时不注入任何内容")
ok("v2.2.2" in skill and "2026-11-12.2" in skill,
   "TC-MAT-57 SKILL.md 登记本版口径")
ok("合并" in skill and ("1—60" in skill or "1-60" in skill),
   "TC-MAT-58 SKILL.md 写明完整完本稿的送审姿势（B 方案，仅作说明）")

print(f"\n结果：{PASS} 通过，{FAIL} 失败")
sys.exit(1 if FAIL else 0)
