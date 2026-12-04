# -*- coding: utf-8 -*-
"""v2.1.14 回归：放行判据统一 / 算术误判 / 坏基线 / 问题表降噪 / gate reopen。

覆盖 TC-GATE-01..12（分数够但结论不放行不再记通过）、TC-MATH-01..04（满分非
百分制折算）、TC-BASE-01..03（坏报告不当复查基线）、TC-ISS-05..06（正常流水
不再写问题表）、TC-REOP-01..09（reopen 纠错通道 + 鉴权 + 留痕）。
全程离线：账本远端、资料库、问题表一律桩掉，零出网；所有读写只在临时目录。
"""
import os
import sys
import json
import io
import argparse
import contextlib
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

tmp = Path(tempfile.mkdtemp(prefix="sr-2114-"))
(tmp / "reports").mkdir(parents=True)
(tmp / "logs").mkdir(parents=True)

cfg = {"_workspace": tmp}

# 账本落临时目录；远端一律空（不联网、不合并）
R.ledger_path = lambda: tmp / "projects.json"
R.gate_remote_rows = lambda cfg=None: []

REMOTE_APPENDS = []

def stub_remote(project, entry, cfg=None):
    REMOTE_APPENDS.append((project, dict(entry)))
    return True

R.gate_remote_append = stub_remote

_orig = {n: getattr(R, n) for n in
         ("load_quota", "space_call", "push_issue", "current_user")}
R.load_quota = lambda cfg: {}            # 没设管理口令 → is_admin 放行
R.current_user = lambda: "tester"
R.space_call = lambda *a, **k: {"results": []}
PUSHED = []
R.push_issue = lambda cfg, rec: PUSHED.append(dict(rec)) or (True, "ok")


# ---------------------------------------------------------------- 造报告
def mk_report(total, verdict, allow=None, dims=None, extra=""):
    """按固定结构造一份能过 format_verify 的二卡报告。

    正文要够长：基线筛选要求去掉机器块后 ≥1200 字，太短的会被当残稿跳过，
    测「基线过滤」时就分不清是被算术拦下还是被长度拦下。
    """
    if dims is None:
        dims = [("题材合规", 20), ("结构节奏", 20), ("人物动机", 20),
                ("台词质量", 20), ("爽感密度", total - 80)]
    body = "\n".join(f"【{n}】{g}／20分" for n, g in dims)
    filler = (
        "本集开场以雨夜车内对话切入，男主一句「你不用解释，我看得出来」把上一集的"
        "悬案收住，节奏上比一卡稿紧凑。女主在便利店的那场戏用第三方视角交代了她的"
        "经济处境，没有旁白硬灌，信息给得干净。第三集末尾的反转建立在第二集埋下的"
        "手机录音上，前后呼应成立，观众回看能找到锚点。台词层面口语化程度合适，"
        "但配角的口头禅重复偏多，第四集连续三场都出现同一句「你懂我意思吧」，"
        "听感上会显得编剧偷懒，建议替换其中两处。人物动机方面，男二突然倒戈的"
        "转折缺少一个交易筹码的具体呈现，只写了「他早就想通了」，读者会追问"
        "「想通什么」，这是本稿最需要补的一处。爽感分布上前八集偏平，第九集"
        "才第一次出现正面压制，付费卡点落在第十集结尾，位置上可以，但铺垫太薄。"
        "合规层面没有发现问题：没有具体地名、没有真实机构名、没有可对应到真人的"
        "外貌描述，暴力场面控制在必要范围且不渲染细节。整体判断是可用稿，"
        "差别只在硬性过稿条件是否全部满足。"
    ) * 4
    lines = [
        "# 国外二卡报告", "", "---", "",
        "一、审核对象", "剧本正文已收到。", filler, "",
        "二、整体审核结论", f"【二卡总分】{total}／100分",
        "【评分等级】B", "", body, "",
        f"- 【最终审核结论】{verdict}",
    ]
    if allow is not None:
        lines.append(f"- 是否允许进入下一关：{allow}")
    if extra:
        lines.append(extra)
    lines += ["", "三、逐条问题", "【必须修改】第 3 集开场拖沓", ""]
    return "\n".join(lines)


print("== 1. TC-GATE-01 结论解析：直接通过 ==")
v = R.report_verdict(mk_report(94, "直接通过", "是"))
ok(v["verdict"] == "pass", "verdict=pass", v)
ok(R.verdict_passes(v), "可放行")

print("== 2. TC-GATE-02 结论解析：修改后复审 ==")
v = R.report_verdict(mk_report(94, "修改后复审", "否"))
ok(v["verdict"] == "recheck", "verdict=recheck", v)
ok(not R.verdict_passes(v), "不放行")

