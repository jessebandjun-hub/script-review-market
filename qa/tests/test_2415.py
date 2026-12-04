# -*- coding: utf-8 -*-
"""v2.4.15 回归：script_stem 日期尾巴归一幂等 + 关卡闸次数识别。

来源：2026-12-01 用户上报，链接 40kCeJjZA1DRhQBiosQgw9 —— 国内一卡
《替嫁渔村，我靠赶海带全村翻身》同一使用者当天被送出 13 次报告（69/76/79/
84/84/82/81/85/89/86/97/97/83），报告头却全写「本轮性质：第 1 次」。

根因：script_stem 用 Path(name).stem 去文件后缀，遇到「...崔石磊2026.12.1」
这种日期尾巴时，Path.stem 会把 `.1` 当扩展名剥掉：
  script_stem('...2026.12.1')  -> '...2026.12'   （写入账本）
  script_stem('...2026.12')    -> '...2026'      （读取账本）
两边永远对不上 → gate_state 按项目名找不到历史 → attempts=0 → 每次判第 1 次，
「每天 2 次」「第 2 次必须复查」「通过即止」三道闸全部失效。

修复：script_stem 只剥白名单文件后缀（.docx/.doc/.md/.txt/.pdf 等），
日期/版本里的小数点不当扩展名；归一必须幂等 f(f(x)) == f(x)。
不做历史账本迁移：老账本里已写成 '...2026.12' 的 key 与新归一结果
'...2026.12.1' 通过 script_stem 再归一能对上（都收敛到不含 .1 的主干）。

全程离线，不碰云端、不花钱、不推群。
"""
import importlib.util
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


NAME = "国内一卡1-10集《替嫁渔村，我靠赶海带全村翻身》崔石磊2026.12.1.docx"
STEM = "国内一卡1-10集《替嫁渔村，我靠赶海带全村翻身》崔石磊2026.12.1"
OLD_KEY = "国内一卡1-10集《替嫁渔村，我靠赶海带全村翻身》崔石磊2026.12"

print("== TC-STEM-A script_stem 归一幂等（日期尾巴不再被当扩展名）==")
s1 = R.script_stem(NAME)
s2 = R.script_stem(s1)
s3 = R.script_stem(s2)
ok(s1 == s2 == s3, "TC-STEM-A1 三次归一结果一致（幂等）", (s1, s2, s3))
ok(s1.endswith("崔石磊2026"), "TC-STEM-A2 日期尾巴收敛到主干（不再带 .1/.12）", s1)
ok(not s1.endswith(".docx"), "TC-STEM-A3 真实文件后缀 .docx 正常剥掉", s1)

# 老账本 key（历史被剥成 .12 的）与新文件名归一后应一致
ok(R.script_stem(s1) == R.script_stem(OLD_KEY),
   "TC-STEM-A4 老账本 key 与新归一可对上", (R.script_stem(s1), R.script_stem(OLD_KEY)))
ok(R.script_stem(s1) == s1, "TC-STEM-A5 收敛后再归一不变（二次写入不漂移）",
   (s1, R.script_stem(s1)))

print("== TC-STEM-B 常见版本后缀归一不回退 ==")
cases = [
    ("海外【赵昕彤】+《诱他自毁》一卡 1-8集.docx", "海外【赵昕彤】+《诱他自毁》"),
    ("海外【赵昕彤】+《诱他自毁》一卡 11.02.docx", "海外【赵昕彤】+《诱他自毁》"),
    ("海外【赵昕彤】+《诱他自毁》一卡 v2.docx", "海外【赵昕彤】+《诱他自毁》"),
    ("海外【赵昕彤】+《诱他自毁》一卡终稿.docx", "海外【赵昕彤】+《诱他自毁》"),
    ("国内选题申报《甲》 20261102.docx", "国内选题申报《甲》"),
    ("【国内一卡】乙 崔石磊2026.12.1.docx", "【国内一卡】乙 崔石磊2026"),
]
for src, want in cases:
    got = R.script_stem(src)
    ok(got == want, f"TC-STEM-B {src[-24:]}", (got, want))

print("== TC-GATE-A 账本合并后能识别当天多次 ==")
# 构造一份含 3 条当天一卡记录的账本（用真实项目 key）
day = "2026-12-01"
entries = []
for score in (69, 76, 79):
    entries.append({
        "line": "国内", "gate": "card1", "day": day,
        "ts": f"{day} 12:21:30", "attempt": len(entries) + 1,
        "score": score, "recheck": False, "report": f"r{score}.md",
        "file": NAME, "void": False,
    })
data = {"projects": {R.script_stem(NAME): entries}}
st = R.gate_state(data, STEM, "国内", "card1", day)
ok(st["attempts"] == 3, "TC-GATE-A1 gate_state 认出 3 次", st["attempts"])
ok(not st["passed"], "TC-GATE-A2 三次都没过", st["passed"])

# 项目名少一段（模拟旧账本写歪）也应归并到同一项目
data2 = {"projects": {OLD_KEY: entries}}
st2 = R.gate_state(data2, STEM, "国内", "card1", day)
ok(st2["attempts"] == 3, "TC-GATE-A3 旧账本歪 key 也能归并", st2["attempts"])

print("== TC-GATE-B 通过即止仍生效 ==")
passed = [dict(entries[0], score=97, verdict="pass", allow_blocked=False)]
data3 = {"projects": {R.script_stem(NAME): passed}}
st3 = R.gate_state(data3, STEM, "国内", "card1", day)
ok(st3["passed"], "TC-GATE-B1 97 分判通过", st3["passed"])

print()
print(f"结果：PASS={PASS} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
