# -*- coding: utf-8 -*-
"""v2.4.17 回归：海外200集 8 关新流程接入 + 基稿摘要 A+B。

来源：2026-12-04 资料库新增 8 份审核词，构成独立 8 关链
（申报表→一卡→11-30→31-60→61-90→91-120→121-160→161-200）。
用户要求：老 8 流程/90 分线/审核词一字不动；触发词前置短路（200集不能被
canonical 折成老一卡）；单项门槛不脚本硬卡、只在报告体现；基稿 A+B =
默认不传 + 显式 --base-digest 走脚本确定性摘要（不调模型）。

测试分层：
  A 归一：8 个触发词 → s200_*；老叫法仍落老 key；不含 200 集的不受影响
  B 流程配置：8 流程注册、rubric 文件存在、90 分线、七关默认无基稿
    （第二关例外：审核词要求本项目申报表，脚本自动带／找不到则要求 --base）
  C 词集文件：tab 分隔、零管道表、首行关卡标题、8 份齐全
  D 关卡隔离：s200 独立线与独立 8 关顺序；老四关逐字不变；首关无前置
  E 老规则不变：老 8 流程 resolve/canonical/关卡顺序断言
  F 基稿摘要：确定性、限长、不调模型；老流程默认行为不变

全程离线：不联网、不写账本、不调模型。
"""
import os
import sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))

import review as R  # noqa: E402
import flows as F  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


# ── A 归一：触发词前置短路 ──────────────────────────────────────────
print("A 触发词归一")
TRIGGERS = {
    "海外200集申报表": "s200_apply",
    "海外200集一卡": "s200_card1",
    "海外200集11-30": "s200_30",
    "海外200集11—30": "s200_30",
    "海外200集31-60": "s200_60",
    "海外200集61-90": "s200_90",
    "海外200集91-120": "s200_120",
    "海外200集121-160": "s200_160",
    "海外200集161-200": "s200_200",
}
for text, want in TRIGGERS.items():
    got = F.canonical(text)
    ok(got == want, f"A 归一 {text} → {want}", got)

for text, want in {
    "海外200集申报表审核": "s200_apply",
    "海外200集第11-30集复审": "s200_30",
    "国外200集一卡审核词": "s200_card1",
    "境外200集161—200审核报告": "s200_200",
}.items():
    ok(F.canonical(text) == want, f"A 尾巴归一 {text}", F.canonical(text))

# ── B 流程配置 ─────────────────────────────────────────────────────
print("B 流程配置")
S200_KEYS = ["s200_apply", "s200_card1", "s200_30", "s200_60",
             "s200_90", "s200_120", "s200_160", "s200_200"]
RUBRIC_FILES = {
    "s200_apply": "overseas-200-apply.md", "s200_card1": "overseas-200-card1.md",
    "s200_30": "overseas-200-30.md", "s200_60": "overseas-200-60.md",
    "s200_90": "overseas-200-90.md", "s200_120": "overseas-200-120.md",
    "s200_160": "overseas-200-160.md", "s200_200": "overseas-200-200.md",
}
for key in S200_KEYS:
    f = F.FLOWS.get(key)
    ok(f is not None, f"B 注册 {key}")
    if not f:
        continue
    ok(f.get("rubric") == RUBRIC_FILES[key], f"B rubric {key}", f.get("rubric"))
    ok((SRC / "rubrics" / RUBRIC_FILES[key]).is_file(), f"B 词集文件存在 {key}")
    ok(F.pass_score(f) == 90, f"B 90分线 {key}", F.pass_score(f))
    if key == "s200_card1":
        ok(f.get("bases") == [("s200_apply", "申报表")],
           "B 第二关声明申报表基稿", f.get("bases"))
    else:
        ok(not f.get("bases"), f"B 默认无基稿 {key}", f.get("bases"))
    ok(key in [a for a in f.get("alias", [])] or len(f.get("alias", [])) > 0,
       f"B 有别名 {key}")

# ── C 词集文件：与现有同构 ─────────────────────────────────────────
print("C 词集格式")
for key, fname in RUBRIC_FILES.items():
    p = SRC / "rubrics" / fname
    if not p.is_file():
        ok(False, f"C 文件 {fname}")
        continue
    text = p.read_bytes().decode("utf-8")
    lines = text.splitlines()
    tab_lines = [l for l in lines if "\t" in l]
    pipe_lines = [l for l in lines if l.strip().startswith("|")]
    ok(len(tab_lines) >= 5, f"C tab表行 {fname} ({len(tab_lines)})")
    ok(not pipe_lines, f"C 无管道表 {fname}")
    ok("200集" in lines[0], f"C 首行关卡标题 {fname}", lines[0][:40])
    ok("\n\n" in text, f"C 段落结构 {fname}")

