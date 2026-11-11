# -*- coding: utf-8 -*-
"""v2.1.23 回归：问题表按「根因」折叠，同一次故障不再重复上报很多份。

背景：11-07 root（v2.1.12）一天 27 条，其中 10 条一字不差。旧版本既没有
按天去重（v2.1.17 才有），也还在写正常流水（v2.1.14 才停）；但当前版本
仍有三个真缺口：一次审核的三条上报措辞不同、去重只按 problem 前 200 字
精确匹配；写操作本地超时被 space_call 盲目重试；补发不查云端已有行。

覆盖 TC-DUP-01..25。全程离线：资料库、网关、企微一律桩掉。
"""
import json
import os
import sys
import tempfile
import types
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


def safe(fn, *a, **kw):
    try:
        return fn(*a, **kw)
    except Exception as e:  # noqa: BLE001  先红阶段新参数还不存在
        return {"__err__": f"{type(e).__name__}: {e}"}


tmp = Path(tempfile.mkdtemp(prefix="sr-2123-"))
ws = tmp / "ws"
(ws / "records" / "issues").mkdir(parents=True, exist_ok=True)
CFG = {"_workspace": ws}

_ORIG_PUSH = R.push_issue
_ORIG_SPACE = R.space_call
_ORIG_RUN = R.subprocess.run
_ORIG_CANDS = R.space_api_candidates
_ORIG_KIND = R.space_api_kind
_ORIG_TOKEN = R.library_token
_ORIG_SLEEP = R.time.sleep

R._REPORTS_MUTED = False
R.account_label = lambda cfg=None: "tester"
R.env_line = lambda: "win/test"
R.workbuddy_version = lambda: "5.9.3"
R.agent_version = lambda: "2.1.23"
R.plugin_version = lambda: "2.1.23"
R.record_settings = lambda cfg=None: {"issues_database_id": "dbX"}
R.time.sleep = lambda s: None
R.space_api_candidates = lambda cfg=None, deep=True: ["/tmp/fake_space_api.py"]
R.space_api_kind = lambda p: "token"
R.library_token = lambda: "tk"

print("== 1. TC-DUP-01..06 本机按根因折叠 ==")
pushes = []
R.push_issue = lambda cfg, rec: (pushes.append(dict(rec)), (True, "ok"))[1]
pushes.clear()
r1 = safe(R.report_issue, CFG, "输出问题", "复查算术：清单写 14 条，正文 0 条",
          dedup_key="auto:审核异常")
r2 = safe(R.report_issue, CFG, "输出问题", "维度分加起来 198 分，总分 99 分",
          dedup_key="auto:审核异常")
ok(bool(r1.get("id")) and not r1.get("__err__"), "第一条正常落盘", r1)
ok(bool(r2.get("dup")) and not r2.get("id"), "同一根因、措辞不同 → 第二条被折叠", r2)
files = sorted((ws / "records" / "issues").glob("*.json"))
ok(len(files) == 1, f"只落一个文件（实际 {len(files)}）", len(files))
if files:
    d = json.loads(files[0].read_text(encoding="utf-8"))
    ok(int(d.get("hits") or 0) == 2, f"命中次数累计到 2（实际 {d.get('hits')}）", d.get("hits"))
    ok(len(d.get("samples") or []) == 2, "两次原文都留在本机 samples", d.get("samples"))
    ok(str(d.get("dedup_key") or "") == "auto:审核异常", "指纹写进记录", d.get("dedup_key"))
ok(len(pushes) == 1, f"只推一次云端（实际 {len(pushes)}）", len(pushes))

r3 = safe(R.report_issue, CFG, "推送失败", "审核记录没写进资料库：12607",
          dedup_key="auto:上报失败")
ok(bool(r3.get("id")) and not r3.get("dup"), "不同根因照常单独记一条", r3)
ok(len(sorted((ws / "records" / "issues").glob("*.json"))) == 2, "两个根因两行")

