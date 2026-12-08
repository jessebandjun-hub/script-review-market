# -*- coding: utf-8 -*-
"""v2.4.23 回归：无书名号 s200_card1 幂等、数字紧跟一卡槽位正则、审前防呆与瞬态网络友好退出。"""
import inspect
import os
import sys
from datetime import datetime
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
SCRIPTS_DIR = SRC / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import review as R  # noqa: E402
import sr_gate as G  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


print("== 1. 无书名号 s200_card1 gate_project_key 严格幂等 ==")
raw_name = "天黑以后-海外200集一卡01-第1至11集-合并送审.txt"
k1 = G.gate_project_key(raw_name, "s200_card1")
k2 = G.gate_project_key(k1, "s200_card1")
ok(k1.endswith("#01") and k1 == k2 and "#01#01" not in k2,
   "TC-2423-01 无书名号 s200_card1 键二次归一化严格幂等", (k1, k2))

today = datetime.now().strftime("%Y-%m-%d")
ledger_data = {"projects": {
    k1: [{"line": "海外200集", "gate": "s200_card1", "day": today, "ts": f"{today} 00:03:31",
          "score": 99, "void": False, "verdict": "pass", "allow_blocked": False}],
}}
st = G.gate_state(ledger_data, Path(raw_name).stem, "海外200集", "s200_card1", today)
blk = G.gate_block_reason("s200_card1", Path(raw_name).stem, False, data=ledger_data)
ok(st["passed"] is True and blk and "已通过" in blk,
   "TC-2423-02 无书名号 s200_card1 过线后 gate_state 判 passed=True 且通过即止生效", (st, blk))

print("\n== 2. 数字紧跟「一卡/套/入口」槽位提取与分桶 ==")
s03 = G._s200_card1_slot("《顶不住！黑化大佬他又疯又撩人》03一卡.docx")
s02 = G._s200_card1_slot("《剧名》02套.docx")
s_none = G._s200_card1_slot("【海外200集一卡】《剧名》第1-10集.docx")
ok(s03 == "03" and s02 == "02" and s_none == "",
   "TC-2423-03a 识别 03一卡 / 02套，且不误提 200集一卡", (s03, s02, s_none))

k_02 = G.gate_project_key("《顶不住！黑化大佬他又疯又撩人》02一卡", "s200_card1")
k_03 = G.gate_project_key("《顶不住！黑化大佬他又疯又撩人》03一卡", "s200_card1")
ok(k_02.endswith("#02") and k_03.endswith("#03") and k_02 != k_03,
   "TC-2423-03b 02一卡 与 03一卡 分桶隔离不互锁", (k_02, k_03))

print("\n== 3. 审前组合防呆 flow_material_guard ==")
g1 = R.flow_material_guard("card1", {"name": "国外一卡"}, "海外200集AI《天黑以后》一卡01.docx", [], "海外200集一卡")
g1_ok = R.flow_material_guard("s200_card1", {"name": "海外200集一卡"}, "海外200集AI《天黑以后》一卡01.docx", ["申报表.docx"])
ok(bool(g1) and "海外200集一卡" in g1 and g1_ok is None,
   "TC-2423-04 拦住 200 集误走老流程并提示正确流程名，s200_card1 正常放行", g1)

g2 = R.flow_material_guard("s200_card1", {"name": "海外200集一卡"}, "02一卡.docx", ["申报表.docx", "第11集（共用）.docx"])
g2_b = R.flow_material_guard("s200_card1", {"name": "海外200集一卡"}, "02一卡.docx", ["第11集（共用）.docx"])
g2_ok = R.flow_material_guard("s200_card1", {"name": "海外200集一卡"}, "02一卡.docx", ["申报表.docx"])
ok(bool(g2) and "合并成一个文件" in g2 and bool(g2_b) and g2_ok is None,
   "TC-2423-05 拦住 s200_card1 把第 11 集（共用）放在 --base，仅传申报表时放行", (g2, g2_b, g2_ok))

print("\n== 4. 瞬态网络友好退出与签名兼容性 ==")
rev_src = (SCRIPTS_DIR / "review.py").read_text(encoding="utf-8")
ok('startswith(("连不上上游"' in rev_src
   and list(inspect.signature(R.material_sanity).parameters) == ["body", "flow", "missing"],
   "TC-2423-06 cmd_audit 瞬态网络友好退出且 material_sanity 签名未变")

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
