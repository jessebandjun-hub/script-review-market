# -*- coding: utf-8 -*-
"""v2.2.1 回归：首次审核一次列全 + 复查新问题分级（A+B，额度与 90 分线不动）。

背景（2026-11-11 微信反馈 + 11-12 第二起实证）：第 1 次审核的官方口径是
「简要列出主要/关键问题」（抽样），作者改完这几条，第 2 次复查又冒出新的
「本次改动引入」问题并计入评分，90 分仍判「修改后复审」，第 2 次结束当天
锁定 → 明天重来，循环不止。国内选题《她拿我的糗事涨粉百万，还要我谢谢她》
11-12 02:02 的复查报告就是实例（上次 87 → 本次 90，仍不放行）。

A：首次审核全量覆盖（_gates.md 第九节 + 8 份审核词报告模板改成一次列全，
   送审信息/system 加「第 1 次是唯一一次全量审核」硬事实）。
B：复查新问题分级（_recheck.md 四、5 / 四、12 / 五、5 / 六第四块 +
   _gates.md 二）：只有能定位到本次改动原文引入的实质硬伤或一票否决级
   才影响放行；漏报、次要项只提示，不扣分、不列【必须修改】、不拦人。

**不动**：90 分通过线、维度权重、一票否决项、每关每天 2 次机会、防规避、
当天锁定、额度（daily_scripts / total / count_mode）。
**机器校验口径**：全量覆盖声明只做宽松提示，不进 format_verify / struct_bad
（守 v2.1.21：不能把「我没认出来」变成「你不合格」）。

覆盖 TC-COV-01..47。全程离线：只读写本地文件，不碰资料库、网关、企微。
"""
import hashlib
import inspect
import json
import os
import re
import sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
R = SRC / "rubrics"
P = SRC / "policy"

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


