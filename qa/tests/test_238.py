# -*- coding: utf-8 -*-
"""v2.3.8 回归：开跑前补推上一轮没收尾的记录。

起因（2026-11-16 现场）：11-16 共有 28 份报告、台账只有 23 行。其中伍六七那台
（v2.3.6）15:45、15:57 两条都正常入表，只有 15:52 的《卿卿本为霍家女》没有。
脚本收尾是「先传报告（1757）→ 再写表（1807）」，写表那一次抛了异常，于是只
留下报告、没有记录行；v2.3.6 那条 except 分支只打一行提示、不写问题表，于是
静默丢了——不查就永远不知道。

补法一直是手动 `records push`，可没人知道自己丢了。这一版把补推挂到每次审核
开跑前：只写台账、不碰关卡账本，补不成也不拦这一轮。三条边界必须成立：
  1) 表里已有同指纹的绝不重写（宁漏不重），查不了那天同样不补；
  2) 只补最近 14 天、最多 8 条，太老的留给人判断；
  3) 演练（--mock）与 --no-records 不补，补推出任何异常都不许冒到审核流程。

覆盖 TC-BK-01..22。全程离线，不碰云端、不碰真实 home。
"""
import os
import sys
import tempfile
import time
from datetime import datetime, timedelta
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


tmp = Path(tempfile.mkdtemp(prefix="sr-238-"))
OUT = []
R.say = lambda m: OUT.append(str(m))

TODAY = datetime.now().strftime("%Y-%m-%d")
_orig = (R._load_records, R.record_settings, R.space_preflight,
         R._record_db_for_day, R._day_rows, R.push_pending, R._set_rec_field)

ST = {"space_id": "SP", "database_id": "DB0",
      "fields": {"fingerprint": {"name": "文件指纹"}}}
SRC_TEXT = "\n".join(
    p.read_text(encoding="utf-8")
    for p in [SRC / "scripts" / "review.py", *sorted((SRC / "scripts").glob("sr_*.py"))]
)


def rec(rid, ts=None, fp="fp1", synced=False, mode="live", **kw):
    r = {"id": rid, "ts": ts or f"{TODAY} 15:52:47", "file": f"{rid}.docx",
         "fingerprint": fp, "synced": synced, "mode": mode, "score": 70,
         "flow": "国内选题", "report_path": str(tmp / f"{rid}.md")}
    r.update(kw)
    (tmp / f"{rid}.md").write_text("x", encoding="utf-8")
    return r


def setup(recs, rows=None, ready=True, settings=None, push=None):
    """装一套桩：本地记录、上报目标、预检、查表、补推。"""
    calls = {"push": [], "set_field": [], "rows": []}
    R._load_records = lambda cfg: [dict(r) for r in recs]
    R.record_settings = (lambda cfg=None: settings) if settings else (lambda cfg=None: ST)
    R.space_preflight = lambda cfg: (ready, "" if ready else "没换到票", "" if ready else "重开客户端")
    R._record_db_for_day = lambda cfg, sid, day: ("DB", True)

    def _rows(cfg, db, day, is_master):
        calls["rows"].append(day)
        if rows is None:
            return []
        if isinstance(rows, Exception):
            raise rows
        return rows
    R._day_rows = _rows

    def _push(cfg, ids=None, want_report=True):
        if isinstance(push, Exception):
            raise push
        calls["push"].append(sorted(ids or []))
        return (push if push is not None else (len(ids or []), 0,
                [f"✅ {i}" for i in (ids or [])]))

    def _setf(cfg, r, k, v):
        calls["set_field"].append((r.get("id"), k, v))
        r[k] = v
    R.push_backlog  # noqa: B018  确认名字存在（下面单独断言）
    R.push_pending = _push
    R._set_rec_field = _setf
    return calls


print("== 1. 新函数接上了 ==")
ok(callable(getattr(R, "push_backlog", None)), "TC-BK-01 push_backlog 已实现")
ok(callable(getattr(R, "_backlog_records", None)), "TC-BK-02 _backlog_records 已实现")
ok(callable(getattr(R, "_backlog_dup_split", None)), "TC-BK-03 _backlog_dup_split 已实现")
ok(R.BACKLOG_MAX == 8 and R.BACKLOG_DAYS == 14,
   "TC-BK-04 默认最多 8 条、只补最近 14 天", f"{R.BACKLOG_MAX}/{R.BACKLOG_DAYS}")

