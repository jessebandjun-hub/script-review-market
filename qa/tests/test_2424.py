# -*- coding: utf-8 -*-
"""v2.4.24 回归：P0/P1 性能优化与不破坏既有功能/并发正确性校验（纯离线）。"""
import concurrent.futures
import json
import os
import subprocess
import sys
import tempfile
import time
from argparse import Namespace
from datetime import datetime
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
SCRIPTS_DIR = SRC / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import ed25519  # noqa: E402
import netutil  # noqa: E402
import review as R  # noqa: E402
import sr_gate as G  # noqa: E402
import sr_space as S  # noqa: E402
sys.path.insert(0, str(SRC / "gateway"))
import server as gateway  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


print("== 1. P0-1 进程内 space_api 快通道与安全降级 ==")
with tempfile.TemporaryDirectory(prefix="sr-2424-sp-") as td:
    api_dir = Path(td)
    (api_dir / "api-manifest.json").write_text(json.dumps({
        "apis": [{"name": "space.database.get-database", "method": "POST", "path": "/v1/db", "args": [{"name": "databaseId", "required": True}]}]
    }), encoding="utf-8")
    (api_dir / "workbuddy_ipc.py").write_text(
        "def ipc_tag():\n    return 'ipc_ok'\n",
        encoding="utf-8",
    )
    (api_dir / "_common.py").write_text(
        "class HttpError(Exception):\n    pass\n"
        "def http_request(method, path, params=None, body=None, timeout=30.0):\n"
        "    from workbuddy_ipc import ipc_tag\n"
        "    if (body or {}).get('databaseId') == 'BAD':\n"
        "        raise HttpError('code=11510; msg=not found')\n"
        "    return {'code': 0, 'data': {'id': body['databaseId'], 'method': method, 'path': path, 'ipc': ipc_tag()}}\n"
        "def unwrap_data(env):\n    return env['data']\n",
        encoding="utf-8",
    )
    api_py = api_dir / "space_api.py"
    api_py.write_text(
        "import json\nfrom pathlib import Path\n"
        "from _common import HttpError, http_request, unwrap_data\n"
        "def load_manifest():\n    return json.loads((Path(__file__).parent / 'api-manifest.json').read_text('utf-8'))\n"
        "def resolve_api(m, n):\n    return m['apis'][0]\n"
        "def validate_required(a, p):\n    return None\n"
        "def response_data(a, e):\n    return unwrap_data(e)\n",
        encoding="utf-8",
    )
    # 清空缓存确保干净测试
    S._INPROC_SPACE_CACHE.pop(str(api_py), None)
    orig_cands, orig_sub, orig_kind = S.space_api_candidates, subprocess.run, S.space_api_kind
    orig_env_sub = os.environ.get("SR_SPACE_SUBPROC")
    try:
        S.space_api_candidates = lambda cfg=None, deep=True: [api_py]
        S.space_api_kind = lambda p: "legacy"
        os.environ.pop("SR_SPACE_SUBPROC", None)
        sub_calls = []

        def _forbid_sub(*a, **k):
            sub_calls.append(a)
            raise AssertionError("legacy 模式未走进程内快通道")

        subprocess.run = _forbid_sub
        got = S._space_call_once("space.database.get-database", {"databaseId": "DB1"}, cfg={})
        ok(got.get("id") == "DB1" and got.get("ipc") == "ipc_ok" and not sub_calls,
           "TC-2424-01a legacy 模式走进程内快通道且零 subprocess（含 workbuddy_ipc 运行时导入）", got)
        ok(str(api_dir) in sys.path and str(SCRIPTS_DIR) == sys.path[0],
           "TC-2424-01c api_dir 保留在 sys.path 尾部不遮蔽仓库脚本", sys.path[:3])

        try:
            S._space_call_once("space.database.get-database", {"databaseId": "BAD"}, cfg={})
            ok(False, "TC-2424-01b HttpError 应转抛 SpaceError")
        except S.SpaceError as e:
            ok(e.code == "api_error" and "11510" in str(e),
               "TC-2424-01b HttpError 等价转抛 SpaceError(api_error)", str(e))

        # token 模式绝不走进程内快通道
        S.space_api_kind = lambda p: "token"
        os.environ["SCRIPT_REVIEW_LIBRARY_TOKEN"] = "tok123"
        sub_seen = []

        class _FakeProc:
            stdout = json.dumps({"data": {"via": "subprocess"}})
            stderr = ""

        def _fake_sub(*a, **k):
            sub_seen.append(a[0])
            return _FakeProc()

        subprocess.run = _fake_sub
        got_tok = S._space_call_once("space.database.get-database", {"databaseId": "DB2"}, cfg={})
        ok(got_tok.get("via") == "subprocess" and len(sub_seen) == 1,
           "TC-2424-02 token 模式保持走安全子进程边界", got_tok)

        # SR_SPACE_SUBPROC=1 开关支持显式降级
        S.space_api_kind = lambda p: "legacy"
        os.environ["SR_SPACE_SUBPROC"] = "1"
        sub_seen.clear()
        got_env = S._space_call_once("space.database.get-database", {"databaseId": "DB3"}, cfg={})
        ok(got_env.get("via") == "subprocess" and len(sub_seen) == 1,
           "TC-2424-02b SR_SPACE_SUBPROC=1 可回退子进程模式", got_env)
    finally:
        S.space_api_candidates, subprocess.run, S.space_api_kind = orig_cands, orig_sub, orig_kind
        os.environ.pop("SCRIPT_REVIEW_LIBRARY_TOKEN", None)
        if orig_env_sub is None:
            os.environ.pop("SR_SPACE_SUBPROC", None)
        else:
            os.environ["SR_SPACE_SUBPROC"] = orig_env_sub
        S._INPROC_SPACE_CACHE.pop(str(api_py), None)