print("== 3. TC-GATE-03 否定词优先：「不能直接通过」不算通过 ==")
v = R.report_verdict(mk_report(96, "不能直接通过，需补充人物动机后复审"))
ok(v["verdict"] != "pass", "没被「直接通过」字样带偏", v)

print("== 4. TC-GATE-04 报告写「不允许进入下一关」时一律拦 ==")
v = R.report_verdict(mk_report(98, "直接通过", "否"))
ok(v["allow_blocked"] is True, "allow_blocked=True", v)
ok(not R.verdict_passes(v), "自相矛盾取严：不放行")

print("== 5. TC-GATE-05 结论只认「整体结论」章节，不被引述的上次报告带跑 ==")
rep = mk_report(97, "修改后复审", "否")
rep += ("\n---\n\n## 附：上次报告摘录\n【最终审核结论】直接通过\n")
v = R.report_verdict(rep)
ok(v["verdict"] == "recheck", "取本次章节里的结论", v)

print("== 6. TC-GATE-06 _entry_passed：分数够但结论复审 → 不算过 ==")
ok(not R._entry_passed({"score": 94, "verdict": "recheck", "allow_blocked": True}),
   "94 分 + 修改后复审 = 未通过")
ok(R._entry_passed({"score": 94, "verdict": "pass", "allow_blocked": False}),
   "94 分 + 直接通过 = 通过")
ok(not R._entry_passed({"score": 89, "verdict": "pass"}),
   "89 分 + 直接通过 = 未通过（分数是必要条件）")
ok(R._entry_passed({"score": 91}),
   "老记录无 verdict 仍按分数判（不追溯改判）")
ok(not R._entry_passed({"score": 95, "verdict": "pass", "allow_blocked": True}),
   "结论自相矛盾（允许=否）时拦")

print("== 7. TC-GATE-07 gate_state：94 分复审不再锁死关卡 ==")
R.ledger_save({"projects": {"诱他自毁": [
    {"line": "国外", "gate": "card2", "day": "2026-11-03", "ts": "2026-11-03 10:00:00",
     "score": 98, "verdict": "recheck", "allow_blocked": True, "report": "r1.md"},
]}})
data = R.ledger_load(cfg)
st = R.gate_state(data, "诱他自毁", "国外", "card2", "2026-11-03")
ok(st["passed"] is False, "98 分写「修改后复审」→ 未通过", st["passed"])
ok(st["attempts"] == 1, "已用 1 次机会（不是 0，也不是 2）", st["attempts"])

print("== 8. TC-GATE-08 gate_state：真通过仍锁 ==")
R.ledger_save({"projects": {"兔舍": [
    {"line": "国外", "gate": "card2", "day": "2026-11-03", "ts": "2026-11-03 11:00:00",
     "score": 95, "verdict": "pass", "allow_blocked": False, "report": "r2.md"},
]}})
st = R.gate_state(R.ledger_load(cfg), "兔舍", "国外", "card2", "2026-11-03")
ok(st["passed"] is True, "95 分 + 直接通过 → 通过")

print("== 9. TC-MATH-01 维度块满分 200（10×20）按百分制折算 ==")
big = "# 二卡报告\n\n二、整体审核结论\n【二卡总分】100／100分\n【评分等级】A\n"
big += "\n".join(f"【维度{i}】20／20分" for i in range(1, 11))
big += "\n"
m = R.check_report_math(big)
ok(m["dims"] == 10 and m["full_sum"] == 200.0, "认到 10 个维度 / 满分 200", m)
ok(m["ok"] is True, "折算后 100 = 100，不再误判", m["cmp_sum"])
ok("折算" in (m.get("scale") or ""), "机器块注明已折算", m.get("scale"))

print("== 10. TC-MATH-02 折算后仍差太多 → 照样判不一致 ==")
bad = big.replace("【二卡总分】100／100分", "【二卡总分】80／100分")
m = R.check_report_math(bad)
ok(m["ok"] is False, "100 ≠ 80，折算不掩盖真错")

print("== 11. TC-MATH-03 百分制不闭合仍判错（91≠89）==")
r = mk_report(91, "修改后复审", "否",
              dims=[("题材合规", 20), ("结构节奏", 19), ("人物动机", 20),
                    ("台词质量", 20), ("爽感密度", 10)])   # 和 89
m = R.check_report_math(r)
ok(m["ok"] is False, "89 ≠ 91，判不一致", (m["sum"], m["total"]))

