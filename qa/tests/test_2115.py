# -*- coding: utf-8 -*-
"""v2.1.15 回归：报告上传回读校验（只传上标题的空壳不再算成功）。

覆盖 TC-UPV-01..14：
  · 节点 id 提取、正文字数回读（含「读到空再等一次」）
  · 上传前拦空文件、上传后拦空壳、重传标题加后缀、三次全空才报错
  · 兜底按标题找节点时跳过空壳
全程离线：资料库、对象存储一律桩掉，零出网；文件只写临时目录。
"""
import os
import sys
import time as _realtime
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


tmp = Path(tempfile.mkdtemp(prefix="sr-2115-"))
(tmp / "reports").mkdir(parents=True)
cfg = {"_workspace": tmp}

_orig = {n: getattr(R, n) for n in ("space_call", "netutil", "time")}


class FakeTime:
    """只把 sleep 变空转，time() 仍是真实时间（15 分钟窗口要用）。"""

    def __init__(self):
        self.sleeps = 0

    def sleep(self, s):
        self.sleeps += 1

    def time(self):
        return _realtime.time()


class FakeResp:
    status = 200

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class FakeNetutil:
    def open_url(self, req, timeout=0, proxy=None):
        return FakeResp()


R.netutil = FakeNetutil()
R.time = FakeTime()

DOC_HEAD = '--- title: 报告 ---\n'
EMPTY_DOC = DOC_HEAD + '<Paragraph id="p1">   </Paragraph>'


def body_doc(n=120):
    txt = "这是报告正文，用来占字数。" * n
    return (DOC_HEAD + '<Heading id="h1" level="1"> 国内三卡报告 </Heading>'
            f'<Paragraph id="p1"> {txt} </Paragraph>')


class Space:
    """按 api 分派。docs 按节点返回内容（同一节点反复读结果一致），doc_seq 按次数轮转。"""

    def __init__(self):
        self.calls = []
        self.import_urls = []
        self.import_titles = []
        self.docs = {}
        self.doc_seq = []
        self.node_list = []
        self.fail_doc = 0
        self._doc_i = 0

    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        self.calls.append((api, dict(body or {})))
        if api == "space.importer.get-upload-credential":
            return {"uploadUrl": "https://cos.example/put", "cosKey": "k1"}
        if api == "space.importer.import-local-file":
            self.import_titles.append((body or {}).get("title"))
            u = self.import_urls.pop(0) if self.import_urls else ""
            return {"url": u} if u else {}
        if api == "space.workspace.get-doc-review":
            if self.fail_doc > 0:
                self.fail_doc -= 1
                raise R.SpaceError("api_error", "boom")
            nid = (body or {}).get("pageId")
            if nid in self.docs:
                return {"content": self.docs[nid]}
            if self.doc_seq:
                i = min(self._doc_i, len(self.doc_seq) - 1)
                self._doc_i += 1
                return {"content": self.doc_seq[i]}
            return {"content": ""}
        if api == "space.workspace.list-nodes":
            return {"nodes": list(self.node_list)}
        return {}

    def n(self, api):
        return sum(1 for a, _ in self.calls if a == api)


def report_file(name="rpt.md", body=None):
    p = tmp / name
    if body is None:
        body = "# 国内三卡报告\n\n" + ("这是一份报告的正文。" * 60) + "\n"
    p.write_text(body, encoding="utf-8")
    return p


print("== 1. TC-UPV-01 从 url 取节点 id ==")
ok(R._node_id_of_url("https://www.workbuddy.cn/space/d/AbC123") == "AbC123", "标准链接")
ok(R._node_id_of_url("https://www.workbuddy.cn/space/d/") == "", "无 id 给空串")
ok(R._node_id_of_url("") == "" and R._node_id_of_url(None) == "", "空值不炸")

print("== 2. TC-UPV-02 回读正文字数 ==")
sp = Space()
sp.docs = {"N1": body_doc()}
R.space_call = sp
n = R.report_body_chars("SP", "https://www.workbuddy.cn/space/d/N1", cfg=cfg)
ok(n > 200, f"有正文时字数远大于阈值（{n}）", n)

sp = Space()
sp.docs = {"N2": EMPTY_DOC}
R.space_call = sp
n = R.report_body_chars("SP", "https://www.workbuddy.cn/space/d/N2", cfg=cfg)
ok(n < R._MIN_REPORT_BODY, f"空壳字数低于阈值（{n}）", n)
ok(sp.n("space.workspace.get-doc-review") == 3, "读到空会再等再读，读满 3 次",
   sp.n("space.workspace.get-doc-review"))

