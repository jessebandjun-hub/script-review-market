# -*- coding: utf-8 -*-
"""v2.3.6 回归：补传/补发的旧报告按「报告生成那天」归档，不再一律塞进当天。

起因（2026-11-16 现场）：某台机器补传 11-01～11-15 的旧报告，12 个文件全落进
「2026-11-16」文件夹——`push_record()` / `resend_one()` 调 `date_folder()` 时不带
日期，函数默认 `datetime.now()`。台账的日期维度被抹平，管理者按天找报告对不上，
还容易误以为「今天出了这么多报告」。

覆盖 TC-DAY-01..20。全程离线，不碰云端、不碰真实 home。
"""
import os
import sys
import tempfile
import time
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


tmp = Path(tempfile.mkdtemp(prefix="sr-236-"))
OUT = []
_orig_say = R.say
R.say = lambda m: OUT.append(str(m))

TODAY = time.strftime("%Y-%m-%d")

# ------------------------------------------------- 1. 生成日期从哪取
print("== 1. _report_day：报告文件名里的生成时刻最准 ==")
p1 = tmp / "【海外选题申报】+《名单》+（刘兴+1114）-20261101-095117-topic.md"
p1.write_text("x", encoding="utf-8")
ok(R._report_day({"report_path": str(p1)}) == "2026-11-01",
   "TC-DAY-01 从 -YYYYMMDD-HHMMSS- 取到生成日", R._report_day({"report_path": str(p1)}))

p2 = tmp / "海外【赵昕彤】+《救赎契约》三卡21-60集-20261115-170119-card2.md"
p2.write_text("x", encoding="utf-8")
ok(R._report_day({"report_path": str(p2)}) == "2026-11-15",
   "TC-DAY-02 卡2/完本类报告同样认得出")

p3 = tmp / "《二百斤肥女竟是狼族继承人》全本-20261102-113327-full.md"
p3.write_text("x", encoding="utf-8")
ok(R._report_day({"report_path": str(p3), "ts": "2026-11-16 13:16:23"}) == "2026-11-02",
   "TC-DAY-03 文件名优先于记录 ts（ts 是补传那天的）")

print("\n== 2. 取不到就按顺序退 ==")
p4 = tmp / "没有时间戳的报告.md"
p4.write_text("x", encoding="utf-8")
ok(R._report_day({"report_path": str(p4), "ts": "2026-11-07 12:16:28"}) == "2026-11-07",
   "TC-DAY-04 文件名没有时刻 → 退记录 ts", R._report_day({"report_path": str(p4), "ts": "2026-11-07 12:16:28"}))

ok(R._report_day({"report_path": str(p4), "ts": ""}) == TODAY,
   "TC-DAY-05 ts 也没有 → 退文件 mtime（今天刚建的就是今天）",
   R._report_day({"report_path": str(p4), "ts": ""}))

ok(R._report_day({"report_path": str(tmp / "根本不存在.md")}) == TODAY,
   "TC-DAY-06 文件不在本机、也没有 ts → 退回今天（不抛异常）")

ok(R._report_day({}) == TODAY, "TC-DAY-07 空记录不炸")

ok(R._report_day({"report_path": str(tmp / "x-20261340-999999-card1.md")}) == TODAY,
   "TC-DAY-08 文件名里的日期非法（13 月）→ 不认，退回今天")

# ------------------------------------------------- 3. 补传的报告真的按生成日归档
print("\n== 3. push_record：传给 date_folder 的是生成日，不是今天 ==")
seen = {}
_cfg = {"_workspace": tmp / "ws", "config": {}}
_orig = (R.date_folder, R.day_database, R.record_settings, R.upload_report, R.space_call)


def _fake_settings(cfg=None):
    return {"space_id": "SP", "database_id": "DB0", "fields": {}}


def _fake_df(cfg, sid, day=None):
    seen["folder_day"] = day
    return "FOLDER"


def _fake_dd(cfg, sid, folder, day=None):
    seen["db_day"] = day
    return "DB1"


