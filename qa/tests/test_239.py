# -*- coding: utf-8 -*-
"""v2.3.9 回归：每天的审核记录另出一份「当日清单」。

起因（2026-11-16 用户）：主表一天天变长、一屏 30 列，管理者打开得在一张表里
翻自己那天那几条，「看不过来」。资料库没有视图/分组接口，只能在日期文件夹里
每天另放一份摘录：一行一条、只留 6 列，点开当天文件夹就看完。

三条边界必须成立：
  1) 清单只是**展示副本**：台账照旧写主表，查重/额度对账/verify 一律不看它；
  2) 同一天重复刷新**原地覆盖同一个文档**（create-doc 带 nodeBlockId），
     一天审二十条也只留一份，不许堆出一排「审核清单」；
  3) 清单读失败、写失败都不许拦上报——它是给人看的，不是账。

覆盖 TC-BRIEF-01..38。全程离线，不碰云端、不碰真实 home。
"""
import os
import sys
import tempfile
from datetime import datetime, timezone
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


tmp = Path(tempfile.mkdtemp(prefix="sr-239-"))
OUT = []
R.say = lambda m: OUT.append(str(m))

TODAY = datetime.now().strftime("%Y-%m-%d")
SRC_TEXT = "\n".join(
    p.read_text(encoding="utf-8")
    for p in [SRC / "scripts" / "review.py", *sorted((SRC / "scripts").glob("sr_*.py"))]
)
SKILL_TEXT = (SRC / "SKILL.md").read_text(encoding="utf-8")

FMAP = {"ts": {"name": "审核时间"}, "user": {"name": "使用者"},
        "file": {"name": "剧本文件"}, "flow": {"name": "流程"},
        "score": {"name": "得分"}, "conclusion": {"name": "结论"},
        "report_url": {"name": "报告链接"}}

_orig = (R.record_settings, R._record_db_for_day, R._day_rows,
         R.date_folder, R.space_call, R.push_record, R._set_rec_field,
         R.flush_wecom_outbox, R.space_preflight)


def row(hm="2026-11-16T06:29:34Z", user="伍六七（b5171b0）",
        stem="国内选题《卿卿本为霍家女》-20261116-155247-topic_cn.docx",
        flow="国内选题", score=70, concl="修改后复审",
        link="https://www.workbuddy.cn/space/d/vr5EB7CS1NNjFOkNzuWML4"):
    r = {"审核时间": hm, "使用者": user, "剧本文件": stem, "流程": flow,
         "得分": score, "结论": concl}
    if link:
        r["报告链接"] = [{"link": link, "text": stem}]
    return r


print("== 1. 函数接上了 ==")
ok(callable(getattr(R, "day_brief_markdown", None)), "TC-BRIEF-01 day_brief_markdown 已实现")
ok(callable(getattr(R, "refresh_day_brief", None)), "TC-BRIEF-02 refresh_day_brief 已实现")
ok(R.BRIEF_PREFIX == "审核清单-", "TC-BRIEF-03 文档名固定前缀", R.BRIEF_PREFIX)

print("\n== 2. 清单长什么样 ==")
md = R.day_brief_markdown([row()], FMAP, "2026-11-16")
ok("| 时间 | 第几次 | 使用者 | 剧本 | 流程 | 得分 | 结论 |" in md,
   "TC-BRIEF-04 只有七列（不是主表的 30 列）")
ok("| 14:29 " in md, "TC-BRIEF-05 审核时间转成本地时区（06:29Z → 14:29）",
   [x for x in md.splitlines() if x.startswith("| 1")])
ok("国内选题《卿卿本为霍家女》" in md and ".docx" not in md,
   "TC-BRIEF-06 剧本名去掉扩展名")
ok("-20261116-155247-topic_cn" not in md, "TC-BRIEF-07 剧本名去掉时间戳与流程后缀")
ok("](https://www.workbuddy.cn/space/d/vr5EB7CS1NNjFOkNzuWML4)" in md,
   "TC-BRIEF-08 有报告链接就做成可点的链接")
