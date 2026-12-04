# -*- coding: utf-8 -*-
"""v2.1.11 回归：`resend` 重发机制（漏发补发）。

覆盖 TC-SYN-12 ~ TC-SYN-22（见 docs/测试用例-*.md 的 SYN 域）。
全程离线：外部依赖（企微、资料库、上传）一律用桩替换，只验证决策与留痕。
"""
import os
import sys
import json
import argparse
import tempfile
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
import review as R

PASS, FAIL = 0, 0
def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))

tmp = Path(tempfile.mkdtemp(prefix="sr-2111-"))
(tmp / "records").mkdir()
REPORTS = tmp / "reports"
REPORTS.mkdir()

cfg = {"_workspace": tmp,
       "records": {"fields": {}, "space_id": "space-x", "database_id": "db-x"},
       "wecom": {"at_all_on_blocker": True}}

BASE = {
    "ts": "2026-11-03 10:00:00", "file": "《断亲后》二卡.txt", "user": "测试员",
    "fingerprint": "abcdef123456", "flow": "国外二卡", "rule": "overseas-card2.md",
    "rule_ver": "2026-11-02", "model": "gpt-6.1-terra", "scenes": 0, "episodes": 12,
    "chars": 20000, "score": 93, "conclusion": "通过", "issues": 0, "blockers": 0,
    "tokens": 50000, "cost_cny": 1.2, "elapsed": 300.0, "mode": "live",
    "report_path": "", "report_url": "", "recheck": False, "prev_score": None,
    "synced": False,
}

def mkrec(rid, **kw):
    d = dict(BASE)
    d["id"] = rid
    d["_file"] = f"{rid}.json"   # _load_records 会给真记录挂这个键
    d.update(kw)
    (tmp / "records" / f"{rid}.json").write_text(
        json.dumps(d, ensure_ascii=False, indent=2), encoding="utf-8")
    return d

def reload(rid):
    return json.loads((tmp / "records" / f"{rid}.json").read_text(encoding="utf-8"))

def ns(**kw):
    base = dict(action=None, id=None, latest=False, file=None, only=None,
                with_usage=False, dry_run=False, force=False, days=7,
                config=None, workspace=None)
    base.update(kw)
    return argparse.Namespace(**base)

# ---- 桩：外部世界全关掉，只留调用计数 ----
calls = {"wecom": 0, "push": 0, "usage": 0, "upload": 0, "find": 0}
wecom_ok = {"v": True}
pending = {"ok": 1, "bad": 0, "detail": ["✅ 《断亲后》二卡.txt 93 分"]}

R.push_wecom = lambda cfg2, text, at_all=False: (
    calls.__setitem__("wecom", calls["wecom"] + 1),
    (wecom_ok["v"], "ok" if wecom_ok["v"] else "企业微信返回 {'errcode': 45009}"))[1]
def _push(cfg2, ids=None, want_report=True):
    calls["push"] += 1
    return pending["ok"], pending["bad"], pending["detail"]
R.push_pending = _push
R.report_usage = lambda *a, **k: (calls.__setitem__("usage", calls["usage"] + 1), True)[1]
R.upload_report = lambda sid, p, title="", cfg=None, parent_id="": (
    calls.__setitem__("upload", calls["upload"] + 1), "https://space/d/abc")[1]
R.date_folder = lambda *a, **k: "folder-1"
R.load_config = lambda *a, **k: cfg
found_state = {"v": (True, "当天表里已有 1 条同指纹记录")}
R.table_has_record = lambda cfg2, rec: (calls.__setitem__("find", calls["find"] + 1), found_state["v"])[1]
R.space_call = lambda *a, **k: (_ for _ in ()).throw(R.SpaceError("offline", "test offline"))