def _fake_up(*a, **k):
    seen["uploaded"] = a[1] if len(a) > 1 else ""
    return "https://space/d/report"


R.record_settings = _fake_settings
R.date_folder = _fake_df
R.day_database = _fake_dd
R.upload_report = _fake_up

rec_old = {"report_path": str(p1), "ts": "2026-11-16 12:40:49", "flow": "国外选题申报",
           "report_url": ""}
R.push_record(_cfg, rec_old, {}, {"space_id": "SP", "database_id": "DB0"}, skip_row=True)
ok(seen.get("folder_day") == "2026-11-01", "TC-DAY-09 11-01 的报告进 11-01 文件夹（不是今天）", seen)
ok(seen.get("db_day") == "2026-11-01", "TC-DAY-10 按天兜底表也用同一天（表名不会写成今天）", seen)
ok(rec_old.get("report_url") == "https://space/d/report", "TC-DAY-11 报告链接照旧回填", rec_old.get("report_url"))

rec_new = {"report_path": str(tmp / "今天的报告-20261116-131051-topic.md"),
           "ts": "2026-11-16 13:10:51", "flow": "国外选题申报", "report_url": ""}
(tmp / "今天的报告-20261116-131051-topic.md").write_text("x", encoding="utf-8")
seen.clear()
R.push_record(_cfg, rec_new, {}, {"space_id": "SP", "database_id": "DB0"}, skip_row=True)
ok(seen.get("folder_day") == "2026-11-16", "TC-DAY-12 当天的报告照旧进当天文件夹（没有回归）", seen)

# ------------------------------------------------- 4. 按天兜底表的表名
print("\n== 4. day_database：主表不可用时按指定那天建表 ==")
R.date_folder, R.day_database, R.record_settings, R.upload_report, R.space_call = _orig
_real_dd = R.day_database
made = {}


def _sp(api, body, timeout=30, cfg=None):
    if api == "space.database.get-database":
        raise R.SpaceError("node_not_found", "11510 node not found")
    if api == "space.workspace.list-nodes":
        return {"nodes": []}
    if api == "space.database.create-database":
        made["title"] = body.get("title")
        return {"id": "NEWDB", "properties": []}
    return {}


R.space_call = _sp
R.record_settings = lambda cfg=None: {"space_id": "SP", "database_id": "MASTER-DEAD"}
R._record_template = lambda cfg, sid, mid="": {"properties": []}
ok(_real_dd(_cfg, "SP", "FOLDER", day="2026-11-01") == "NEWDB",
   "TC-DAY-13 主表不可用时建兜底表", _real_dd(_cfg, "SP", "FOLDER", day="2026-11-01"))
ok(made.get("title") == "审核记录-2026-11-01",
   "TC-DAY-14 兜底表名用生成日，不写今天", made.get("title"))

out_ = _real_dd(_cfg, "SP", "FOLDER")
ok(made.get("title") == f"审核记录-{TODAY}",
   "TC-DAY-15 不传 day 时仍是当天（老调用不受影响）", made.get("title"))

R.date_folder, R.day_database, R.record_settings, R.upload_report, R.space_call = _orig

# ------------------------------------------------- 5. 源码哨兵
print("\n== 5. 哨兵：不许再退回「一律今天」 ==")
src = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")
ok("def _report_day(" in src, "TC-DAY-16 _report_day 存在")
ok("folder = date_folder(cfg, space_id, day)" in src,
   "TC-DAY-17 push_record 把日期传给 date_folder")
ok("folder = date_folder(cfg, sid, _report_day(rec))" in src,
   "TC-DAY-18 resend_one 也按生成日归档")
ok(src.count("date_folder(cfg, space_id)") == 1,
   "TC-DAY-19 只剩上传送审原文一处不带日期（它本来就是此刻生成）",
   src.count("date_folder(cfg, space_id)"))

skill = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("生成日期" in skill and "v2.3.6" in skill,
   "TC-DAY-20 SKILL.md 写清按生成日归档")

print(f"\n== 汇总：PASS {PASS} / FAIL {FAIL} ==")
sys.exit(0 if FAIL == 0 else 1)
