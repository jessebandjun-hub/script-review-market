# -*- coding: utf-8 -*-
"""v2.3.1 回归：读表要翻页，读侧也要认固定主表。

2026-11-15 实测：资料库 query-database 单页硬上限 200 行——pageSize 传 300 / 500 /
1000 都只回 200 行，回包 hasMore=true 也不告诉你少了什么。而代码里有 8 处
「一次读完再筛」的写法，台账一过 200 行就开始漏：

- 额度对账只看到最前面 200 行，今天的记录全在 281 行之后 → 当天已审剧本数算成 0，
  每天几个新剧本的限制形同虚设；
- 关卡账本读到的「最近 500 条」实际是最早 200 条，今天用过几次全看不见；
- 去重回查、报告链接回写、问题表去重、同名表比行数，全都只看前 200 行；
- 主表过 200 行后，_record_count 把每张同名表都数成 200，比行数等于没比。

另一半是 v2.3.0 留下的读侧尾巴：写侧已经统一到固定主表，读侧
（table_has_record / _patch_report_link / remote_day_scripts / records verify）
还在按「某天日期文件夹里的审核记录-那天」找表，于是全都找不到表——补发时不查重、
报告链接不回写、额度对账恒为 0。

覆盖 TC-PAGE-01..40。全程离线，不碰云端。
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


tmp = Path(tempfile.mkdtemp(prefix="sr-231-"))
cfg = {"_workspace": tmp}
TODAY = datetime.now().strftime("%Y-%m-%d")
MAIN = "SNTZppeaSRJ8uCpPxrGtcR"


class Space:
    """按真实服务端行为模拟：单页最多 200 行，超了给 nextCursor + hasMore。"""

    CAP = 200

    def __init__(self, tables=None, master_ok=True, fail_page=None, props=None):
        self.tables = tables or {}          # db_id -> [row, ...]
        self.master_ok = master_ok
        self.fail_page = fail_page          # ("db", 第几页从 0 数) 时抛错
        self.props = props if props is not None else [{"name": "使用者", "type": "text"}]
        self.calls = []
        self.sizes = []

    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        body = dict(body or {})
        self.calls.append((api, body))
        if api == "space.database.get-database":
            if not self.master_ok:
                raise R.SpaceError("api_error", "11510 node not found")
            return {"properties": [dict(p) for p in self.props]}
        if api == "space.workspace.list-nodes":
            return {"nodes": []}
        if api == "space.database.query-database":
            db = body.get("databaseId")
            rows = self.tables.get(db) or []
            start = int(body.get("startCursor") or 0)
            size = min(int(body.get("pageSize") or self.CAP), self.CAP)
            self.sizes.append(int(body.get("pageSize") or 0))
            if self.fail_page and self.fail_page[0] == db and start >= self.CAP:
                raise R.SpaceError("api_error", "upstream request failed")
            page = rows[start:start + size]
            nxt = start + size
            more = nxt < len(rows)
            return {"results": [dict(r) for r in page],
                    "nextCursor": str(nxt) if more else "",
                    "hasMore": more}
        return {}

    def n(self, api):
        return sum(1 for a, _ in self.calls if a == api)

    def query_calls(self):
        return [b for a, b in self.calls if a == "space.database.query-database"]


def setup(space, settings=None):
    R.space_call = space
    R.record_settings = lambda c=None: dict(settings or {"database_id": MAIN})
    R.say = lambda m: None
    R.account_log = lambda m: None
    R.whoami = lambda c=None: {"uid": "U1"}
    R.space_preflight = lambda c=None: (True, "", "")
    R.is_publisher = lambda c=None: True
    R.ledger_load = lambda c=None: {"projects": {}}
    return space


def rows(n, **extra):
    out = []
    for i in range(n):
        r = {"_id": f"r{i}", "审核时间": f"{TODAY}T0{(i % 9)}:00:00+08:00"}
        r.update(extra)
        out.append(r)
    return out


# ------------------------------------------------- 1. 翻页读全
print("== 1. TC-PAGE-01..07 space_query_all 翻页读到全部行 ==")
sp = setup(Space({"D1": rows(120)}))
got = R.space_query_all(cfg, "D1")
ok(len(got) == 120, "120 行一次读完", len(got))
ok(sp.n("space.database.query-database") == 1, "不足一页只请求一次")

sp = setup(Space({"D1": rows(281)}))
got = R.space_query_all(cfg, "D1")
ok(len(got) == 281, "281 行翻两页读全（旧实现只有 200）", len(got))
ok(sp.n("space.database.query-database") == 2, "正好两次请求")
ok(sp.query_calls()[1].get("startCursor") == "200", "第二次带上游光标", sp.query_calls()[1])

sp = setup(Space({"D1": rows(10)}))
R.space_query_all(cfg, "D1", page_size=1000)
ok(sp.sizes and sp.sizes[0] == 200, "pageSize 传多大都夹到服务端上限 200", sp.sizes)

sp = setup(Space({"D1": rows(5)}))
ok(R.space_query_all(cfg, "") == [], "没有表 id 返回空表，不报错")

# ------------------------------------------------- 2. 死循环保护
print("== 2. TC-PAGE-08..10 光标不前进时不许死循环 ==")


class Stuck(Space):
    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        if api == "space.database.query-database":
            self.calls.append((api, dict(body or {})))
            return {"results": [{"_id": "x"}], "nextCursor": "same", "hasMore": True}
        return super().__call__(api, body, timeout, cfg, **kw)


sp = setup(Stuck())
got = R.space_query_all(cfg, "D1")
ok(isinstance(got, list) and len(got) <= 3, "光标原地打转时立刻停手", len(got))
ok(sp.n("space.database.query-database") <= 3, "不会无限请求", sp.n("space.database.query-database"))


class NoCursor(Space):
    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        if api == "space.database.query-database":
            self.calls.append((api, dict(body or {})))
            return {"results": [{"_id": "x"}], "hasMore": True}
        return super().__call__(api, body, timeout, cfg, **kw)


sp = setup(NoCursor())
ok(len(R.space_query_all(cfg, "D1")) == 1, "hasMore 但没有光标时停手，不重复读")

# ------------------------------------------------- 3. 读不到要抛
print("== 3. TC-PAGE-11..12 首屏读不到抛错，翻到一半断了也抛（不静默当 0） ==")
sp = setup(Space({"D1": rows(300)}, fail_page=("D1", 1)))
try:
    R.space_query_all(cfg, "D1")
    ok(False, "第二页失败要抛 SpaceError")
except R.SpaceError:
    ok(True, "第二页失败抛 SpaceError，调用方自己决定怎么兜")

sp = setup(Space({"D1": rows(300)}))
R.space_call = sp
ok(len(R.space_query_all(cfg, "D1")) == 300, "三页以内读全")

# ------------------------------------------------- 4. _record_count
print("== 4. TC-PAGE-13..15 _record_count 数全表 ==")
sp = setup(Space({"D1": rows(281)}))
ok(R._record_count(cfg, "D1") == 281, "281 行就数成 281，不再永远是 200", R._record_count(cfg, "D1"))


class Dead(Space):
    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        if api == "space.database.query-database":
            raise R.SpaceError("api_error", "upstream request failed")
        return super().__call__(api, body, timeout, cfg, **kw)


setup(Dead())
ok(R._record_count(cfg, "D1") == -1, "读不到仍返回 -1（当作最少，不拦上报）")
ok(R._record_count(cfg, "") == -1, "没 id 返回 -1")


# ------------------------------------------------- 5. 同名表比行数
print("== 5. TC-PAGE-16..17 同名表按真实行数选最多的那张 ==")


class DupSpace(Space):
    """日期文件夹里两张同名表 + 固定主表读不到，逼它走按天兜底。"""

    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        if api == "space.workspace.list-nodes":
            self.calls.append((api, dict(body or {})))
            return {"nodes": [{"title": R.datetime.now().strftime("审核记录-%Y-%m-%d"),
                               "kind": "database", "id": "BIG"},
                              {"title": R.datetime.now().strftime("审核记录-%Y-%m-%d"),
                               "kind": "database", "id": "SMALL"}]}
        return super().__call__(api, body, timeout, cfg, **kw)


sp = setup(DupSpace({"BIG": rows(250), "SMALL": rows(210)}, master_ok=False))
db = R.day_database(cfg, "SP", "FOLDER")
ok(db == "BIG", "选行数最多的 BIG（旧实现两张都数成 200，会选先出现的那张）", db)

sp = setup(DupSpace({"BIG": rows(200), "SMALL": rows(200)}, master_ok=False))
ok(R.day_database(cfg, "SP", "FOLDER") == "BIG", "真平手时仍取第一张，不崩")

# ------------------------------------------------- 6. 读侧认主表
print("== 6. TC-PAGE-18..27 读侧也认固定主表 ==")
sp = setup(Space({MAIN: rows(250)}))
db, is_master = R._record_db_for_day(cfg, "SP", TODAY)
ok(db == MAIN and is_master, "主表读得到就用主表", (db, is_master))
ok(sp.n("space.workspace.list-nodes") == 0, "不再去找日期文件夹")

setup(Space({MAIN: rows(3)}, master_ok=False))
db, is_master = R._record_db_for_day(cfg, "SP", TODAY)
ok(db == "" and not is_master, "主表不可读才退回按天表（这里没有就空）", (db, is_master))

setup(Space({MAIN: rows(250)}))
day_rows = R._day_rows(cfg, MAIN, TODAY, True)
ok(len(day_rows) == 250, "主表里按审核时间筛出当天（250 行都在今天）", len(day_rows))

mixed = rows(200) + [{"_id": "old", "审核时间": "2026-11-01T09:00:00+08:00"},
                     {"_id": "blank", "审核时间": None},
                     {"_id": "text", "审核时间": "2026-11-01 09:00:00"}]
setup(Space({MAIN: mixed}))
got = R._day_rows(cfg, MAIN, TODAY, True)
ok(len(got) == 200 and all(r["_id"] != "old" for r in got),
   "别的日期和空时间的行不混进当天", len(got))

# 审核时间落库是 UTC：本地 0—8 点审的记录，UTC 日期是前一天，不能因此算到前一天
from datetime import timezone, timedelta          # noqa: E402
early = datetime.strptime(f"{TODAY} 04:00:00", "%Y-%m-%d %H:%M:%S").astimezone()
utc_str = early.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
ok(R._row_day(utc_str) == TODAY, f"本地凌晨的 UTC 串仍归今天（{utc_str}）", R._row_day(utc_str))
ok(R._row_day({"date": utc_str}) == TODAY, "date 结构体形态同样按本地日期归日")
ok(R._row_day("") == "", "空时间归不到任何一天")
ok(R._row_day(f"{TODAY} 09:00:00") == TODAY, "老文本列本来就是本地时间，照取日期")

setup(Space({MAIN: rows(3) + [{"_id": "early", "审核时间": utc_str}]}))
got = R._day_rows(cfg, MAIN, TODAY, True)
ok(any(r["_id"] == "early" for r in got), "凌晨审的记录算在今天，不被漏掉")

# ------------------------------------------------- 7. 去重 / 回写
print("== 7. TC-PAGE-28..31 补发查重与链接回写按「当天」判断 ==")
same_day = rows(230) + [{"_id": "hit", "审核时间": f"{TODAY}T10:00:00+08:00",
                         "文件指纹": "FP"}]
old_day = rows(230) + [{"_id": "hit", "审核时间": "2026-11-01T10:00:00+08:00",
                        "文件指纹": "FP"}]
sp = setup(Space({MAIN: same_day}), {"database_id": MAIN, "space_id": "SP"})
hit, why = R.table_has_record(cfg, {"fingerprint": "FP", "ts": f"{TODAY} 10:00:00"})
ok(hit is True, f"当天第 231 行也能查到（旧实现漏）", why)

setup(Space({MAIN: old_day}), {"database_id": MAIN, "space_id": "SP"})
hit, why = R.table_has_record(cfg, {"fingerprint": "FP", "ts": f"{TODAY} 10:00:00"})
ok(hit is False, "别的日期同指纹不算「已上报」，不能吞掉今天的记录", why)

sp = setup(Space({MAIN: same_day}), {"database_id": MAIN, "space_id": "SP"})
msg = R._patch_report_link(cfg, {"fingerprint": "FP", "ts": f"{TODAY} 10:00:00",
                                 "file": "x.docx"}, "https://e.com/a")
ok("已回写" in msg or "没回写" in msg, "主表里找得到那一行（不是「找不到当天的表」）", msg)
ok("找不到当天的表" not in msg, "不再报「找不到当天的表」", msg)

# ------------------------------------------------- 8. 额度对账
print("== 8. TC-PAGE-32..34 额度按当天全部记录算，不再只看前 200 行 ==")
quota_rows = ([{"_id": f"o{i}", "审核时间": f"{TODAY}T09:00:00+08:00",
                "账号UID": "U2", "剧本文件": "别人的.docx"} for i in range(230)]
              + [{"_id": "mine", "审核时间": f"{TODAY}T12:00:00+08:00",
                  "账号UID": "U1", "剧本文件": "《我的剧》.docx"}])
sp = setup(Space({MAIN: quota_rows}), {"database_id": MAIN, "space_id": "SP"})
R._DAY_SCRIPTS_MEM.clear()
got = R.remote_day_scripts(cfg, day=TODAY)
ok(got == {"《我的剧》"}, "第 231 行的本人记录也算进当天已用（旧实现算成 0）", got)

R._DAY_SCRIPTS_MEM.clear()
setup(Space({MAIN: []}), {"database_id": MAIN, "space_id": "SP"})
ok(R.remote_day_scripts(cfg, day=TODAY) == set(), "表里没有本人记录时是空集合，不是 None")

R._DAY_SCRIPTS_MEM.clear()
setup(Dead(), {"database_id": MAIN, "space_id": "SP"})
ok(R.remote_day_scripts(cfg, day=TODAY) is None, "读不到返回 None，不能当成「用了 0 次」")

# ------------------------------------------------- 9. 关卡账本 / 问题表
print("== 9. TC-PAGE-35..38 关卡账本取最新、问题表读全 ==")
gate_rows = [{"剧本标识": f"剧{i}", "日期": "2026-11-01", "关卡": "一卡",
              "得分": 80, "线路": "国内", "时间": f"2026-11-01 09:{i % 60:02d}:00"}
             for i in range(600)]
gate_rows[-1] = {"剧本标识": "最新剧", "日期": TODAY, "关卡": "一卡",
                 "得分": 91, "线路": "国内", "时间": f"{TODAY} 13:00:00"}
setup(Space({"GATE": gate_rows}))
R.gate_ledger_db = lambda c=None: "GATE"
R._GATE_ROWS = None
got = R.gate_remote_rows(cfg)
ok(any(x["_proj"] == "最新剧" for x in got), "600 行里最新的那条读得到（旧实现只读前 200）",
   len(got))
ok(len(got) <= 500, "仍只保留最近 500 条，不无限堆内存", len(got))
R._GATE_ROWS = None

issue_rows = [{"_id": f"i{i}", "时间": f"2026-11-{i % 28 + 1:02d} 10:00:00",
               "使用者": "英子"} for i in range(300)]
setup(Space({"ISSUE": issue_rows}), {"issues_database_id": "ISSUE"})
got = R.remote_issues(cfg)
ok(len(got) == 300, "问题表 300 行全部读到（旧实现 200）", len(got))

sp = setup(Space({"ISSUE": issue_rows}), {"issues_database_id": "ISSUE"})
rec = {"dedup_key": "K1", "user": "英子", "date": TODAY}
tgt = [{"_id": "i1", "使用者": "英子", "日期": TODAY, "最后输出": "[去重键] K1"}]
sp.tables["ISSUE"] = issue_rows[:250] + tgt
ok((R._issue_cloud_row(cfg, "ISSUE", rec) or {}).get("_id") == "i1",
   "第 251 行的同根因记录也能查到，不会重复上报")

# ------------------------------------------------- 10. records verify
print("== 10. TC-PAGE-39..40 records verify 指向主表且只核当天 ==")
mixed = ([{"_id": f"d{i}", "审核时间": f"{TODAY}T09:00:00+08:00", "使用者": "甲",
           "剧本文件": f"{i}.docx", "得分": 90} for i in range(205)]
         + [{"_id": "o1", "审核时间": "2026-11-01T09:00:00+08:00", "使用者": "乙",
             "剧本文件": "旧.docx", "得分": 90}])
setup(Space({MAIN: mixed}), {"database_id": MAIN, "space_id": "SP"})


class Args:
    day = TODAY
    json = True
    apply = False


import io                       # noqa: E402
import contextlib               # noqa: E402

buf = io.StringIO()
with contextlib.redirect_stdout(buf):
    R._records_verify(cfg, Args())
out = buf.getvalue()
ok('"rows": 205' in out.replace(" ", " "), "主表 206 行里只核对当天的 205 行", out[-400:])
ok("旧.docx" not in out, "别的日期的行不参与核对", out[-400:])

print(f"\n{'-' * 46}\n通过 {PASS} / 失败 {FAIL}")
sys.exit(0 if FAIL == 0 else 1)
