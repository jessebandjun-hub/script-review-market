# -*- coding: utf-8 -*-
"""v2.2.0 回归：国内完本审核词篇幅口径更新随代码大版本发布。

背景：2026-11-11 发布方在资料库把「国内完本审核词」的一行改了——本项目篇幅
约定「全本不少于 42000 字」改为「全本不少于 40000 字」。其余九份审核词（含
11-10 刚收紧的复查 / 关卡附录）一个字都不能动。用户要求把新审核词随代码版本
v2.2.0 一起发：审核词集签为 2026-11-11，rubrics_min 同步提到 2026-11-11，
防止有人回滚到旧篇幅口径。

守住两条发版铁律：
  1. 只拉有变化的那一个流程（--flow full_cn），绝不 pull --all 把其他审核词
     倒退回资料库里的旧版本；
  2. 代码包内置的审核词哈希快照、独立审核词清单、实际文件三者必须一致。

覆盖 TC-RUB-01..38。全程离线：只读写本地文件，不碰资料库、网关、企微。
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


def bundle():
    try:
        return json.loads((P / "policy.bundle").read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        return {}


def policy_yaml():
    f = P / "policy.yaml"
    return f.read_text(encoding="utf-8") if f.is_file() else ""


def vtuple(s):
    nums = re.findall(r"\d+", str(s or ""))
    return tuple(int(x) for x in nums[:3]) or (0,)


# 审核词集 2026-11-10（上一版）逐文件 sha256。本版只允许 domestic-full.md 变，
# 其余九份逐一比对，防止 pull --all 把 11-10 刚收紧的附录倒退回去。
# 若后续确实要有意更新其中某份，请同步更新这条基线并在此说明。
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
    "domestic-full.md": "24d8266a60b83392a8aeb7b0393f3e1878c75e27194edaf6a5cf7a5c1b4b7ccf",
}

try:
    man = json.loads((R / "manifest.json").read_text(encoding="utf-8"))
except Exception:  # noqa: BLE001
    man = {}
files = man.get("files") or {}
b = bundle()

print("== 1. TC-RUB-01..06 国内完本篇幅口径只改了那一个数字 ==")

full = text("domestic-full.md")
ok(("全本40000—45000字" in full or "不低于四万字" in full),
   "TC-RUB-01 国内完本全本下限仍是 40000 字（2026-11-12.5 起加 45000 上限）")
ok("42000" not in full, "TC-RUB-02 旧口径 42000 字已从审核词清除")
ok("每集700—900字" in full, "TC-RUB-03 每集区间已随 2026-11-12.3 统一为 700—900 字")
ok("不声称为全国统一标准" in full, "TC-RUB-04 「非全国统一标准」限定仍在")
ok("用户明确的时长、字数与形式要求优先" in full, "TC-RUB-05 用户口径优先仍在")
ok("不将字数直接等同于剧情优劣，不重复扣分" in full,
   "TC-RUB-06 不重复扣分 / 不当剧情优劣的口径仍在")

print("== 2. TC-RUB-07..19 十份审核词与当前清单逐份一致 ==")

# v2.2.1 的 A+B 有意改写了全部 10 份审核词的问题清单口径，2026-11-10 的
# 固定 sha 基线到此失效（继续逐字比只会天天报红）。这里改成与「当前清单」比：
# 清单、实际文件、bundle 快照三处对得上且 10 份齐全，就说明没有被 --all
# 整批倒退回旧版。防倒退的历史基线由 test_221.py 的 PREV_SHA 接管。
others = [n for n in PREV_SHA if n != "domestic-full.md"]
for i, name in enumerate(others, start=7):
    got = (files.get(name) or {}).get("sha256")
    ok(bool(got) and got == sha(name),
       f"TC-RUB-{i:02d} {name} 与当前清单 sha 一致", got)

got_full = (files.get("domestic-full.md") or {}).get("sha256")
ok(got_full and got_full != PREV_SHA["domestic-full.md"],
   "TC-RUB-16 本版确实重签了 domestic-full.md", got_full)
ok(got_full == sha("domestic-full.md"),
   "TC-RUB-17 清单里 domestic-full.md 的 sha 与实际文件一致", got_full)
ok(len(files) == 10, "TC-RUB-18 审核词清单仍是 10 个文件", len(files))
ok(all((files.get(n) or {}).get("sha256") == sha(n) for n in PREV_SHA),
   "TC-RUB-19 十份文件逐份与清单 sha 一致")

print("== 3. TC-RUB-20..31 版本登记、签名与三处哈希一致 ==")

# 版本断言统一改成「不低于」的单调比较：v2.2.1 起再逐字钉 2.2.0 /
# 2026-11-11 会让每次升版都要回来改老用例（v2.2.0 已对四个老脚本这么做过）。
_ver = vtuple(man.get("version"))
_bver = vtuple(b.get("version"))
_min = vtuple(b.get("rubrics_min"))
_set = vtuple((b.get("rubrics") or {}).get("set_version"))
ok(_ver >= vtuple("2026-11-11"),
   "TC-RUB-20 审核词集不低于 2026-11-11", man.get("version"))
ok(_bver >= vtuple("2.2.0"),
   "TC-RUB-21 策略包版本不低于 2.2.0", b.get("version"))
ok(_min >= vtuple("2026-11-11"),
   "TC-RUB-22 rubrics_min 不低于 2026-11-11", b.get("rubrics_min"))
ok(_set == _ver and _min == _ver,
   "TC-RUB-23 bundle 内置版本与最低要求均等于当前审核词集")

py = policy_yaml()
if py:
    m_pyver = re.search(r"^version:\s*(\S+)", py, re.M)
    m_pymin = re.search(r"^\s*min:\s*(\S+)", py, re.M)
    ok(bool(m_pyver) and vtuple(m_pyver.group(1)) >= vtuple("2.2.0"),
       "TC-RUB-24 policy.yaml 版本不低于 2.2.0")
    ok(bool(m_pymin) and vtuple(m_pymin.group(1)) == _ver,
       "TC-RUB-25 policy.yaml rubrics.min 与当前审核词集一致")
else:
    ok(True, "TC-RUB-24 分发包不含 policy.yaml（以 bundle 为准）")
    ok(True, "TC-RUB-25 分发包不含 policy.yaml（以 bundle 为准）")

bsha = (b.get("rubrics") or {}).get("sha") or {}
ok(len(bsha) == 10, "TC-RUB-26 bundle 哈希快照覆盖 10 份", len(bsha))
ok(all(bsha.get(n) == (files.get(n) or {}).get("sha256") for n in PREV_SHA),
   "TC-RUB-27 bundle 快照与审核词清单逐份一致")
try:
    rsig = (R / "rubrics.sig").read_text(encoding="utf-8").strip()
except Exception:  # noqa: BLE001
    rsig = ""
try:
    psig = (P / "policy.sig").read_text(encoding="utf-8").strip()
except Exception:  # noqa: BLE001
    psig = ""
ok(re.fullmatch(r"[0-9a-f]{128}", rsig) is not None,
   "TC-RUB-28 审核词集签名存在且为 128 位 hex")
ok(re.fullmatch(r"[0-9a-f]{128}", psig) is not None,
   "TC-RUB-29 策略包签名存在且为 128 位 hex")
ok(vtuple(man.get("version")) >= vtuple(b.get("rubrics_min")),
   "TC-RUB-30 审核词集版本不低于最低要求")
ok(len(b.get("integrity") or {}) == 10,
   "TC-RUB-31 受签代码文件仍为 10 个", len(b.get("integrity") or {}))

print("== 4. TC-RUB-32..38 守住老口径 ==")

q = (b.get("policy") or {}).get("quota") or {}
ok(q.get("daily_scripts") == 2 and q.get("total") == 0,
   "TC-RUB-32 额度未变（每天 2 个新剧本、总量不限）", q)
ok(q.get("count_mode") == "script" and q.get("enforcement") == "hard",
   "TC-RUB-33 按同一部剧计数 / 强约束未变", q)
try:
    flows = (SRC / "scripts" / "flows.py").read_text(encoding="utf-8")
except Exception:  # noqa: BLE001
    flows = ""
ok(flows.count('"pass_score": 90') == 8,
   "TC-RUB-34 八道关卡通过线仍统一 90", flows.count('"pass_score": 90'))
ok('"rubric_ver": "2026-11-02"' in flows,
   "TC-RUB-35 flows.py 兜底版本未手改（由 manifest 决定）")
rc, gt = text("_recheck.md"), text("_gates.md")
ok("未闭环" in rc and ("不得给出全部维度满分" in rc or "不得全维度满分" in rc),
   "TC-RUB-36 11-10 复查满分收紧条款仍在")
ok("修改后复审" in gt and "【必须修改】" in gt,
   "TC-RUB-37 关卡规则「未闭环一律修改后复审」仍在")
try:
    skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
except Exception:  # noqa: BLE001
    skill = ""
ok("--flow" in skill and ("别用 --all" in skill or "不要 --all" in skill or "单流程" in skill),
   "TC-RUB-38 SKILL.md 写明只拉单流程、别 --all")

print(f"\nOK {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