ok(R.day_brief_markdown([row(link="")], FMAP, "2026-11-16").count("](") == 0,
   "TC-BRIEF-09 没有报告链接就不硬造方括号")

md = R.day_brief_markdown([row(score=100, concl="通过"), row(score=70),
                           row(score=90, concl="通过")], FMAP, "2026-11-16")
ok("共 3 条" in md and "90 分及以上 2 条" in md and "90 分以下 1 条" in md,
   "TC-BRIEF-10 按分数分档统计（90 分线上算达标）",
   [x for x in md.splitlines() if x.startswith("共")])

md = R.day_brief_markdown([row(hm="2026-11-16T09:00:00Z"),
                           row(hm="2026-11-16T01:00:00Z")], FMAP, "2026-11-16")
lines = [x for x in md.splitlines() if x.startswith("| 0") or x.startswith("| 1")]
ok(lines[0].startswith("| 09:00") and lines[1].startswith("| 17:00"),
   "TC-BRIEF-11 按时间升序排（表里是乱序回来的）", lines)

md = R.day_brief_markdown([row(hm=""), row(hm="2026-11-16T06:29:34Z")], FMAP, "2026-11-16")
lines = [x for x in md.splitlines() if x.startswith("| ") and "---" not in x][1:]
ok(lines[-1].startswith("| —"), "TC-BRIEF-12 时间空着的排最后，不顶到最上面", lines)

md = R.day_brief_markdown([{**row(), "使用者": "", "流程": "", "得分": None}],
                          FMAP, "2026-11-16")
body = [x for x in md.splitlines() if x.startswith("| ") and "---" not in x][1]
ok(body.count("—") >= 3, "TC-BRIEF-13 缺值显示破折号，不留空格子", body)

long_name = "国内完本《" + "很长的剧名" * 12 + "》-20261116-155247-final.docx"
md = R.day_brief_markdown([row(stem=long_name)], FMAP, "2026-11-16")
ok("…" in md, "TC-BRIEF-14 超长剧名截断加省略号，不把表格撑爆")

print("\n== 3. 时间兼容 ==")
exp = datetime(2026, 11, 16, 6, 29, 34, tzinfo=timezone.utc).astimezone().strftime("%H:%M")
ok(R._row_hm("2026-11-16T06:29:34Z") == exp, "TC-BRIEF-15 UTC 的 ISO 串转本地", R._row_hm("2026-11-16T06:29:34Z"))
ok(R._row_hm("2026-11-16 15:52:47") == "15:52",
   "TC-BRIEF-16 老文本列（本来就是本地时间）照取时分", R._row_hm("2026-11-16 15:52:47"))
ok(R._row_hm("") == "" and R._row_hm(None) == "", "TC-BRIEF-17 空值给空串，不抛异常")


print("\n== 4. 写文档：新建 vs 覆盖 ==")


def setup(rows, existing=None, db="DB", fail_doc=None, fail_list=False):
    calls = {"doc": [], "list": [], "folder": []}
    R.record_settings = lambda cfg=None: {"space_id": "SP", "fields": FMAP}
    R._record_db_for_day = lambda cfg, sid, day: (db, True)
    R._day_rows = lambda cfg, did, day, is_master: ([] if isinstance(rows, Exception) else rows)

    def _folder(cfg, sid, day=None):
        calls["folder"].append(day)
        return "FOLDER-" + str(day)
    R.date_folder = _folder

    def _call(api, args, timeout=60, cfg=None):
        if api == "space.workspace.list-nodes":
            calls["list"].append(args)
            if fail_list:
                raise R.SpaceError("12607", "节点没权限")
            return {"nodes": ([{"id": "NODE1", "title": f"审核清单-{TODAY}",
                                "kind": "doc"}] if existing else [])}
        if api == "space.importer.create-doc":
            calls["doc"].append(args)
            if fail_doc:
                raise fail_doc
            return {"nodeBlockId": args.get("nodeBlockId") or "NEW1"}
        return {}
    R.space_call = _call
    return calls


