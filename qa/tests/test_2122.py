# -*- coding: utf-8 -*-
"""v2.1.22 回归：上报目标表 id 失效不再全员丢记录／不再误报「没权限」；
维度分不再把元信息行算成维度。覆盖 TC-DB-01..08、TC-PRM-01..04、TC-MTH-01..08。
全程离线，不碰真实资料库、不推群。
"""
import json
import os
import sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
import review as R

R.push_wecom = lambda *a, **k: None  # 绝不真发群消息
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
        return getattr(R, fn)(*a, **kw), None
    except Exception as e:  # noqa: BLE001
        return None, e


DEAD = "vyXtDEADmaster"
GOOD = "day-db-1106"
OLDER = "day-db-1105"
PROPS = [
    {"name": "审核时间", "type": "date", "config": {}},
    {"name": "流程", "type": "select",
     "config": {"options": [{"id": "opt-1", "text": "国外二卡"}]}},
    {"name": "得分", "type": "number", "config": {"decimalPlaces": 0}},
]
APPLY = "https://apply.test/space"
CFG = {"_workspace": Path("."),
       "records": {"space_id": "sp", "database_id": DEAD, "apply_url": APPLY}}


class Net:
    """桩掉 space_call：控制主表是否活着、空间里有哪些按天表。"""

    def __init__(self, dead_ids=(DEAD,), folders=True, add_ok=True):
        self.dead = set(dead_ids)
        self.folders = folders
        self.add_ok = add_ok
        self.calls = []
        self.orig = None

    def __enter__(self):
        self.orig = R.space_call
        R.space_call = self.call
        return self

    def __exit__(self, *a):
        R.space_call = self.orig

    def call(self, api, body, **kw):
        self.calls.append((api, dict(body)))
        if api == "space.database.get-database":
            did = body.get("databaseId")
            if did in self.dead:
                raise R.SpaceError("11510", f"code=11510; msg=node not found, node_id:{did}")
            return {"properties": PROPS, "name": "审核记录-2026-11-06"}
        if api == "space.workspace.list-nodes":
            parent = body.get("parentNodeId")
            if parent == "folder-today":
                return {"nodes": []}
            if parent == "folder-1106":
                return {"nodes": [{"id": GOOD, "kind": "database",
                                   "title": "审核记录-2026-11-06"}]}
            if parent == "folder-1105":
                return {"nodes": [{"id": OLDER, "kind": "database",
                                   "title": "审核记录-2026-11-05"}]}
            if self.folders:
                return {"nodes": [
                    {"id": "folder-today", "kind": "folder", "title": "2026-11-08"},
                    {"id": "folder-1106", "kind": "folder", "title": "2026-11-06"},
                    {"id": "folder-1105", "kind": "folder", "title": "2026-11-05"},
                ]}
            return {"nodes": []}
        if api == "space.database.create-database":
            return {"id": "new-day-db", "properties": PROPS}
        if api == "space.database.batch-add-records":
            if not self.add_ok:
                raise R.SpaceError(
                    "12607", "code=12607; msg=spaceengine/database: permission denied")
            return {"results": [{"success": True}]}
        return {}


print("== 1. TC-DB-01..05 主表 id 过期时自动找按天表当字段模板 ==")
ok(hasattr(R, "_record_template"), "TC-DB-01 有字段模板自动发现函数")
ok(hasattr(R, "record_failure_hint"), "TC-DB-05 有失败归因函数")

_orig_settings, _orig_folder = R.record_settings, R.date_folder
R.record_settings = lambda cfg=None: CFG["records"]

with Net() as net:
    tmpl, err = safe("_record_template", CFG, "sp", DEAD)
    ok(err is None and bool(tmpl) and len(tmpl.get("properties") or []) == 3,
       "TC-DB-02 主表 11510 时改用已有按天表模板", f"{err}, tmpl={tmpl}")
    ok(any(c[0] == "space.database.get-database" and c[1].get("databaseId") == GOOD
           for c in net.calls), "TC-DB-02b 取的是最新一张按天表（11-06 而非 11-05）")
    db, err = safe("day_database", CFG, "sp", "folder-today")
    ok(err is None and db == "new-day-db",
       "TC-DB-03 主表失效也能建出当天表", f"{err}, db={db}")
    created = [c for c in net.calls if c[0] == "space.database.create-database"]
    ok(bool(created) and len(created[0][1].get("properties") or []) == 3,
       "TC-DB-03b 新表字段结构照抄模板", created[:1])
    _sel = [p for p in (created[0][1]["properties"] if created else [])
            if p["name"] == "流程"][0] if created else {}
    ok("id" not in json.dumps(_sel, ensure_ascii=False) if _sel else False,
       "TC-DB-03c select 选项不带旧表 id")

