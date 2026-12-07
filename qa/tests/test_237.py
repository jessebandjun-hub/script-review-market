# -*- coding: utf-8 -*-
"""v2.3.7 回归：基稿与正文是同一段内容时，审前就拦下。

起因（2026-11-16 现场，海外三卡《救赎契约》）：送审指令里三个文件依次是
「一卡 / 二卡8-20集 / 三卡21-60集」，实际传参把三卡填进了第二个 `--base`，
二卡没传。脚本按 `--base` 顺序贴标签，于是「二卡正式过审基准：第21—60集」
与待审正文完全同一范围——模型没有「二卡之后新增正文」可审，第8—20集被判
「未提供」，各维度全给满分、只在篇幅扣 1 分，出 99 分却写「修改后复审」不放行。

作者以为自己的文档坏了（原话「我发给他之前检查的还是正常的」），其实一个字
没动；错在材料角色对错了位置。这一版把这种「基稿与正文同源」在调模型之前拦下：
不花额度、不占当天次数、不出废报告。

覆盖 TC-BASE-01..14。全程离线。
"""
import os
import sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
import review as R          # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


_orig_say = R.say
OUT = []
R.say = lambda m: OUT.append(str(m))


def script(lo, hi, per=260):
    """造一份能被 _ep_spans 认出来的正文：每集 260 字、行首集标、集号递增。"""
    body = "林晚走进咖啡馆，把杯子放在桌上，窗外下着小雨。"
    out = []
    for n in range(lo, hi + 1):
        piece = (body * (per // len(body) + 1))[:per]
        out.append(f"第{n}集\n{piece}\n")
    return "\n".join(out)


print("== 1. 函数存在 ==")
fn = getattr(R, "base_scope_mismatch", None)
ok(callable(fn), "TC-BASE-01 base_scope_mismatch 已实现")

if not callable(fn):
    print(f"\n{PASS} passed, {FAIL} failed")
    sys.exit(1)

print("\n== 2. 该拦的：基稿与正文同一段 ==")
# 现场复现：正文 21—60，第二个基稿（本该是二卡 8—20）传成了 21—60
body3 = script(21, 60)
msg = fn(body3, [("一卡正文", script(1, 7)), ("二卡正文", script(21, 60))])
ok(bool(msg), "TC-BASE-02 二卡位放了三卡正文 → 拦住", msg)
ok(msg and "二卡" in msg, "TC-BASE-03 提示点名是哪个基稿出问题", msg)
ok(msg and "21" in msg and "60" in msg, "TC-BASE-04 提示带上识别出的集号范围", msg)
ok(msg and "没" in msg and ("扣" in msg or "机会" in msg),
   "TC-BASE-05 说明没调模型、没扣今天机会", msg)

# 正文 8—20（二卡流程），基稿传成 21—60：顺序倒了
body2 = script(8, 20)
ok(bool(fn(body2, [("一卡正文", script(21, 60))])),
   "TC-BASE-06 基稿跑到正文后面（倒挂）→ 拦住")

# 完本正文不是从第 1 集开始，却把其中一段当基稿
ok(bool(fn(script(21, 60), [("一卡正文", script(21, 60))])),
   "TC-BASE-07 基稿与正文完全同区间 → 拦住")

print("\n== 3. 不该拦的：正常的卡点切分 ==")
ok(fn(script(21, 60), [("一卡正文", script(1, 7)), ("二卡正文", script(8, 20))]) is None,
   "TC-BASE-08 一卡1-7 / 二卡8-20 / 正文21-60 → 放行")
ok(fn(script(8, 20), [("一卡正文", script(1, 7))]) is None,
   "TC-BASE-09 一卡1-7 / 正文8-20 → 放行")
ok(fn(script(1, 60), [("一卡正文", script(1, 7)), ("二卡正文", script(8, 20))]) is None,
   "TC-BASE-10 完本1-60 带一卡二卡（前缀重叠是合法的）→ 放行")
ok(fn(script(31, 60), [("一卡正文", script(1, 10)), ("二卡正文", script(11, 30))]) is None,
   "TC-BASE-11 卡点不规整（1-10 / 11-30 / 31-60）→ 放行")

print("\n== 4. 认不出就不判 ==")
ok(fn(script(21, 60), [("一卡正文", "没有任何集标的一段话。" * 40)]) is None,
   "TC-BASE-12 基稿认不出集标 → 不拦（宁可少说）")
ok(fn("没有任何集标的一段话。" * 40, [("一卡正文", script(1, 7))]) is None,
   "TC-BASE-13 正文认不出集标 → 不拦")

print("\n== 5. 字数下限取消与缺基稿拦截 ==")
ok(R.material_sanity("太短", R.flows_mod.FLOWS["card2"], []) is None,
   "TC-BASE-14 正文再短只要非空也不再硬拦（已取消 1500 字下限）")
ok(R.material_sanity("太短", R.flows_mod.FLOWS["card2"], ["一卡正文"]) is not None,
   "TC-BASE-14b 缺基稿仍然按原逻辑拦下")

print("\n== 6. 接到审前体检上 ==")
src = (SRC / "scripts" / "review.py").read_text(encoding="utf-8", errors="ignore")
ok("base_scope_mismatch(" in src.replace("def base_scope_mismatch(", ""),
   "TC-BASE-15 cmd_audit 里真的调了这道检查")

skill = (SRC / "SKILL.md").read_text(encoding="utf-8", errors="ignore")
ok("--base" in skill and ("顺序" in skill or "依次" in skill),
   "TC-BASE-16 SKILL.md 写明 --base 的顺序与角色")

R.say = _orig_say
print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