c = setup([row()])
state = R.refresh_day_brief({}, "SP", TODAY)
ok(state == "new", "TC-BRIEF-18 第一次生成返回 new", state)
ok(len(c["doc"]) == 1, "TC-BRIEF-19 建了一份文档", c["doc"])
ok("nodeBlockId" not in c["doc"][0], "TC-BRIEF-20 新建时不带 nodeBlockId")
ok(c["doc"][0].get("parentId") == f"FOLDER-{TODAY}", "TC-BRIEF-21 放在当天日期文件夹里", c["doc"][0].get("parentId"))
ok(c["doc"][0].get("title") == f"审核清单-{TODAY}", "TC-BRIEF-22 名字是「审核清单-日期」", c["doc"][0].get("title"))
ok("| 时间 | 第几次 | 使用者 |" in (c["doc"][0].get("markdown") or ""), "TC-BRIEF-23 正文就是那张七列表")

c = setup([row()], existing=True)
state = R.refresh_day_brief({}, "SP", TODAY)
ok(state == "update", "TC-BRIEF-24 已有那份时返回 update", state)
ok(c["doc"][0].get("nodeBlockId") == "NODE1",
   "TC-BRIEF-25 带 nodeBlockId 原地覆盖（一天审二十条也只留一份）", c["doc"][0].get("nodeBlockId"))

c = setup([])
ok(R.refresh_day_brief({}, "SP", TODAY) == "", "TC-BRIEF-26 当天还没有记录 → 不建空清单")
ok(c["doc"] == [], "TC-BRIEF-27 一条记录也没有的时候什么都不写", c["doc"])

c = setup([], db="")
ok(R.refresh_day_brief({}, "SP", TODAY) == "", "TC-BRIEF-28 表都定位不到 → 直接放弃")
ok(c["doc"] == [], "TC-BRIEF-29 不硬写", c["doc"])

c = setup([row()], fail_list=True)
ok(R.refresh_day_brief({}, "SP", TODAY) == "new",
   "TC-BRIEF-30 列文件夹失败就当没有，照建", c["doc"])
ok("nodeBlockId" not in c["doc"][0], "TC-BRIEF-31 找不到就新建，不瞎猜 id")

c = setup([row()], fail_doc=R.SpaceError("403", "没权限"))
try:
    R.refresh_day_brief({}, "SP", TODAY)
    raised = False
except R.SpaceError:
    raised = True
ok(raised, "TC-BRIEF-32 建文档失败如实抛出，交调用方决定（不在这里吞）")

print("\n== 5. 接在上报收尾：一次审核只刷一次 ==")


def setup_push(recs, good=True, brief_state="update", brief_raises=False):
    calls = {"brief": []}
    R.record_settings = lambda cfg=None: {"space_id": "SP", "fields": FMAP}
    R.space_preflight = lambda cfg: (True, "", "")
    R.flush_wecom_outbox = lambda cfg: (0, 0)
    R._load_records = lambda cfg: [dict(r) for r in recs]
    R._set_rec_field = lambda cfg, r, k, v: r.__setitem__(k, v)
    R.push_record = lambda cfg, r, fmap, st, want_report=True, skip_row=False: (good, "ok")

    def _brief(cfg, sid, day):
        calls["brief"].append(day)
        if brief_raises:
            raise RuntimeError("清单写崩了")
        return brief_state
    R.refresh_day_brief = _brief
    return calls


def rr(rid, ts=None, synced=False, mode="live"):
    return {"id": rid, "ts": ts or f"{TODAY} 15:52:47", "file": f"{rid}.docx",
            "fingerprint": "FP", "synced": synced, "mode": mode,
            "score": 70, "flow": "国内选题"}


c = setup_push([rr("a1")])
n_ok, n_bad, _ = R.push_pending({"records": {}, "_workspace": tmp}, ids=["a1"])
ok(n_ok == 1, "TC-BRIEF-33 记录照常写进台账", (n_ok, n_bad))
ok(c["brief"] == [TODAY], "TC-BRIEF-34 写成功后刷当天清单", c["brief"])

c = setup_push([rr("a1"), rr("a2"), rr("a3")])
R.push_pending({"records": {}, "_workspace": tmp}, ids=["a1", "a2", "a3"])
ok(c["brief"] == [TODAY], "TC-BRIEF-35 同一天三条只刷一次（不全表扫三遍）", c["brief"])