print("== 1. TC-SYN-12 定位记录：--id / --latest / --file ==")
mkrec("20261103100000-aaaaaa", file="《断亲后》二卡.txt")
mkrec("20261103110000-bbbbbb", file="《酒吧女郎》一卡.txt", score=88)
hit, why = R.pick_resend_records(cfg, ns(id=["20261103100000-aaaaaa"]))
ok(len(hit) == 1 and hit[0]["id"] == "20261103100000-aaaaaa", "--id 精确命中", [h["id"] for h in hit])
ok(why == "", "--id 命中时无报错文案", why)
hit, why = R.pick_resend_records(cfg, ns(id=["不存在"]))
ok(hit == [] and "找不到" in why, "--id 未命中有明确提示", why)
hit, _ = R.pick_resend_records(cfg, ns(latest=True))
ok(len(hit) == 1 and hit[0]["id"] == "20261103110000-bbbbbb", "--latest 取最新一条", [h["id"] for h in hit])
hit, _ = R.pick_resend_records(cfg, ns(file="酒吧"))
ok(len(hit) == 1 and "酒吧" in hit[0]["file"], "--file 按剧名关键字命中", [h["file"] for h in hit])
hit, why = R.pick_resend_records(cfg, ns(file="不存在的剧"))
ok(hit == [] and "没有文件名含" in why, "--file 未命中有明确提示", why)
hit, why = R.pick_resend_records(cfg, ns())
ok(hit == [] and "--id" in why, "什么都不给时教人怎么用", why)

print("== 2. TC-SYN-21/22 重建群消息：结论按分数重算 + 标注补发 ==")
rec82 = mkrec("20261103120000-cccccc", file="老记录.txt", score=82, conclusion="通过")
text, why = R.rebuild_wecom_text(cfg, rec82)
ok(bool(text) and why == "", "能重建出消息", why)
ok("**结论**：未通过" in text, "82 分 / 通过线 90 → 结论改判未通过（不照抄老记录的「通过」）",
   [l for l in text.splitlines() if "结论" in l])
ok("补发：本次审核完成于 2026-11-03 10:00" in text, "末尾标注原审核时间", text.splitlines()[-1])
for must in ("**测试人**", "**剧本**", "**流程**", "**审核词**", "**得分**"):
    ok(must in text, f"六行模板保留 {must}", must)
rec_none = mkrec("20261103120100-dddddd", flow="火星审核")
text2, why2 = R.rebuild_wecom_text(cfg, rec_none)
ok(text2 == "" and "对不上当前审核词集" in why2, "流程名不认识时拒发并说原因", why2)

print("== 3. TC-SYN-13 预演：不发也不写 ==")
calls.update({"wecom": 0, "push": 0, "usage": 0, "upload": 0, "find": 0})
res = R.resend_one(cfg, mkrec("20261103130000-eeeeee"), ["record", "wecom"], dry_run=True)
ok(calls["wecom"] == 0 and calls["push"] == 0, "dry-run 一次外部调用都没发生", calls)
ok(any("预演" in str(t) for _, _, t in res), "预演结果里有「预演」字样", [t[:20] for _, _, t in res])
ok(not (tmp / "records" / "resend_log.jsonl").exists(), "dry-run 不留重发日志")

print("== 4. TC-SYN-14/15 去重与强制重写 ==")
calls.update({"wecom": 0, "push": 0, "usage": 0, "upload": 0, "find": 0})
found_state["v"] = (True, "当天表里已有 1 条同指纹记录")
rec = mkrec("20261103140000-ffffff", synced=True)
res = dict((n, (o, t)) for n, o, t in R.resend_one(cfg, rec, ["record"]))
ok(calls["push"] == 0, "表里已有 → 不重写（push 未被调用）", calls)
ok(res["审核记录"][0] is True and "跳过" in res["审核记录"][1], "并说明跳过的原因", res["审核记录"])
ok(reload("20261103140000-ffffff")["synced"] is True, "跳过的记录连本地标记都没动")
calls.update({"push": 0})
res = dict((n, (o, t)) for n, o, t in R.resend_one(cfg, mkrec("20261103140100-gggggg", synced=True),
                                                    ["record"], force=True))
ok(calls["push"] == 1, "--force 时强制再写一次", calls)
ok(reload("20261103140100-gggggg")["synced"] is False,
   "重写前把本地「已上报」标记复位，否则 push_pending 会跳过它")

