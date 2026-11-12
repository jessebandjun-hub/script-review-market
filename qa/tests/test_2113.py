# -*- coding: utf-8 -*-
"""v2.1.13 回归：「上报问题」触发词 + 报告上传自愈。

覆盖 TC-ISS-01..04（issue --list / 上报留痕）、TC-UPD-01..09（上传重试、
url 兜底、失败留痕、自动补传、表行回写、56057 提示）。
全程离线：资料库 / COS / 企微一律桩掉，零出网；所有写盘只在临时目录。
"""
import os
import sys
import json
import io
import argparse
import contextlib
import tempfile
import urllib.error
from datetime import datetime, timedelta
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

tmp = Path(tempfile.mkdtemp(prefix="sr-2113-"))
(tmp / "records" / "issues").mkdir(parents=True)

cfg = {"_workspace": tmp,
       "records": {"fields": {"fingerprint": {"name": "文件指纹"},
                              "report_url": {"name": "报告链接"}},
                   "space_id": "space-x", "database_id": "db-x",
                   "apply_url": "https://fake.example/apply"},
       "wecom": {"at_all_on_blocker": True}}

# cmd_issue 内部会 load_config(args.config, args.workspace)，桩掉让所有读写都落在临时目录
R.load_config = lambda *a, **k: cfg

CALLS = []

def stub_space(handler):
    def fake(api, body, timeout=90, cfg=None):
        CALLS.append((api, body))
        # v2.1.15 起上传成功要回读正文：本脚本关心的是重试/兜底，正文一律给「有内容」
        if api == "space.workspace.get-doc-review":
            txt = "这是报告正文。" * 40
            return {"content": '<Heading id="h" level="1"> 报告 </Heading>'
                               f'<Paragraph id="p"> {txt} </Paragraph>'}
        return handler(api, body)
    R.space_call = fake

class FakeResp:
    def __init__(self, status=200):
        self.status = status
    def __enter__(self):
        return self
    def __exit__(self, *a):
        return False

def ns(**kw):
    base = dict(problem=None, prompt=None, output=None, kind="其他", list=False,
                config=None, workspace=None)
    base.update(kw)
    return argparse.Namespace(**base)

_orig = {n: getattr(R, n) for n in
         ("space_call", "push_issue", "flush_issues", "whoami",
          "account_label", "space_preflight", "flush_wecom_outbox")}

print("== 1. TC-ISS-01 issue --list：空目录 ==")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = R.cmd_issue(ns(list=True))
out = buf.getvalue()
ok(rc == 0 and "没有记录过任何问题" in out, "空目录给出明确提示", out[:120])