y = (datetime.now()).strftime("%Y-%m-%d %H:%M:%S")
y2 = "2026-11-15 10:00:00"
c = setup_push([rr("b1", ts=y), rr("b2", ts=y2)])
R.push_pending({"records": {}, "_workspace": tmp}, ids=["b1", "b2"])
ok(len(c["brief"]) == 2 and set(c["brief"]) == {TODAY, "2026-11-15"},
   "TC-BRIEF-36 跨两天的记录各刷各的清单", c["brief"])

c = setup_push([rr("only", synced=True)])
R.push_pending({"records": {}, "_workspace": tmp}, ids=["only"])
ok(c["brief"] == [], "TC-BRIEF-37 只补报告链接（没写新行）不刷清单", c["brief"])

c = setup_push([rr("bad1")], good=False)
n_ok, n_bad, _ = R.push_pending({"records": {}, "_workspace": tmp}, ids=["bad1"])
ok(n_bad == 1 and c["brief"] == [], "TC-BRIEF-38 没写进表的记录不刷清单", (n_ok, n_bad, c["brief"]))

c = setup_push([rr("x1")], brief_raises=True)
n_ok, n_bad, _ = R.push_pending({"records": {}, "_workspace": tmp}, ids=["x1"])
ok(n_ok == 1 and n_bad == 0, "TC-BRIEF-39 清单写崩了不许把已成功的上报算成失败", (n_ok, n_bad))

c = setup_push([rr("m1", mode="mock")])
n_ok, _, _ = R.push_pending({"records": {}, "_workspace": tmp}, ids=["m1"])
ok(n_ok == 0 and c["brief"] == [], "TC-BRIEF-40 演练记录既不写表也不出清单", (n_ok, c["brief"]))

print("\n== 7. 使用者列别把表格撑爆 ==")
SHORT = "伍六七（b5171b）"
LONG = "Strive·(日夜颠倒没回就是没看见（18ce94）"
ok(R._brief_user(SHORT) == SHORT, "TC-BRIEF-47 没超宽的名字原样照抄", R._brief_user(SHORT))
got = R._brief_user(LONG)
ok(len(got) <= 20 and got.endswith("（18ce94）") and "…" in got,
   "TC-BRIEF-48 超宽昵称截断，但账号尾号必须留住（同名不同号靠它分）", got)
ok(R._brief_user("没有尾号的超长昵称" * 4).endswith("…"),
   "TC-BRIEF-49 没有尾号的就纯截断", R._brief_user("没有尾号的超长昵称" * 4))

print("\n== 8. 不许碰台账 ==")
body = SRC_TEXT[SRC_TEXT.find("def day_brief_markdown"):
                SRC_TEXT.find("def table_has_record")]
ok("batch-add-records" not in body and "batch-update-records" not in body,
   "TC-BRIEF-41 清单只读表、写文档，绝不改台账行")
ok("ledger" not in body and "gate_" not in body, "TC-BRIEF-42 也不碰关卡账本")
ok("space_query_all" not in body, "TC-BRIEF-43 读表统一走 _day_rows，不自己扫全表")

i_brief = SRC_TEXT.find('if refresh_day_brief(cfg, st.get("space_id", ""), _d) == "new"')
ok(i_brief > 0, "TC-BRIEF-44 只有 push_pending 收尾这一处调用")
ok(SRC_TEXT.count("refresh_day_brief(") == 2,
   "TC-BRIEF-45 一处定义、一处调用，别的路径不重复刷",
   SRC_TEXT.count("refresh_day_brief("))

print("\n== 7. 文档要讲清楚 ==")
ok("审核清单" in SKILL_TEXT, "TC-BRIEF-46 SKILL.md 说明了这份清单")

(R.record_settings, R._record_db_for_day, R._day_rows,
 R.date_folder, R.space_call, R.push_record, R._set_rec_field,
 R.flush_wecom_outbox, R.space_preflight) = _orig

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(0 if FAIL == 0 else 1)
