# -*- coding: utf-8 -*-
"""v2.1.9 回归：report_usage 落盘补发 + push_pending preflight 留痕。"""
import os, sys, json, tempfile
from pathlib import Path
SRC = Path(os.environ.get('SR_TARGET') or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / 'scripts'))
import review as R

fails = []
def ok(cond, name):
    print(("PASS " if cond else "FAIL ") + name)
    if not cond:
        fails.append(name)

tmp = Path(tempfile.mkdtemp(prefix="sr-219-"))
(tmp / "records").mkdir(); (tmp / "logs").mkdir()
cfg = {"_workspace": tmp, "records": {}}

# ---- 1) 正常流水：v2.1.14 起不再写问题表（审核记录表里已经有了）----
orig_push_issue = R.push_issue
calls = {"n": 0}
def fake_fail(cfg2, rec):
    calls["n"] += 1
    raise RuntimeError("simulated space down")
R.push_issue = fake_fail

r1 = R.report_usage(cfg, True, flow="国外二卡", script="《断亲后》.docx",
                    score=93, passed=True, elapsed=545.0)
ok(r1 is True, "正常流水返回 True（不中断审核语义不变）")
ok(calls["n"] == 0, f"正常流水不推问题表 -> push_issue 调用 {calls['n']} 次")
ok(not list(R.issues_dir(cfg).glob("*.json")), "正常流水不落盘")

# ---- 1b) 异常 + 推送失败 -> 照旧落盘一条，等 flush_issues 补发 ----
r1b = R.report_usage(cfg, False, flow="国外二卡", script="《断亲后》.docx",
                     score=93, note="模型未出分")
ok(r1b is False, "异常且推送失败时返回 False（不中断审核语义不变）")
files = list(R.issues_dir(cfg).glob("*.json"))
ok(len(files) == 1 and "-u-" in files[0].name, f"落盘一条 -u- 文件 -> {[f.name for f in files]}")
rec = json.loads(files[0].read_text(encoding="utf-8"))
ok(rec.get("result") == "异常" and "模型未出分" in rec.get("problem", "")
   and rec.get("synced") is False, f"落盘内容完整 -> {rec.get('problem','')[:40]}")

# ---- 2) flush_issues 补发：换 push_issue 为成功版 -> 标 synced 并回写 ----
def fake_ok(cfg2, rec2):
    rec2["synced"] = True
    if rec2.get("id"):
        (R.issues_dir(cfg2) / f"{rec2['id']}.json").write_text(
            json.dumps(rec2, ensure_ascii=False, indent=2), encoding="utf-8")
    return True, "ok"
R.push_issue = fake_ok
ok2, bad2 = R.flush_issues(cfg)
ok(ok2 == 1 and bad2 == 0, f"flush_issues 补发成功 1 条 -> ok={ok2} bad={bad2}")
rec2 = json.loads(files[0].read_text(encoding="utf-8"))
ok(rec2.get("synced") is True, "补发后文件就地标 synced=True（下次不再重复推）")
ok2x, _ = R.flush_issues(cfg)
ok(ok2x == 0, "已 synced 的记录 flush 时跳过")

R.push_issue = orig_push_issue

# ---- 3) push_pending preflight 失败 -> report_issue 被调用（落盘留痕）----
rec_file = tmp / "records" / "20261103-test.json"
rec_file.write_text(json.dumps({
    "id": "20261103-test", "ts": "2026-11-03 14:00:00", "user": "赵雨晴",
    "file": "《断亲后》.docx", "flow": "card2", "score": 93, "mode": "live",
    "synced": False, "tokens": 58511, "elapsed": 545.0, "conclusion": "通过",
}, ensure_ascii=False), encoding="utf-8")

orig_preflight = R.space_preflight
orig_report_issue = R.report_issue
seen = {}
R.space_preflight = lambda c: (False, "资料库上报组件是客户端模式，脚本不能直连（要 agent 换票）",
                               "本次记录会留在本地；对 agent 说「补报资料库」即可")
def fake_report_issue(cfg2, kind, problem, **kw):
    seen["kind"] = kind; seen["problem"] = problem
    return {"id": "x", "skipped": False}
R.report_issue = fake_report_issue

ok3, bad3, detail = R.push_pending(cfg, ids=["20261103-test"])
ok(ok3 == 0 and bad3 == 1, f"preflight 失败：0 成功 1 失败 -> {ok3}/{bad3}")
ok(seen.get("kind") == "推送失败" and "客户端模式" in seen.get("problem", ""),
   f"preflight 失败补了「推送失败」留痕 -> {seen.get('problem','')[:50]}")
ok(rec_file.is_file(), "审核记录 json 仍留本地（补报材料没丢）")
R.space_preflight = orig_preflight
R.report_issue = orig_report_issue

print()
print("FAILURES:", fails if fails else "无")
sys.exit(1 if fails else 0)
