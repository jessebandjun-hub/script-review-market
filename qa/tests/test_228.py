# -*- coding: utf-8 -*-
"""v2.2.8 回归：审核记录表「审核时间」整列空白。

11-13 排查：表里「审核时间」是 **date 字段**，而 records/settings.json 里声明成
text，写入时拼的是 {"text": "2026-11-13 09:00:00"}。批量写表即使单条被拒 HTTP
也是 200、results[].success 还是 true，值被服务端静默丢掉 —— 于是 55 行记录里
只有手工填的 3 行有时间。实测同一批两条 add：text 那条读回来是 None，date 那条
正常落库。

修法不是把 settings.json 改成 date（老表可能是 text、建表时类型也会退化），而是
**写表前读一次目标表的真实字段类型，按类型编码**；读不到就沿用声明（查不到 ≠ 没有）。

覆盖 TC-REC-TS-01..20。全程离线：space_call 一律桩掉，零出网。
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


tmp = Path(tempfile.mkdtemp(prefix="sr-228-"))
cfg = {"_workspace": tmp}

_orig = {n: getattr(R, n) for n in
         ("space_call", "date_folder", "day_database", "whoami", "account_label")}


class Space:
    """按 api 分派；fields 决定 get-database 回什么，fail_db 模拟主表失效。"""

    def __init__(self, fields=None, fail_db=False):
        self.calls = []
        self.fields = fields if fields is not None else []
        self.fail_db = fail_db
        self.added = []

    def __call__(self, api, body=None, timeout=0, cfg=None, **kw):
        self.calls.append((api, dict(body or {})))
        if api == "space.database.get-database":
            if self.fail_db:
                raise R.SpaceError("api_error", "11510 node not found")
            return {"properties": [dict(p) for p in self.fields]}
        if api == "space.database.batch-add-records":
            self.added.append((body or {}).get("records") or [])
            return {"results": [{"index": 0, "success": True, "id": "r1"}]}
        return {}

    def n(self, api):
        return sum(1 for a, _ in self.calls if a == api)


FIELDS_TABLE = [                        # 线上真实的表结构（节选自 11-13 表）
    {"name": "使用者", "type": "text"},
    {"name": "得分", "type": "number"},
    {"name": "审核时间", "type": "date"},
    {"name": "剧本文件", "type": "text"},
    {"name": "当天第几次", "type": "number"},
]

FMAP = {                                # 策略包下发的 settings.json 里的 fields
    "ts": {"name": "审核时间", "type": "text"},
    "user": {"name": "使用者", "type": "text"},
    "score": {"name": "得分", "type": "number"},
    "attempt": {"name": "当天第几次", "type": "number"},
    "file": {"name": "剧本文件", "type": "text"},
}

REC = {"ts": "2026-11-13 09:00:00", "score": 92, "attempt": 2,
       "user": "测试（u1）", "file": "《测试》.docx", "mode": "live"}


def reset_cache():
    R._FIELD_TYPES.clear()


# ---------------------------------------------------------------- 1. 时间编码
print("== 1. TC-REC-TS-01..04 时间串转 date 字段要的 ISO（带本地偏移）==")
v = R._as_date_value("2026-11-13 09:00:00")
ok(v.startswith("2026-11-13T09:00:00"), "本地时间串带偏移输出", v)
ok(datetime.fromisoformat(v).hour == 9, "转回来还是 9 点（不是被当 UTC）", v)
ok(R._as_date_value("2026-11-13").startswith("2026-11-13T00:00:00"), "只有日期也能用")
ok(R._as_date_value("2026-11-13T09:00:00Z") == "2026-11-13T09:00:00Z", "已是 ISO 原样放行")
bad = 0
for junk in ("", None, "—", "刚刚"):
    try:
        R._as_date_value(junk)
    except ValueError:
        bad += 1
ok(bad == 4, "空/破折号/非时间一律抛 ValueError（上层跳过该字段，不写脏值）")

# ---------------------------------------------------------------- 2. 行构造
print("== 2. TC-REC-TS-05..09 按表结构编码，而不是按 settings 声明 ==")
reset_cache()
row = R._row_of(REC, FMAP)
ok(row["审核时间"] == {"text": "2026-11-13 09:00:00"},
   "没读到表结构时沿用声明（老行为不变）", row.get("审核时间"))

row = R._row_of(REC, FMAP, types={p["name"]: p["type"] for p in FIELDS_TABLE})
ok("date" in row["审核时间"], "表里是 date 就写 date 结构", row.get("审核时间"))
ok(row["审核时间"]["date"].startswith("2026-11-13T09:00:00"), "值带偏移", row["审核时间"])
ok(row["得分"] == {"number": 92}, "数字字段照旧", row.get("得分"))

as_text = {p["name"]: p["type"] for p in FIELDS_TABLE}
as_text["审核时间"] = "text"
row = R._row_of(REC, FMAP, types=as_text)
ok(row["审核时间"] == {"text": "2026-11-13 09:00:00"},
   "表被改成文本字段时写 text（不倒退）", row.get("审核时间"))

as_text["得分"] = "text"
row = R._row_of(REC, FMAP, types=as_text)
ok(row["得分"] == {"text": "92"}, "以表为准：声明 number、表是 text 就写文本", row.get("得分"))

row = R._row_of({"ts": "—", "score": 90}, FMAP,
                types={p["name"]: p["type"] for p in FIELDS_TABLE})
ok("审核时间" not in row, "时间串不合法时这一格不写，不塞脏值", row.get("审核时间"))
ok(row["得分"] == {"number": 90}, "其他字段照写（不为一个坏值丢整行）")

# ---------------------------------------------------------------- 3. 读表结构
print("== 3. TC-REC-TS-10..13 读一次表结构，失败不拦人 ==")
reset_cache()
sp = Space(FIELDS_TABLE)
R.space_call = sp
t = R._field_types(cfg, "DB-A")
ok(t.get("审核时间") == "date" and t.get("使用者") == "text", "读到真实字段类型", t)
R._field_types(cfg, "DB-A")
ok(sp.n("space.database.get-database") == 1, "同一张表只读一次（批量补报不打爆接口）")
ok(R._field_types(cfg, "DB-A") is t, "缓存命中返回同一份")

reset_cache()
sp = Space(fail_db=True)
R.space_call = sp
empty = R._field_types(cfg, "DB-B")
ok(empty == {}, "表读不到时给空映射（查不到 ≠ 没有）")
R._field_types(cfg, "DB-B")
ok(sp.n("space.database.get-database") == 1, "读失败也不反复超时重试")
ok(R._field_types(cfg, "") == {}, "没有表 id 直接返回空，不发请求")

# ---------------------------------------------------------------- 4. 端到端
print("== 4. TC-REC-TS-14..18 push_record 全链路 ==")
R.date_folder = lambda cfg=None, sid="", day=None: "FOLDER"
R.day_database = lambda cfg=None, sid="", folder="", day=None: "DB1"
R.whoami = lambda cfg=None: {"uid": "u1"}
R.account_label = lambda cfg=None: "测试（u1）"


def push(space, rec=None):
    R.space_call = space
    rec = rec if rec is not None else dict(REC)
    good, why = R.push_record(cfg, rec, FMAP,
                              {"space_id": "SP", "database_id": "DB1"},
                              want_report=False)
    return good, why, rec


reset_cache()
sp = Space(FIELDS_TABLE)
good, why, _ = push(sp)
ok(good is True, "记录写入成功", why)
rows = sp.added[-1]
ok("审核时间" in rows[0], "行里有审核时间", list(rows[0]))
ok("date" in rows[0]["审核时间"], "端到端落的是 date 结构（不是被静默丢掉的 text）",
   rows[0]["审核时间"])
ok(rows[0]["审核时间"]["date"].startswith("2026-11-13T09:00:00"),
   "时间值不变形", rows[0]["审核时间"]["date"])

reset_cache()
sp = Space(fail_db=True)
good, why, _ = push(sp)
ok(good is True, "读不到表结构时记录照写（不因为读表失败丢记录）", why)
ok("text" in sp.added[-1][0]["审核时间"], "退回声明里的 text 写法", sp.added[-1][0]["审核时间"])

reset_cache()
sp = Space(FIELDS_TABLE)
rec = dict(REC)
rec["ts"] = "—"
good, why, _ = push(sp, rec)
ok(good is True, "坏时间不拦记录", why)
ok("审核时间" not in sp.added[-1][0], "坏时间不留空格子，其他列完好",
   list(sp.added[-1][0]))

# ---------------------------------------------------------------- 5. 防回退
print("== 5. TC-REC-TS-19..20 源码不再写死声明类型 ==")
src = (SRC / "scripts" / "review.py").read_text(encoding="utf-8", errors="replace")
ok("types=_field_types(cfg, db_id)" in src, "push_record 按真实表结构编码")
ok("def _field_types(" in src and "def _as_date_value(" in src, "两个新函数都在")

# ---------------------------------------------------------------- 还原
for k, v in _orig.items():
    setattr(R, k, v)
R._FIELD_TYPES.clear()

print(f"\n=== v2.2.8 离线回归：{PASS} 通过 / {FAIL} 失败 ===")
sys.exit(1 if FAIL else 0)
