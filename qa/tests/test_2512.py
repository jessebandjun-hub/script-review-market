# -*- coding: utf-8 -*-
"""v2.5.12 回归：gpt-6.1-terra 价目表按 2026-12-25 实际账单校准。

来源：2026-12-25 团团账单 33 笔调用全部 Rate Multiplier=1.66；
逐行验证 Original Cost = 未命中输入×$1 + 缓存读取×$0.05 + 输出×$5（每百万 token），
Billed Cost = Original Cost × 1.66。因此实际单价为：
    未命中输入 $1.66 / 缓存读取 $0.083（输入的 5%）/ 输出 $8.30（每百万 token）。
旧价目 (2.00, 0.10, 10.00) 把预估费用记高了 1.2048 倍（约 20.5%）。

边界：
- 只校准 gpt-6.1-terra 一条；gpt-6.1-sol 等历史价目与 DeepSeek 峰谷规则不动。
- 不改 cost_cny 算法、审核词、评分规则。
- 用例里的账单样本只保留 token 数与金额，脱敏掉了 IP、账号与时间。
"""
import os
import sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))

import review as R  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


TARGET = "gpt-6.1-terra"
FX = 7.1

print("== TC-PRC-A 价目表按账单校准 ==")
ok(R.PRICES.get(TARGET) == (1.66, 0.083, 8.30),
   "TC-PRC-A1 gpt-6.1-terra 单价为 $1.66/$0.083/$8.30（每百万 token）",
   R.PRICES.get(TARGET))
_pi, _pc, _po = R.PRICES.get(TARGET, (0, 0, 0))
ok(abs(_pc - _pi * 0.05) < 1e-9,
   "TC-PRC-A2 缓存读取价仍为未命中输入价的 5%（账单口径）", (_pi, _pc))
ok(R.FX_CNY == 7.1, "TC-PRC-A3 美元折人民币汇率保持 7.1", R.FX_CNY)
ok(R.PRICES.get("gpt-6.1-sol") == (2.00, 0.10, 10.00),
   "TC-PRC-A4 历史价目 gpt-6.1-sol 未被误改", R.PRICES.get("gpt-6.1-sol"))
ok(R.PRICES.get("deepseek-v4-pro") == (1.32, 0.044, 3.96),
   "TC-PRC-A5 DeepSeek 价目未受影响", R.PRICES.get("deepseek-v4-pro"))

print("== TC-PRC-B 用 2026-12-25 真实账单行复算 ==")
# (未命中输入, 缓存读取, 输出, 账单 Billed Cost / 美元)
# 9 笔有缓存命中的行 + 6 笔代表行（含首笔、高价行与末笔）。
BILL_ROWS = [
    (49131, 0, 7250, 0.14173246),
    (35763, 0, 6928, 0.11686898),
    (56752, 0, 8257, 0.16274142),
    (106067, 0, 12775, 0.28210372),
    (101428, 0, 15538, 0.29733588),
    (48175, 0, 10500, 0.16712050),
    (286, 58752, 15103, 0.13070608),
    (3, 101425, 12993, 0.11626515),
    (16627, 23296, 8345, 0.09879789),
    (70283, 30848, 14908, 0.24296656),
    (375, 103040, 14874, 0.13262902),
    (72323, 30848, 15220, 0.24894256),
    (70920, 34560, 11321, 0.21455998),
    (10112, 27264, 9083, 0.09443773),
    (15511, 27264, 5249, 0.07157787),
]
for idx, (inp, cr, out, billed) in enumerate(BILL_ROWS, 1):
    got = R.cost_cny(TARGET, inp + cr, cr, out)
    want = round(billed * FX, 2)
    ok(abs(got - want) < 1e-9,
       f"TC-PRC-B{idx:02d} 账单行 {idx} 复算 ¥{got:.2f} = 账单 ${billed:.5f}×7.1",
       (got, want))

print("== TC-PRC-C 当日 33 笔账单汇总 ==")
# 2026-12-25 账单 33 笔合计（未命中输入 / 缓存读取 / 输出 / Billed Cost 美元）。
TOTAL_IN, TOTAL_CR, TOTAL_OUT, TOTAL_BILLED = 1874663, 437297, 357073, 6.11194212
got_total = R.cost_cny(TARGET, TOTAL_IN + TOTAL_CR, TOTAL_CR, TOTAL_OUT)
want_total = round(TOTAL_BILLED * FX, 2)
ok(got_total == want_total,
   f"TC-PRC-C1 当日汇总复算 ¥{got_total:.2f} = 账单 ${TOTAL_BILLED:.4f}×7.1",
   (got_total, want_total))

# 旧价目会高估约 20.5%：确认校准确实修正了偏差而不是巧合。
_old_usd = (TOTAL_IN * 2.00 + TOTAL_CR * 0.10 + TOTAL_OUT * 10.00) / 1e6
ok(abs(_old_usd / TOTAL_BILLED - 1.2048) < 1e-3,
   "TC-PRC-C2 旧价目较实际账单高约 20.5%", round(_old_usd / TOTAL_BILLED, 4))

# 缓存命中仍比全价便宜：同为 10 万输入，命中 100% 与 0% 的价差。
_full = R.cost_cny(TARGET, 100000, 0, 0)
_cached = R.cost_cny(TARGET, 100000, 100000, 0)
ok(_cached < _full and _cached == round((100000 * 0.083 / 1e6) * FX, 2),
   "TC-PRC-C3 缓存读取按 $0.083/M 计费，显著低于未命中", (_full, _cached))

print()
print(f"结果：PASS={PASS} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