print("== 2. TC-ISS-02 issue --list：列出已落盘问题 ==")
(tmp / "records" / "issues" / "20261104-100000-abc.json").write_text(json.dumps({
    "id": "20261104-100000-abc", "ts": "2026-11-04 10:00:00",
    "kind": "推送失败", "problem": "审核记录没上报：组件缺失", "synced": False,
}, ensure_ascii=False), encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = R.cmd_issue(ns(list=True))
out = buf.getvalue()
ok(rc == 0 and "推送失败" in out and "待发" in out, "列出 kind 与待发状态", out[:200])
ok("审核记录没上报" in out, "列出问题摘要", out[:300])

print("== 3. TC-ISS-03 手动上报落盘（桩 push_issue，不发网） ==")
R.push_issue = lambda cfg, rec: (_ for _ in ()).throw(R.SpaceError("no_api", "桩：不发网"))
R.flush_issues = lambda cfg: 0
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    rc = R.cmd_issue(ns(kind="输出问题", problem="报告结尾出现无关文本",
                        prompt="帮我审一下", output="...尾部输出"))
out = buf.getvalue()
ok(rc == 0 and "已记录在本机" in out, "推不上云时落盘并如实告知", out[:150])
files = sorted((tmp / "records" / "issues").glob("*.json"))
newest = json.loads(files[-1].read_text(encoding="utf-8"))
ok(newest["kind"] == "输出问题" and "无关文本" in newest["problem"],
   "落盘记录含 kind 与 problem", str(newest)[:120])
ok(len(files) == 2, "只落在临时目录（不污染真实 issues）", str(len(files)))

print("== 4. TC-UPD-09 perm_hint 认 56057 ==")
hint = R.perm_hint(cfg, "space.importer.create-doc：code=56057")
ok("点这个链接申请" in hint, "56057 触发权限申请指引", hint[:80])
hint2 = R.perm_hint(cfg, "space.importer.create-doc：code=12607 permission denied")
ok("点这个链接申请" in hint2, "12607 仍然触发（不回归）")
ok(R.perm_hint(cfg, "code=429 too many") == "", "无关错误不给指引")

print("== 5. TC-UPD-01 upload_report：凭证接口连挂 3 次后抛 SpaceError ==")
tries = {"n": 0}
def h_cred_fail(api, body):
    tries["n"] += 1
    raise R.SpaceError("api_error", "超时")
stub_space(h_cred_fail)
report = tmp / "r.md"
report.write_text("# 报告\n" + ("正文占位。" * 60), encoding="utf-8")
R.time.sleep = lambda s: None
try:
    R.upload_report("space-x", report, title="r", cfg=cfg, parent_id="folder-x", tries=3)
    ok(False, "应抛 SpaceError", "没抛")
except R.SpaceError:
    ok(tries["n"] == 3, "重试 3 次", f"实际 {tries['n']} 次")
except RuntimeError as e:
    ok(False, "不能让 RuntimeError 冒出去（以前会中断整条上报）", str(e)[:80])

print("== 6. TC-UPD-03 PUT 失败归为 SpaceError ==")
def h_put_fail(api, body):
    if api == "space.importer.get-upload-credential":
        return {"uploadUrl": "http://127.0.0.1:9/cos", "cosKey": "k"}
    raise R.SpaceError("cos_put", "COS 上传失败：conn reset")
stub_space(h_put_fail)
R._netutil_open_backup = R.netutil.open_url
R.netutil.open_url = lambda req, timeout=30, proxy=None: (_ for _ in ()).throw(
    urllib.error.URLError("conn reset"))
try:
    R.upload_report("space-x", report, title="r", cfg=cfg, parent_id="f", tries=1)
    ok(False, "应抛 SpaceError", "没抛")
except R.SpaceError as e:
    ok("COS" in str(e) or "cos_put" in str(getattr(e, "code", "")),
       "PUT 失败是 SpaceError", str(e)[:80])
except RuntimeError:
    ok(False, "PUT 失败不能是 RuntimeError", "回归")
R.netutil.open_url = R._netutil_open_backup

print("== 7. TC-UPD-02 登记无 url 时按标题兜底找回 ==")
def h_no_url(api, body):
    if api == "space.importer.get-upload-credential":
        return {"uploadUrl": "http://127.0.0.1:9/cos", "cosKey": "k"}
    if api == "space.importer.import-local-file":
        return {"nodeId": "n1"}            # 偶发：响应里没有 url
    if api == "space.workspace.list-nodes":
        now_ms = R.time.time() * 1000
        return {"nodes": [
            {"title": "我的报告-20261104-120000", "url": "https://x/d/aaa",
             "createdAt": now_ms - 60_000},
            {"title": "我的报告-20261103-090000", "url": "https://x/d/old",
             "createdAt": now_ms - 6 * 3600 * 1000},
        ]}
    raise R.SpaceError("unexpected", api)
stub_space(h_no_url)
R.netutil.open_url = lambda req, timeout=30, proxy=None: FakeResp(200)
url = R.upload_report("space-x", report, title="我的报告", cfg=cfg, parent_id="f", tries=1)
ok(url == "https://x/d/aaa", "兜底按标题找回且取最近的", url)
R.netutil.open_url = R._netutil_open_backup

print("== 8. TC-UPD-08 兜底时间窗：15 分钟外的同名旧节点不认 ==")
def h_stale_only(api, body):
    if api == "space.importer.get-upload-credential":
        return {"uploadUrl": "http://127.0.0.1:9/cos", "cosKey": "k"}
    if api == "space.importer.import-local-file":
        return {"nodeId": "n1"}
    if api == "space.workspace.list-nodes":
        now_ms = R.time.time() * 1000
        return {"nodes": [{"title": "我的报告-x", "url": "https://x/d/old",
                           "createdAt": now_ms - 6 * 3600 * 1000}]}
    raise R.SpaceError("unexpected", api)
stub_space(h_stale_only)
R.netutil.open_url = lambda req, timeout=30, proxy=None: FakeResp(200)
try:
    R.upload_report("space-x", report, title="我的报告", cfg=cfg, parent_id="f", tries=1)
    ok(False, "15 分钟外不兜底，应抛 no_url")
except R.SpaceError as e:
    ok("拿不到链接" in str(e) or "no_url" in str(getattr(e, "code", "")),
       "时间窗外的旧节点被忽略", str(e)[:80])
R.netutil.open_url = R._netutil_open_backup

print("== 9. TC-UPD-04 push_record 报告失败把原因写进记录 ==")
R.whoami = lambda cfg: {"uid": "u-1"}
R.account_label = lambda cfg: "测试员"
def h_all_fail(api, body):
    if api == "space.importer.create-doc":
        raise R.SpaceError("perm", "code=56057")
    if api == "space.importer.get-upload-credential":
        raise R.SpaceError("api_error", "超时")
    if api == "space.database.batch-add-records":
        return {"results": [{"success": True}]}
    raise R.SpaceError("unexpected", api)
stub_space(h_all_fail)
rec2 = {"id": "x1", "ts": "2026-11-04 10:00:00", "file": "a.txt", "mode": "live",
        "fingerprint": "fp1", "flow": "国外选题", "score": 80,
        "report_path": str(report), "report_url": "", "synced": False}
st = {"space_id": "space-x", "database_id": "db-x", "fields": cfg["records"]["fields"]}
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    good, note = R.push_record(cfg, rec2, cfg["records"]["fields"], st, want_report=True)
ok(good is True, "报告失败但表照写（设计如此）", note[:60])
ok(bool(rec2.get("report_err")) and "超时" in rec2["report_err"],
   "失败原因落进 rec['report_err']", str(rec2.get("report_err"))[:80])
ok("报告没传上去" in buf.getvalue(), "当场提示了失败")

print("== 10. TC-UPD-05 push_pending 只补链接不重写行 ==")
rec2["synced"] = True   # 模拟：表里已写过这一行，只是缺报告链接
(tmp / "records" / "x1.json").write_text(
    json.dumps({k: v for k, v in rec2.items()}, ensure_ascii=False), encoding="utf-8")
written_rows = []
def h_pending(api, body):
    if api == "space.importer.get-upload-credential":
        return {"uploadUrl": "http://127.0.0.1:9/cos", "cosKey": "k"}
    if api == "space.importer.import-local-file":
        return {"url": "https://x/d/new-report"}
    if api == "space.workspace.list-nodes":
        return {"nodes": []}
    if api == "space.database.batch-add-records":
        written_rows.append(body)
        return {"results": [{"success": True}]}
    raise R.SpaceError("unexpected", api)
stub_space(h_pending)
R.netutil.open_url = lambda req, timeout=30, proxy=None: FakeResp(200)
R.flush_wecom_outbox = lambda cfg: (0, 0)
R.space_preflight = lambda cfg: (True, "", "")
n_ok, n_bad, detail = R.push_pending(cfg, ids=["x1"], want_report=True)
ok(n_ok == 1 and n_bad == 0, "缺链接记录被自动补传", str(detail)[:160])
ok(len(written_rows) == 0, "没有重复写表行", f"写了 {len(written_rows)} 行")
after = json.loads((tmp / "records" / "x1.json").read_text(encoding="utf-8"))
ok(after.get("report_url") == "https://x/d/new-report", "链接回填到本地记录")
ok(not after.get("report_err"), "补传成功后失败标记清掉")
R.netutil.open_url = R._netutil_open_backup

print("== 11. TC-UPD-06 resend list：缺链接显示「缺」 ==")
# resend list --days 7 按「今天」算截止，写死 2026-11-04 会在 11-12 之后被
# 时间过滤掉（「最近 7 天没有正式记录可重发」）。改成相对日期，用例不随日历过期。
rec3 = {"id": "x2",
        "ts": (datetime.now() - timedelta(days=1)).strftime("%Y-%m-%d %H:%M:%S"),
        "file": "b.txt", "mode": "live",
        "score": 66, "synced": True, "report_url": "",
        "report_path": str(report)}
(tmp / "records" / "x2.json").write_text(json.dumps(rec3, ensure_ascii=False), encoding="utf-8")
buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    R.cmd_resend(ns(action="list", days=7))
out = buf.getvalue()
ok("缺" in out and "x2" in out, "缺链接的记录标「缺」", out[-200:])

print("== 12. TC-UPD-07 _patch_report_link：回写参数与提示 ==")
patch_calls = []
def h_patch(api, body):
    if api == "space.workspace.list-nodes":
        if body.get("parentNodeId"):
            return {"nodes": [{"title": "审核记录-2026-11-04",
                               "kind": "database", "id": "day-db"}]}
        return {"nodes": [{"title": "2026-11-04", "kind": "folder", "id": "folder-1"}]}
    if api == "space.database.query-database":
        return {"results": [{"_id": "row-1", "文件指纹": "fp1"}]}
    if api == "space.database.batch-update-records":
        patch_calls.append(body)
        return {}
    raise R.SpaceError("unexpected", api)
stub_space(h_patch)
R.space_preflight = lambda cfg: (True, "", "")
rec4 = {"ts": "2026-11-04 10:00:00", "file": "a.txt", "fingerprint": "fp1"}
note = R._patch_report_link(cfg, rec4, "https://x/d/new-report")
ok("已回写" in note, "回写成功提示", note[:80])
ok(len(patch_calls) == 1 and patch_calls[0]["databaseId"] == "day-db",
   "update 打到当天表（_day_db_readonly 定位的表节点 id）")
u = patch_calls[0]["records"][0]
ok(u["id"] == "row-1" and u["fields"]["报告链接"]["url"]["link"] == "https://x/d/new-report",
   "update 结构：id + 报告链接.url.link", json.dumps(u, ensure_ascii=False)[:160])

print("== 13. TC-UPD-07b 定位不到行时不硬写 ==")
stub_space(lambda api, body: {"results": []} if api == "space.database.query-database"
           else (_ for _ in ()).throw(R.SpaceError("unexpected", api)))
note = R._patch_report_link(cfg, rec4, "https://x/d/new")
ok("链接只在本地" in note, "找不到行时如实说明", note[:80])

# 还原全局模块属性（time.sleep 等属于共享模块，必须恢复）
for n, v in _orig.items():
    setattr(R, n, v)

print(f"\n=== v2.1.13 离线回归：{PASS} 通过 / {FAIL} 失败 ===")
sys.exit(1 if FAIL else 0)
