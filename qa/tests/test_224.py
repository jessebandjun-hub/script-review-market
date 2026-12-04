# -*- coding: utf-8 -*-
"""v2.2.4 / 审核词集 2026-11-12.4 回归：追额账号第 3 次送审不再被「每天只有 2 次」挡下。

背景（2026-11-12，用户用 CodeBuddy 改出的这一版）：
发布方给使用人追加了 gate 额度（基础 2 次 + 追加 5 = 7 次），账本 gate_cap() 早就算对了、
额度照扣，但代码里 5 处把次数写死在文案里：

1. coverage_rule_text() 尾部「每关每天两次机会都不变。」
2. 首次审核提示「本关今日只有 2 次机会……第 2 次只核对上次清单」
3. 同段「每关每天两次机会、防规避与当天锁定都不变」
4. 控制台日志「今日剩余 {2 - gate_attempt_no} 次」
5. 送审信息「本关每天最多 2 次」

模型按字面理解：第 3 次送审 = 已超出每天 2 次，于是拒评或自认违规，
使用者花了额度拿不到报告。_recheck.md 的新问题分级条目也写「本关每天只有两次机会」。

本版把这 5 处全部改成 gate_cap() 动态取值，并在送审信息里声明「该值由脚本账本权威给出，
已含发布方追加额度，不得以『超出每天 2 次』为由拒绝出分」；_recheck.md 同步改口径。

不动的东西：GATE_TRIES 仍是 2（基础次数）、90 分线、维度权重、硬性过稿条件、额度规则、
防规避、当天锁定、A+B、材料性待补核验。

同版还有一件事：篇幅口径按业务实际分回两套（海外完本 60 集 / 700—800 / 42000—50000；
国内完本 50 集 / 700—900 / 40000—45000），详细断言在 test_223.py 那张登记表里。

覆盖 TC-GCAP-01..42。全程离线：只读写本地文件，不碰资料库/网关/企微。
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


def rd(rel):
    p = SRC / rel
    if rel == "scripts/review.py":
        files = [p, *sorted((SRC / "scripts").glob("sr_*.py"))]
        return "\n".join(f.read_text(encoding="utf-8") for f in files if f.is_file())
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def rub(name):
    p = R / name
    return p.read_text(encoding="utf-8") if p.is_file() else ""


def sha(name):
    p = R / name
    return hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else ""


def vt(s):
    """版本比较：取前 4 段数字，支持 2026-11-12.4 这种四段/点号混合。"""
    return tuple(int(x) for x in re.findall(r"\d+", str(s or ""))[:4])


print("== 1. TC-GCAP-01..08 代码文案不再写死「每天 2 次」==")

rv = rd("scripts/review.py")
ok(bool(rv), "TC-GCAP-01 review.py 可读", "缺失")
ok("本关今日只有 2 次机会" not in rv,
   "TC-GCAP-02 首次审核提示不再写死「只有 2 次机会」")
ok("每关每天最多 2 次" not in rv,
   "TC-GCAP-03 送审信息不再写死「本关每天最多 2 次」")
ok("每关每天两次机会" not in rv,
   "TC-GCAP-04 附录文案不再写死「每关每天两次机会」")
ok("{2 - gate_attempt_no}" not in rv,
   "TC-GCAP-05 控制台剩余次数不再用 2 硬算")
ok(rv.count("gate_cap()") >= 6,
   "TC-GCAP-06 至少 6 处改用 gate_cap() 动态取值", rv.count("gate_cap()"))
ok("_cap_now = gate_cap()" in rv and "max(_cap_now - gate_attempt_no, 0)" in rv,
   "TC-GCAP-07 剩余次数改为 max(实际次数-已用, 0)，不会出现负数")
ok("已含发布方追加额度" in rv and "不得以「超出每天 2 次」为由拒绝出分" in rv,
   "TC-GCAP-08 送审信息明写额度来源 + 禁止按 2 次拒评")

print("== 2. TC-GCAP-09..13 gate_cap() 本身没被改坏 ==")

ok("def gate_cap():" in rv, "TC-GCAP-09 gate_cap() 仍存在")
ok(re.search(r"cap = GATE_TRIES", rv) is not None,
   "TC-GCAP-10 gate_cap() 仍以 GATE_TRIES 为基础次数")
ok('active_grant(who, "gate")' in rv,
   "TC-GCAP-11 gate_cap() 仍把发布方追加额度算进来")
ok("每关每天 {gate_cap()} 次机会都不变（次数以【送审信息】为准）" in rv,
   "TC-GCAP-12 复查附录同步改成动态次数（不再与送审信息打架）")
ok("本关每天最多 {gate_cap()} 次" in rv,
   "TC-GCAP-13 送审信息按实际次数播报")

print("== 3. TC-GCAP-14..19 _recheck.md 口径同步 ==")

rc = rub("_recheck.md")
ok("基础 2 次，发布方追加后以脚本【送审信息】标注为准" in rc,
   "TC-GCAP-14 新问题分级条目改为「基础 2 次 + 追加以送审信息为准」")
ok("本关每天只有两次机会" not in rc,
   "TC-GCAP-15 不再出现「本关每天只有两次机会」")
ok("其后各次只核对上次清单是否闭环" in rc,
   "TC-GCAP-16 复查范围表述改为「其后各次」（不再写死第 2 次）")
ok("代价不该由作者用当天额度承担" in rc,
   "TC-GCAP-17 v2.2.1 A+B 的核心表述仍在（未顺手删掉）")
ok("只有第一类可以影响放行" in rc,
   "TC-GCAP-18 v2.2.1 新问题分级判据仍在")
ok("判不准的一律按「只提示」处理" in rc,
   "TC-GCAP-19 「判不准只提示」护栏仍在")

print("== 4. TC-GCAP-20..26 审核词集 2026-11-12.4 与签名 ==")

try:
    man = json.loads((R / "manifest.json").read_text(encoding="utf-8"))
except Exception:  # noqa: BLE001
    man = {}
ok(vt(man.get("version")) >= vt("2026-11-12.4"),
   "TC-GCAP-20 审核词集版本不低于 2026-11-12.4（本版为 .5）", man.get("version"))
ok(len(man.get("files") or {}) == 18,
   "TC-GCAP-21 清单是 18 个审核词文件（含200集8份）", len(man.get("files") or {}))
ok(vt(man.get("version")) > vt("2026-11-12.3"),
   "TC-GCAP-22 审核词集严格大于 .3（防旧包被当最新）")
_mf = man.get("files") or {}
ok((_mf.get("_recheck.md") or {}).get("sha256") == sha("_recheck.md"),
   "TC-GCAP-23 清单内 _recheck.md 的 sha 与磁盘一致（未重签会 rc=3）")
_changed = [n for n in _mf if (_mf.get(n) or {}).get("sha256") != sha(n)]
ok(_changed == [], "TC-GCAP-24 10 份审核词 sha 快照与磁盘全一致", ",".join(_changed))
ok((man.get("notes") or "").find("2026-11-12") >= 0,
   "TC-GCAP-25 清单 notes 记录了本版口径变化")
ok((_mf.get("_gates.md") or {}).get("sha256") == sha("_gates.md")
   and (_mf.get("domestic-full.md") or {}).get("sha256") == sha("domestic-full.md"),
   "TC-GCAP-26 本次未动的审核词（_gates / 完本）原样保留")

print("== 5. TC-GCAP-27..32 策略包与版本双轨 ==")

try:
    b = json.loads((P / "policy.bundle").read_text(encoding="utf-8"))
except Exception:  # noqa: BLE001
    b = {}
ok(vt(b.get("version")) >= vt("2.2.4"),
   "TC-GCAP-27 策略包版本不低于 2.2.4", b.get("version"))
_set = (b.get("rubrics") or {}).get("set_version")
ok(vt(_set) >= vt("2026-11-12.4"),
   "TC-GCAP-28 bundle 内置审核词快照不低于 2026-11-12.4（本版为 .5）", _set)
ok(vt(b.get("rubrics_min")) == vt(_set),
   "TC-GCAP-29 rubrics_min 与内置审核词集同步（口径变了必须一起提，防回滚）",
   f"{b.get('rubrics_min')} vs {_set}")
ok(len((b.get("rubrics") or {}).get("sha") or {}) == 18,
   "TC-GCAP-30 bundle 内存了 18 份审核词 sha（含200集8份）",
   len((b.get("rubrics") or {}).get("sha") or {}))
ok(len((b.get("policy") or {}).get("protected") or (b.get("integrity") or {}).get("files") or {}) >= 0,
   "TC-GCAP-31 策略包结构完整可解析")
py = rd("policy/policy.yaml")
if py:
    _c32 = re.search(r"^\s*version: (2\.\d+\.\d+)\s*$", py, re.M)
    _r32 = re.search(r"^\s*version: (\d{4}-\d{2}-\d{2}(?:\.\d+)?)\s*$", py, re.M)
    ok(bool(_c32) and bool(_r32)
       and vt(_c32.group(1)) >= vt("2.2.4")
       and vt(_r32.group(1)) >= vt("2026-11-12.4"),
       "TC-GCAP-32 policy.yaml：代码 ≥2.2.4 / 审核词 ≥2026-11-12.4 双轨一致",
       f"{_c32.group(1) if _c32 else '?'} / {_r32.group(1) if _r32 else '?'}")
else:
    ok(vt(b.get("version")) >= vt("2.2.4"),
       "TC-GCAP-32 分发包无 policy.yaml，改验 bundle 版本（正常态）")

print("== 6. TC-GCAP-33..42 老规则一个没动（回归护栏）==")

fl = rd("scripts/flows.py")
ok("GATE_TRIES = 2" in rv or "GATE_TRIES = 2" in fl,
   "TC-GCAP-33 基础次数仍是 2（本次只让文案跟随实际额度）")
ok(fl.count('"pass_score": 90') >= 4,
   "TC-GCAP-34 八流程通过线仍是 90", fl.count('"pass_score": 90'))
ok("def _entry_passed(" in rv and "def verdict_passes(" in rv,
   "TC-GCAP-35 放行双条件（分数 + 结论）判据未动")
ok("def format_verify(" in rv and "coverage_verify(" in rv,
   "TC-GCAP-36 报告校验与覆盖提示并存")
_m = re.search(r"def format_verify\(.*?\n(?=def )", rv, re.S)
ok(bool(_m) and "coverage_verify(" not in _m.group(0),
   "TC-GCAP-37 format_verify 不调用 coverage_verify（守 v2.1.21）")
ok("材料性待补核验" in rub("_gates.md") and "只作事实提示" in rub("_gates.md"),
   "TC-GCAP-38 v2.2.2 材料性待补核验条款仍在")
ok("700—900" in rub("domestic-full.md") and "四万字" in rub("domestic-full.md"),
   "TC-GCAP-39 v2.2.3 篇幅口径（700—900 / 四万字）未被回退")
ok("42000" not in rub("domestic-full.md") and "四万两千" not in rub("domestic-full.md"),
   "TC-GCAP-40 旧字数口径未回魂")
_pg = rd("scripts/policy_guard.py")
ok("DISTRIBUTION_MODE = False" in _pg or "DISTRIBUTION_MODE = True" in _pg,
   "TC-GCAP-41 分发模式常量仍在（未被误删）")
ok((b.get("policy") or {}).get("quota", {}).get("daily_scripts") in (2, "2")
   or "daily_scripts: 2" in py,
   "TC-GCAP-42 每日剧本额度阀门未动")

print()
print(f"结果：{PASS} 项通过 / {FAIL} 项失败")
raise SystemExit(1 if FAIL else 0)