with Net(dead_ids=()) as net:
    db, err = safe("day_database", CFG, "sp", "folder-today")
    # v2.3.0 起口径反过来了：主表活着就直接写主表（所有人所有日期一张表），
    # 不再每天在日期文件夹里新建「审核记录-当天日期」——那样台账位置天天漂移。
    ok(err is None and db == DEAD, "TC-DB-04 主表正常时直接用主表（不再按天建）",
       f"{err}, db={db}")
    ok(not any(c[0] == "space.workspace.list-nodes" and not c[1].get("parentNodeId")
               for c in net.calls), "TC-DB-04b 主表可用就不全空间扫描")
    ok(not any(c[0] == "space.database.create-database" for c in net.calls),
       "TC-DB-04c 主表可用时不建任何新表")

with Net(folders=False) as net:
    tmpl, err = safe("_record_template", CFG, "sp", DEAD)
    ok(err is not None and "申请" not in str(err) and "配置" in str(err),
       "TC-DB-06 一张模板都没有时报「配置失效」而非发申请链接", f"{err}")
R.record_settings, R.date_folder = _orig_settings, _orig_folder

print("== 2. TC-PRM-01..04 12607 不再一律解释成账号没权限 ==")
with Net() as net:
    hint, err = safe("record_failure_hint", CFG,
                     "code=12607; msg=spaceengine/database: permission denied", DEAD)
    ok(err is None and "申请" not in str(hint) and "节点" in str(hint)
       and "不是" in str(hint),
       "TC-PRM-01 目标表节点已不存在时不给申请链接", f"{err}, hint={hint}")
    ok("records push" in str(hint), "TC-PRM-02 说明本地留痕与补报路径", hint)
with Net(dead_ids=()) as net:
    hint, err = safe("record_failure_hint", CFG,
                     "code=12607; msg=spaceengine/database: permission denied", GOOD)
    ok("申请" in str(hint), "TC-PRM-03 真权限错误仍给申请链接", hint)
hint, err = safe("record_failure_hint", CFG, "TEMPORARY_ERROR: upstream failed", DEAD)
ok(hint == "" and err is None, "TC-PRM-04 非权限错误不加提示", f"{err}, {hint}")
ok("申请" in R.perm_hint(CFG, "code=12607 permission denied"),
   "TC-PRM-05 perm_hint 本身不回归")

print("== 3. TC-MTH-01..08 元信息行不算维度 ==")
NINE = """## 二、整体结论
【二卡总分】99／100分
【维度一】12／12分
【维度二】11／12分
【维度三】12／12分
【维度四】11／12分
【维度五】10／10分
【维度六】10／10分
【维度七】11／12分
【维度八】11／12分
【维度九】11／12分
"""
m = R.check_report_math(NINE + "【本次得分及关卡状态】99分\n")
ok(m["dims"] == 9, "TC-MTH-01 九个维度仍是 9 个", m)
ok(abs(m["sum"] - 99.0) < 0.01, "TC-MTH-02 加和不再翻倍成 198", m)
ok(m["scale"] == "", "TC-MTH-03 不再生成假的「满分折算」说明", m)
ok(m["ok"] is True, "TC-MTH-04 自洽报告仍判通过", m)

m100 = R.check_report_math(NINE.replace("【二卡总分】99／100分", "【二卡总分】100／100分")
                           .replace("【维度二】11／12分", "【维度二】12／12分")
                           + "【本次得分及关卡状态】100分\n")
ok(m100["dims"] == 9 and abs(m100["sum"] - 100.0) < 0.01,
   "TC-MTH-05 100 分那份事故报告也不再翻倍", m100)

m2 = R.check_report_math(NINE + "【卡点得分】20／20分\n")
ok(m2["dims"] == 10, "TC-MTH-06 真维度【卡点得分】20／20 不被误排", m2)

for label in ("【本次得分】99分", "【上次得分】86分", "【关卡状态说明】99分",
              "【评分等级】99分", "【通过线】90分"):
    mm = R.check_report_math(NINE + label + "\n")
    ok(mm["dims"] == 9, f"TC-MTH-07 排除元信息行 {label}", mm)

bad = NINE.replace("【维度九】11／12分", "【维度九】4／12分")
mb = R.check_report_math(bad)
ok(mb["ok"] is False, "TC-MTH-08 真算错的报告仍拦得住", mb)

print("== 4. TC-CFG-01..03 配置与说明同步（防止改完代码又漏改文档） ==")
import policy_guard as PG
ok(PG.RECORDS_TARGET.get("database_id") != "vyXtNZHhdaiemU2OpGCiHr",
   "TC-CFG-01 不再下发已失效的主表 id", PG.RECORDS_TARGET.get("database_id"))
ok(PG.RECORDS_TARGET.get("database_id") in
   (PG.RECORDS_TARGET.get("database_url") or ""),
   "TC-CFG-02 database_url 与 id 一致")
skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("不要一律当成「没权限」" in skill and "配置失效" in skill,
   "TC-CFG-03 文档写明 12607 不一定是权限问题")

print()
print(f"test_2122: {PASS} passed, {FAIL} failed")
sys.exit(1 if FAIL else 0)