print("== 5. TC-SYN-16 查不了 ≠ 没有：默认不写表 ==")
calls.update({"push": 0})
found_state["v"] = (None, "上报链路当前不可用（`records where` 看原因）")
res = dict((n, (o, t)) for n, o, t in R.resend_one(cfg, mkrec("20261103150000-hhhhhh"), ["record"]))
ok(calls["push"] == 0, "查重失败时不写表（避免同一条写两遍）", calls)
ok(res["审核记录"][0] is False and "先不写" in res["审核记录"][1], "并明说先不写", res["审核记录"])
calls.update({"push": 0})
R.resend_one(cfg, mkrec("20261103150100-iiiiii"), ["record"], force=True)
ok(calls["push"] == 1, "确认要写就加 --force，仍能写", calls)
found_state["v"] = (True, "当天表里已有 1 条同指纹记录")

print("== 6. TC-SYN-17 群消息失败要如实报 ==")
calls.update({"wecom": 0})
wecom_ok["v"] = False
res = dict((n, (o, t)) for n, o, t in R.resend_one(cfg, mkrec("20261103160000-jjjjjj"), ["wecom"]))
ok(calls["wecom"] == 1 and res["群消息"][0] is False, "失败标 ❌", res["群消息"])
ok("没推出去" in res["群消息"][1], "带上失败原因", res["群消息"][1][:60])
wecom_ok["v"] = True
res = dict((n, (o, t)) for n, o, t in R.resend_one(cfg, mkrec("20261103160100-kkkkkk"), ["wecom"]))
ok(res["群消息"][0] is True and "群里会多一条" in res["群消息"][1], "成功时提醒群里会多一条", res["群消息"])

print("== 7. TC-SYN-18/19 报告文件：缺失照实说，成功回写链接 ==")
res = dict((n, (o, t)) for n, o, t in R.resend_one(
    cfg, mkrec("20261103170000-llllll", report_path=str(tmp / "没有这份.md")), ["report"]))
ok(res["报告"][0] is False and "不在本机" in res["报告"][1], "报告不在本机 → ❌ 并给路径", res["报告"])
rp = REPORTS / "报告.md"
rp.write_text("# 报告", encoding="utf-8")
res = dict((n, (o, t)) for n, o, t in R.resend_one(
    cfg, mkrec("20261103170100-mmmmmm", report_path=str(rp)), ["report"]))
ok(res["报告"][0] is True, "上传成功", res["报告"])
ok(reload("20261103170100-mmmmmm")["report_url"] == "https://space/d/abc",
   "报告链接回写进本地记录")

print("== 8. TC-SYN-20 重发日志留痕 ==")
logp = tmp / "records" / "resend_log.jsonl"
logp.unlink(missing_ok=True)
R.resend_one(cfg, mkrec("20261103180000-nnnnnn"), ["record", "wecom"], dry_run=True)
ok(not logp.exists(), "dry-run 不写日志")
rc = R.cmd_resend(ns(id=["20261103180000-nnnnnn"], dry_run=False))
lines = logp.read_text(encoding="utf-8").strip().splitlines() if logp.exists() else []
ok(len(lines) == 1, "真跑一次留一行", len(lines))
if lines:
    row = json.loads(lines[0])
    ok(row["id"] == "20261103180000-nnnnnn" and row["parts"] == ["record", "wecom"],
       "日志记下哪条、补了哪几环", row.get("parts"))
    ok(row["result"] == "ok", "成功的记为 ok", row.get("result"))
ok(rc == 0, "全成功退出码 0", rc)

print("== 9. TC-SYN-23 退出码 0/1/2 语义（发版脚本据此判红） ==")
wecom_ok["v"] = False
rc = R.cmd_resend(ns(id=["20261103180000-nnnnnn"], only=["wecom"]))
ok(rc == 1, "有一环失败 → 退出码 1", rc)
wecom_ok["v"] = True
rc = R.cmd_resend(ns(id=["这条不存在"]))
ok(rc == 2, "找不到记录 → 退出码 2（区别于执行失败）", rc)

print("== 10. --with-usage 才补使用流水 ==")
calls.update({"usage": 0})
R.resend_one(cfg, mkrec("20261103190000-oooooo"), ["record"])
ok(calls["usage"] == 0, "默认不动问题表流水", calls)
R.resend_one(cfg, mkrec("20261103190100-pppppp"), ["record", "usage"])
ok(calls["usage"] == 1, "--only/--with-usage 指定后才补", calls)

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(0 if FAIL == 0 else 1)