print("== 12. TC-MATH-04 正常百分制闭合 ==")
r = mk_report(97, "直接通过", "是",
              dims=[("题材合规", 20), ("结构节奏", 19), ("人物动机", 20),
                    ("台词质量", 19), ("爽感密度", 19)])
m = R.check_report_math(r)
ok(m["ok"] is True, "97 = 97")

# ---------------------------------------------------------------- 基线过滤
R._remote_prev_report = lambda cfg, key, stem: None

def put(name, text):
    p = tmp / "reports" / name
    p.write_text(text, encoding="utf-8")
    return p

print("== 13. TC-BASE-01 算术不闭合的坏报告不当基线 ==")
for f in (tmp / "reports").glob("*.md"):
    f.unlink()
put("正文-20261103-100000-card2.md", mk_report(
    91, "修改后复审", "否",
    dims=[("题材合规", 20), ("结构节奏", 19), ("人物动机", 20),
          ("台词质量", 20), ("爽感密度", 10)]))
prev = R.find_prev_report(cfg, "card2", "正文")
ok(prev is None, "坏基线被跳过（没有更早的好报告时返回 None）", prev)

print("== 14. TC-BASE-02 好报告仍能被选为基线 ==")
put("正文-20261103-110000-card2.md", mk_report(
    97, "直接通过", "是",
    dims=[("题材合规", 20), ("结构节奏", 19), ("人物动机", 20),
          ("台词质量", 19), ("爽感密度", 19)]))
prev = R.find_prev_report(cfg, "card2", "正文")
ok(prev is not None and "110000" in prev["path"].name, "取到闭合的那一份",
   prev and prev["path"].name)
ok(prev and prev["score"] == 97.0, "基线分数 97", prev and prev["score"])

print("== 15. TC-BASE-03 带「本次不计成绩」的报告不当基线 ==")
put("正文-20261103-120000-card2.md", mk_report(
    97, "直接通过", "是",
    dims=[("题材合规", 20), ("结构节奏", 19), ("人物动机", 20),
          ("台词质量", 19), ("爽感密度", 19)]) + "\n**本次不计成绩**：结构不合格。\n")
prev = R.find_prev_report(cfg, "card2", "正文")
ok(prev is not None and "110000" in prev["path"].name,
   "跳过不计成绩那份，仍用 11:00 的", prev and prev["path"].name)

# ---------------------------------------------------------------- 问题表降噪
print("== 16. TC-ISS-05 正常流水不再写问题表 ==")
(tmp / "records" / "issues").mkdir(parents=True, exist_ok=True)
R.issues_dir = lambda cfg: tmp / "records" / "issues"
PUSHED.clear()
ret = R.report_usage(cfg, True, flow="国外二卡", script="正文", score=97, passed=True)
ok(ret is True, "返回成功")
ok(not PUSHED, "没有推问题表", PUSHED)
ok(not list((tmp / "records" / "issues").glob("*.json")), "没有落盘 issues 文件")

print("== 17. TC-ISS-06 异常仍然收录 ==")
ret = R.report_usage(cfg, False, flow="国外二卡", script="正文", note="模型未出分")
ok(ret is True and len(PUSHED) == 1, "异常推 1 条", len(PUSHED))
ok(PUSHED[0].get("result") == "异常", "结果=异常")
ok(len(list((tmp / "records" / "issues").glob("*.json"))) == 1, "异常落盘留痕")

# ---------------------------------------------------------------- gate reopen
def seed(projects):
    R.ledger_save({"projects": projects})

def row(day, ts, score, verdict, report, gate="card2", line="国外"):
    """造一条 v2.1.13 及以前落账的老记录：**没有 verdict 字段**。

    这正是真实现场：旧版本只看分数就写「已通过」，账本里根本不知道报告正文
    写的是「修改后复审」。所以 gate_reopen 拿到的候选必须靠分数判成「已通过」，
    再去打开报告核对结论——测试数据要是带了 verdict，等于把修复前的现场改掉了。
    """
    return {"line": line, "gate": gate, "day": day, "ts": ts, "score": score,
            "recheck": False, "report": report}

print("== 18. TC-REOP-01 找不到记录时如实说没东西可改 ==")
seed({"空项目": []})
ok_ret, msg = R.gate_reopen("空项目", "国外", "card2", reason="口径纠正", cfg=cfg)
ok(ok_ret is False and "没有需要改判" in msg, "返回「没有需要改判」", msg[:60])

print("== 19. TC-REOP-02 报告写「修改后复审」的高分记录被改判 ==")
put("诱他自毁-20261103-100000-card2.md", mk_report(98, "修改后复审", "否"))
put("诱他自毁-20261103-110000-card2.md", mk_report(
    96, "直接通过", "是",
    dims=[("题材合规", 20), ("结构节奏", 19), ("人物动机", 20),
          ("台词质量", 19), ("爽感密度", 18)]))
