# -*- coding: utf-8 -*-
"""v2.2.9 回归：同一天的记录表被建出两张，写表位置在两张之间摇摆。

2026-11-15 现场：`2026-11-15` 文件夹下有两张同名「审核记录-2026-11-15」，
A 表 9 行、B 表 1 行。使用者打开 B 表只看到 1 行，反馈「微信收到、工作台没收到」。
根因 = day_database() 用 next() 取列表第一个同名节点，而 list-nodes 的排序随
updatedAt 每次写入刷新，于是 11:49 写 B 表、12:03 又写 A 表，同一天的数据被劈开。

另一处：推群在写表之前，群里「已推送」只证明 webhook 通了，记录没落账照发。
现在先写表再推群，写不进去就在推送正文里明写「记录未落账」。

覆盖 TC-REC-DUP-01..12、TC-WECOM-DB-01..05、TC-ORDER-01..04。全程离线。
"""
import os
import sys
import tempfile
from datetime import datetime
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


tmp = Path(tempfile.mkdtemp(prefix="sr-229-"))
cfg = {"_workspace": tmp}

_orig = {n: getattr(R, n) for n in
         ("space_call", "record_settings", "say", "wecom_summary")}

SAID = []


def _say(msg):
    SAID.append(str(msg))


class Space:
    """nodes 决定 list-nodes；counts 决定每张表的行数；fail_count 模拟读表被拒。

    v2.3.0 起 day_database() 会先试固定主表。本文件测的是「主表失效 → 退回按天表」
    这条容灾路径，所以 master_ok 默认 False：get-database 对主表 id 抛 11510。
    主表可用时不该走按天逻辑，那是 test_230.py 的范围。
    """

    def __init__(self, nodes=None, counts=None, fail_count=False, master_ok=False):
        self.calls = []
        self.nodes = nodes or []
        self.counts = counts or {}
        self.fail_count = fail_count
        self.master_ok = master_ok
        self.master = ""
        self.children = {}
        self.created = []

    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        self.calls.append((api, dict(body or {})))
        if api == "space.workspace.list-nodes":
            pid = (body or {}).get("parentNodeId")
            if pid and pid in self.children:
                return {"nodes": [dict(n) for n in self.children[pid]]}
            return {"nodes": [dict(n) for n in self.nodes]}
        if api == "space.database.query-database":
            if self.fail_count:
                raise R.SpaceError("api_error", "12607 permission denied")
            db = (body or {}).get("databaseId")
            n = self.counts.get(db, 0)
            return {"results": [{"_id": f"row{i}"} for i in range(n)]}
        if api == "space.database.get-database":
            if (body or {}).get("databaseId") == self.master and not self.master_ok:
                raise R.SpaceError("api_error", "11510 node not found")
            return {"properties": [{"name": "使用者", "type": "text"},
                                   {"name": "得分", "type": "number"}]}
        if api == "space.database.create-database":
            self.created.append((body or {}).get("title"))
            return {"id": "NEWDB", "properties": [
                {"name": "使用者", "type": "text"},
                {"name": "得分", "type": "number"}]}
        return {}

    def n(self, api):
        return sum(1 for a, _ in self.calls if a == api)


TITLE = datetime.now().strftime("审核记录-%Y-%m-%d")


def db_node(nid):
    return {"title": TITLE, "kind": "database", "id": nid}


def setup(space, master="MASTER"):
    space.master = master
    R.space_call = space
    R.record_settings = lambda c=None: {"database_id": master}
    R.say = _say
    SAID.clear()
    return space


# ---------------------------------------------------------------- 1. 数行
print("== 1. TC-REC-DUP-01..03 _record_count 只做参照，读不到不阻断 ==")
setup(Space(counts={"A": 9}))
ok(R._record_count(cfg, "A") == 9, "读到 9 行", R._record_count(cfg, "A"))

setup(Space(fail_count=True))
ok(R._record_count(cfg, "X") == -1, "读表被拒返回 -1（不抛，不当 0 行）")

sp = setup(Space(counts={"A": 9}))
ok(R._record_count(cfg, "") == -1, "空 id 直接 -1")
ok(sp.n("space.database.query-database") == 0, "空 id 不发请求")

# ---------------------------------------------------------------- 2. 单表
print("== 2. TC-REC-DUP-04..05 只有一张时行为与以前完全一致 ==")
sp = setup(Space(nodes=[db_node("A")], counts={"A": 9}))
db = R.day_database(cfg, "SP", "FOLDER")
ok(db == "A", "单表直接返回", db)
ok(sp.n("space.database.query-database") == 0, "单表不额外查行数（零成本）")
ok(not any("同名记录表" in s for s in SAID), "单表不出重复提示")