print("\n== 2. 该补的补上 ==")
c = setup([rec("20261116155247-aaaaaa")])
n_ok, n_bad, lines = R.push_backlog({})
ok(n_ok == 1 and n_bad == 0, "TC-BK-05 表里没有这条 → 补推 1 条", (n_ok, n_bad, lines))
ok(c["push"] == [["20261116155247-aaaaaa"]], "TC-BK-06 补的是这条记录本身", c["push"])
ok(any("✅" in x for x in lines), "TC-BK-07 明细里带成功行", lines)

c = setup([rec("a1"), rec("a2"), rec("a3")])
n_ok, _, _ = R.push_backlog({})
ok(c["push"] and len(c["push"][0]) == 3,
   "TC-BK-08 多条只调一次 push_pending（换票/读记录只做一遍）", c["push"])
ok(n_ok == 3, "TC-BK-09 三条都算补上", n_ok)

print("\n== 3. 表里已有：绝不重写 ==")
c = setup([rec("dup", fp="FP-X")], rows=[{"文件指纹": "FP-X"}])
n_ok, n_bad, lines = R.push_backlog({})
ok(c["push"] == [], "TC-BK-10 同指纹已在表里 → 不调补推", c["push"])
ok(n_ok == 0 and n_bad == 0, "TC-BK-11 不算成功也不算失败", (n_ok, n_bad))
ok(any(k == "synced" and v is True for _, k, v in c["set_field"]),
   "TC-BK-12 顺手把本地标记成已上报", c["set_field"])
ok(any("已有这一条" in x for x in lines), "TC-BK-13 说明里讲清为什么没补", lines)

print("\n== 4. 查不了 / 判不了重：宁漏不重 ==")
c = setup([rec("unk")], rows=R.SpaceError("12607", "节点没权限"))
n_ok, n_bad, lines = R.push_backlog({})
ok(c["push"] == [], "TC-BK-14 那天表查不了 → 不补", c["push"])
ok(any("查不了" in x for x in lines), "TC-BK-15 说明里点出查不了重", lines)

c = setup([rec("nofp", fp="")])
n_ok, n_bad, lines = R.push_backlog({})
ok(c["push"] == [], "TC-BK-16 没有内容指纹 → 不自动补", c["push"])
ok(any("内容指纹" in x for x in lines), "TC-BK-17 告诉人要补用 records push --ids", lines)

print("\n== 5. 范围：演练、老记录、条数上限 ==")
c = setup([rec("mock1", mode="mock")])
ok(R.push_backlog({})[:2] == (0, 0) and c["push"] == [],
   "TC-BK-18 演练记录不补（mode!=live）", c["push"])

old_ts = (datetime.now() - timedelta(days=R.BACKLOG_DAYS + 5)).strftime("%Y-%m-%d %H:%M:%S")
c = setup([rec("old", ts=old_ts)])
ok(R.push_backlog({})[:2] == (0, 0) and c["push"] == [],
   "TC-BK-19 超过 14 天的老记录不自动补", c["push"])

recs = [rec(f"n{i}", ts=f"{TODAY} 1{i}:00:00") for i in range(10)]
c = setup(recs)
n_ok, _, lines = R.push_backlog({})
ok(c["push"] and len(c["push"][0]) == R.BACKLOG_MAX,
   "TC-BK-20 超过上限只补最近 8 条", (len(c["push"][0]) if c["push"] else 0))
ok(any("留到下次" in x for x in lines), "TC-BK-21 剩余条数说出来", lines)
ok("n9" in c["push"][0] and "n0" not in c["push"][0],
   "TC-BK-22 补的是最近的，不是最早的", c["push"])

c = setup([rec("lim1"), rec("lim2")])
R.push_backlog({}, limit=1)
ok(c["push"] and len(c["push"][0]) == 1, "TC-BK-23 limit 参数能收紧", c["push"])

# 查重是按天读表：候选再多，读表次数也不能跟着涨（否则开跑前先干等半分钟）
span = [rec(f"d{i}", ts=(datetime.now() - timedelta(days=i)).strftime("%Y-%m-%d %H:%M:%S"))
        for i in range(13)]
c = setup(span)
R.push_backlog({})
ok(len(c["rows"]) <= R.BACKLOG_MAX,
   "TC-BK-39 候选 13 条跨 13 天，读表不超过上限 8 次", c["rows"])