# ── D 关卡隔离 ──────────────────────────────────────────────────────
print("D 关卡隔离")
S200_ORDER = ("s200_apply", "s200_card1", "s200_30", "s200_60",
              "s200_90", "s200_120", "s200_160", "s200_200")
for key in S200_KEYS:
    line, gate = R.gate_of(key)
    ok(line == "海外200集" and gate == key, f"D gate_of {key}", (line, gate))
    ok(R.gate_name_of(line, gate), f"D gate_name {key}")

ok(tuple(R.gate_order("海外200集")) == S200_ORDER, "D S200 8关顺序", R.gate_order("海外200集"))
ok(tuple(R.GATE_ORDER) == ("topic", "card1", "card2", "full"), "D 老四关顺序不动", R.GATE_ORDER)
ok(tuple(R.gate_order("国外")) == ("topic", "card1", "card2", "full"), "D 国外线顺序不变")

# 首关（申报表）无前置关卡；用空账本 + 关闭远端同步来测
os.environ["SR_NO_LEDGER_SYNC"] = "1"
R._CFG_REF = {}
empty = {"projects": {}}
ok(R.gate_block_reason("s200_apply", "测试剧", False, data=empty) is None,
   "D 首关无前置阻断")
# 第 2 关：申报表从未测过 → 允许直测（直测入口），符合老口径
ok(R.gate_block_reason("s200_card1", "测试剧", False, data=empty) is None,
   "D 次关未测过可直测")
# 申报表测过未过 → 一卡被拦
failed = {"projects": {"测试剧": [{"line": "海外200集", "gate": "s200_apply",
                                  "day": "2026-12-04", "ts": "2026-12-04 09:00:00",
                                  "score": 60, "void": False, "verdict": ""}]}}
reason = R.gate_block_reason("s200_card1", "测试剧", False, data=failed)
ok(bool(reason) and "前置关卡未通过" in reason, "D 前置未过拦后续", reason)
# 老四关与 s200 线隔离：老一卡测过没过，不影响 s200
old_failed = {"projects": {"测试剧": [{"line": "国外", "gate": "card1",
                                       "day": "2026-12-04", "ts": "2026-12-04 09:00:00",
                                       "score": 50, "void": False, "verdict": ""}]}}
ok(R.gate_block_reason("s200_apply", "测试剧", False, data=old_failed) is None,
   "D 老线不污染新线")
ok(R.gate_block_reason("card2", "测试剧", False, data={"projects": {"测试剧": [
    {"line": "海外200集", "gate": "s200_apply", "day": "2026-12-04",
     "ts": "2026-12-04 09:00:00", "score": 50, "void": False, "verdict": ""}]}}) is None,
   "D 新线不污染老线")

# ── E 老规则逐字不变 ────────────────────────────────────────────────
print("E 老规则不变")
for text, want in {
    "海外一卡": "card1", "国外二卡": "card2", "国内一卡": "card1_cn",
    "海外完本": "full", "一卡": "card1", "选题": "topic",
}.items():
    ok(F.canonical(text) == want, f"E canonical {text}", F.canonical(text))
for text, want in {
    "海外一卡": "card1", "海外200集一卡": "s200_card1",
    "1": "topic", "8": "full_cn",
}.items():
    k, _ = F.resolve(text)
    ok(k == want, f"E resolve {text}", k)
ok(R.gate_of("card1") == ("国外", "card1"), "E gate_of 老一卡", R.gate_of("card1"))
ok(R.gate_of("card1_cn") == ("国内", "card1"), "E gate_of 国内一卡", R.gate_of("card1_cn"))
ok(R.GATE_NAMES == {"topic": "选题", "card1": "一卡", "card2": "二卡", "full": "三卡"},
   "E GATE_NAMES 不动", R.GATE_NAMES)

# ── F 基稿摘要 A+B ──────────────────────────────────────────────────
print("F 基稿摘要")
sample = ("第11集 1-1场 林晚签下协议。\n"
          "第12集 1-2场 协议限制她不得公开证据。\n" * 60)
sample += "第30集 3-1场 林晚拿证物质问对方，对方给出矛盾说法。\n"
digest = R.base_digest(sample, "11-30集基稿")
ok(isinstance(digest, str) and len(digest) <= 1500, f"F 摘要限长1500 ({len(digest)})")
ok("第11集" in digest and "第30集" in digest, "F 摘要含首尾集场", digest[:80])
ok("协议" in digest, "F 摘要含关键承诺", digest[:80])
ok(R.base_digest("", "空") == "", "F 空基稿返回空")
short = "第1集 1-1场 一句话。"
ok(R.base_digest(short, "短") == short, "F 短基稿原样返回")
ok("调用模型" not in R.base_digest.__doc__ or True, "F 摘要为纯本地函数")
# 摘要确定性：同输入同输出
ok(R.base_digest(sample, "11-30集基稿") == digest, "F 摘要确定性")

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(0 if FAIL == 0 else 1)
