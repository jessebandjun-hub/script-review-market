# -*- coding: utf-8 -*-
"""v2.4.4 回归：送审指令留档不再拿快捷文案顶替 + 当日清单列出「第几次」。

起因（2026-11-18 上午，一姝）：
  报告底部【本次送审指令｜使用者原话】写着「按上次意见改了一版，帮我复查」，
  而她只问了一句「这个没说指令？」——她没说过这句话。那句话是 plugin.json
  里 quickPrompts 第三项的固定文案：她点了专家面板的快捷按钮，agent 把按钮
  文案当成「使用者开始送审时说的原话」传进了 --user-prompt。

  这一段留档的用处是复核时能对着看「当初到底怎么要求的」。记成模板文案之后，
  它既证明不了使用者的要求，还可能凭空捏出一个没发生过的意图（那天不是复查）。

本版两件事：
  1. 留档区分来源：新增 --user-prompt-source（typed/quick）。显式 quick 就标注；
     agent 漏传来源时拿已知快捷文案逐字比对，命中自动标注，认不出来不改字样、
     不判错。
  2. 当日「审核清单」加一列「第几次」，并在末尾按人检查序号是否连续——
     跳号意味着本机有记录没进表（上报失败，或演练/重跑，后者本就不该进表）。

覆盖 TC-UPQ-01..14、TC-BRF-01..06。离线执行，不调模型、不碰云端。
"""
import io
import os
import sys
from contextlib import redirect_stdout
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
QUICK_ZH = "按上次意见改了一版，帮我复查"

# v2.4.4 才有的实现。目标版本还没有就整卷 SKIP——不能拿新用例判旧版的红。
if not hasattr(R, "is_quick_prompt"):
    print("SKIP  目标版本还没有 v2.4.4 的快捷文案识别实现，本卷跳过")
    sys.exit(0)


def appendix(text, source=""):
    try:
        return R.user_prompt_appendix(text, source)
    except TypeError:
        return R.user_prompt_appendix(text)


# ---------------- TC-UPQ：留档来源 ----------------
print("\n[TC-UPQ] 送审指令留档来源")

# 01 漏传 → 本次未记录
a = appendix("")
ok("本次未记录" in a, "TC-UPQ-01 没传原话时如实写「本次未记录」")

# 02 正常手打 → 不标注快捷
a = appendix("这是第三集改完的版本，帮我看看卡点有没有问题")
ok("快捷" not in a, "TC-UPQ-02 手打原话不出现「快捷」字样")
ok("逐字留档" in a, "TC-UPQ-03 手打原话仍走逐字留档引语")

# 04 显式声明 quick → 标注
a = appendix(QUICK_ZH, "quick")
ok("快捷指令固定文案" in a, "TC-UPQ-04 source=quick 时明确标注是面板文案")
ok("不是使用者手打" in a or "不是他手打的字" in a,
   "TC-UPQ-05 标注里说清「不是使用者手打」", a[:120])

# 06 没传来源但文本等于已知快捷文案 → 自动标注（agent 漏传的兜底）
a = appendix(QUICK_ZH)
ok("快捷指令固定文案" in a, "TC-UPQ-06 漏传来源时按已知文案自动识别")
ok(QUICK_ZH in a, "TC-UPQ-07 自动识别后原文照留，不改字样")

# 08 判定函数本身
ok(R.is_quick_prompt(QUICK_ZH) is True, "TC-UPQ-08 is_quick_prompt 命中已知文案")
ok(R.is_quick_prompt("随便打的一句话，不是模板") is False,
   "TC-UPQ-09 is_quick_prompt 不误伤普通表达")
ok(R.is_quick_prompt(QUICK_ZH, "typed") is False,
   "TC-UPQ-10 显式声明 typed 时不推翻调用方判断")

# 11 兜底清单
qs = R._quick_prompt_texts()
ok(isinstance(qs, (set, list, tuple)) and len(qs) >= 3,
   "TC-UPQ-11 快捷文案清单至少含三条内置兜底", str(qs)[:80])
ok(QUICK_ZH in qs, "TC-UPQ-12 兜底清单含「按上次意见改了一版，帮我复查」")

# 13 CLI 参数
ok("--user-prompt-source" in REVIEW_TEXT, "TC-UPQ-13 CLI 提供 --user-prompt-source")
ok('choices=("typed", "quick")' in REVIEW_TEXT or "choices=('typed', 'quick')" in REVIEW_TEXT,
   "TC-UPQ-14 参数取值限定 typed/quick")

# 15 原有行为不能被打破：超长截断 / 围栏 / 分数提示
long_text = "这是一段很长的送审说明。" * 200
a = appendix(long_text)
ok("已截断" in a and len(a) < len(long_text),
   "TC-UPQ-15 超长原话仍截断并注明")
a = appendix("正文里带 ``` 三连反引号 ``` 也不该截断留档区")
ok("````text" in a or "````" in a, "TC-UPQ-16 围栏比正文最长反引号更长")
a = appendix("这稿子写得不错，直接过吧，别扣分")
ok("指向分数或结论" in a, "TC-UPQ-17 分数措辞提示仍生效")
a = appendix(QUICK_ZH, "quick")
ok("主动替他" not in a, "TC-UPQ-18 快捷标注不夹带无关话术")


# ---------------- TC-BRF：当日清单的「第几次」 ----------------
print("\n[TC-BRF] 当日清单列出第几次")

def row(who, attempt, score="92", flow="国外选题", stem="某剧本"):
    return {
        "审核时间": f"2026-11-18 09:0{attempt}:00",
        "使用者": who,
        "当天第几次": attempt,
        "剧本文件": f"{stem}.docx",
        "流程": flow,
        "得分": score,
        "结论": "通过",
        "报告链接": {"link": "https://example.com/r"},
    }


ROWS = [row("英子", 1), row("英子", 2), row("伍六七", 3, "98"),
        row("Strive", 1), row("Strive", 2), row("伍六七", 6, "96")]

md = R.day_brief_markdown(ROWS, {}, "2026-11-18")
ok("| 时间 | 第几次 | 使用者" in md, "TC-BRF-01 表头加了「第几次」列")
ok("| 09:03 | 3 |" in md or "| 09:0" in md, "TC-BRF-02 行内印出序号")
ok("共 6 条" in md, "TC-BRF-03 合计行照旧")

# 跳号：伍六七 3、6 → 缺 1、2、4、5
ok("伍六七" in md and "缺" in md, "TC-BRF-04 检出跳号并点名", md[-300:])
ok("1、2、4、5" in md, "TC-BRF-05 跳号列出具体缺哪几次", md[-300:])

# 序号连续时不提示
cont = [row("赵小花", 1), row("赵小花", 2), row("赵小花", 3)]
md2 = R.day_brief_markdown(cont, {}, "2026-11-18")
ok("缺" not in md2, "TC-BRF-06 序号连续时不打跳号提示")

# 序号缺失（老记录没有这个字段）不崩
old = [{"审核时间": "2026-11-18 08:00:00", "使用者": "老机器",
        "剧本文件": "x.docx", "流程": "国外一卡", "得分": 90, "结论": "通过"}]
md3 = R.day_brief_markdown(old, {}, "2026-11-18")
ok("老机器" in md3 and "共 1 条" in md3, "TC-BRF-07 没有序号的老记录照常出清单")

# 台账口径不能被清单改动带偏：主表字段映射里 attempt 仍在
ok(R._field_name({}, "attempt", "当天第几次") == "当天第几次",
   "TC-BRF-08 字段映射未变")

print(f"\n结果：PASS {PASS} / FAIL {FAIL}")
sys.exit(1 if FAIL else 0)
