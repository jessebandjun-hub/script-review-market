# -*- coding: utf-8 -*-
"""v2.1.27 回归：复查「还有没改完的问题却给 100 分直接通过」。

背景：11-10 Strive 的国内二卡复查《我的资源，你拿去养他？》，上次 98 分列了
7 条修改要求，本轮核对行仍写「部分修复 1｜未修改 2」，九个维度却全部满分、
总分 100、【必须修改】无、结论「直接通过」。绕过路径是三层：
  1. 报告头无条件印「85～90 分防压分校准」（上次 98 分根本不触发），误导模型；
  2. 模型把未闭环条目说成「不作确定性扣分」「可选优化不影响主线」「待制作前
     核验」，把四、3/4 的「部分修复按残留缺陷扣分、未修改照原标准扣分」抹平；
  3. 材料齐全却自认「未完成逐集字数统计，不据此扣分」，把「待补充核验按满分
     暂计」扩大成「没做的检查也给满分」。
机器侧只有一条「核对行与逐条标签统计不一致」的提示，放行。

本版收紧复查审核词（_recheck.md / _gates.md），代码侧修报告头条件显示 + 在
recheck_verify 加一条客观满分兜底提示。守住 v2.1.21：新提示只进 problems，
不判 hard——「我没认出来」永远不能变成「你不合格」。

覆盖 TC-FUL-01..30。全程离线：不碰资料库、网关、企微。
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


def call(name, *a, **kw):
    try:
        return getattr(R, name)(*a, **kw)
    except Exception as e:  # noqa: BLE001  先红阶段新函数还不存在
        return f"__err__ {type(e).__name__}: {e}"


def policy_text():
    p = SRC / "policy" / "policy.yaml"
    if p.is_file():
        return p.read_text(encoding="utf-8")
    try:
        d = json.loads((SRC / "policy" / "policy.bundle").read_text(encoding="utf-8"))
        # 分发包里没有 policy.yaml，rubrics 版本/最低要求只能从 bundle 读
        return (f"version: {d.get('version')}\n"
                f"version: {(d.get('rubrics') or {}).get('set_version')}\n"
                f"min: {d.get('rubrics_min')}\n"
                f"notes: {d.get('notes', '')}")
    except Exception:  # noqa: BLE001
        return ""


def rubric(name):
    p = SRC / "rubrics" / name
    return p.read_text(encoding="utf-8") if p.is_file() else ""


print("== 1. TC-FUL-01..07 报告头复查规则行按上次分数条件显示 ==")

BASE = "逐条闭环、已修复不重复扣分、禁止前后矛盾"


def rule(sc):
    return call("recheck_rule_line", sc)


for sc in (85, 87, 89.9):
    s = rule(sc)
    ok(isinstance(s, str) and "85～90 分防压分校准" in s and "本次生效" in s,
       f"上次 {sc} 分 → 校准条款标注生效", s)
for sc in (84.9, 90, 98):
    s = rule(sc)
    ok(isinstance(s, str) and "不适用防压分校准" in s and "85～90 分防压分校准" not in s,
       f"上次 {sc} 分 → 明确标注不适用", s)
s = rule(98)
ok(isinstance(s, str) and "98" in s, "不适用时带上上次分数，便于复核", s)
s = rule(None)
ok(isinstance(s, str) and "防压分" not in s and BASE in s,
   "读不到上次分数 → 不提校准、固定前缀不变", s)
ok(isinstance(rule("坏输入"), str), "异常分数不炸", rule("坏输入"))
for sc in (85, 89.9, 90, 98, None):
    ok(BASE in rule(sc), f"固定前缀始终保留（{sc}）", rule(sc))

print("== 2. TC-FUL-08..14 复查满分兜底提示（只提示，不判 hard） ==")

CN = "①②③④⑤⑥⑦"
DIMS = ("【二卡总分】100／100分\n"
        "【一卡与二卡跨卡一致性】20／20分\n"
        "【一卡付费卡点与二卡开篇兑现】15／15分\n"
        "【二卡剧情升级与避免重复】15／15分\n"
        "【人物主动性与人设延续】10／10分\n"
        "【剧情逻辑、伏笔与道具连续性】10／10分\n"
        "【国内语境适配与台词】5／5分\n"
        "【普通集尾钩子】5／5分\n"
        "【二卡末尾正式付费卡点】15／15分\n"
        "【平台合规、拍摄与格式】5／5分\n")
PREV = "## 二、整体结论\n【二卡总分】98／100分\n上次报告列了 7 条修改要求。\n"


def make(labels, summary=None, total=100, dims=None, cnt=True):
    rows = []
    for i, lab in enumerate(labels):
        rows.append(f"复查{CN[i]} 第{i + 1}条问题\n- 本次结论：{lab}\n"
                    "- 本次证据：第20集 场2 原文「……」\n"
                    "- 扣分变化：上次扣 2 分 → 本次不扣分\n")
    a, b, c, d = summary if summary else (
        labels.count("已修复"), labels.count("部分修复"),
        labels.count("未修改"), labels.count("无法核实"))
    line = (f"复查清单 {len(labels)} 条｜已修复 {a}｜部分修复 {b}｜"
            f"未修改 {c}｜无法核实 {d}｜上次问题 7 条") if cnt else ""
    block = dims if dims is not None else DIMS
    block = block.replace("【二卡总分】100／100分", f"【二卡总分】{total}／100分")
    return ("## 二、整体审核结论\n" + block + "\n## 三、复查对照\n"
            + "\n".join(rows) + "\n" + line)


def full_hint(v):
    return [p for p in v.get("problems", []) if "全满分" in p]


# 复刻 11-10 那份报告：逐条是 5/1/1，核对行却写 4/1/2
UNFIXED = ["已修复"] * 5 + ["部分修复"] + ["未修改"]
bad = make(UNFIXED, summary=(4, 1, 2, 0))
v = R.recheck_verify(PREV, bad, prev_score=98)
_h = full_hint(v)
_h0 = _h[0] if _h else ""
ok(len(_h) == 1, "仍有部分修复/未修改 + 全维度满分 → 出兜底提示", v["problems"])
ok(not any("全满分" in p for p in v["hard"]), "兜底提示不进 hard（守住 v2.1.21）", v["hard"])
ok("部分修复" in _h0 and "未修改" in _h0,
   "提示点明是哪类未闭环条目", _h0)
ok("残留缺陷" in _h0 or "原标准" in _h0,
   "提示给出扣分依据，不是空泛警告", _h0)
ok(not full_hint(R.recheck_verify(PREV, make(["已修复"] * 7), prev_score=98)),
   "全部已修复 + 全满分 → 不误报", "")
ok(not full_hint(R.recheck_verify(PREV, make(["已修复"] * 6 + ["无法核实"]), prev_score=98)),
   "只有无法核实（材料缺失）+ 全满分 → 不误报", "")
ok(not full_hint(R.recheck_verify(PREV, make(
    ["已修复"] * 4 + ["部分修复"] + ["未修改"] * 2,
    summary=(4, 1, 2, 0), total=96,
    dims=DIMS.replace("【人物主动性与人设延续】10／10分", "【人物主动性与人设延续】6／10分")),
    prev_score=98)), "未闭环但维度未满 → 不误报", "")
ok(not full_hint(R.recheck_verify(PREV, make(
    ["已修复"] * 4 + ["部分修复"] + ["未修改"] * 2,
    summary=(4, 1, 2, 0), cnt=False), prev_score=98)),
   "读不到核对行 → 不判人（查不到 ≠ 没有）", "")
ok(any("逐条条目统计不一致" in p for p in v["problems"])
   and not any("逐条条目统计不一致" in p for p in v["hard"]),
   "原有标签分类差异仍只提示、不判死", v["problems"])

print("== 3. TC-FUL-15..22 复查审核词收紧 ==")

rc = rubric("_recheck.md")
gt = rubric("_gates.md")
ok("不得擅自降级" in rc and "【必须修改】" in rc,
   "禁止把上次必须修改项降级为可选优化")
ok("未闭环" in rc and "按残留缺陷" in rc and "不作确定性扣分" in rc,
   "未闭环条目必须扣分，点名堵住三类免责话术")
ok("不得给出全部维度满分" in rc or "不得全维度满分" in rc,
   "未闭环 / 检查未完成不得全维度满分")
ok("待补充核验" in rc and "材料齐全" in rc,
   "满分暂计只限材料缺失，堵住没做的检查给满分")
ok("不得在报告任何位置引用" in rc and "85 分及以上、90 分以下" in rc,
   "防压分校准只在 85～90 区间可引用")
ok("三处的四个数字必须一致" in rc and "逐条数出来是多少就写多少" in rc,
   "总览 / 仍未解决 / 核对行三处数字必须一致")
ok("修改后复审" in gt and "【必须修改】" in gt and "未闭环" in gt,
   "关卡规则：必须修改项未闭环一律修改后复审")
ok("按条件生效" in gt and "不得引用" in gt,
   "关卡规则不再无条件宣称含防压分校准")

print("== 4. TC-FUL-23..26 版本与文档口径 ==")

pol = policy_text()
try:
    man = json.loads((SRC / "rubrics" / "manifest.json").read_text(encoding="utf-8"))
except Exception:  # noqa: BLE001
    man = {}
_m27 = tuple(int(x) for x in str(man.get("version") or "").replace("-", ".").split(".") if x.isdigit())
ok(len(_m27) >= 3 and _m27[:3] >= (2026, 11, 10),
   "审核词集不低于 2026-11-10（允许 .2 等同日多版后缀）", man.get("version"))
_p27 = next((l.split(":", 1)[1].strip() for l in pol.splitlines()
             if l.startswith("version:")), "")
_n27 = tuple(int(x) for x in _p27.split(".") if x.isdigit())
ok(len(_n27) == 3 and _n27 >= (2, 1, 27),
   "策略版本不低于 2.1.27（跨 2.2.x 仍成立）", _p27)
try:
    _b27 = json.loads((SRC / "policy" / "policy.bundle").read_text(encoding="utf-8"))
except Exception:  # noqa: BLE001
    _b27 = {}
_s27 = str((_b27.get("rubrics") or {}).get("set_version") or "")
_f27 = str(_b27.get("rubrics_min") or "")
_c27 = tuple(int(x) for x in _s27.replace("-", ".").split(".") if x.isdigit())
_cf27 = tuple(int(x) for x in _f27.replace("-", ".").split(".") if x.isdigit())
# v2.2.4 起允许 min < set：审核词集 2026-11-12.4 只把「每天只有两次机会」这句话改成
# 「基础 2 次 + 追加以送审信息为准」，判分口径一个字没动，没必要强制老机器升级。
# 这里守住「不能回滚到 2026-11-10 以前」这条底线即可。
ok(bool(_c27) and bool(_cf27) and _cf27[:3] <= _c27[:3] and _c27[:3] >= (2026, 11, 10),
   "内置审核词集版本不低于 2026-11-10，最低要求不高于当前集", f"{_s27} / {_f27}")
skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("未闭环" in skill and "满分" in skill,
   "SKILL.md 同步复查满分口径")

print("== 5. TC-FUL-27..30 守住老行为 ==")

ok(any("维度分" in p for p in R.recheck_verify(
    PREV, make(["已修复"] * 7, total=98), prev_score=98)["hard"]),
   "维度分 ≠ 总分仍判 hard")
contr = make(["已修复"] * 7)
contr = contr.replace("复查清单 7 条｜已修复 7", "复查清单 9 条｜已修复 7")
ok(any("核对行自相矛盾" in p for p in R.recheck_verify(PREV, contr, prev_score=98)["hard"]),
   "核对行自相矛盾仍判 hard")
ok(not any("防压分校准" in p for p in R.recheck_verify(
    PREV, make(["已修复"] * 7, total=80), prev_score=87)["hard"]),
   "防压分校准仍只提示、不判 hard")
ok(not any("正文只数到" in p for p in R.recheck_verify(
    PREV, make(["已修复"] * 7, cnt=False), prev_score=98)["hard"]),
   "读不到核对行不触发条数硬判")

print(f"\nOK {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