print("== 3. TC-UPV-03 读到空再读一次就出内容（服务端异步写块）==")
sp = Space()
sp.doc_seq = [EMPTY_DOC, body_doc()]
R.space_call = sp
n = R.report_body_chars("SP", "https://www.workbuddy.cn/space/d/N3", cfg=cfg)
ok(n > 200, f"第二次读到正文即返回（{n}）", n)
ok(sp.n("space.workspace.get-doc-review") == 2, "只读了 2 次，没过早判死",
   sp.n("space.workspace.get-doc-review"))

print("== 4. TC-UPV-04 读不到文档给 -1（查不了 ≠ 没有）==")
sp = Space()
sp.fail_doc = 99
R.space_call = sp
ok(R.report_body_chars("SP", "https://www.workbuddy.cn/space/d/N4", cfg=cfg) == -1,
   "全程异常返回 -1")
ok(R.report_body_chars("SP", "no-url-here", cfg=cfg) == -1, "取不到 id 也返回 -1")

print("== 5. TC-UPV-05 本地文件太小直接拦，不上传 ==")
sp = Space()
sp.docs = {"T1": body_doc()}
R.space_call = sp
tiny = tmp / "tiny.md"
tiny.write_text("# 只有标题", encoding="utf-8")
try:
    R.upload_report("SP", str(tiny), title="t", cfg=cfg, tries=1)
    ok(False, "应当抛 SpaceError")
except R.SpaceError as e:
    ok(e.code == "file_too_small", f"code=file_too_small（{e.code}）")
ok(sp.n("space.importer.get-upload-credential") == 0, "一个接口都没调")

print("== 6. TC-UPV-06 文件不存在返回空串 ==")
ok(R.upload_report("SP", str(tmp / "nope.md"), cfg=cfg) == "", "不存在给空串")

print("== 7. TC-UPV-07 正常一次上传：只调一次登记，回读校验通过 ==")
sp = Space()
sp.import_urls = ["https://www.workbuddy.cn/space/d/OK1"]
sp.docs = {"OK1": body_doc()}
R.space_call = sp
u = R.upload_report("SP", str(report_file("ok.md")), title="国内三卡报告-1", cfg=cfg)
ok(u.endswith("/OK1"), f"返回上传后的链接（{u}）")
ok(sp.n("space.importer.import-local-file") == 1, "只登记一次")
ok(sp.import_titles == ["国内三卡报告-1"], "标题不加后缀", sp.import_titles)
ok(sp.n("space.workspace.get-doc-review") >= 1, "上传后确实回读了正文")

print("== 8. TC-UPV-08 空壳 → 自动重传，标题带「·重传2」==")
sp = Space()
sp.import_urls = ["https://www.workbuddy.cn/space/d/BAD",
                  "https://www.workbuddy.cn/space/d/GOOD"]
sp.docs = {"BAD": EMPTY_DOC, "GOOD": body_doc()}
R.space_call = sp
u = R.upload_report("SP", str(report_file("retry.md")), title="国内三卡报告-2", cfg=cfg)
ok(u.endswith("/GOOD"), f"最终返回重传成功那份（{u}）", u)
ok(sp.n("space.importer.import-local-file") == 2, "登记了两次")
ok(sp.import_titles[1].endswith("·重传2"), f"第二次标题带后缀（{sp.import_titles[1]}）",
   sp.import_titles)

print("== 9. TC-UPV-09 连传三遍都是空壳 → 报错，不当成功 ==")
sp = Space()
sp.import_urls = [f"https://www.workbuddy.cn/space/d/B{i}" for i in range(3)]
sp.docs = {f"B{i}": EMPTY_DOC for i in range(3)}
R.space_call = sp
try:
    R.upload_report("SP", str(report_file("blank.md")), title="国内三卡报告-3", cfg=cfg)
    ok(False, "应当抛 SpaceError")
except R.SpaceError as e:
    ok(e.code == "blank_doc", f"code=blank_doc（{e.code}）")
    ok("空" in str(e), f"原因说清是正文空（{e}）")
ok(sp.n("space.importer.import-local-file") == 3, "重试次数用满",
   sp.n("space.importer.import-local-file"))