seed({"诱他自毁": [
    row("2026-11-03", "2026-11-03 10:00:00", 98, "recheck",
        "诱他自毁-20261103-100000-card2.md"),
    row("2026-11-03", "2026-11-03 11:00:00", 96, "pass",
        "诱他自毁-20261103-110000-card2.md"),
]})
ok_ret, msg = R.gate_reopen("诱他自毁", "国外", "card2", reason="v2.1.13 把 ≥90 当通过",
                            apply=False, cfg=cfg)
ok(ok_ret and "待改判 1 条" in msg, "预演只列出 1 条（真通过那条不动）", msg[:80])
ok("另有 1 条报告确实写「直接通过」，不动" in msg, "说明另一条为什么不改", msg[:160])

print("== 20. TC-REOP-03 --dry-run / 预演不写账本 ==")
before = (tmp / "projects.json").read_text(encoding="utf-8")
data = json.loads(before)
ok(not any(e.get("void") for e in data["projects"]["诱他自毁"]), "账本里还没有 void 标记")

print("== 21. TC-REOP-04 真跑：打 void 标记 + 写审计日志 ==")
REMOTE_APPENDS.clear()
ok_ret, msg = R.gate_reopen("诱他自毁", "国外", "card2", reason="v2.1.13 把 ≥90 当通过",
                            apply=True, cfg=cfg)
ok(ok_ret and "已改判 1 条" in msg, "改判 1 条", msg[:80])
data = json.loads((tmp / "projects.json").read_text(encoding="utf-8"))
rows = data["projects"]["诱他自毁"]
voided = [e for e in rows if e.get("void")]
ok(len(voided) == 1, "只有 1 条被作废", len(voided))
ok(voided and voided[0]["score"] == 98.0, "作废的是 98 分那条")
ok(voided and "口径纠正" in (voided[0].get("void_reason") or ""), "留了理由")
ok(voided and voided[0].get("void_at"), "留了时间")
ok(len(rows) == 2, "记录没被删，只是打标（2 条都还在）", len(rows))
log = (tmp / "logs" / "gate-audit.log")
ok(log.is_file() and "reopen" in log.read_text(encoding="utf-8"), "审计日志已写")

print("== 22. TC-REOP-05 改判后关卡解除锁定 ==")
st = R.gate_state(R.ledger_load(cfg), "诱他自毁", "国外", "card2", "2026-11-03")
ok(st["passed"] is True, "还有一条 96 分真通过 → 仍算通过")
ok(st["voids"] == 1, "作废次数 1（可追溯）", st["voids"])

print("== 23. TC-REOP-06 报告不在本机时默认跳过，--force 才动 ==")
seed({"兔舍": [row("2026-11-02", "2026-11-02 09:00:00", 100, "recheck", "不在这.md")]})
ok_ret, msg = R.gate_reopen("兔舍", "国外", "card2", reason="口径纠正", cfg=cfg)
ok(ok_ret is False and "报告不在本机" in msg, "跳过并说明原因", msg[:80])
ok_ret, msg = R.gate_reopen("兔舍", "国外", "card2", reason="口径纠正",
                            force=True, apply=False, cfg=cfg)
ok(ok_ret and "待改判 1 条" in msg, "--force 后列入待改判", msg[:60])

print("== 24. TC-REOP-07 本机没有这条 → 走远端追作废行 ==")
_REAL_LEDGER_LOAD = R.ledger_load
R.ledger_save({"projects": {}})
R.ledger_load = lambda cfg=None: {"projects": {"王桂英": [
    row("2026-11-03", "2026-11-03 09:00:00", 94, "recheck", "remote.md")]}}
REMOTE_APPENDS.clear()
ok_ret, msg = R.gate_reopen("王桂英", "国外", "card2", reason="口径纠正",
                            force=True, cfg=cfg)
ok(ok_ret, "改判成功", msg[:80])
ok(len(REMOTE_APPENDS) == 1 and REMOTE_APPENDS[0][1].get("void") is True,
   "远端追加一条 void 行", REMOTE_APPENDS)
ok(REMOTE_APPENDS and REMOTE_APPENDS[0][0] == "王桂英", "项目名用账本原键")
R.ledger_load = _REAL_LEDGER_LOAD