c = setup([rec("e1", fp="FP1"), rec("e2", fp="FP2")],
          rows=[{"文件指纹": "FP1"}, {"文件指纹": "FP2"}])
n_ok, n_bad, _ = R.push_backlog({})
ok(c["push"] == [] and n_ok == 0 and n_bad == 0,
   "TC-BK-40 全部已在表里 → 一条不补、不算失败", c["push"])
ok(sum(1 for _, k, v in c["set_field"] if k == "synced") == 2,
   "TC-BK-41 两条都在本地标成已上报（下次不再进候选）",
   [x for x in c["set_field"] if x[1] == "synced"])

print("\n== 6. 出错也不许拦审核 ==")
c = setup([rec("crash")], push=RuntimeError("网络断了"))
n_ok, n_bad, lines = R.push_backlog({})
ok(n_ok == 0 and n_bad == 0, "TC-BK-24 补推抛异常 → 不往上抛", (n_ok, n_bad))
ok(any("下次再补" in x for x in lines), "TC-BK-25 留一句「下次再补」", lines)

c = setup([rec("x1")], push=(0, 1, ["❌ x1：写表被拒"]))
n_ok, n_bad, _ = R.push_backlog({})
ok(n_bad == 1, "TC-BK-26 补推失败照样如实报失败数", (n_ok, n_bad))

c = setup([rec("y1")], ready=False)
n_ok, n_bad, lines = R.push_backlog({})
ok(c["push"] == [] and n_ok == 0, "TC-BK-27 链路不可用 → 一条不试", c["push"])
ok(any("链路" in x for x in lines), "TC-BK-28 说出为什么先不补", lines)

c = setup([rec("z1")], settings={"space_id": "SP"})
ok(R.push_backlog({})[:2] == (0, 0) and c["push"] == [],
   "TC-BK-29 策略包没下发 database_id → 静默跳过", c["push"])

print("\n== 7. 只差报告链接的也算没收尾 ==")
c = setup([rec("onlyrep", synced=True, report_err="11-16 15:52 上传失败", report_url="")])
ok(R.push_backlog({})[0] == 1 and c["push"] == [["onlyrep"]],
   "TC-BK-30 synced=True 但报告链接空着 → 参与补推", c["push"])

c = setup([rec("done", synced=True)])
ok(R.push_backlog({})[:2] == (0, 0) and c["push"] == [],
   "TC-BK-31 已上报且链接齐 → 不碰", c["push"])

print("\n== 8. 接线位置 ==")
i_flush = SRC_TEXT.find("_in, _out = flush_issues(cfg)")
i_call = SRC_TEXT.find("_pb_ok, _pb_bad, _pb_lines = push_backlog(cfg)")
i_gate = SRC_TEXT.find("gate_reason = gate_block_reason(")
i_mat = SRC_TEXT.find("_bad = material_sanity(")
ok(i_call > 0, "TC-BK-32 audit 里真的调了 push_backlog")
ok(i_flush < i_call, "TC-BK-33 接在问题补发之后", (i_flush, i_call))
ok(0 < i_call < i_mat < i_gate,
   "TC-BK-34 接在体检与关卡之前：被关卡拦下也先把上轮的补上", (i_call, i_mat, i_gate))
snippet = SRC_TEXT[max(0, i_call - 320):i_call]
ok('getattr(args, "mock", False)' in snippet and 'getattr(args, "no_records", False)' in snippet,
   "TC-BK-35 演练与 --no-records 不进补推", snippet[-120:])

print("\n== 9. 边界：补推不碰关卡账本 ==")
body = SRC_TEXT[SRC_TEXT.find("def push_backlog"):
                SRC_TEXT.find("# ---------------------------------------------------------------- 报告重发")]
ok("ledger" not in body and "gate_" not in body,
   "TC-BK-36 push_backlog 不写关卡账本（补报不占当天次数）")
ok("quote" not in body and "consume" not in body,
   "TC-BK-37 也不扣额度")
ok("except Exception" in body, "TC-BK-38 整段有兜底 except")

# ---------------------------------------------------------------- 收尾
(R._load_records, R.record_settings, R.space_preflight, R._record_db_for_day,
 R._day_rows, R.push_pending, R._set_rec_field) = _orig

print(f"\n{PASS} passed, {FAIL} failed")
sys.exit(0 if FAIL == 0 else 1)