print("== 10. TC-UPV-10 登记没给 url → 按标题兜底，且跳过空壳 ==")
sp = Space()
sp.import_urls = [""]           # 登记响应不带 url
sp.node_list = [
    {"id": "OLD", "title": "国内三卡报告-4", "url": "https://www.workbuddy.cn/space/d/OLD",
     "createdAt": (_realtime.time() - 3600) * 1000},
    {"id": "SHELL", "title": "国内三卡报告-4", "url": "https://www.workbuddy.cn/space/d/SHELL",
     "createdAt": _realtime.time() * 1000},
    {"id": "REAL", "title": "国内三卡报告-4", "url": "https://www.workbuddy.cn/space/d/REAL",
     "createdAt": (_realtime.time() - 3) * 1000},
]
sp.docs = {"SHELL": EMPTY_DOC, "REAL": body_doc()}
R.space_call = sp
u = R.upload_report("SP", str(report_file("fb.md")), title="国内三卡报告-4", cfg=cfg, tries=1)
ok(u.endswith("/REAL"), f"跳过空壳取有正文那份（{u}）", u)

print("== 11. TC-UPV-11 兜底候选全是空壳 → 判失败 ==")
sp = Space()
sp.import_urls = [""]
sp.node_list = [{"id": "S1", "title": "国内三卡报告-5",
                 "url": "https://www.workbuddy.cn/space/d/S1",
                 "createdAt": _realtime.time() * 1000}]
sp.docs = {"S1": EMPTY_DOC}
R.space_call = sp
try:
    R.upload_report("SP", str(report_file("fb2.md")), title="国内三卡报告-5", cfg=cfg, tries=1)
    ok(False, "应当抛 SpaceError")
except R.SpaceError as e:
    ok(e.code in ("no_url", "blank_doc"), f"不当成功（{e.code}）")

print("== 12. TC-UPV-12 _find_node_url：前缀 + 15 分钟窗口 ==")
sp = Space()
sp.node_list = [
    {"id": "OTHER", "title": "别的剧本报告", "url": "https://www.workbuddy.cn/space/d/OTHER",
     "createdAt": _realtime.time() * 1000},
    {"id": "OLD", "title": "目标报告甲乙", "url": "https://www.workbuddy.cn/space/d/OLD",
     "createdAt": (_realtime.time() - 3600) * 1000},
]
sp.docs = {"OTHER": body_doc(), "OLD": body_doc()}
R.space_call = sp
ok(R._find_node_url(cfg, "SP", "F", "目标报告") == "", "前缀不符 / 超时的都不算")

sp = Space()
sp.node_list = [{"id": "HIT", "title": "目标报告甲乙",
                 "url": "https://www.workbuddy.cn/space/d/HIT",
                 "createdAt": _realtime.time() * 1000}]
sp.docs = {"HIT": body_doc()}
R.space_call = sp
ok(R._find_node_url(cfg, "SP", "F", "目标报告").endswith("/HIT"), "前缀对、刚建的能认出来")

print("== 13. TC-UPV-13 常量与调用点都在 ==")
src = (SRC / "scripts" / "review.py").read_text(encoding="utf-8", errors="replace")
ok("_MIN_REPORT_BODY = 200" in src, "阈值常量 200")
ok("def report_body_chars(" in src and "def _node_id_of_url(" in src, "两个新函数都在")
ok("chars = report_body_chars(space_id, got, cfg=cfg)" in src, "upload_report 里挂了回读")
ok('raise SpaceError("file_too_small"' in src, "上传前拦小文件")
ok("·重传" in src, "重传标题带后缀")

print("== 14. TC-UPV-14 push_record 上传失败落到 report_err ==")
sp = Space()
sp.import_urls = ["https://www.workbuddy.cn/space/d/B1"] * 3
sp.docs = {"B1": EMPTY_DOC}
R.space_call = sp
R.date_folder = lambda cfg=None, sid="", day=None: "FOLDER"
R.day_database = lambda cfg=None, sid="", folder="", day=None: "DB1"
R.whoami = lambda cfg=None: {"uid": "u1"}
R.account_label = lambda cfg=None: "tester（u1）"
rec = {"flow": "国内三卡", "script": "《测试》.docx",
       "report_path": str(report_file("pr.md")), "ts": "2026-11-04 19:00:00",
       "fingerprint": "fp1", "score": 90, "conclusion": "通过"}
okr, why = R.push_record(cfg, rec, {}, {"space_id": "SP", "database_id": "DB1"},
                         want_report=True)
ok(okr is True, "记录照写，不因报告失败丢记录", okr)
ok(bool(rec.get("report_err")),
   f"失败原因记进 report_err（{str(rec.get('report_err'))[:44]}）")

# ---------------------------------------------------------------- 还原
for k, v in _orig.items():
    setattr(R, k, v)

print(f"\n=== v2.1.15 离线回归：{PASS} 通过 / {FAIL} 失败 ===")
sys.exit(1 if FAIL else 0)