def sha(name):
    p = R / name
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def text(name):
    p = R / name
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def code(name):
    p = SRC / "scripts" / name
    if name == "review.py":
        files = [p, *sorted((SRC / "scripts").glob("sr_*.py"))]
        return "\n".join(f.read_text(encoding="utf-8") for f in files if f.is_file())
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def bundle():
    try:
        return json.loads((P / "policy.bundle").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def policy_yaml():
    f = P / "policy.yaml"
    return f.read_text(encoding="utf-8") if f.is_file() else ""


# 2026-11-11（v2.2.0 发布时）逐文件 sha256。A+B 有意改写全部 10 份，
# 因此本版要求「每一份都与旧基线不同」+「清单/文件/bundle 三处一致」；
# 任何一份被意外倒退回旧版，或三处对不上，都会在这里报红。
PREV_SHA = {
    "_recheck.md": "79a0e0d5f66a0058f30c53bc0bdd1cca9651fdd579c5da5b658098eca0759de0",
    "_gates.md": "aa738fa66f4240f4039b3ca6a03bdc0424908aa0d62176445381b566c5ed1ed5",
    "overseas-topic.md": "7dc4889452fdc14aa3548744a652e45b8a1078808012596296c66bc52cb6bde4",
    "overseas-card1.md": "30efa09b4d40dedd30d2ed007370d1407a946a356e7fa15451e42c41a603fe7e",
    "overseas-card2.md": "563b478f21299d806caa7c3d095bb67a5ff33fc1911c08885a9df2291986c3cb",
    "overseas-full.md": "58706934fa885c8e90115f66e14f704d326bda48b9c5b4828fcee30906028aac",
    "domestic-topic.md": "12e8a826e0d39193f513aae63dd6e13e89cd27c23ca61cec5f05a48ca5c98ff3",
    "domestic-card1.md": "98ee8197696716ae574f6afe5f19666279232cefb532b5f4a24e8eca29b03857",
    "domestic-card2.md": "1f1e8fa16552dfe822ca20af18e66c8047ba1020205a0d94b47f420e7c8e5a60",
    "domestic-full.md": "2787d8a051960b39316afb90646047d452c9ed3844f3adc37fc8e48e23583f2e",
}

try:
    man = json.loads((R / "manifest.json").read_text(encoding="utf-8"))
except Exception:  # noqa: BLE001
    man = {}
files = man.get("files") or {}
b = bundle()
gt, rc = text("_gates.md"), text("_recheck.md")
rv = code("review.py")

print("== 1. TC-COV-01..13 A：首次审核必须一次列全 ==")

ok("九、首次审核必须一次列全" in gt, "TC-COV-01 _gates.md 增第九节")
ok("唯一一次全量审核" in gt, "TC-COV-02 明确第 1 次是唯一一次全量审核", gt[-400:])
ok("本轮未列出的问题" in gt, "TC-COV-03 未列出的问题不得后续拿来拦人")
ok("不得留待下轮再提" in gt, "TC-COV-04 禁止留待下轮再提")
ok("逐集" in gt and "全部检查维度" in gt, "TC-COV-05 要求按全部维度逐集通读")

TEMPLATES = ["domestic-topic.md", "domestic-card1.md", "domestic-card2.md",
             "domestic-full.md", "overseas-topic.md", "overseas-card1.md",
             "overseas-card2.md", "overseas-full.md"]
for i, name in enumerate(TEMPLATES, start=6):
    t = text(name)
    ok("全部不达标事项" in t and "不得留待下轮再提" in t,
       f"TC-COV-{i:02d} {name} 报告模板已改为一次列全口径",
       t[:120])

print("== 2. TC-COV-14..20 B：复查新问题分级 ==")

ok("新问题分级" in rc, "TC-COV-14 _recheck.md 四、5 建立新问题分级")
ok("可影响放行的新问题" in rc, "TC-COV-15 定义可影响放行的一类")
ok("只提示、不影响放行" in rc, "TC-COV-16 定义只提示的一类")
ok("不扣分、不列【必须修改】" in rc, "TC-COV-17 只提示类不扣分不列必须修改")
ok("引入位置" in rc, "TC-COV-18 可放行类必须写清改动引入位置")
ok("判不准的一律按「只提示」处理" in rc, "TC-COV-19 判不准归只提示")
ok("归为「仅提示」的新问题" in gt, "TC-COV-20 _gates.md 二同步放行判据")

print("== 3. TC-COV-21..28 版本登记与签名 ==")


def vtuple(v):
    """v2.2.2 起统一单调比较：升版不必再逐版改这些基线断言。"""
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


ok(vtuple(man.get("version")) >= vtuple("2026-11-12"),
   "TC-COV-21 审核词集不低于 2026-11-12", man.get("version"))
ok(vtuple(b.get("version")) >= vtuple("2.2.1"),
   "TC-COV-22 策略包版本不低于 2.2.1", b.get("version"))
ok(vtuple(b.get("rubrics_min")) >= vtuple("2026-11-12"),
   "TC-COV-23 rubrics_min 不低于 2026-11-12", b.get("rubrics_min"))
ok(vtuple((b.get("rubrics") or {}).get("set_version")) >= vtuple("2026-11-12"),
   "TC-COV-24 bundle 内置审核词集版本不低于 2026-11-12")
py = policy_yaml()
if py:
    _mv = re.search(r"^version:\s*([0-9.]+)", py, re.M)
    ok(_mv is not None and vtuple(_mv.group(1)) >= vtuple("2.2.1"),
       "TC-COV-25 policy.yaml 版本不低于 2.2.1", py[:80])
    _mm = re.search(r"^\s*min:\s*([0-9.\-]+)", py, re.M)
    ok(_mm is not None and vtuple(_mm.group(1)) >= vtuple("2026-11-12"),
       "TC-COV-26 policy.yaml rubrics.min 不低于 2026-11-12")
else:
    ok(True, "TC-COV-25 分发包不含 policy.yaml（以 bundle 为准）")
    ok(True, "TC-COV-26 分发包不含 policy.yaml（以 bundle 为准）")
try:
    rsig = (R / "rubrics.sig").read_text(encoding="utf-8").strip()
    psig = (P / "policy.sig").read_text(encoding="utf-8").strip()
except Exception:  # noqa: BLE001
    rsig = psig = ""
ok(re.fullmatch(r"[0-9a-f]{128}", rsig) is not None,
   "TC-COV-27 审核词集签名存在且为 128 位 hex")
ok(re.fullmatch(r"[0-9a-f]{128}", psig) is not None,
   "TC-COV-28 策略包签名存在且为 128 位 hex")

print("== 4. TC-COV-29..35 代码侧：分流指令 + 不误杀 ==")

try:
    sys.path.insert(0, str(SRC / "scripts"))
    import review as RM
except Exception:  # noqa: BLE001
    RM = None
cov = getattr(RM, "coverage_rule_text", None) if RM else None
ok(callable(cov), "TC-COV-29 新增 coverage_rule_text 分流指令")
first = cov(False) if callable(cov) else ""
again = cov(True) if callable(cov) else ""
ok("唯一一次全量审核" in first and "不得留待下轮再提" in first,
   "TC-COV-30 首次模式注入全量覆盖硬事实")
ok("新问题分级" in again and "仅提示" in again,
   "TC-COV-31 复查模式注入新问题分级硬事实")
ok(rv.count("coverage_rule_text") >= 2,
   "TC-COV-32 system prompt 已接入分流指令", rv.count("coverage_rule_text"))
cv = getattr(RM, "coverage_verify", None) if RM else None
ok(callable(cv), "TC-COV-33 新增 coverage_verify 宽松提示")
if callable(cv) and RM:
    probe = "二、整体结论\n【选题总分】80／100分\n【评分等级】修改后复审\n"
    ok(bool(cv(probe, False)), "TC-COV-34 缺全量覆盖声明时给出提示")
    ok(RM.format_verify(probe, "topic_cn") == [],
       "TC-COV-35 缺声明不进 format_verify（不判结构不合格、不误杀）")
else:
    ok(False, "TC-COV-34 缺全量覆盖声明时给出提示")
    ok(False, "TC-COV-35 缺声明不进 format_verify（不判结构不合格、不误杀）")

print("== 5. TC-COV-36..43 守住老口径 ==")

q = (b.get("policy") or {}).get("quota") or {}
ok(q.get("daily_scripts") == 2 and q.get("total") == 0,
   "TC-COV-36 额度未变（每天 2 个新剧本、总量不限）", q)
ok(q.get("count_mode") == "script" and q.get("enforcement") == "hard",
   "TC-COV-37 按同一部剧计数 / 强约束未变", q)
flows = code("flows.py")
# v2.4.17：老八流程 + 海外200集八关 = 16 道流程，全部 90 分线。
# 200 集是独立新线，老四关顺序与老流程口径一字未动。
ok(flows.count('"pass_score": 90') == 16,
   "TC-COV-38 十六道流程通过线仍统一 90", flows.count('"pass_score": 90'))
ok("GATE_TRIES = 2" in rv, "TC-COV-39 每关每天仍是 2 次机会")
ok("防规避" in gt and "当天锁定" in gt, "TC-COV-40 防规避与当天锁定未动")
ok("不得给出全部维度满分" in rc and "未闭环" in rc,
   "TC-COV-41 11-10 复查满分收紧条款仍在")
full = text("domestic-full.md")
ok(("全本40000—45000字" in full or "不低于四万字" in full) and "42000" not in full,
   "TC-COV-42 国内完本 40000 字口径仍在（42000 未回魂）")
try:
    skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
except Exception:  # noqa: BLE001
    skill = ""
# SKILL.md 原文写的是「别用 `--all`」（带反引号），只认字面会把识别不出来
# 当成文档没写（v2.1.21 口径）。单流程警示与本版口径都认宽松写法。
ok(("单流程" in skill or "--all" in skill) and "一次列全" in skill,
   "TC-COV-43 SKILL.md 同步说明单流程警示与本版口径")

print("== 6. TC-COV-44..47 十份审核词确实重签、三处哈希一致 ==")

ok(all(sha(n) != old for n, old in PREV_SHA.items()),
   "TC-COV-44 十份审核词均与 2026-11-11 旧基线不同（确实重签）")
ok(len(files) == 18 and all((files.get(n) or {}).get("sha256") == sha(n)
                            for n in PREV_SHA),
   "TC-COV-45 清单 sha 与十八份实际文件逐份一致（含200集8份）")
bsha = (b.get("rubrics") or {}).get("sha") or {}
ok(len(bsha) == 18 and all(bsha.get(n) == sha(n) for n in PREV_SHA),
   "TC-COV-46 bundle 快照与十八份实际文件逐份一致")
_want_signed = 10 + len(list((SRC / "scripts").glob("sr_*.py")))
ok(len(b.get("integrity") or {}) == _want_signed,
   f"TC-COV-47 受签代码文件仍为 {_want_signed} 个", len(b.get("integrity") or {}))

print(f"\nOK {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