# ---------------------------------------------------------------- 3. 两张表
print("== 3. TC-REC-DUP-06..09 两张同名表：按行数选，不按列表顺序 ==")
sp = setup(Space(nodes=[db_node("B"), db_node("A")], counts={"B": 1, "A": 9}))
db = R.day_database(cfg, "SP", "FOLDER")
ok(db == "A", "选 9 行那张，而不是列表第一个（1 行）", db)
ok(any("2 张同名记录表" in s for s in SAID), "提示说出重复张数", SAID)
ok(any("已按行数选最多的那张" in s and "9 条" in s for s in SAID),
   "提示写出选中那张的行数")
ok(any("另 1 张请合并后改名作废" in s for s in SAID), "提示要求人工合并")

# ---------------------------------------------------------------- 4. 兜底
print("== 4. TC-REC-DUP-10..11 读不到行数 / 全空时仍要能写 ==")
setup(Space(nodes=[db_node("B"), db_node("A")], fail_count=True))
db = R.day_database(cfg, "SP", "FOLDER")
ok(db in ("A", "B"), "两张都读不到行数时仍返回一张（查不到 ≠ 没有）", db)

setup(Space(nodes=[db_node("B"), db_node("A")], counts={"B": 0, "A": 0}))
db = R.day_database(cfg, "SP", "FOLDER")
ok(db == "B", "都空时取列表第一个，行为可预期（不随机）", db)

# ---------------------------------------------------------------- 5. 同名非表
print("== 5. TC-REC-DUP-12 同名但类型不是 database 的不参与 ==")
sp = setup(Space(nodes=[
    {"title": TITLE, "kind": "doc", "id": "DOC1"},
    db_node("A"),
], counts={"A": 5}))
db = R.day_database(cfg, "SP", "FOLDER")
ok(db == "A", "同名文档节点不参与选表", db)
ok(sp.n("space.database.query-database") == 0, "只有一张真表，不查行数")

# ---------------------------------------------------------------- 6. 建表
print("== 6. TC-REC-DUP-13 主表失效且当天没表时照旧现场建（容灾不能把建表弄丢）==")
FOLDER = {"title": "2026-11-15", "kind": "folder", "id": "D1"}
OLD = {"title": "审核记录-2026-11-14", "kind": "database", "id": "Y1"}
sp = setup(Space(nodes=[FOLDER]))
sp.children["D1"] = [OLD]      # 主表读不到时靠它当字段模板，否则建表会抛 no_template
db = R.day_database(cfg, "SP", "FOLDER")
ok(db == "NEWDB", "没表时建表并返回新 id", db)
ok(sp.created and sp.created[0] == TITLE, "建出来的表名是当天日期", sp.created)
ok(any("固定主表不可用" in s for s in SAID), "退回按天表时明确报出来，不静默降级", SAID)

# ---------------------------------------------------------------- 7. 推送文案
print("== 7. TC-WECOM-DB-01..05 记录没落账时推送正文要明说 ==")
R.flows_mod.pass_score = lambda f, default=80: 90
R.flow_no = lambda k: 1
R.agent_version = lambda: "2.2.9"
R.scrub_external = lambda s: s

FLOW = {"name": "国外选题", "rubric": "overseas-topic.md", "rubric_ver": "2026-11-12.7"}
REPORT = Path("x") / "破笼-20261115-113704-topic.md"

clean = R.wecom_summary(FLOW, "破笼.docx", 100, "通过", REPORT, [], tester="一姝")
ok("记录未落账" not in clean, "写表成功时推送里不出现这一行")

bad = R.wecom_summary(FLOW, "破笼.docx", 100, "通过", REPORT, [], tester="一姝",
                      db_note="记录没写进资料库")
ok("⚠ 记录未落账" in bad, "写表失败时推送里带警示", bad[-120:])
ok("记录没写进资料库" in bad, "警示里写明原因")
ok("records push" in bad, "警示里给补报命令")
ok("得分" in bad and "100" in bad, "成绩本身照常推送（审核有效，不是没做）")

# ---------------------------------------------------------------- 8. 顺序
print("== 8. TC-ORDER-01..04 源码里写表必须在推群之前 ==")
src = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")
i_write = src.find("ok_p, bad_p, detail = push_pending")
i_push = src.find("ok, msg = push_wecom(cfg, summary")
i_rec = src.find('rec = write_record(cfg, {\n        "ts": ts, "file": script_path.name')
ok(i_write > 0, "找到写表调用", i_write)
ok(i_push > 0, "找到推群调用", i_push)
ok(0 < i_rec < i_write < i_push, "顺序：write_record → push_pending → push_wecom",
   (i_rec, i_write, i_push))
ok('db_note=("" if db_ok else db_note)' in src, "入库结果真的传进了推送文案")

ok(src.count("ok_p, bad_p, detail = push_pending") == 1,
   "写表只调用一次（没有残留的重复块）")

print(f"\n{'-' * 46}\n通过 {PASS} / 失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
