# -*- coding: utf-8 -*-
"""v2.5.2 回归：200集复查管道表结论判读与历史引号去噪、本次得分/管道评分表识别、GBK基线读取、SSE 502/503重试与截断残稿拦截。"""
import io
import json
import os
import sys
import tempfile
from argparse import Namespace
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
SCRIPTS_DIR = SRC / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import review as R  # noqa: E402
import sr_gateway as GW  # noqa: E402
import sr_report as RP  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


# TC-252-01: 12-17《我的假男友是MVP》161-200集 100分复查：管道表 | 最终审核结论 | **直接通过** | 不再误判「材料待补」
rep_1217 = (
    "《我的假男友是MVP》—第161—200集—2026-12-17\n"
    "## 一、审核范围\n第161—200集，40集完整通读\n\n"
    "## 二、整体结论（评分汇总）\n"
    "【161-200集总分】100／100分\n"
    "【主线方向与最终收束】30／30分\n"
    "【人物选择、代价与前后连续性】25／25分\n"
    "【大结局与核心看点兑现】35／35分\n"
    "【海外本土化一致性】10／10分\n"
    "- **当前机会序号：**第2次（修改后复查）\n"
    "- **上次审核基线：**2026-12-17 21:29:40；85/100；最终结论“修改后再审”；上次审核词版本未登记。\n"
    "- **是否允许进入下一关：**本关为完结关，无后续关卡；本次完结初审通过。\n\n"
    "## 【复查对照】\n"
    "**复查①（问题01）**\n上次问题：必须修改；上次扣15分。\n本次结论：已修复\n扣分变化：上次扣15分 → 本次扣0分。\n"
    "**复查②（问题02）**\n上次问题：优化建议；上次扣0分。\n本次结论：已修复\n"
    "**复查③（问题03）**\n上次问题：优化建议；上次扣0分。\n本次结论：已修复\n\n"
    "复查清单 **3条**｜已修复 **3**｜部分修复 **0**｜未修改 **0**｜无法核实 **0**｜上次问题 **3条**\n\n"
    "## 五、修改清单与完结结论\n"
    "| 汇总项 | 内容 |\n|---|---|\n"
    "| 必须修改 | 无；上次问题均已修复。 |\n"
    "| 待核事项 | 第七关原追踪表未在本轮可读材料中出现，沿用上次报告；此项不影响本次结论。 |\n"
    "| 最终审核结论 | **直接通过** |\n"
    "| 完结放行 | **第八关通过，海外200集专审完结初审通过。**本次100分，达到90分通过线，无阻断项。 |\n"
)
v1217 = R.report_verdict(rep_1217)
rv1217 = R.recheck_verify("【161-200集总分】85／100分\n", rep_1217, prev_score=85)
ok(
    v1217.get("verdict") == "pass"
    and R.verdict_passes(v1217) is True
    and R.extract_verdict(rep_1217) == "直接通过"
    and not rv1217["problems"],
    "TC-252-01 管道表「| 最终审核结论 | **直接通过** |」正确判放行且无自相矛盾误报",
    (v1217, R.extract_verdict(rep_1217), rv1217["problems"]),
)

# TC-252-02: 12-18 报告回顾「上一轮报告曾出现“100分但不放行”的残留表述」不覆盖本轮通过；真实本轮阻断仍拦截
rep_1218 = (
    "## 二、整体结论（评分汇总）\n"
    "评分汇总：主线30/30；人物25/25；大结局35/35；本土化10/10；总分100/100。\n"
    "报告结论：通过\n"
    "- 是否允许进入下一关：允许；本关为完结关，无后续关卡\n\n"
    "仅作程序记录：上一轮报告头部曾出现“100分但不放行”的残留表述，与其后“最终审核结论：直接通过”不一致。\n"
    "上一轮报告头部关于“不放行”的文字存在内部残留，本次统一表述为“直接通过”。\n"
    "| 最终审核结论 | **直接通过** |\n"
)
rep_real_block = (
    "## 二、整体结论（评分汇总）\n"
    "评分汇总：主线28/30；人物24/25；大结局32/35；本土化10/10；总分94/100。\n"
    "报告结论：通过\n"
    "因存在关键连续性硬伤，本关暂不放行，不允许进入下一关。\n"
)
v1218 = R.report_verdict(rep_1218)
v_blk = R.report_verdict(rep_real_block)
ok(
    v1218.get("verdict") == "pass"
    and R.verdict_passes(v1218) is True
    and not R.verdict_passes(v_blk),
    "TC-252-02 引述上一轮引号内“不放行”不误杀本轮通过，本轮真实「暂不放行」照常拦截",
    (v1218, v_blk),
)