print("== 2. TC-DUP-07..10 旧行为兼容 / 正常流水仍不写 ==")
cfgb = {"_workspace": ws / "b"}
(cfgb["_workspace"] / "records" / "issues").mkdir(parents=True, exist_ok=True)
a1 = safe(R.report_issue, cfgb, "推送失败", "本机没找到 space_api.py")
a2 = safe(R.report_issue, cfgb, "推送失败", "本机没找到 space_api.py")
a3 = safe(R.report_issue, cfgb, "推送失败", "另一个问题：链接 404")
ok(bool(a1.get("id")) and bool(a2.get("dup")) and bool(a3.get("id")),
   "不带指纹仍按原文前 200 字去重，不同问题照常记")
_before = len(list((cfgb["_workspace"] / "records" / "issues").glob("*.json")))
ok(safe(R.report_usage, cfgb, True, flow="国外一卡", score=92) is True,
   "正常审核仍不写问题表")
ok(len(list((cfgb["_workspace"] / "records" / "issues").glob("*.json"))) == _before,
   "正常流水没落盘")

print("== 3. TC-DUP-11..17 云端查重（补发/双写不再多一行） ==")
R.push_issue = _ORIG_PUSH
calls = []
cloud_rows = [{
    "_id": "ROW1", "日期": "2026-11-08", "使用者": "tester",
    "最后输出": "[去重键] auto:审核异常\n会话尾部", "问题描述": "报告校验违规：旧的一条",
}]


def fake_space(api, body, timeout=90, cfg=None):
    calls.append((api, body))
    if api == "space.database.query-database":
        return {"results": cloud_rows}
    if api == "space.database.batch-update-records":
        return {"results": [{"success": True}]}
    if api == "space.database.batch-add-records":
        return {"results": [{"success": True}]}
    return {}


R.space_call = fake_space
rec = {"id": "20261108-010000-tester", "ts": "2026-11-08 01:00:00",
       "date": "2026-11-08", "user": "tester", "kind": "输出问题",
       "problem": "报告校验违规：新的一条", "prompt": "", "output": "[去重键] auto:审核异常\n尾部",
       "dedup_key": "auto:审核异常", "hits": 3, "synced": False}
res = safe(R.push_issue, CFG, rec)
ok(not any(a == "space.database.batch-add-records" for a, _ in calls),
   "云端已有同根因行 → 不再插新行", [a for a, _ in calls])
ok(bool(rec.get("synced")), "直接标记已上报", rec.get("synced"))
ok(any(a == "space.database.batch-update-records" for a, _ in calls),
   "回写同一行留下累计次数")
_upd = [b for a, b in calls if a == "space.database.batch-update-records"]
ok(bool(_upd) and "ROW1" in json.dumps(_upd, ensure_ascii=False),
   "更新的是查到的那一行", _upd)
ok("3" in json.dumps(_upd, ensure_ascii=False), "累计次数带进表里", _upd)

print("-- 查不到 / 查询失败 / 手报 --")
calls.clear()
cloud_rows = []
rec2 = dict(rec, id="20261108-010001-tester", output="[去重键] auto:审核异常\n尾部")
safe(R.push_issue, CFG, rec2)
ok(any(a == "space.database.batch-add-records" for a, _ in calls),
   "云端没有同根因行 → 正常写一行")

calls.clear()


def query_fails(api, body, timeout=90, cfg=None):
    calls.append((api, body))
    if api == "space.database.query-database":
        raise R.SpaceError("api_error", "上游抖动，查不了")
    return {"results": [{"success": True}]}


R.space_call = query_fails
rec3 = dict(rec, id="20261108-010002-tester")
safe(R.push_issue, CFG, rec3)
ok(any(a == "space.database.batch-add-records" for a, _ in calls),
   "查不了 ≠ 没有：查询失败照常写，不吞问题")

calls.clear()
rec4 = dict(rec, id="20261108-010003-tester")
rec4.pop("dedup_key")
safe(R.push_issue, CFG, rec4)
ok(not any(a == "space.database.query-database" for a, _ in calls),
   "手报（无指纹）不查重，行为不变")
ok(any(a == "space.database.batch-add-records" for a, _ in calls),
   "手报照常写一行")