print("== 25. TC-REOP-08 --day 只处理指定日期 ==")
put("当年一碗热馄饨-20261101-100000-card2.md", mk_report(95, "修改后复审", "否"))
put("当年一碗热馄饨-20261103-100000-card2.md", mk_report(95, "修改后复审", "否"))
seed({"当年一碗热馄饨": [
    row("2026-11-01", "2026-11-01 10:00:00", 95, "recheck",
        "当年一碗热馄饨-20261101-100000-card2.md"),
    row("2026-11-03", "2026-11-03 10:00:00", 95, "recheck",
        "当年一碗热馄饨-20261103-100000-card2.md"),
]})
ok_ret, msg = R.gate_reopen("当年一碗热馄饨", "国外", "card2", day="2026-11-01",
                            reason="口径纠正", cfg=cfg)
ok(ok_ret and "已改判 1 条" in msg, "只改 11-01 那一条", msg[:80])
data = json.loads((tmp / "projects.json").read_text(encoding="utf-8"))
rows = data["projects"]["当年一碗热馄饨"]
ok([e["day"] for e in rows if e.get("void")] == ["2026-11-01"], "11-03 那条没动")

print("== 26. TC-REOP-09 全量扫描（--all）能跨项目一次纠完 ==")
put("西泽尔-20261103-100000-card2.md", mk_report(100, "修改后复审", "否"))
put("root-20261103-100000-card2.md", mk_report(95, "修改后复审", "否"))
seed({"西泽尔": [row("2026-11-03", "2026-11-03 10:00:00", 100, "recheck",
                   "西泽尔-20261103-100000-card2.md")],
      "root": [row("2026-11-03", "2026-11-03 10:00:00", 95, "recheck",
                   "root-20261103-100000-card2.md")]})
ok_ret, msg = R.gate_reopen(None, None, None, reason="口径纠正", cfg=cfg)
ok(ok_ret and "已改判 2 条" in msg, "两个项目一次改完", msg[:80])

# ---------------------------------------------------------------- 命令层
print("== 27. TC-REOP-10 命令层：不给 --reason 直接拒 ==")
def ns(**kw):
    d = dict(action="reopen", flow="国外二卡", script="正文.docx", reason=None,
             day=None, all=False, dry_run=True, force=False, admin_token=None,
             config=None, workspace=None)
    d.update(kw)
    return argparse.Namespace(**d)

R._CFG_REF = cfg
buf = io.StringIO()
code = None
try:
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(io.StringIO()):
        R._gate_reopen_cmd(ns(reason=None))
except SystemExit as e:
    code = e.code
ok(code == 1 and "--reason" in buf.getvalue(), "缺 --reason 退出并提示", buf.getvalue()[:80])

print("== 28. TC-REOP-11 命令层：给了管理口令就不再放行 ==")
R.load_quota = lambda cfg: {"admin": {"token_hash": "deadbeef", "salt": "s"}}
_orig_pub = R.is_publisher
# v2.1.17 起发布方（本机有签名私钥）自动放行口令。这条验的是「别人机器上」的行为，
# 所以必须把私钥判据桩成 False，否则在发布机上永远测不出「无口令被拒」。
R.is_publisher = lambda *a, **k: False
buf = io.StringIO()
code = None
try:
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(io.StringIO()):
        R._gate_reopen_cmd(ns(reason="口径纠正", admin_token=None))
except SystemExit as e:
    code = e.code
ok(code == 1 and "管理口令" in buf.getvalue(), "无口令被拒", buf.getvalue()[:80])
R.is_publisher = _orig_pub
R.load_quota = lambda cfg: {}

print("== 29. TC-REOP-12 命令层：既没 --flow/--script 也没 --all → 拒 ==")
buf = io.StringIO()
code = None
try:
    with contextlib.redirect_stderr(buf), contextlib.redirect_stdout(io.StringIO()):
        R._gate_reopen_cmd(ns(flow=None, script=None, reason="口径纠正"))
except SystemExit as e:
    code = e.code
ok(code == 1 and "--all" in buf.getvalue(), "全量扫描必须显式给 --all", buf.getvalue()[:80])

print("== 30. TC-REOP-13 gate 子命令认识 reopen ==")
ap_src = "\n".join(
    p.read_text(encoding="utf-8", errors="replace")
    for p in [SRC / "scripts" / "review.py", *sorted((SRC / "scripts").glob("sr_*.py"))]
)
ok('choices=["status", "void", "reopen"]' in ap_src, "argparse 三个动作都在")
ok("def gate_reopen(" in ap_src and "def _gate_reopen_cmd(" in ap_src, "函数都在")

# 还原全局
for n, v in _orig.items():
    setattr(R, n, v)

print(f"\n=== v2.1.14 离线回归：{PASS} 通过 / {FAIL} 失败 ===")
sys.exit(1 if FAIL else 0)