# TC-252-03: 加粗标签「- **报告结论**：修改后复审」extract_verdict 无残留「**：」脏前缀
ok(
    R.extract_verdict("- **报告结论**：修改后复审\n") == "修改后复审"
    and R.extract_verdict("| 最终审核结论 | **直接通过** |\n") == "直接通过",
    "TC-252-03 extract_verdict 剥净加粗星号与管道符，无「**：」脏字符",
)

# TC-252-04: 「- **本次得分**：98/100」与 Markdown 四列管道评分表可识别，且不误读往次得分
rep_tbl_score = (
    "# 海外200集第三关·31-60集审核报告（复查）\n"
    "- 上次得分：82/100\n"
    "- **本次得分**：87/100，较上次提升5分\n"
    "报告结论：修改后复审\n\n"
    "## 二、四项评分\n"
    "| 审核项目 | 满分 | 得分 | 正文依据 |\n"
    "|---|---|---|---|\n"
    "| 主线推进 | 40 | 35 | 依据A |\n"
    "| 人物关系 | 30 | 26 | 依据B |\n"
    "| 因果逻辑 | 20 | 17 | 依据C |\n"
    "| 本土化 | 10 | 9 | 依据D |\n"
    "| 合计 | 100 | 87 | 与首页一致 |\n"
)
rep_refuse_prev = "本次暂缓审核，材料缺失。上次得分：82/100，上一轮总分82/100。\n"
m_tbl = R.check_report_math(rep_tbl_score)
ok(
    R.extract_score(rep_tbl_score) == 87
    and m_tbl["ok"] is True
    and m_tbl["dims"] == 4
    and m_tbl["sum"] == 87
    and R.extract_score(rep_refuse_prev) is None,
    "TC-252-04 识别「本次得分：x/100」与四列管道评分表，且拒答报告不误读上次得分",
    (R.extract_score(rep_tbl_score), m_tbl, R.extract_score(rep_refuse_prev)),
)