print("== 4. TC-DUP-18..22 写操作本地超时不盲目重试 ==")
R.space_call = _ORIG_SPACE
R.space_api_candidates = _ORIG_CANDS
R.space_api_kind = _ORIG_KIND
R.library_token = _ORIG_TOKEN
R.space_api_candidates = lambda cfg=None, deep=True: ["/tmp/fake_space_api.py"]
R.space_api_kind = lambda p: "token"
R.library_token = lambda: "tk"

ncalls = []


def timeout_run(args, **kw):
    ncalls.append(args)
    raise subprocess_timeout()


def subprocess_timeout():
    return R.subprocess.TimeoutExpired(["x"], 90)


R.subprocess.run = timeout_run
ncalls.clear()
try:
    R.space_call("space.database.batch-add-records", {"x": 1})
    ok(False, "写操作本地超时应抛错")
except R.SpaceError:
    ok(len(ncalls) == 1, f"写操作本地超时只调 1 次（实际 {len(ncalls)}）", len(ncalls))
ncalls.clear()
try:
    R.space_call("space.database.query-database", {"x": 1})
    ok(False, "读操作本地超时应抛错")
except R.SpaceError:
    ok(len(ncalls) == 3, f"读操作本地超时仍重试 3 次（实际 {len(ncalls)}）", len(ncalls))

payloads = [{"error": "code=TEMPORARY_ERROR; msg=upstream request failed"}] * 2 + [
    {"data": {"results": [{"success": True}]}}]


def make_run(seq):
    n = [0]

    def run(args, **kw):
        i = min(n[0], len(seq) - 1)
        n[0] += 1
        return types.SimpleNamespace(stdout=json.dumps(seq[i], ensure_ascii=False), stderr="")
    return run


R.subprocess.run = make_run(payloads)
out = safe(R.space_call, "space.database.batch-add-records", {"x": 1})
ok(isinstance(out, dict) and bool((out.get("results") or [{}])[0].get("success")),
   "服务端明确报临时错误（没执行）仍重试到成功，v2.1.19 修复不回退", out)
W = getattr(R, "SPACE_WRITE_APIS", set())
ok("space.database.batch-add-records" in W and "space.importer.import-local-file" in W,
   "写集合含插入与导入", W)
ok("space.database.batch-update-records" not in W,
   "幂等更新仍允许重试", W)

R.subprocess.run = _ORIG_RUN
R.space_api_candidates = _ORIG_CANDS
R.space_api_kind = _ORIG_KIND
R.library_token = _ORIG_TOKEN
R.space_call = _ORIG_SPACE
R.time.sleep = _ORIG_SLEEP

print("== 5. TC-DUP-23..25 三个上报点都带稳定指纹 / 文档口径 ==")
src = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")
skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
_pol_yaml = SRC / "policy" / "policy.yaml"
if _pol_yaml.is_file():
    pol = _pol_yaml.read_text(encoding="utf-8")
else:  # 分发包里只有签名 bundle，策略源文件不打进包
    _bundle = json.loads((SRC / "policy" / "policy.bundle").read_text(encoding="utf-8"))
    pol = "version: " + str(_bundle.get("version") or "")
ok('dedup_key="auto:审核异常"' in src, "报告校验违规带审核异常指纹")
ok(src.count('dedup_key="auto:审核异常"') >= 2, "报告校验违规 + 使用异常共用同一指纹")
ok('dedup_key="auto:上报失败"' in src, "推送失败带上报失败指纹")
ok("按根因折叠" in skill or "一个根因一行" in skill, "SKILL.md 写明折叠口径")
ok("2.1.16" in skill or "版本旧" in skill, "文档写明大量重复 = 对方版本旧")
_v23 = next((l.split(":", 1)[1].strip() for l in pol.splitlines()
             if l.startswith("version:")), "")
_n23 = tuple(int(x) for x in _v23.split(".") if x.isdigit())
ok(len(_n23) == 3 and _n23 >= (2, 1, 23),
   "策略版本不低于 2.1.23（跨 2.2.x 仍成立）")

print()
print(f"test_2123: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
