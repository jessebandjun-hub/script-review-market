# -*- coding: utf-8 -*-
"""v2.1.12 回归：演练（--mock）不惊动群。

覆盖 TC-SYN-24 ~ TC-SYN-28（见 docs/测试用例-*.md 的 SYN 域）。

**全程不出网**：`push_wecom` 整个被桩替换，只验证「該不该推、@ 不 @、推什么」。
这一点是写这份用例时踩出来的教训——策略包会把真实群 webhook 写进工作区
`wecom.json`，其优先级高于环境变量，所以「起个本地假服务器 + 改环境变量」
根本拦不住 push，跑一次就真往群里发一条。桩掉函数才是唯一干净的边界。
"""
import io
import contextlib
import json
import os
import sys
import tempfile
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
import review as R
import flows

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


tmp = Path(tempfile.mkdtemp(prefix="sr-2112-"))
ws = tmp / "ws"
ws.mkdir()
# 材料要过「太短」体检（阈值 1500 字），走真路径不靠 --force
script = tmp / "演练稿.txt"
script.write_text(
    "选题申报：都市悬疑。\n一句话：离婚当天，她收到自己十年后的遗书。\n\n"
    + "人物与梗概占位正文，用于验证演练链路是否完整。" * 200,
    encoding="utf-8")

# ── 出网闸：任何真实推送都直接判失败，别让测试自己制造事故 ──────────────
SENT = []


def fake_push(cfg, content, at_all=False):
    SENT.append({"content": content, "at_all": at_all})
    return True, "ok"


R.push_wecom = fake_push


def run_mock(*extra):
    """在进程内跑一次真 CLI（走 main 的完整解析与分支），只桩掉推送。"""
    argv = ["review.py", "audit", "--flow", "1", "--script", str(script),
            "--mock", "--workspace", str(ws), "--tester", "测试"] + list(extra)
    buf = io.StringIO()
    old = sys.argv
    sys.argv = argv
    code = 0
    try:
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            try:
                R.main()
            except SystemExit as e:
                code = int(e.code or 0)
    finally:
        sys.argv = old
    return code, buf.getvalue()


# ── 1. 决策层：@ 的判定 ────────────────────────────────────────────────
print("== 1. TC-SYN-25 决策层：演练永不 @，正式未过线仍 @ ==")
ok(R.wecom_should_at_all(0, 90, mock=True) is False,
   "演练 0 分不 @（这次的 bug 就出在这里）")
ok(R.wecom_should_at_all(None, 90, mock=True) is False, "演练未评分不 @")
ok(R.wecom_should_at_all(0, 90, mock=False) is True, "正式 0 分照旧 @")
ok(R.wecom_should_at_all(None, 90, mock=False) is True, "正式未评分照旧 @")
ok(R.wecom_should_at_all(95, 90, mock=False) is False, "正式过线不 @（行为没被改坏）")
ok(R.wecom_should_at_all(90, 90, mock=False) is False, "正好压线不 @（>= 通过线）")

# ── 2. 演练默认不推 ───────────────────────────────────────────────────
print("\n== 2. TC-SYN-24 演练默认不推群 ==")
SENT.clear()
rc, out = run_mock()
ok(rc == 0, "演练正常结束、退出码 0（缺评分块也不算结构不合格）", f"rc={rc} {out[-300:]}")
ok(len(SENT) == 0, "push_wecom 一次都没被调用", len(SENT))
ok("演练模式，本次不推送" in out, "输出里明确说不推送")
ok("演练消息预览（未发送）" in out, "本地打印预览，方便核对渲染")
ok("--push-mock" in out, "告诉使用者真有需要怎么验 webhook")
ok(not (ws / "wecom_outbox").is_dir() or not any((ws / "wecom_outbox").glob("*")),
   "也没往待发箱里塞（演练消息不该在下次审核时偷偷补发）")

# ── 3. --push-mock 才推，且永不 @ ─────────────────────────────────────
print("\n== 3. TC-SYN-25/26 --push-mock 推、但不 @、不露 0 分 ==")
SENT.clear()
rc, out = run_mock("--push-mock", "--force")
ok(rc == 0, "演练 + --push-mock 正常结束", rc)
ok(len(SENT) == 1, "显式 --push-mock 才推，且只推一条", len(SENT))
sent = SENT[0] if SENT else {}
content = sent.get("content") or ""
ok(sent.get("at_all") is False, "at_all=False（0 分也绝不惊动全组）", sent.get("at_all"))
ok("（演练 · 非真实成绩）" in content, "标题带演练标记，扫一眼就不是成绩")
ok("**得分**：<font color=\"comment\">演练</font>" in content,
   "得分行显示「演练」，不显示假的 0 分", content[:400])
ok("0</font> / 100" not in content, "任何位置都不出现「0 / 100」")
ok("> 模拟模式（--mock）" not in content, "旧的底部提示已并入得分行，不再重复")

# ── 4. 正式消息没被改坏 ────────────────────────────────────────────────
print("\n== 4. TC-SYN-27 正式推送照旧露数字分 ==")
flow = flows.by_name("海外选题")
live = R.wecom_summary(flow, "某剧.txt", 50, "未通过", None, [],
                       tester="测试", stats={"mode": "live", "chars": 1200}, key="")
ok("50</font> / 100" in live, "正式消息得分行仍是数字分")
ok("演练" not in live, "正式消息里不出现演练字样")
ok(R.wecom_should_at_all(50, flow.get("pass_score") or 90) is True,
   "正式 50 分仍会 @（@ 的原始用途没丢）")

# ── 5. 演练不产生可上报痕迹 ────────────────────────────────────────────
print("\n== 5. TC-SYN-28 演练记录不进上报队列 ==")
recs = sorted((ws / "records").glob("*.json"))
modes = []
for f in recs:
    try:
        d = json.loads(f.read_text(encoding="utf-8"))
    except Exception:  # noqa: BLE001
        continue
    if "ts" in d and "id" in d:      # records/settings.json 之类不是记录
        modes.append(d.get("mode"))
ok(bool(modes), "演练会留本地记录（便于事后查链路）", len(modes))
ok(all(m == "mock" for m in modes), "记录全部标 mode=mock", modes)
ok(not any(m == "live" for m in modes),
   "push_pending 只收 mode==live —— 这些记录不会自动进资料库")

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(0 if FAIL == 0 else 1)