# TC-252-05: _load_prev 兼容 GB18030 / UTF-16 基线报告，不抛 UnicodeDecodeError
with tempfile.TemporaryDirectory(prefix="sr-252-", ignore_cleanup_errors=True) as td:
    td_p = Path(td)
    gbk_p = td_p / "prev_gbk.md"
    gbk_txt = "# 国内二卡报告\n审核时间：2026-12-07 18:00:00\n【二卡总分】84／100分\n"
    gbk_p.write_bytes(gbk_txt.encode("gb18030"))
    loaded_gbk = RP._load_prev(gbk_p)
    ok(
        loaded_gbk["score"] == 84 and "国内二卡报告" in loaded_gbk["text"],
        "TC-252-05 _load_prev 兼容 GB18030 编码基线报告不抛 UnicodeDecodeError",
        loaded_gbk,
    )

    # TC-252-06: 0 分可选优化项未修改 + 全满分不误报警，必改项未修改仍正常告警
    base_prev = "【二卡总分】88／100分\n"
    rep_opt_unfixed = (
        "## 二、整体结论\n【二卡总分】100／100分\n【维度A】60／60分\n【维度B】40／40分\n【最终审核结论】直接通过\n"
        "## 三、复查对照\n"
        "复查①\n上次问题：【必须修改】人物动机缺失，上次扣12分。\n本次结论：已修复\n"
        "复查②\n上次问题：优化建议／不扣分（上次扣0分），旁观者台词可更精炼。\n本次结论：未修改\n"
        "复查③\n上次问题：可选优化（上次扣0分）。\n本次结论：已修复\n"
        "复查清单 3条｜已修复 2｜部分修复 0｜未修改 1｜无法核实 0｜上次问题 3条\n"
    )
    rep_must_unfixed = rep_opt_unfixed.replace("优化建议／不扣分（上次扣0分）", "【必须修改】核心冲突缺失，上次扣5分")
    rv_opt = R.recheck_verify(base_prev, rep_opt_unfixed, prev_score=88)
    rv_must = R.recheck_verify(base_prev, rep_must_unfixed, prev_score=88)
    ok(
        not any("仍有" in p and "全满分" in p for p in rv_opt["problems"])
        and any("仍有" in p and "全满分" in p for p in rv_must["problems"]),
        "TC-252-06 0 分可选优化未改不触发全满分误告警，必改未改照常告警",
        (rv_opt["problems"], rv_must["problems"]),
    )

    # TC-252-07: _consume_sse 遇到上游 502/503 转 _SseInterruptedError 支持自动重试
    sse_502 = io.BytesIO(
        b'data: {"error": "OpenAI \\u8fd4\\u56de 502: Upstream service temporarily unavailable", "phase": ""}\n\n'
    )
    caught_cls = None
    try:
        GW._consume_sse({"_workspace": td_p}, sse_502, {"flow": "topic"}, 0.0)
    except Exception as e:  # noqa: BLE001
        caught_cls = type(e)
    ok(
        caught_cls is GW._SseInterruptedError,
        "TC-252-07 SSE 上游 502/503 转为可重试的 _SseInterruptedError（不裸抛未捕获 RuntimeError）",
        caught_cls,
    )

    # TC-252-08: cmd_audit 复查遇到 <1000 字且无任何复查结论的骤停残稿判不计成绩、不写关卡账本
    ws = td_p / "ws"
    (ws / "reports").mkdir(parents=True)
    (ws / "sample.json").write_text('{"enabled": false}', encoding="utf-8")
    cfg_p = td_p / "config.yaml"
    cfg_p.write_text(f"workspace: {ws}\n", encoding="utf-8")
    scr = td_p / "《残稿拦截测试》31-60集.txt"
    scr.write_text("第31集\n正文内容。\n" * 80, encoding="utf-8")
    prev_f = ws / "reports" / "《残稿拦截测试》31-60集-20261215-100000-s200_60.md"
    prev_f.write_text("评分汇总：主线32/40；人物25/30；因果18/20；本土化10/10；总分85/100。\n报告结论：修改后复审\n", encoding="utf-8")

    recorded_gates = []
    _orig_r = (
        R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
        R.whoami, R.write_report_docx, R.write_report_html,
        R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
        R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say,
        R.gate_block_reason, R.gate_record, R.report_issue,
    )
    try:
        R.call_gateway = lambda cfg, payload: {
            "text": (
                "# 海外200集第三关·31-60集审核报告（复查）\n"
                "评分汇总：主线37/40；人物30/30；因果18/20；本土化10/10；总分95/100。\n"
                "报告结论：修改后复审\n"
                "上次总分85"
            ),
            "usage": {},
        }
        R.ensure_gateway_or_die = lambda *a, **k: None
        R.ledger_load = lambda *a, **k: {"projects": {}}
        R.check_quota = lambda *a, **k: (True, "ok")
        R.whoami = lambda *a, **k: {"uid": "u1", "name": "t1"}
        R.write_report_docx = lambda *a, **k: None
        R.write_report_html = lambda *a, **k: None
        R.push_pending = lambda cfg, ids=None, want_report=True: (len(ids or []), 0, [])
        R.push_wecom = lambda *a, **k: (False, "skip")
        R.report_usage = lambda *a, **k: None
        R.flush_wecom_outbox = lambda *a, **k: (0, 0)
        R.flush_issues = lambda *a, **k: (0, 0)
        R.push_backlog = lambda *a, **k: (0, 0, [])
        R.maybe_refresh_rubrics = lambda *a, **k: ""
        R.say = lambda *a, **k: None
        R.gate_block_reason = lambda *a, **k: None
        R.gate_record = lambda *a, **k: recorded_gates.append(a)
        R.report_issue = lambda *a, **k: None

        args = Namespace(
            flow="海外200集31-60集", script=str(scr), base=[], append=[], config=str(cfg_p),
            workspace=str(ws), recheck=True, prev_report=str(prev_f), mock=False, dry_run=False,
            no_records=True, no_report_upload=True, no_push=True, offline=True, force=True,
            base_digest=False, no_prompt_appendix=True, user_prompt="", user_prompt_source="",
            material_upload=False, tester="测试员", model=None, no_retry=True,
        )
        rc = R.cmd_audit(args)
        ok(
            rc == 2 and len(recorded_gates) == 0,
            "TC-252-08 复查骤停残稿（<1000字且无复查条目结论）判不计成绩（rc=2）、不写关卡账本",
            (rc, recorded_gates),
        )
    finally:
        (
            R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
            R.whoami, R.write_report_docx, R.write_report_html,
            R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
            R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say,
            R.gate_block_reason, R.gate_record, R.report_issue,
        ) = _orig_r

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
