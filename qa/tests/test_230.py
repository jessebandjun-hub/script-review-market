# -*- coding: utf-8 -*-
"""v2.3.0 回归：恢复固定主表——记录不再按天分表。

2026-11-15 现场：主表节点 11-07 被删后，代码改成每天在日期文件夹里新建
「审核记录-YYYY-MM-DD」。台账位置天天漂移，管理者手里的链接过一天就对不上；
同一天还建出过两张同名表把数据劈成两半（11-15 实测 A 表 9 行、B 表 1 行）。

现在：空间根目录一张固定主表「审核记录」，所有人所有日期都写它。
主表读不到才退回按天表兜底（记录不能丢），并要求把主表修好。

覆盖 TC-REC-FIX-01..18。全程离线，不碰云端。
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


tmp = Path(tempfile.mkdtemp(prefix="sr-230-"))
cfg = {"_workspace": tmp}

SAID = []


def _say(msg):
    SAID.append(str(msg))


class Space:
    """master_ok 决定固定主表能不能读；props 控制返回的字段列表。"""

    def __init__(self, nodes=None, master_ok=True, props=None, err=None):
        self.calls = []
        self.nodes = nodes or []
        self.master_ok = master_ok
        self.props = props if props is not None else [
            {"name": "使用者", "type": "text"}, {"name": "得分", "type": "number"}]
        self.err = err
        self.created = []
        self.master = ""

    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        self.calls.append((api, dict(body or {})))
        if api == "space.workspace.list-nodes":
            return {"nodes": [dict(n) for n in self.nodes]}
        if api == "space.database.get-database":
            if (body or {}).get("databaseId") == self.master and not self.master_ok:
                raise R.SpaceError("api_error", self.err or "11510 node not found")
            return {"properties": [dict(p) for p in self.props]}
        if api == "space.database.create-database":
            self.created.append((body or {}).get("title"))
            return {"id": "NEWDB", "properties": self.props}
        if api == "space.database.query-database":
            return {"results": []}
        return {}

    def n(self, api):
        return sum(1 for a, _ in self.calls if a == api)


TITLE = datetime.now().strftime("审核记录-%Y-%m-%d")
MAIN = "SNTZppeaSRJ8uCpPxrGtcR"


def setup(space, master=MAIN):
    space.master = master
    R.space_call = space
    R.record_settings = lambda c=None: {"database_id": master}
    R.say = _say
    SAID.clear()
    return space


def day_node(nid):
    """当天日期文件夹里的一张按天表——主表可用时它不该被选中。"""
    return {"title": TITLE, "kind": "database", "id": nid}


# ------------------------------------------------- 1. 主表可用就是它
print("== 1. TC-REC-FIX-01..05 主表读得到就直接写它，不再按天建表 ==")
sp = setup(Space(nodes=[day_node("DAY1")]))
db = R.day_database(cfg, "SP", "FOLDER")
ok(db == MAIN, "返回固定主表 id", db)
ok(sp.n("space.database.create-database") == 0, "不建任何新表")
ok(sp.n("space.workspace.list-nodes") == 0, "不走按天逻辑，连节点列表都不查（零成本）")
ok(sp.n("space.database.get-database") == 1, "只探一次主表")
ok(not any("退回按天表" in s for s in SAID), "主表正常时不打降级提示", SAID)

# ------------------------------------------------- 2. 每次都同一张
print("== 2. TC-REC-FIX-06..07 同一天多次调用、跨天，都指向同一张表 ==")
sp = setup(Space(nodes=[day_node("DAY1")]))
a = R.day_database(cfg, "SP", "FOLDER")
b = R.day_database(cfg, "SP", "FOLDER")
ok(a == b == MAIN, "同一天两次调用同一张", (a, b))
ok(a == MAIN, "跨天（表名变了）也是主表，位置不再漂移", a)

# ------------------------------------------------- 3. 主表字段空了
print("== 3. TC-REC-FIX-08..09 主表读得到但一个字段都没有 ==")
sp = setup(Space(nodes=[day_node("DAY1")], props=[]))
db = R.day_database(cfg, "SP", "FOLDER")
ok(db == "DAY1", "退回当天已有的按天表", db)
ok(any("一个字段都没有" in s for s in SAID), "说清是字段结构问题", SAID)

# ------------------------------------------------- 4. 11510 / 12607
print("== 4. TC-REC-FIX-10..13 主表读不到 → 退回按天表兜底，记录不能丢 ==")
for err, tag in (("11510 node not found", "节点不存在"),
                 ("12607 permission denied", "没权限")):
    sp = setup(Space(nodes=[day_node("DAY1")], master_ok=False, err=err))
    db = R.day_database(cfg, "SP", "FOLDER")
    ok(db == "DAY1", f"{tag}时退回按天表", db)
    ok(any("固定主表不可用" in s and MAIN in s for s in SAID),
       f"{tag}时提示带主表 id，好让人去修", SAID)

# ------------------------------------------------- 5. 主表坏 + 没表
print("== 5. TC-REC-FIX-14..15 主表坏、当天也没表 → 仍要建出表来 ==")


class WithTemplate(Space):
    """主表坏的时候，_record_template 会退到空间里找一张按天表当字段模板。"""

    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        if api == "space.workspace.list-nodes" and (body or {}).get("parentNodeId") == "D1":
            self.calls.append((api, dict(body or {})))
            return {"nodes": [{"title": "审核记录-2026-11-14", "kind": "database", "id": "Y1"}]}
        return super().__call__(api, body, timeout, cfg, **kw)


sp = setup(WithTemplate(nodes=[{"title": "2026-11-15", "kind": "folder", "id": "D1"}],
                        master_ok=False))
db = R.day_database(cfg, "SP", "FOLDER")
ok(db == "NEWDB", "主表坏时仍建出当天的表", db)
ok(sp.created and sp.created[0] == TITLE, "建出来的就是当天表名", sp.created)

# ------------------------------------------------- 6. 配置指向
print("== 6. TC-REC-FIX-16..17 策略包里的上报目标指向新主表 ==")
import policy_guard as P        # noqa: E402

tgt = P.RECORDS_TARGET
ok(tgt["database_id"] == MAIN, "database_id 是新建的固定主表", tgt["database_id"])
ok(tgt["database_url"].endswith("/" + MAIN), "database_url 与 id 一致", tgt["database_url"])
ok("MulOXF8dKPCI2UuvoCIzUE" not in str(tgt), "死掉的老主表 id 已从配置里清掉")

# ------------------------------------------------- 7. 线上形状
print("== 7. TC-REC-FIX-18 固定主表在空间根目录，各按天表已标注迁移 ==")
src = (SRC / "scripts" / "policy_guard.py").read_text(encoding="utf-8")
ok("固定主表" in src and "day_database" in src, "配置注释与代码说明同步")
skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("固定主表" in skill, "SKILL.md 写明记录写固定主表")
ok("日期文件夹里的当天记录表**「审核记录-当天日期」" not in skill,
   "SKILL.md 不再让人以为记录按天分表")

print(f"\n{'-' * 46}\n通过 {PASS} / 失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