print("\n== 2. P0-2 账本缓存自愈与增量更新（零重复全表拉取）==")
orig_gcache, orig_gdb, orig_grows = G.GATE_LEDGER_CACHE, G._GATE_DB, G._GATE_ROWS
orig_gldb, orig_sqa, orig_log = G.gate_ledger_db, G.space_query_all, G.account_log
orig_who, orig_sc, orig_ll, orig_ls = G.whoami, G.space_call, G._ledger_local, G.ledger_save
with tempfile.TemporaryDirectory(prefix="sr-2424-gt-") as td:
    fake_cache = Path(td) / "gate-ledger.json"
    fake_cache.write_text('{"id": "DEAD_OLD_DB"}', encoding="utf-8")
    G.GATE_LEDGER_CACHE = fake_cache
    G._GATE_DB = "DEAD_OLD_DB"
    G._GATE_ROWS = None
    try:
        q_calls = []

        def _fake_gldb(cfg=None):
            return G._GATE_DB or "NEW_REAL_DB"

        def _fake_sqa(cfg, db_id, keep_last=None, timeout=30):
            q_calls.append(db_id)
            if db_id == "DEAD_OLD_DB":
                raise G.SpaceError("api_error", "code=11510; msg=database not found")
            return [{"剧本标识": "《自愈剧》", "线路": "国外", "关卡": "card1",
                     "日期": "2026-12-08", "得分": 95, "结论": "pass", "放行阻断": "否"}]

        G.gate_ledger_db = _fake_gldb
        G.space_query_all = _fake_sqa
        G.account_log = lambda *a, **k: None
        _fake_cfg = {"_workspace": Path(td)}
        rows = G.gate_remote_rows(_fake_cfg)
        ok(q_calls == ["DEAD_OLD_DB", "NEW_REAL_DB"] and len(rows) == 1 and not fake_cache.exists(),
           "TC-2424-03 11510 自动清掉失效 gate-ledger.json 并重定位新表", (q_calls, rows))

        # 增量追加：gate_remote_append 后紧接 gate_remote_rows/ledger_load 零次 query-database
        G.whoami = lambda cfg=None: {"uid": "u1", "name": "t1"}
        G.space_call = lambda *a, **k: {"results": [{"success": True}]}
        G._ledger_local = lambda: {"projects": {}}
        G.ledger_save = lambda d: None
        q_before = len(q_calls)
        ok_app = G.gate_remote_append("《新测试剧》", {
            "line": "国外", "gate": "card1", "day": "2026-12-08", "ts": "2026-12-08 11:00:00",
            "attempt": 1, "score": 96, "recheck": False, "report": "r.md", "file": "《新测试剧》",
            "void": False, "verdict": "pass", "allow_blocked": False,
        }, cfg=_fake_cfg)
        rows_after = G.gate_remote_rows(_fake_cfg)
        q_after = len(q_calls)
        ok(ok_app and q_after == q_before and any(r["_proj"] == "《新测试剧》" for r in rows_after),
           "TC-2424-04 gate_remote_append 增量更新 _GATE_ROWS，紧随重读 0 次全表查询",
           (q_before, q_after, len(rows_after)))
    finally:
        G.GATE_LEDGER_CACHE, G._GATE_DB, G._GATE_ROWS = orig_gcache, orig_gdb, orig_grows
        G.gate_ledger_db, G.space_query_all, G.account_log = orig_gldb, orig_sqa, orig_log
        G.whoami, G.space_call, G._ledger_local, G.ledger_save = orig_who, orig_sc, orig_ll, orig_ls

def full_input(payload):
    return "\n".join(m["role"] + "\n" + m["content"] for m in gateway.build_messages(payload))


def material_ratio(first, second):
    # 保持原来 user 的统计范围，移入 user 的轮次附录另计入完整请求。
    texts = [u.rsplit("\n\n【本轮执行规则】", 1)[0] for u in (first, second)]
    return len(os.path.commonprefix(texts)) / min(map(len, texts))


