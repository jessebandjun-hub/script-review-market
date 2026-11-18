# -*- coding: utf-8 -*-
"""v2.4.5 回归：补发的群消息不再丢掉「上轮问题」那一行。

起因（2026-11-18 10:27，一姝）：
  「别人的复查都有本次改了什么，他这个不显示是正常的，还是他捣鬼了？」
  她截的那条 100 分复查消息，`复查：上次 72 → 本次 100（+28）` 之后直接接
  `规模`，中间没有「上轮问题：27 条 → 已修复 27／…」。

  这行不是模型写的，是审核脚本按报告结尾的核对行算出来的。那份报告的核对行
  完整（27 条、27 条全部已修复），报告底部【复查机器校验】也写着「本次清单：
  27 条，正文条目 27 个（已修复 27…）」，所以审核当时推的消息不可能缺这行。

  缺的是**补发**那条：`resend` 用记录字段重建消息，而 `recheck_count` 这组数
  当时既没进记录、也没进报告头，`rebuild_wecom_text()` 干脆不传——那一行就整段
  消失。群里看到的是「别人的复查都有，他没有」，等于把一个显示缺陷摆在「他改过
  消息」的位置上。这是本案真正的伤害：缺一行显示，给人背上一个嫌疑。

本版三件事：
  1. `write_record` 把复查核对数存进记录（新记录从此可重建）；
  2. `resend_recheck_count()` 三级兜底：记录里的 → 报告正文的核对行 → 明说拿不到；
  3. 拿不到时群消息写「补发时拿不到核对数（老记录里没存，报告也不在本机）」，
     不再静默省略——静默省略就是这次的误会的来源。

覆盖 TC-RSC-01..12。离线执行，不调模型、不碰云端。
"""
import os
import sys
import tempfile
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


REVIEW_TEXT = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")

# v2.4.5 才有的实现。目标版本还没有就整卷 SKIP——不能拿新用例判旧版的红。
if not hasattr(R, "resend_recheck_count"):
    print("SKIP  目标版本还没有 v2.4.5 的补发兜底实现，本卷跳过")
    sys.exit(0)

CFG = R.load_config(None, None)

BASE = {
    "id": "5XritAFlwVpgkKREUq72vY",
    "ts": "2026-11-18 10:23:05",
    "file": "海外《未婚夫被假千金撬走后，我嫁给了所有人畏惧的男人》黄振2026116 二卡9-20集.docx",
    "user": "root",
    "flow": "国外二卡",
    "score": 100,
    "conclusion": "通过",
    "tokens": 58544, "cost_cny": 1.23, "chars": 9774,
    "episodes": 12, "elapsed": 137.3,
    "recheck": True, "prev_score": 72,
    "report_path": "C:/definitely-not-here/x.md",
    "mode": "live",
}
FULL = {"n": 27, "m": 27, "fixed": 27, "partial": 0, "unfixed": 0, "unknown": 0}


def line_of(text, kw="上轮问题"):
    return next((ln for ln in text.splitlines() if kw in ln), "")


print("\n[TC-RSC 补发消息的上轮问题行]")

# 1) 记录里存了核对数 → 原样还原
t1, _ = R.rebuild_wecom_text(CFG, {**BASE, "recheck_count": FULL})
ok("27 条 → 已修复 27" in line_of(t1),
   "TC-RSC-01 记录里存了核对数时，补发消息还原那一行")
ok("／部分修复 0／未修改 0／无法核实 0" in t1,
   "TC-RSC-02 四档数字都带上（不是只写总条数）")

# 2) 记录没有，但报告在本机 → 从结尾核对行解析
tmp = Path(tempfile.mkdtemp())
rep = tmp / "海外二卡-20261118-102522-card2.md"
rep.write_text(
    "# 国外二卡报告（复查）\n\n【复查对照】\n\n..."
    "\n\n<Mark bold>复查清单27条｜已修复20｜部分修复4｜未修改3｜无法核实0"
    "｜上次问题27条</Mark>\n", encoding="utf-8")
t2, _ = R.rebuild_wecom_text(CFG, {**BASE, "report_path": str(rep)})
ok("已修复 20／部分修复 4／未修改 3" in line_of(t2),
   "TC-RSC-03 记录没存时，从报告正文的核对行解析出来")

# 3) 两处都没有 → 明说拿不到，不许静默省略
t3, _ = R.rebuild_wecom_text(CFG, dict(BASE))
ok("上轮问题" in t3, "TC-RSC-04 拿不到时这一行仍然在（不静默消失）")
ok("拿不到核对数" in t3, "TC-RSC-05 拿不到时写明拿不到")
ok("补发" in t3, "TC-RSC-06 说明是补发造成的，不是没核对")
ok("上次 72 → 本次 100" in t3, "TC-RSC-07 分数行不受影响")

# 4) 非复查记录不许多出一行
t4, _ = R.rebuild_wecom_text(CFG, {**BASE, "recheck": False, "prev_score": None,
                                   "recheck_count": FULL})
ok("上轮问题" not in t4, "TC-RSC-08 首审记录不会被塞进「上轮问题」")
ok("复查" not in t4, "TC-RSC-09 首审记录也没有「复查」行")

# 5) 解析器边界：核对行写法宽松一点也得认
ok(R.resend_recheck_count({"recheck_count": {"n": 0}})["missing"] is True,
   "TC-RSC-10 核对数为 0 视为没有，退回下一级兜底")
rep2 = tmp / "b.md"
rep2.write_text("复查清单 8 条｜已修复 8｜部分修复 0｜未修改 0｜无法核实 0｜上次问题 8 条",
                encoding="utf-8")
ok(R.resend_recheck_count({}, str(rep2)).get("n") == 8,
   "TC-RSC-11 带空格的核对行也认")
ok(R.resend_recheck_count({}, str(tmp / "nope.md")).get("missing") is True,
   "TC-RSC-12 报告文件不存在时不抛异常，返回 missing")

# 6) 记录侧：新记录必须把这组数存下来（源码级断言，免得又是「忘了传」）
ok('"recheck_count": ((ver or {}).get("count") or None) if recheck else None' in REVIEW_TEXT,
   "TC-RSC-13 write_record 把核对数写进记录 JSON")

print(f"\n结果：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