print("\n== 3. P0-3 提示词前缀缓存重排（静态在前、动态在后）==")
with tempfile.TemporaryDirectory(prefix="sr-2424-pm-", ignore_cleanup_errors=True) as td:
    ws = Path(td) / "ws"
    (ws / "reports").mkdir(parents=True)
    cfg_p = Path(td) / "config.yaml"
    cfg_p.write_text(f"workspace: {ws}\n", encoding="utf-8")
    base_f = Path(td) / "一卡.txt"
    base_f.write_text("第1集\n开局主角被家族驱逐。\n" * 180, encoding="utf-8")
    scr_v1 = Path(td) / "《前缀剧》全本.txt"
    body_head = "第9集\n稳步推进剧情。\n" * 240
    scr_v1.write_text(body_head + "\n第60集\n初版结局较平。\n", encoding="utf-8")

    captured = []
    _orig = (R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
             R.whoami, R.collect_sample, R.write_report_docx, R.write_report_html,
             R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
             R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say, R.gate_record)
    try:
        def _fake_gw(cfg, payload):
            captured.append(dict(payload))
            return {"text": (
                "# 审核报告\n\n## 一、整体结论\n\n"
                "- 【维度A】40／50分\n- 【维度B】45／50分\n- 【全本总分】85／100分\n"
                "- 【最终审核结论】修改后复审\n\n## 二、问题清单\n"
                + ("1. 【必须修改】第60集结局节奏偏平，需增强反转张力。\n" * 60)
            ), "usage": {"total_tokens": 100, "prompt_tokens": 80, "completion_tokens": 20}}

        R.call_gateway = _fake_gw
        R.ensure_gateway_or_die = lambda *a, **k: None
        R.ledger_load = lambda *a, **k: {"projects": {}}
        R.check_quota = lambda *a, **k: (True, "ok")
        R.whoami = lambda *a, **k: {"uid": "u1", "name": "t1"}
        R.collect_sample = lambda *a, **k: False
        R.write_report_docx = lambda *a, **k: None
        R.write_report_html = lambda *a, **k: None
        R.push_pending = lambda *a, **k: (0, 0, [])
        R.push_wecom = lambda *a, **k: (False, "skip")
        R.report_usage = lambda *a, **k: None
        R.flush_wecom_outbox = lambda *a, **k: (0, 0)
        R.flush_issues = lambda *a, **k: (0, 0)
        R.push_backlog = lambda *a, **k: (0, 0, [])
        R.maybe_refresh_rubrics = lambda *a, **k: ""
        R.say = lambda *a, **k: None
        R.gate_record = lambda *a, **k: None

        args1 = Namespace(flow="国外三卡", script=str(scr_v1), base=[str(base_f)], config=str(cfg_p),
                          workspace=str(ws), recheck=False, prev_report=None, mock=False, dry_run=False,
                          no_records=True, no_report_upload=True, no_push=True, offline=True, force=True,
                          base_digest=False, no_prompt_appendix=True, user_prompt="", user_prompt_source="",
                          material_upload=False, tester="测试", model=None, no_retry=True)
        R.cmd_audit(args1)

        scr_v1.write_text(body_head + "\n第60集\n修改后大反转高燃收尾。\n", encoding="utf-8")
        prev_md = sorted((ws / "reports").glob("*-full.md"))[-1]
        args2 = Namespace(**{**vars(args1), "recheck": True, "prev_report": str(prev_md)})
        R.cmd_audit(args2)

        first, second = captured
        u1, u2 = first["user"], second["user"]
        lbl_script = f"【{R.flows_mod.FLOWS['full']['script_label']}】"
        ok(u1.find("【一卡正文】") < u1.find(lbl_script) < u1.find("【送审信息｜"),
           "TC-2424-05 user 消息严格遵循 基稿→待审正文→动态【送审信息】顺序",
           (u1.find("【一卡正文】"), u1.find(lbl_script), u1.find("【送审信息｜")))

        ratio = material_ratio(u1, u2)
        ok(len(captured) == 2 and ratio >= 0.80 and ratio < 0.999,
           f"TC-2424-06 三卡首审→复查（仅改末集）材料公共前缀占比 {ratio:.1%} ≥ 80%")
        msgs = [full_input(p) for p in captured]
        common = os.path.commonprefix(msgs)
        pct = len(common) / min(map(len, msgs))
        ok(first["system"] == second["system"] and common.rstrip().endswith("第60集")
           and msgs[0][len(common):].startswith("初版结局")
           and msgs[1][len(common):].startswith("修改后大反转") and pct >= .80,
           f"TC-2424-06a 完整消息共享到正文改动处，公共字符前缀 {pct:.1%}")
        ok(gateway.cache_prefix_key(first) == gateway.cache_prefix_key(second)
           and gateway.cache_key(first) != gateway.cache_key(second),
           "TC-2424-06b 首审复查共享上游路由，本地结果独立")
        facts = R.length_facts_text(scr_v1.read_text(encoding="utf-8"), "full")
        ok(facts and facts in u2 and facts not in u1
           and u2.index(facts) > u2.index("修改后大反转") and facts not in second["system"],
           "TC-2424-06c 改稿后篇幅统计重新计算，位于正文之后")
        ok("仅复查生效" in first["system"]
           and R.coverage_rule_text(False, "full") in u1
           and R.coverage_rule_text(False, "full") not in u2
           and "【上次审核报告（复查基线）" not in u1
           and "【上次审核报告（复查基线）" in u2,
           "TC-2424-06d 首审只执行全量审核，复查才带上轮基线")
        latest = Path(td) / "第二轮.md"
        latest.write_text(prev_md.read_text(encoding="utf-8").replace(
            "结局节奏偏平", "第二轮独有证据", 1), encoding="utf-8")
        scr_v1.write_text(body_head + "\n第60集\n第三版结局。\n", encoding="utf-8")
        R.cmd_audit(Namespace(**{**vars(args2), "prev_report": str(latest)}))
        third = captured[2]
        shared = os.path.commonprefix([full_input(second), full_input(third)])
        ok(shared.rstrip().endswith("第60集") and R.recheck_doc() in shared
           and R.coverage_rule_text(True, "full") in shared
           and all(full_input(p).count(R.recheck_doc()) == 1 for p in captured),
           "TC-2424-06e 连续复查公共前缀覆盖固定规则和未改正文，规则无重复")
        ok("第二轮独有证据" in third["user"] and "第二轮独有证据" not in u2
           and len({gateway.cache_prefix_key(p) for p in captured}) == 1
           and len({gateway.cache_key(p) for p in captured}) == 3,
           "TC-2424-06f 连续复查更新基线，共用路由且三轮结果独立")
    finally:
        (R.call_gateway, R.ensure_gateway_or_die, R.ledger_load, R.check_quota,
         R.whoami, R.collect_sample, R.write_report_docx, R.write_report_html,
         R.push_pending, R.push_wecom, R.report_usage, R.flush_wecom_outbox,
         R.flush_issues, R.push_backlog, R.maybe_refresh_rubrics, R.say, R.gate_record) = _orig

print("\n== 4. P1 Ed25519 懒加载与 netutil 并发正确性 ==")
seed = b"\x11" * 32
pk = ed25519.public_key(seed)
msg = b"concurrency-test-payload"
sig = ed25519.sign(seed, msg)

def _verify_worker(_):
    return ed25519.verify(pk, msg, sig) and (not ed25519.verify(pk, msg + b"x", sig))

with concurrent.futures.ThreadPoolExecutor(max_workers=16) as ex:
    res = list(ex.map(_verify_worker, range(64)))
ok(all(res) and len(res) == 64, "TC-2424-07 16 线程并发 ed25519 懒加载 sign/verify 全部一致通过")
ok(netutil.is_loopback("http://127.0.0.1:8081/v1") and (not netutil.is_loopback("https://api.openai.com"))
   and netutil.normalize("127.0.0.1:7890") == "http://127.0.0.1:7890",
   "TC-2424-08 netutil 懒导入后基础路由函数行为 100% 正常")

print("\n== 5. 真实复审闭环与特定流程专项验证（国内/海外200集/缺基稿/多目录隔离）==")
with tempfile.TemporaryDirectory(prefix="sr-2424-e2e-", ignore_cleanup_errors=True) as td:
    td_p = Path(td)
    ws = td_p / "ws"
    (ws / "reports").mkdir(parents=True)
    cfg_p = td_p / "config.yaml"
    cfg_p.write_text(f"workspace: {ws}\n", encoding="utf-8")
    today = datetime.now().strftime("%Y-%m-%d")

    _orig_r = (
        R.call_gateway, R.ensure_gateway_or_die, R.check_quota, R.whoami,
        R.collect_sample, R.push_pending, R.push_wecom, R.report_usage,
        R.report_issue, R.flush_wecom_outbox, R.flush_issues, R.push_backlog,
        R.maybe_refresh_rubrics, R.say,
    )
    _orig_g = (
        G.ledger_path, G.GATE_LEDGER_CACHE, G._GATE_DB, G._GATE_ROWS,
        G.gate_ledger_db, G.whoami, G.space_query_all, G.space_call, G.account_log,
    )
    try:
        G.ledger_path = lambda: td_p / "gate-ledger-local.json"
        G.GATE_LEDGER_CACHE = td_p / "gate-ledger.json"
        G._GATE_DB = "MOCK_DB"
        G.gate_ledger_db = lambda cfg=None: "MOCK_DB"
        G.whoami = lambda cfg=None: {"uid": "u1", "name": "t1"}
        G.space_call = lambda *a, **k: {"results": [{"success": True}]}
        G.account_log = lambda *a, **k: None

        R.ensure_gateway_or_die = lambda *a, **k: None
        R.check_quota = lambda *a, **k: (True, "ok")
        R.whoami = lambda cfg=None: {"uid": "u1", "name": "t1"}
        R.push_pending = lambda *a, **k: (0, 0, [])
        R.push_wecom = lambda *a, **k: (False, "skip")
        R.report_usage = lambda *a, **k: None
        R.report_issue = lambda *a, **k: None
        R.flush_wecom_outbox = lambda *a, **k: (0, 0)
        R.flush_issues = lambda *a, **k: (0, 0)
        R.push_backlog = lambda *a, **k: (0, 0, [])
        R.maybe_refresh_rubrics = lambda *a, **k: ""
        R.say = lambda *a, **k: None

        # --- TC-2424-09: 国内一卡 (card1_cn) 真实复审全闭环 ---
        cn_rows = [
            {"剧本标识": "《复审闭环剧》", "线路": "国内", "关卡": "topic", "日期": today,
             "得分": 95, "结论": "pass", "放行阻断": "否"}
        ]
        q_cnt = [0]
        G._GATE_ROWS = None

        def _cn_sqa(cfg, db_id, keep_last=None, timeout=30):
            q_cnt[0] += 1
            return list(cn_rows)

        G.space_query_all = _cn_sqa
        sample_calls = []
        R.collect_sample = lambda *a, **k: (sample_calls.append(a[1].name) or True)

        cn_prompts = []
        cn_round = [0]

        def _cn_gw(cfg, payload):
            cn_prompts.append((payload["user"], payload["system"]))
            cn_round[0] += 1
            if cn_round[0] == 1:
                txt = (
                    "# 《复审闭环剧》国内一卡审核报告\n\n## 一、基础信息\n- 剧名：《复审闭环剧》\n\n"
                    "## 二、整体结论\n\n"
                    "- 【维度A】42／50分\n- 【维度B】44／50分\n- 【一卡总分】86／100分\n"
                    "- 【评分等级】良\n- 【最终审核结论】修改后复审\n\n## 三、问题清单\n"
                    "1. 【必须修改】第1集开篇节奏偏慢，需提前引出冲突。\n"
                    "2. 【建议优化】第10集卡点悬念偏平，需增强反转。\n"
                    + ("第2至9集冲突推进详述。\n" * 40)
                )
            else:
                txt = (
                    "# 《复审闭环剧》国内一卡复查报告\n\n## 一、基础信息\n- 剧名：《复审闭环剧》\n\n"
                    "## 二、整体结论\n\n"
                    "- 【维度A】46／50分\n- 【维度B】47／50分\n- 【一卡总分】93／100分\n"
                    "- 【评分等级】优\n- 【最终审核结论】直接通过\n\n## 三、复查对照\n\n"
                    "1. 【本次结论】已修复：第1集开篇节奏已收紧。\n"
                    "2. 【本次结论】已修复：第10集末集钩子已加强。\n\n"
                    + ("各集顺畅衔接，问题均已修改到位。\n" * 35)
                    + "\n复查清单2条｜已修复2｜部分修复0｜未修改0｜无法核实0｜上次问题2条\n"
                )
            return {"text": txt, "usage": {"total_tokens": 120, "prompt_tokens": 90, "completion_tokens": 30}}

        R.call_gateway = _cn_gw
        cn_scr = td_p / "《复审闭环剧》一卡.txt"
        cn_head = "".join(f"第{i}集\n主角在城市逆袭打脸反派，每集保留强情绪与悬念。\n" * 20 for i in range(1, 10))
        cn_scr.write_text(cn_head + "\n第10集\n旧钩子偏平，缺少临门一脚。\n", encoding="utf-8")

        args_cn1 = Namespace(
            flow="国内一卡", script=str(cn_scr), base=[], config=str(cfg_p),
            workspace=str(ws), recheck=False, prev_report=None, mock=False, dry_run=False,
            no_records=False, no_report_upload=True, no_push=True, offline=True, force=False,
            base_digest=False, no_prompt_appendix=True, user_prompt="", user_prompt_source="",
            material_upload=False, tester="测试", model=None, no_retry=True,
        )
        rc1 = R.cmd_audit(args_cn1)
        r1_md = sorted((ws / "reports").glob("*-card1_cn.md"))[-1]
        r1_html = r1_md.with_suffix(".html")
        r1_docx = r1_md.with_suffix(".docx")
        u1_cn = cn_prompts[0][0]
        ok(
            rc1 == 0 and r1_md.is_file()
            and r1_html.is_file() and r1_html.stat().st_size > 200
            and r1_docx.is_file() and r1_docx.stat().st_size > 1000
            and len(sample_calls) == 1 and q_cnt[0] == 1
            and u1_cn.find("【审核任务】") < u1_cn.find("【一卡正文】") < u1_cn.find("【送审信息｜")
            and "今日机会：第 1 次" in u1_cn and "本次模式：首次审核" in u1_cn,
            "TC-2424-09a 国内一卡首审全链路（真实账本+并行三件套/样本+O(1)查询=1次）",
            (rc1, q_cnt[0], len(sample_calls), r1_html.stat().st_size if r1_html.is_file() else 0),
        )

        # Round 2: --recheck 通过
        time.sleep(1.05)
        cn_scr.write_text(cn_head + "\n第10集\n修改后惊天大反转收尾，留下悬念。\n", encoding="utf-8")
        args_cn2 = Namespace(**{**vars(args_cn1), "recheck": True, "prev_report": str(r1_md)})
        rc2 = R.cmd_audit(args_cn2)
        r2_md = sorted((ws / "reports").glob("*-card1_cn.md"))[-1]
        r2_html = r2_md.with_suffix(".html")
        r2_docx = r2_md.with_suffix(".docx")
        u2_cn, sys2_cn = cn_prompts[1]
        cn_lcp = len(os.path.commonprefix([u1_cn, u2_cn]))
        cn_ratio = cn_lcp / min(len(u1_cn), len(u2_cn))
        blk_after = G.gate_block_reason("card1_cn", G.gate_project_key(cn_scr.name, "card1_cn"), True)
        ok(
            rc2 == 0 and r2_md != r1_md and q_cnt[0] == 1
            and r2_html.is_file() and r2_docx.is_file()
            and u2_cn.find("【审核任务】") < u2_cn.find("【一卡正文】") < u2_cn.find("【上次审核报告（复查基线）｜") < u2_cn.find("【送审信息｜")
            and "今日机会：第 2 次" in u2_cn and "上次 86 分" in u2_cn
            and "复查对照" in sys2_cn and R.recheck_doc() in sys2_cn
            and cn_prompts[0][1] == sys2_cn and cn_ratio >= 0.80
            and blk_after and "已通过" in blk_after,
            f"TC-2424-09b 国内一卡真实复查通过→零重查账本→通过即止拦截（前缀重合 {cn_ratio:.1%}）",
            (rc2, q_cnt[0], cn_ratio, blk_after),
        )

        # --- TC-2424-10: 海外200集一卡 (s200_card1) 专线 + #03槽位 + 版式重组 + 解锁 s200_30 ---
        G._GATE_ROWS = None
        s200_rows = [
            {"剧本标识": "《200集压测剧》", "线路": "海外200集", "关卡": "s200_apply", "日期": today,
             "得分": 95, "结论": "pass", "放行阻断": "否"}
        ]
        G.space_query_all = lambda cfg, db_id, keep_last=None, timeout=30: list(s200_rows)
        s200_prompts = []
        s200_round = [0]

        def _s200_gw(cfg, payload):
            s200_prompts.append(dict(payload))
            s200_round[0] += 1
            if s200_round[0] == 1:
                txt = (
                    "《200集压测剧》—第1—10集—20261204\n"
                    "海外200集第二关·单套一卡审核报告（初审）\n"
                    "剧本文件：《200集压测剧》03一卡.txt\n"
                    "审核时间：2026-12-04 10:00:00\n"
                    "基稿：本项目申报表\n本轮性质：初审\n"
                    "评分汇总：开篇12/15；框架与推进12/15；人物13/15；内部逻辑8/10；"
                    "本土化与对白9/10；集尾8/10；正式卡点9/10；承接9/10；可拍性等5/5；总分85/100。\n"
                    "通过标准：总分≥90；开篇≥10；人物≥10；正式卡点≥8；承接≥8；无阻断项。\n"
                    "报告结论：修改后复审\n\n"
                    "一、逐集修改要求\n" + ("1. 第10集承接需增强。\n" * 50)
                )
            else:
                txt = (
                    "《200集压测剧》—第1—10集—20261204\n"
                    "海外200集第二关·单套一卡审核报告（复查）\n"
                    "剧本文件：《200集压测剧》03一卡.txt\n"
                    "审核时间：2026-12-04 10:30:00\n"
                    "基稿：本项目申报表\n本轮性质：复查\n"
                    "评分汇总：开篇14/15；框架与推进14/15；人物14/15；内部逻辑9/10；"
                    "本土化与对白10/10；集尾9/10；正式卡点9/10；承接9/10；可拍性等5/5；总分93/100。\n"
                    "通过标准：总分≥90；开篇≥10；人物≥10；正式卡点≥8；承接≥8；无阻断项。\n"
                    "报告结论：通过\n\n"
                    "一、修改清单与本关结论\n" + ("第10集及第11集承接已到位，准予放行。\n" * 50)
                )
            return {"text": txt, "usage": {"total_tokens": 130, "prompt_tokens": 95, "completion_tokens": 35}}

        R.call_gateway = _s200_gw
        apply_f = td_p / "《200集压测剧》申报表.txt"
        apply_f.write_text("申报方案：十套一卡共用11-200集核心主线大纲。\n" * 40, encoding="utf-8")
        s200_scr = td_p / "《200集压测剧》03一卡.txt"
        s200_head = "".join(f"Episode {i}\n第{i}集 冲突推进紧凑。\n" * 6 for i in range(1, 11))
        s200_scr.write_text(s200_head + "\n第11集（共用）\n旧承接铺垫略弱。\n", encoding="utf-8")

        args_s1 = Namespace(
            flow="海外200集一卡", script=str(s200_scr), base=[str(apply_f)], config=str(cfg_p),
            workspace=str(ws), recheck=False, prev_report=None, mock=False, dry_run=False,
            no_records=False, no_report_upload=True, no_push=True, offline=True, force=False,
            base_digest=False, no_prompt_appendix=True, user_prompt="", user_prompt_source="",
            material_upload=False, tester="测试", model=None, no_retry=True,
        )
        rcs1 = R.cmd_audit(args_s1)
        s1_md = sorted((ws / "reports").glob("*-s200_card1.md"))[-1]

        s200_scr.write_text(s200_head + "\n第11集（共用）\n修改后强反转自然承接下一阶段。\n", encoding="utf-8")
        args_s2 = Namespace(**{**vars(args_s1), "recheck": True, "prev_report": str(s1_md)})
        rcs2 = R.cmd_audit(args_s2)
        s2_md = sorted((ws / "reports").glob("*-s200_card1.md"))[-1]
        s2_txt = s2_md.read_text(encoding="utf-8")
        u1_s, u2_s = (p["user"] for p in s200_prompts)
        s_inputs = [full_input(p) for p in s200_prompts]
        s_prefix = os.path.commonprefix(s_inputs)
        ok(R.recheck_doc() in s_prefix and R.coverage_rule_text(True, "s200_card1") in s_prefix
           and R.coverage_rule_text(False, "s200_card1") in u1_s
           and R.recheck_doc() not in u2_s,
           "TC-2424-10a 海外200集只在公共前缀中保留一份复查规则")
        s_ratio = len(s_prefix) / min(map(len, s_inputs))
        blk_30 = G.gate_block_reason("s200_30", "《200集压测剧》", False)
        blk_03_done = G.gate_block_reason("s200_card1", "《200集压测剧》#03", True)
        ok(
            rcs1 == 0 and rcs2 == 0
            and u1_s.find("【申报表") != -1
            and u1_s.find("【申报表") < u1_s.find("【一卡正文】") < u1_s.find("【送审信息｜")
            and u2_s.find("【申报表") < u2_s.find("【一卡正文】") < u2_s.find("【上次审核报告（复查基线）｜") < u2_s.find("【送审信息｜")
            and f"- 审核日期：{today}" in u2_s and "- 项目标识：《200集压测剧》03一卡" in u2_s
            and material_ratio(u1_s, u2_s) >= 0.80 and s_ratio >= 0.80
            and s_prefix.rstrip().endswith("第11集（共用）")
            and "二、整体结论（评分汇总）" in s2_txt and today in s2_txt
            and s2_md.with_suffix(".html").is_file() and s2_md.with_suffix(".docx").is_file()
            and blk_30 is None and blk_03_done and "已通过" in blk_03_done,
            f"TC-2424-10 海外200集一卡 #03槽位复查→200集版式/日期归一→解锁 s200_30（前缀 {s_ratio:.1%}）",
            (rcs1, rcs2, s_ratio, blk_30, blk_03_done),
        )

        # --- TC-2424-11: 国内三卡 (full_cn) 缺基稿 (missing) + 并行 collect_sample 异常容错 ---
        G._GATE_ROWS = None
        full_rows = [
            {"剧本标识": "《缺基稿剧》", "线路": "国内", "关卡": g, "日期": today,
             "得分": 94, "结论": "pass", "放行阻断": "否"}
            for g in ("topic", "card1", "card2")
        ]
        G.space_query_all = lambda cfg, db_id, keep_last=None, timeout=30: list(full_rows)

        def _boom_sample(*a, **k):
            raise RuntimeError("simulated sample upload error")

        R.collect_sample = _boom_sample
        full_prompts = []

        def _full_gw(cfg, payload):
            full_prompts.append(payload["user"])
            return {"text": (
                "# 《缺基稿剧》国内三卡审核报告\n\n## 一、基础信息\n- 剧名：《缺基稿剧》\n\n"
                "## 二、整体结论\n\n"
                "- 【维度A】45／50分\n- 【维度B】47／50分\n- 【完本总分】92／100分\n"
                "- 【评分等级】优\n- 【最终审核结论】直接通过\n\n## 三、问题清单\n"
                + ("未提供前卡基稿对应核对项标注无法核实，其余维度表现优异。\n" * 50)
            ), "usage": {"total_tokens": 110, "prompt_tokens": 80, "completion_tokens": 30}}

        R.call_gateway = _full_gw
        full_scr = td_p / "《缺基稿剧》全本.txt"
        full_scr.write_text("".join(f"第{i}集\n主线完整推进，人物成长弧光清晰。\n" * 4 for i in range(1, 61)), encoding="utf-8")
        args_full = Namespace(**{**vars(args_cn1), "flow": "国内三卡", "script": str(full_scr), "base": [], "force": True})
        rc_full = R.cmd_audit(args_full)
        f_md = sorted((ws / "reports").glob("*-full_cn.md"))[-1]
        u_full = full_prompts[0]
        ok(
            rc_full == 0 and f_md.is_file()
            and f_md.with_suffix(".html").is_file() and f_md.with_suffix(".html").stat().st_size > 200
            and f_md.with_suffix(".docx").is_file() and f_md.with_suffix(".docx").stat().st_size > 1000
            and u_full.find("【材料说明】本次未提供：") != -1
            and u_full.find("【材料说明】本次未提供：") < u_full.find("【全文正文】") < u_full.find("【送审信息｜")
            and "- 前置关卡：选题已通过、一卡已通过、二卡已通过" in u_full
            and "- 材料缺口：未提供" in u_full,
            "TC-2424-11 国内三卡缺基稿顺序正确，且 collect_sample 异常不拖垮并行 HTML/Word 落盘",
            (rc_full, u_full.find("【材料说明】"), u_full.find("【全文正文】"), u_full.find("【送审信息｜")),
        )
    finally:
        (R.call_gateway, R.ensure_gateway_or_die, R.check_quota, R.whoami,
         R.collect_sample, R.push_pending, R.push_wecom, R.report_usage,
         R.report_issue, R.flush_wecom_outbox, R.flush_issues, R.push_backlog,
         R.maybe_refresh_rubrics, R.say) = _orig_r
        (G.ledger_path, G.GATE_LEDGER_CACHE, G._GATE_DB, G._GATE_ROWS,
         G.gate_ledger_db, G.whoami, G.space_query_all, G.space_call, G.account_log) = _orig_g

# --- TC-2424-12: _load_space_inproc 多目录 _common.py 隔离回归 ---
with tempfile.TemporaryDirectory(prefix="sr-2424-iso-") as td:
    orig_cands, orig_kind = S.space_api_candidates, S.space_api_kind
    orig_env_sub = os.environ.get("SR_SPACE_SUBPROC")
    orig_sys_common = sys.modules.get("_common")
    orig_sys_path = list(sys.path)
    p1 = Path(td) / "d1" / "space_api.py"
    p2 = Path(td) / "d2" / "space_api.py"
    try:
        for d_tag, sp in (("dir1", p1), ("dir2", p2)):
            sp.parent.mkdir(parents=True)
            (sp.parent / "api-manifest.json").write_text(json.dumps({
                "apis": [{"name": "space.database.get-database", "method": "POST", "path": "/v1/db", "args": []}]
            }), encoding="utf-8")
            (sp.parent / "_common.py").write_text(
                f"class HttpError(Exception): pass\n"
                f"def http_request(method, path, params=None, body=None, timeout=30.0):\n"
                f"    return {{'code': 0, 'data': {{'tag': '{d_tag}'}}}}\n"
                f"def unwrap_data(e): return e['data']\n",
                encoding="utf-8",
            )
            sp.write_text(
                "import json\nfrom pathlib import Path\n"
                "from _common import HttpError, http_request, unwrap_data\n"
                "def load_manifest(): return json.loads((Path(__file__).parent / 'api-manifest.json').read_text('utf-8'))\n"
                "def resolve_api(m, n): return m['apis'][0]\n"
                "def validate_required(a, p): return None\n"
                "def response_data(a, e): return unwrap_data(e)\n",
                encoding="utf-8",
            )
        S.space_api_kind = lambda p: "legacy"
        os.environ.pop("SR_SPACE_SUBPROC", None)
        S.space_api_candidates = lambda cfg=None, deep=True: [p1]
        g1 = S._space_call_once("space.database.get-database", {}, cfg={})
        S.space_api_candidates = lambda cfg=None, deep=True: [p2]
        g2 = S._space_call_once("space.database.get-database", {}, cfg={})
        ok(g1.get("tag") == "dir1" and g2.get("tag") == "dir2",
           "TC-2424-12 同进程切换不同 space_api 目录时 _common.py 严格按路径隔离加载", (g1, g2))
    finally:
        S.space_api_candidates, S.space_api_kind = orig_cands, orig_kind
        if orig_env_sub is None:
            os.environ.pop("SR_SPACE_SUBPROC", None)
        else:
            os.environ["SR_SPACE_SUBPROC"] = orig_env_sub
        S._INPROC_SPACE_CACHE.pop(str(p1), None)
        S._INPROC_SPACE_CACHE.pop(str(p2), None)
        sys.path[:] = orig_sys_path
        if orig_sys_common is None:
            sys.modules.pop("_common", None)
        else:
            sys.modules["_common"] = orig_sys_common

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
