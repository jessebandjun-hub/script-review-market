# -*- coding: utf-8 -*-
"""v2.4.20 回归：批次 3 模块化拆分（scripts/review.py -> 5 个 sr_*.py + 门面）生产级 6 层验证。

覆盖：
  Layer 1  无循环导入 + 350 个基线符号及参数签名 100% 等价 + _ReviewFacade 双向 monkeypatch 同步
  Layer 2  15 个受签文件完整性 + 逐文件篡改检测与启动拦截
  Layer 3  跨工作目录真实 CLI 子进程冒烟（--help / policy info / menu / init / peek / md2docx / audit --mock）
  Layer 4  真实生产自动升级端到端模拟（v2.4.19.zip -> v2.4.20.zip 原子换位 + swopped=False 降级替换双路径）
  Layer 6  不可变红线（SKILL.md 与 18 份审核词哈希一字未改 + CRLF 保真 + review.py 行数收敛）
"""
import hashlib
import inspect
import json
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
SCRIPTS_DIR = SRC / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


import review as R  # noqa: E402
import policy_guard  # noqa: E402

BASELINE_SYMBOLS = json.loads('{"SpaceError":{"kind":"class","params":[["code","POSITIONAL_OR_KEYWORD"],["message","POSITIONAL_OR_KEYWORD"]]},"_ArgParser":{"kind":"class","params":[["prog","POSITIONAL_OR_KEYWORD"],["usage","POSITIONAL_OR_KEYWORD"],["description","POSITIONAL_OR_KEYWORD"],["epilog","POSITIONAL_OR_KEYWORD"],["parents","POSITIONAL_OR_KEYWORD"],["formatter_class","POSITIONAL_OR_KEYWORD"],["prefix_chars","POSITIONAL_OR_KEYWORD"],["fromfile_prefix_chars","POSITIONAL_OR_KEYWORD"],["argument_default","POSITIONAL_OR_KEYWORD"],["conflict_handler","POSITIONAL_OR_KEYWORD"],["add_help","POSITIONAL_OR_KEYWORD"],["allow_abbrev","POSITIONAL_OR_KEYWORD"],["exit_on_error","POSITIONAL_OR_KEYWORD"]]},"_RemoteReport":{"kind":"class","params":[["url","POSITIONAL_OR_KEYWORD"],["title","POSITIONAL_OR_KEYWORD"]]},"_SseInterruptedError":{"kind":"class","params":null},"_as_date_value":{"kind":"def","params":[["val","POSITIONAL_OR_KEYWORD"]]},"_audit_lock_acquire":{"kind":"def","params":[["flow","POSITIONAL_OR_KEYWORD"],["project","POSITIONAL_OR_KEYWORD"],["label","POSITIONAL_OR_KEYWORD"]]},"_audit_lock_release":{"kind":"def","params":[]},"_audit_running":{"kind":"def","params":[]},"_auto_update":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"_b32d":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"_b32e":{"kind":"def","params":[["raw","POSITIONAL_OR_KEYWORD"]]},"_backlog_dup_split":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["cands","POSITIONAL_OR_KEYWORD"],["st","POSITIONAL_OR_KEYWORD"]]},"_backlog_records":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"_blank_row":{"kind":"def","params":[["row","POSITIONAL_OR_KEYWORD"],["fields","POSITIONAL_OR_KEYWORD"]]},"_brief_user":{"kind":"def","params":[["u","POSITIONAL_OR_KEYWORD"],["width","POSITIONAL_OR_KEYWORD"]]},"_cell_link":{"kind":"def","params":[["v","POSITIONAL_OR_KEYWORD"]]},"_cell_text":{"kind":"def","params":[["v","POSITIONAL_OR_KEYWORD"]]},"_check_models_exist":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["prov","POSITIONAL_OR_KEYWORD"],["ids","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"]]},"_cn_num":{"kind":"def","params":[["s","POSITIONAL_OR_KEYWORD"]]},"_consume_sse":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["resp","POSITIONAL_OR_KEYWORD"],["payload","POSITIONAL_OR_KEYWORD"],["started","POSITIONAL_OR_KEYWORD"]]},"_cos_put":{"kind":"def","params":[["url","POSITIONAL_OR_KEYWORD"],["data","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"]]},"_date_folder_hits":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["space_id","POSITIONAL_OR_KEYWORD"],["title","POSITIONAL_OR_KEYWORD"]]},"_day_db_readonly":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["space_id","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"]]},"_day_rows":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["db_id","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"],["is_master","POSITIONAL_OR_KEYWORD"]]},"_deep_find_space_api":{"kind":"def","params":[["max_depth","POSITIONAL_OR_KEYWORD"],["budget","POSITIONAL_OR_KEYWORD"]]},"_dim_parts":{"kind":"def","params":[["sec","POSITIONAL_OR_KEYWORD"],["pattern","POSITIONAL_OR_KEYWORD"],["seen","POSITIONAL_OR_KEYWORD"],["meta_re","POSITIONAL_OR_KEYWORD"]]},"_docx_part_text":{"kind":"def","params":[["xml","POSITIONAL_OR_KEYWORD"]]},"_docxml_to_md":{"kind":"def","params":[["s","POSITIONAL_OR_KEYWORD"]]},"_drop_pidfile":{"kind":"def","params":[]},"_dw":{"kind":"def","params":[["s","POSITIONAL_OR_KEYWORD"]]},"_entry_passed":{"kind":"def","params":[["e","POSITIONAL_OR_KEYWORD"]]},"_ep_spans":{"kind":"def","params":[["body","POSITIONAL_OR_KEYWORD"]]},"_exp_num":{"kind":"def","params":[["v","POSITIONAL_OR_KEYWORD"]]},"_fence_for":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"_field_name":{"kind":"def","params":[["fmap","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"],["default","POSITIONAL_OR_KEYWORD"]]},"_field_types":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["db_id","POSITIONAL_OR_KEYWORD"]]},"_find_node_url":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["space_id","POSITIONAL_OR_KEYWORD"],["parent_id","POSITIONAL_OR_KEYWORD"],["title","POSITIONAL_OR_KEYWORD"]]},"_fix_console":{"kind":"def","params":[]},"_flow_key_of":{"kind":"def","params":[["flow","POSITIONAL_OR_KEYWORD"]]},"_fmt_s200_num":{"kind":"def","params":[["val","POSITIONAL_OR_KEYWORD"]]},"_gate_db_create":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["space_id","POSITIONAL_OR_KEYWORD"]]},"_gate_db_remember":{"kind":"def","params":[["db_id","POSITIONAL_OR_KEYWORD"]]},"_gate_key":{"kind":"def","params":[["e","POSITIONAL_OR_KEYWORD"]]},"_gate_project_match":{"kind":"def","params":[["k","POSITIONAL_OR_KEYWORD"],["project","POSITIONAL_OR_KEYWORD"],["gate","POSITIONAL_OR_KEYWORD"],["match_all_slots","POSITIONAL_OR_KEYWORD"]]},"_gate_reopen_cmd":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"_gate_status":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"_gate_void_cmd":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"_gh_fetch_json":{"kind":"def","params":[["url","POSITIONAL_OR_KEYWORD"],["headers","POSITIONAL_OR_KEYWORD"],["proxy","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"],["tries","POSITIONAL_OR_KEYWORD"]]},"_gh_json":{"kind":"def","params":[["url","POSITIONAL_OR_KEYWORD"],["token","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"]]},"_guess_flow_for":{"kind":"def","params":[["stem","POSITIONAL_OR_KEYWORD"]]},"_has_must_tag":{"kind":"def","params":[["seg","POSITIONAL_OR_KEYWORD"]]},"_header_ts":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"_issue_cloud_row":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["db_id","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"]]},"_issue_key":{"kind":"def","params":[["problem","POSITIONAL_OR_KEYWORD"],["dedup_key","POSITIONAL_OR_KEYWORD"]]},"_issue_link":{"kind":"def","params":[["row","POSITIONAL_OR_KEYWORD"]]},"_issue_match":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"],["user","POSITIONAL_OR_KEYWORD"],["problem","POSITIONAL_OR_KEYWORD"],["dedup_key","POSITIONAL_OR_KEYWORD"]]},"_issue_note_dup":{"kind":"def","params":[["path","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"]]},"_issue_seen":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"],["user","POSITIONAL_OR_KEYWORD"],["problem","POSITIONAL_OR_KEYWORD"],["dedup_key","POSITIONAL_OR_KEYWORD"]]},"_known_space_api_paths":{"kind":"def","params":[]},"_label_counts":{"kind":"def","params":[["norm","POSITIONAL_OR_KEYWORD"],["head_re","POSITIONAL_OR_KEYWORD"]]},"_latest_rubrics_release":{"kind":"def","params":[["token","POSITIONAL_OR_KEYWORD"]]},"_ledger_local":{"kind":"def","params":[]},"_ledger_merge":{"kind":"def","params":[["base","POSITIONAL_OR_KEYWORD"],["rows","POSITIONAL_OR_KEYWORD"]]},"_legacy_run_block":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"]]},"_len_int":{"kind":"def","params":[["s","POSITIONAL_OR_KEYWORD"]]},"_load_prev":{"kind":"def","params":[["p","POSITIONAL_OR_KEYWORD"]]},"_load_records":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"_lock_read":{"kind":"def","params":[["path","POSITIONAL_OR_KEYWORD"]]},"_machine_block":{"kind":"def","params":[["ver","POSITIONAL_OR_KEYWORD"],["prev","POSITIONAL_OR_KEYWORD"]]},"_md_inline":{"kind":"def","params":[["s","POSITIONAL_OR_KEYWORD"]]},"_md_table_row":{"kind":"def","params":[["s","POSITIONAL_OR_KEYWORD"]]},"_node_id_of_url":{"kind":"def","params":[["url","POSITIONAL_OR_KEYWORD"]]},"_nonspace_len":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"_norm_line":{"kind":"def","params":[["v","POSITIONAL_OR_KEYWORD"]]},"_norm_scores":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"_open":{"kind":"def","params":[["req","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"]]},"_pad":{"kind":"def","params":[["s","POSITIONAL_OR_KEYWORD"],["width","POSITIONAL_OR_KEYWORD"]]},"_patch_report_link":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"],["url","POSITIONAL_OR_KEYWORD"]]},"_pick_update_asset":{"kind":"def","params":[["rel","POSITIONAL_OR_KEYWORD"],["tag","POSITIONAL_OR_KEYWORD"]]},"_pid_alive":{"kind":"def","params":[["pid","POSITIONAL_OR_KEYWORD"]]},"_pid_cmdline":{"kind":"def","params":[["pid","POSITIONAL_OR_KEYWORD"]]},"_proj_entries":{"kind":"def","params":[["data","POSITIONAL_OR_KEYWORD"],["project","POSITIONAL_OR_KEYWORD"],["gate","POSITIONAL_OR_KEYWORD"],["match_all_slots","POSITIONAL_OR_KEYWORD"]]},"_quick_prompt_texts":{"kind":"def","params":[]},"_read_sample_file":{"kind":"def","params":[["p","POSITIONAL_OR_KEYWORD"]]},"_record_count":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["db_id","POSITIONAL_OR_KEYWORD"]]},"_record_db_for_day":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["space_id","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"]]},"_record_template":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["space_id","POSITIONAL_OR_KEYWORD"],["master_id","POSITIONAL_OR_KEYWORD"]]},"_records_verify":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["args","POSITIONAL_OR_KEYWORD"]]},"_remote_latest_code":{"kind":"def","params":[["token","POSITIONAL_OR_KEYWORD"]]},"_remote_prev_report":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"],["stem","POSITIONAL_OR_KEYWORD"]]},"_report_day":{"kind":"def","params":[["rec","POSITIONAL_OR_KEYWORD"]]},"_report_file":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["e","POSITIONAL_OR_KEYWORD"]]},"_report_total":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"_resend_log_path":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"_restart_self":{"kind":"def","params":[]},"_row_day":{"kind":"def","params":[["value","POSITIONAL_OR_KEYWORD"]]},"_row_hm":{"kind":"def","params":[["value","POSITIONAL_OR_KEYWORD"]]},"_row_of":{"kind":"def","params":[["rec","POSITIONAL_OR_KEYWORD"],["fmap","POSITIONAL_OR_KEYWORD"],["types","POSITIONAL_OR_KEYWORD"]]},"_rubrics_update":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"],["quiet","POSITIONAL_OR_KEYWORD"]]},"_s200_card1_slot":{"kind":"def","params":[["name","POSITIONAL_OR_KEYWORD"]]},"_safe_rmtree":{"kind":"def","params":[["path","POSITIONAL_OR_KEYWORD"]]},"_sample_write":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["merged","POSITIONAL_OR_KEYWORD"]]},"_score_scope":{"kind":"def","params":[["report","POSITIONAL_OR_KEYWORD"]]},"_score_section":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"_set_rec_field":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"],["val","POSITIONAL_OR_KEYWORD"]]},"_space_call_once":{"kind":"def","params":[["api_name","POSITIONAL_OR_KEYWORD"],["body","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"]]},"_split_s200_field":{"kind":"def","params":[["line","POSITIONAL_OR_KEYWORD"]]},"_stash_wecom":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["payload","POSITIONAL_OR_KEYWORD"]]},"_stem_key":{"kind":"def","params":[["v","POSITIONAL_OR_KEYWORD"]]},"_strip_machine_block":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"_switch_on":{"kind":"def","params":[["v","POSITIONAL_OR_KEYWORD"]]},"_update_lock":{"kind":"def","params":[]},"_update_unlock":{"kind":"def","params":[["p","POSITIONAL_OR_KEYWORD"]]},"_ver_tuple":{"kind":"def","params":[["v","POSITIONAL_OR_KEYWORD"]]},"_verdict_of_tail":{"kind":"def","params":[["tail","POSITIONAL_OR_KEYWORD"]]},"_wait_update_idle":{"kind":"def","params":[["limit","POSITIONAL_OR_KEYWORD"]]},"_wecom_outbox":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"_wecom_post":{"kind":"def","params":[["hook","POSITIONAL_OR_KEYWORD"],["payload","POSITIONAL_OR_KEYWORD"]]},"_word_hit":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"],["word","POSITIONAL_OR_KEYWORD"],["negatable","POSITIONAL_OR_KEYWORD"]]},"account_cache":{"kind":"def","params":[]},"account_label":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"account_log":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"account_probe":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"account_save":{"kind":"def","params":[["uid","POSITIONAL_OR_KEYWORD"],["name","POSITIONAL_OR_KEYWORD"]]},"account_tag":{"kind":"def","params":[["uid","POSITIONAL_OR_KEYWORD"]]},"active_grant":{"kind":"def","params":[["user","POSITIONAL_OR_KEYWORD"],["kind","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"]]},"agent_version":{"kind":"def","params":[]},"apply_rubrics_versions":{"kind":"def","params":[]},"attempt_gaps":{"kind":"def","params":[["rows","POSITIONAL_OR_KEYWORD"],["user_f","POSITIONAL_OR_KEYWORD"],["att_f","POSITIONAL_OR_KEYWORD"]]},"audit_quota":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["action","POSITIONAL_OR_KEYWORD"],["detail","POSITIONAL_OR_KEYWORD"]]},"auto_apply_base":{"kind":"def","params":[["script_path","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"]]},"base_digest":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"],["label","POSITIONAL_OR_KEYWORD"]]},"base_label":{"kind":"def","params":[["declared","POSITIONAL_OR_KEYWORD"],["i","POSITIONAL_OR_KEYWORD"],["path","POSITIONAL_OR_KEYWORD"]]},"base_scope_mismatch":{"kind":"def","params":[["body","POSITIONAL_OR_KEYWORD"],["bases","POSITIONAL_OR_KEYWORD"]]},"build_report":{"kind":"def","params":[["meta","POSITIONAL_OR_KEYWORD"],["scenes","POSITIONAL_OR_KEYWORD"],["chunks","POSITIONAL_OR_KEYWORD"],["issues","POSITIONAL_OR_KEYWORD"],["rulepack","POSITIONAL_OR_KEYWORD"]]},"cache_static_sig":{"kind":"def","params":[["rubric","POSITIONAL_OR_KEYWORD"],["gates","POSITIONAL_OR_KEYWORD"]]},"cache_stats":{"kind":"def","params":[["n","POSITIONAL_OR_KEYWORD"]]},"call_gateway":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["payload","POSITIONAL_OR_KEYWORD"]]},"check_latest_code":{"kind":"def","params":[]},"check_quota":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["quiet","POSITIONAL_OR_KEYWORD"],["user","POSITIONAL_OR_KEYWORD"],["stem","POSITIONAL_OR_KEYWORD"]]},"check_report_math":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"chunk_scenes":{"kind":"def","params":[["scenes","POSITIONAL_OR_KEYWORD"],["max_chars","POSITIONAL_OR_KEYWORD"],["overlap","POSITIONAL_OR_KEYWORD"]]},"clean_issues":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["ids","POSITIONAL_OR_KEYWORD"],["apply_","POSITIONAL_OR_KEYWORD"]]},"cli":{"kind":"def","params":[]},"cmd_audit":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_check":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_doctor":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_gate":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_gateway":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_init":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_issue":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_md2docx":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_menu":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_peek":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_policy":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_provider":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_quota":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_records":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_resend":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_rubrics":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_run":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_sample":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"cmd_update":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"collect_files":{"kind":"def","params":[["inbox","POSITIONAL_OR_KEYWORD"],["only","POSITIONAL_OR_KEYWORD"]]},"collect_sample":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["script_path","POSITIONAL_OR_KEYWORD"],["body","POSITIONAL_OR_KEYWORD"],["stamp","POSITIONAL_OR_KEYWORD"]]},"cost_cny":{"kind":"def","params":[["model","POSITIONAL_OR_KEYWORD"],["prompt_tokens","POSITIONAL_OR_KEYWORD"],["cached_tokens","POSITIONAL_OR_KEYWORD"],["completion_tokens","POSITIONAL_OR_KEYWORD"]]},"count_episodes":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"count_item_labels":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"count_prev_issues":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"coverage_rule_text":{"kind":"def","params":[["recheck","POSITIONAL_OR_KEYWORD"],["flow_key","POSITIONAL_OR_KEYWORD"]]},"coverage_verify":{"kind":"def","params":[["report","POSITIONAL_OR_KEYWORD"],["recheck","POSITIONAL_OR_KEYWORD"],["flow_key","POSITIONAL_OR_KEYWORD"]]},"current_user":{"kind":"def","params":[]},"date_folder":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["space_id","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"]]},"day_attempt":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["user","POSITIONAL_OR_KEYWORD"],["ts","POSITIONAL_OR_KEYWORD"]]},"day_brief_markdown":{"kind":"def","params":[["rows","POSITIONAL_OR_KEYWORD"],["fmap","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"]]},"day_database":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["space_id","POSITIONAL_OR_KEYWORD"],["folder_id","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"]]},"db_conn":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"db_path":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"die":{"kind":"def","params":[["msg","POSITIONAL_OR_KEYWORD"],["code","POSITIONAL_OR_KEYWORD"]]},"docx_parts":{"kind":"def","params":[["path","POSITIONAL_OR_KEYWORD"]]},"drop_gateway_cache":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"],["reason","POSITIONAL_OR_KEYWORD"]]},"ensure_gateway":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["wait","POSITIONAL_OR_KEYWORD"],["quiet","POSITIONAL_OR_KEYWORD"]]},"ensure_gateway_or_die":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"env_line":{"kind":"def","params":[]},"extract_score":{"kind":"def","params":[["report","POSITIONAL_OR_KEYWORD"]]},"extract_verdict":{"kind":"def","params":[["report","POSITIONAL_OR_KEYWORD"]]},"find_config":{"kind":"def","params":[["explicit","POSITIONAL_OR_KEYWORD"],["create_default","POSITIONAL_OR_KEYWORD"]]},"find_prev_report":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"],["stem","POSITIONAL_OR_KEYWORD"],["explicit","POSITIONAL_OR_KEYWORD"]]},"find_previous":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["chash","POSITIONAL_OR_KEYWORD"],["rule_id","POSITIONAL_OR_KEYWORD"],["rulever","POSITIONAL_OR_KEYWORD"],["model","POSITIONAL_OR_KEYWORD"]]},"find_space_api":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"flow_no":{"kind":"def","params":[["key","POSITIONAL_OR_KEYWORD"]]},"flush_issues":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"flush_wecom_outbox":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"format_rule_text":{"kind":"def","params":[["flow_key","POSITIONAL_OR_KEYWORD"]]},"format_verify":{"kind":"def","params":[["report","POSITIONAL_OR_KEYWORD"],["flow_key","POSITIONAL_OR_KEYWORD"]]},"gate_audit_log":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["action","POSITIONAL_OR_KEYWORD"],["detail","POSITIONAL_OR_KEYWORD"]]},"gate_block_reason":{"kind":"def","params":[["key","POSITIONAL_OR_KEYWORD"],["project","POSITIONAL_OR_KEYWORD"],["recheck","POSITIONAL_OR_KEYWORD"],["data","POSITIONAL_OR_KEYWORD"]]},"gate_cap":{"kind":"def","params":[]},"gate_ledger_db":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"gate_name_of":{"kind":"def","params":[["line","POSITIONAL_OR_KEYWORD"],["gate","POSITIONAL_OR_KEYWORD"]]},"gate_of":{"kind":"def","params":[["key","POSITIONAL_OR_KEYWORD"]]},"gate_order":{"kind":"def","params":[["line","POSITIONAL_OR_KEYWORD"]]},"gate_project_key":{"kind":"def","params":[["name","POSITIONAL_OR_KEYWORD"],["gate","POSITIONAL_OR_KEYWORD"]]},"gate_record":{"kind":"def","params":[["key","POSITIONAL_OR_KEYWORD"],["project","POSITIONAL_OR_KEYWORD"],["score","POSITIONAL_OR_KEYWORD"],["recheck","POSITIONAL_OR_KEYWORD"],["attempt_no","POSITIONAL_OR_KEYWORD"],["report_name","POSITIONAL_OR_KEYWORD"],["verdict","POSITIONAL_OR_KEYWORD"],["allow_blocked","POSITIONAL_OR_KEYWORD"]]},"gate_remote_append":{"kind":"def","params":[["project","POSITIONAL_OR_KEYWORD"],["entry","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"]]},"gate_remote_rows":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"gate_reopen":{"kind":"def","params":[["project","POSITIONAL_OR_KEYWORD"],["line","POSITIONAL_OR_KEYWORD"],["gate","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"],["reason","POSITIONAL_OR_KEYWORD"],["apply","POSITIONAL_OR_KEYWORD"],["force","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"],["limit","POSITIONAL_OR_KEYWORD"]]},"gate_state":{"kind":"def","params":[["data","POSITIONAL_OR_KEYWORD"],["project","POSITIONAL_OR_KEYWORD"],["line","POSITIONAL_OR_KEYWORD"],["gate","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"],["match_all_slots","POSITIONAL_OR_KEYWORD"]]},"gate_status_line":{"kind":"def","params":[["project","POSITIONAL_OR_KEYWORD"],["line","POSITIONAL_OR_KEYWORD"],["gate","POSITIONAL_OR_KEYWORD"],["attempt_no","POSITIONAL_OR_KEYWORD"],["score","POSITIONAL_OR_KEYWORD"],["cap","POSITIONAL_OR_KEYWORD"],["attempts_after","POSITIONAL_OR_KEYWORD"],["blocked","POSITIONAL_OR_KEYWORD"],["verdict","POSITIONAL_OR_KEYWORD"]]},"gate_void":{"kind":"def","params":[["project","POSITIONAL_OR_KEYWORD"],["line","POSITIONAL_OR_KEYWORD"],["gate","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"],["reason","POSITIONAL_OR_KEYWORD"]]},"gates_doc":{"kind":"def","params":[]},"gateway_alive":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"]]},"gateway_caps":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["force","POSITIONAL_OR_KEYWORD"]]},"gateway_endpoint":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"gateway_pids":{"kind":"def","params":[]},"grant_add":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["user","POSITIONAL_OR_KEYWORD"],["add","POSITIONAL_OR_KEYWORD"],["note","POSITIONAL_OR_KEYWORD"],["kind","POSITIONAL_OR_KEYWORD"],["exp","POSITIONAL_OR_KEYWORD"],["serial","POSITIONAL_OR_KEYWORD"]]},"grant_push":{"kind":"def","params":[["user","POSITIONAL_OR_KEYWORD"],["kind","POSITIONAL_OR_KEYWORD"],["add","POSITIONAL_OR_KEYWORD"],["exp","POSITIONAL_OR_KEYWORD"],["serial","POSITIONAL_OR_KEYWORD"],["note","POSITIONAL_OR_KEYWORD"]]},"grant_revoke":{"kind":"def","params":[["user","POSITIONAL_OR_KEYWORD"],["serial","POSITIONAL_OR_KEYWORD"],["kind","POSITIONAL_OR_KEYWORD"]]},"grant_used":{"kind":"def","params":[["user","POSITIONAL_OR_KEYWORD"],["kind","POSITIONAL_OR_KEYWORD"]]},"grants_raw":{"kind":"def","params":[]},"guard_limits":{"kind":"def","params":[]},"guard_module":{"kind":"def","params":[]},"health":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"is_admin":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["token","POSITIONAL_OR_KEYWORD"]]},"is_publisher":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"is_quick_prompt":{"kind":"def","params":[["prompt_text","POSITIONAL_OR_KEYWORD"],["source","POSITIONAL_OR_KEYWORD"]]},"issued_log":{"kind":"def","params":[["name","POSITIONAL_OR_KEYWORD"],["kind","POSITIONAL_OR_KEYWORD"],["add","POSITIONAL_OR_KEYWORD"],["exp","POSITIONAL_OR_KEYWORD"],["serial","POSITIONAL_OR_KEYWORD"],["code","POSITIONAL_OR_KEYWORD"]]},"issued_raw":{"kind":"def","params":[]},"issues_dir":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"ledger_load":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"ledger_path":{"kind":"def","params":[]},"ledger_save":{"kind":"def","params":[["data","POSITIONAL_OR_KEYWORD"]]},"length_facts_text":{"kind":"def","params":[["body","POSITIONAL_OR_KEYWORD"],["flow_key","POSITIONAL_OR_KEYWORD"]]},"library_token":{"kind":"def","params":[]},"load_config":{"kind":"def","params":[["explicit","POSITIONAL_OR_KEYWORD"],["workspace","POSITIONAL_OR_KEYWORD"],["create_default","POSITIONAL_OR_KEYWORD"]]},"load_quota":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"log_resend":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["info","POSITIONAL_OR_KEYWORD"]]},"main":{"kind":"def","params":[]},"material_rule_text":{"kind":"def","params":[["base_count","POSITIONAL_OR_KEYWORD"],["flow_key","POSITIONAL_OR_KEYWORD"]]},"material_sanity":{"kind":"def","params":[["body","POSITIONAL_OR_KEYWORD"],["flow","POSITIONAL_OR_KEYWORD"],["missing","POSITIONAL_OR_KEYWORD"]]},"math_mismatch_note":{"kind":"def","params":[["math","POSITIONAL_OR_KEYWORD"]]},"maybe_flush_backlog":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["args","POSITIONAL_OR_KEYWORD"]]},"maybe_refresh_rubrics":{"kind":"def","params":[]},"md_to_html":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"],["title","POSITIONAL_OR_KEYWORD"]]},"mirror_path":{"kind":"def","params":[]},"mirror_raw":{"kind":"def","params":[]},"mirror_save":{"kind":"def","params":[["data","POSITIONAL_OR_KEYWORD"]]},"mock_issues":{"kind":"def","params":[["chunk","POSITIONAL_OR_KEYWORD"],["dims","POSITIONAL_OR_KEYWORD"],["idx","POSITIONAL_OR_KEYWORD"]]},"mock_report":{"kind":"def","params":[["flow","POSITIONAL_OR_KEYWORD"],["filename","POSITIONAL_OR_KEYWORD"],["chars","POSITIONAL_OR_KEYWORD"],["nbase","POSITIONAL_OR_KEYWORD"],["missing","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"]]},"model_override_allowed":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"]]},"name_tag":{"kind":"def","params":[["name","POSITIONAL_OR_KEYWORD"]]},"net_exit_label":{"kind":"def","params":[]},"parse_recheck_line":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"parse_recheck_lines":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"perm_hint":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["msg","POSITIONAL_OR_KEYWORD"]]},"pick_resend_records":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["args","POSITIONAL_OR_KEYWORD"]]},"pid_alive":{"kind":"def","params":[["pid","POSITIONAL_OR_KEYWORD"]]},"plugin_version":{"kind":"def","params":[]},"port_open":{"kind":"def","params":[["host","POSITIONAL_OR_KEYWORD"],["port","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"]]},"prev_report_meta":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"print_issues":{"kind":"def","params":[["rows","POSITIONAL_OR_KEYWORD"]]},"probe_model":{"kind":"def","params":[["spec","POSITIONAL_OR_KEYWORD"],["proxy","POSITIONAL_OR_KEYWORD"],["model","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"]]},"probe_openai":{"kind":"def","params":[["proxy","POSITIONAL_OR_KEYWORD"],["base_url","POSITIONAL_OR_KEYWORD"]]},"provider_models":{"kind":"def","params":[["prov","POSITIONAL_OR_KEYWORD"]]},"provider_spec":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"push_backlog":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["limit","POSITIONAL_OR_KEYWORD"]]},"push_issue":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"]]},"push_pending":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["ids","POSITIONAL_OR_KEYWORD"],["want_report","POSITIONAL_OR_KEYWORD"]]},"push_record":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"],["fmap","POSITIONAL_OR_KEYWORD"],["st","POSITIONAL_OR_KEYWORD"],["want_report","POSITIONAL_OR_KEYWORD"],["skip_row","POSITIONAL_OR_KEYWORD"]]},"push_wecom":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["content","POSITIONAL_OR_KEYWORD"],["at_all","POSITIONAL_OR_KEYWORD"]]},"quota_code_make":{"kind":"def","params":[["name","POSITIONAL_OR_KEYWORD"],["add","POSITIONAL_OR_KEYWORD"],["days","POSITIONAL_OR_KEYWORD"],["kind","POSITIONAL_OR_KEYWORD"]]},"quota_code_read":{"kind":"def","params":[["code","POSITIONAL_OR_KEYWORD"],["user","POSITIONAL_OR_KEYWORD"]]},"quota_identity":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"quota_key":{"kind":"def","params":[["name","POSITIONAL_OR_KEYWORD"]]},"quota_path":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"quota_state":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["user","POSITIONAL_OR_KEYWORD"]]},"read_docx":{"kind":"def","params":[["path","POSITIONAL_OR_KEYWORD"]]},"read_mirror":{"kind":"def","params":[["user","POSITIONAL_OR_KEYWORD"]]},"read_text":{"kind":"def","params":[["path","POSITIONAL_OR_KEYWORD"]]},"rebuild_wecom_text":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"]]},"recheck_doc":{"kind":"def","params":[]},"recheck_rule_line":{"kind":"def","params":[["prev_score","POSITIONAL_OR_KEYWORD"]]},"recheck_system_lines":{"kind":"def","params":[["prev","POSITIONAL_OR_KEYWORD"],["flow","POSITIONAL_OR_KEYWORD"],["script_name","POSITIONAL_OR_KEYWORD"],["attempt","POSITIONAL_OR_KEYWORD"],["cap","POSITIONAL_OR_KEYWORD"],["today","POSITIONAL_OR_KEYWORD"]]},"recheck_verify":{"kind":"def","params":[["prev_text","POSITIONAL_OR_KEYWORD"],["new_text","POSITIONAL_OR_KEYWORD"],["prev_score","POSITIONAL_OR_KEYWORD"]]},"reconcile_length_facts":{"kind":"def","params":[["report","POSITIONAL_OR_KEYWORD"],["body","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"]]},"reconcile_review_time":{"kind":"def","params":[["report","POSITIONAL_OR_KEYWORD"],["ts","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"]]},"record_failure_hint":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["msg","POSITIONAL_OR_KEYWORD"],["db_id","POSITIONAL_OR_KEYWORD"]]},"record_settings":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"record_usage":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["file_name","POSITIONAL_OR_KEYWORD"],["rulepack","POSITIONAL_OR_KEYWORD"],["model","POSITIONAL_OR_KEYWORD"],["tokens","POSITIONAL_OR_KEYWORD"],["status","POSITIONAL_OR_KEYWORD"],["user","POSITIONAL_OR_KEYWORD"]]},"records_dir":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"reformat_s200_report":{"kind":"def","params":[["report","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"]]},"refresh_day_brief":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["space_id","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"]]},"refusal_signal":{"kind":"def","params":[["report","POSITIONAL_OR_KEYWORD"]]},"remote_day_scripts":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["uid","POSITIONAL_OR_KEYWORD"],["day","POSITIONAL_OR_KEYWORD"]]},"remote_issues":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"report_body_chars":{"kind":"def","params":[["space_id","POSITIONAL_OR_KEYWORD"],["url","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"],["tries","POSITIONAL_OR_KEYWORD"],["wait","POSITIONAL_OR_KEYWORD"]]},"report_issue":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["kind","POSITIONAL_OR_KEYWORD"],["problem","POSITIONAL_OR_KEYWORD"],["prompt","POSITIONAL_OR_KEYWORD"],["output","POSITIONAL_OR_KEYWORD"],["report_url","POSITIONAL_OR_KEYWORD"],["result","POSITIONAL_OR_KEYWORD"],["dedup_key","POSITIONAL_OR_KEYWORD"]]},"report_usage":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["ok","POSITIONAL_OR_KEYWORD"],["flow","POSITIONAL_OR_KEYWORD"],["script","POSITIONAL_OR_KEYWORD"],["score","POSITIONAL_OR_KEYWORD"],["passed","POSITIONAL_OR_KEYWORD"],["elapsed","POSITIONAL_OR_KEYWORD"],["report","POSITIONAL_OR_KEYWORD"],["note","POSITIONAL_OR_KEYWORD"],["dedup_key","POSITIONAL_OR_KEYWORD"]]},"report_verdict":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"resend_one":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"],["parts","POSITIONAL_OR_KEYWORD"],["dry_run","POSITIONAL_OR_KEYWORD"],["force","POSITIONAL_OR_KEYWORD"]]},"resend_recheck_count":{"kind":"def","params":[["rec","POSITIONAL_OR_KEYWORD"],["report_path","POSITIONAL_OR_KEYWORD"]]},"reset_mirror":{"kind":"def","params":[["user","POSITIONAL_OR_KEYWORD"]]},"resolve_model":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"],["default","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"]]},"resolve_rule":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["rule","POSITIONAL_OR_KEYWORD"]]},"retry_user_note":{"kind":"def","params":[["why","POSITIONAL_OR_KEYWORD"]]},"rubrics_set":{"kind":"def","params":[]},"run_one":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["path","POSITIONAL_OR_KEYWORD"],["rulepack","POSITIONAL_OR_KEYWORD"],["rule_path","POSITIONAL_OR_KEYWORD"],["args","POSITIONAL_OR_KEYWORD"]]},"sample_settings":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"sample_staging_nodes":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["sc","POSITIONAL_OR_KEYWORD"]]},"sample_watch_loop":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["interval","POSITIONAL_OR_KEYWORD"]]},"sample_watch_once":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["quiet","POSITIONAL_OR_KEYWORD"]]},"save_partial":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["payload","POSITIONAL_OR_KEYWORD"],["text","POSITIONAL_OR_KEYWORD"],["reason","POSITIONAL_OR_KEYWORD"]]},"save_quota":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["quota","POSITIONAL_OR_KEYWORD"]]},"save_run":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"]]},"say":{"kind":"def","params":[["msg","POSITIONAL_OR_KEYWORD"]]},"score_of":{"kind":"def","params":[["issues","POSITIONAL_OR_KEYWORD"]]},"script_stem":{"kind":"def","params":[["name","POSITIONAL_OR_KEYWORD"]]},"scrub_external":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"shoot_exec_unknown_items":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"show_model":{"kind":"def","params":[]},"signing_seed":{"kind":"def","params":[]},"space_api_candidates":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["deep","POSITIONAL_OR_KEYWORD"]]},"space_api_kind":{"kind":"def","params":[["path","POSITIONAL_OR_KEYWORD"]]},"space_call":{"kind":"def","params":[["api_name","POSITIONAL_OR_KEYWORD"],["body","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"],["tries","POSITIONAL_OR_KEYWORD"]]},"space_error_retryable":{"kind":"def","params":[["err","POSITIONAL_OR_KEYWORD"]]},"space_preflight":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"space_query_all":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["db_id","POSITIONAL_OR_KEYWORD"],["page_size","POSITIONAL_OR_KEYWORD"],["keep_last","POSITIONAL_OR_KEYWORD"],["timeout","POSITIONAL_OR_KEYWORD"]]},"split_scenes":{"kind":"def","params":[["text","POSITIONAL_OR_KEYWORD"]]},"stop_gateway":{"kind":"def","params":[]},"table_has_record":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["rec","POSITIONAL_OR_KEYWORD"]]},"tester_name":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["explicit","POSITIONAL_OR_KEYWORD"]]},"token_digest":{"kind":"def","params":[["token","POSITIONAL_OR_KEYWORD"],["salt","POSITIONAL_OR_KEYWORD"]]},"try_upload_material":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["script_path","POSITIONAL_OR_KEYWORD"],["body","POSITIONAL_OR_KEYWORD"],["stamp","POSITIONAL_OR_KEYWORD"]]},"upload_file_drive":{"kind":"def","params":[["space_id","POSITIONAL_OR_KEYWORD"],["parent_id","POSITIONAL_OR_KEYWORD"],["file_name","POSITIONAL_OR_KEYWORD"],["data","POSITIONAL_OR_KEYWORD"],["title","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"],["tries","POSITIONAL_OR_KEYWORD"]]},"upload_report":{"kind":"def","params":[["space_id","POSITIONAL_OR_KEYWORD"],["path","POSITIONAL_OR_KEYWORD"],["title","POSITIONAL_OR_KEYWORD"],["cfg","POSITIONAL_OR_KEYWORD"],["parent_id","POSITIONAL_OR_KEYWORD"],["tries","POSITIONAL_OR_KEYWORD"]]},"usage_counts":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"user_prompt_appendix":{"kind":"def","params":[["prompt_text","POSITIONAL_OR_KEYWORD"],["source","POSITIONAL_OR_KEYWORD"]]},"verdict_passes":{"kind":"def","params":[["v","POSITIONAL_OR_KEYWORD"]]},"verdict_why":{"kind":"def","params":[["v","POSITIONAL_OR_KEYWORD"]]},"verify_record_row":{"kind":"def","params":[["row","POSITIONAL_OR_KEYWORD"],["official_model","POSITIONAL_OR_KEYWORD"],["has_ledger","POSITIONAL_OR_KEYWORD"]]},"version_gate":{"kind":"def","params":[["args","POSITIONAL_OR_KEYWORD"]]},"wecom_hook":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"]]},"wecom_should_at_all":{"kind":"def","params":[["score","POSITIONAL_OR_KEYWORD"],["line","POSITIONAL_OR_KEYWORD"],["mock","POSITIONAL_OR_KEYWORD"]]},"wecom_summary":{"kind":"def","params":[["flow","POSITIONAL_OR_KEYWORD"],["filename","POSITIONAL_OR_KEYWORD"],["score","POSITIONAL_OR_KEYWORD"],["verdict","POSITIONAL_OR_KEYWORD"],["report_path","POSITIONAL_OR_KEYWORD"],["missing","POSITIONAL_OR_KEYWORD"],["tester","POSITIONAL_OR_KEYWORD"],["stats","POSITIONAL_OR_KEYWORD"],["key","POSITIONAL_OR_KEYWORD"],["db_note","POSITIONAL_OR_KEYWORD"],["report_note","POSITIONAL_OR_KEYWORD"]]},"whoami":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["force","POSITIONAL_OR_KEYWORD"]]},"workbuddy_version":{"kind":"def","params":[]},"write_mirror":{"kind":"def","params":[["user","POSITIONAL_OR_KEYWORD"],["used","POSITIONAL_OR_KEYWORD"],["granted","POSITIONAL_OR_KEYWORD"]]},"write_record":{"kind":"def","params":[["cfg","POSITIONAL_OR_KEYWORD"],["info","POSITIONAL_OR_KEYWORD"]]},"write_report_docx":{"kind":"def","params":[["report_path","POSITIONAL_OR_KEYWORD"]]},"write_report_html":{"kind":"def","params":[["report_path","POSITIONAL_OR_KEYWORD"],["title","POSITIONAL_OR_KEYWORD"]]}}')
IMMUTABLE_HASHES = {
    "rubrics/_gates.md": "24e2406896c657b84b8dfae581581bcd2d08094630399b9f3fa98bec22fd5e89",
    "rubrics/_recheck.md": "9cb7e2ab756d24cebb47feae1bffda47cd10e307f8093f8262236e3482530ba2",
    "rubrics/domestic-card1.md": "6a0b85208ca23cf156783d01b71c86c51af208343977ce51056f7ba299f415f1",
    "rubrics/domestic-card2.md": "ebbb4f98e71fb8281e2edf88c2c8202fe7bd028eeb09834a29b7336ff65c72f4",
    "rubrics/domestic-full.md": "02117146adf6e9f7231bc8c0873688c6513f6d8b8050a3048d9032b95c30d341",
    "rubrics/domestic-topic.md": "752b7d46cbf309bc4e94667cb6478a2e0a352afbb8261f47d91b1577e43a5148",
    "rubrics/overseas-200-120.md": "f8df36a16a3316fe8c1a904f6a57d5f965032e073377bbcadff4a818ccd85185",
    "rubrics/overseas-200-160.md": "ac2db5c68337bd6158648bdfeff0dbf48a8c55c22c6c22c528117ad54f6a8c72",
    "rubrics/overseas-200-200.md": "f6b7ffe7fbf700611a45f5d4ef1c8b5e3fafd9ccc0a9dd180c5016b257922c9a",
    "rubrics/overseas-200-30.md": "1f336d595a47cbd1efe1bebbe987c3cd016fea9bba4ebe457b16775ba151ed39",
    "rubrics/overseas-200-60.md": "a659554e9fe27ca759699c8a01a2fe3c0dca177782cec9f0b47b4350189ab54e",
    "rubrics/overseas-200-90.md": "7aa1cdbe6fa017ec31b2b79a23a2c196859103f3c355e23eb7cd9b22bca8c8db",
    "rubrics/overseas-200-apply.md": "3edc85278480c6730870edf5ebee4b6ea284b7a3e14997d1b0152dd37dfb5e9d",
    "rubrics/overseas-200-card1.md": "53fa506dc8aa2fb0ba0d99bde80b23fdf29cd53c8f844a86a7f3d8eeac51e8b6",
    "rubrics/overseas-card1.md": "d376c94259aaca286a2b2c4aa18bc15fbb86ec0ae9e1955754ac067071850226",
    "rubrics/overseas-card2.md": "c10ff6efdbe04c062b77425e28e8aa4495da069a605458b470e56b97b71666a9",
    "rubrics/overseas-full.md": "f88a1338cc5034632ac32bddb0dffab81e7713a834720765f05f90890f2dd38c",
    "rubrics/overseas-topic.md": "90a5aa26eaabb5f9450eda14f2de87bf94fc9a0595b9aa4affc54f70299e9765"
}
SUBMOD_NAMES = ["sr_updater", "sr_gateway", "sr_space", "sr_gate", "sr_report"]


# =====================================================================
# Layer 1: 无循环导入 + 350 个符号与签名 100% 等价 + Monkeypatch 双向同步
# =====================================================================
print("== Layer 1: 无循环导入 / 符号签名等价 / Monkeypatch 双向同步 ==")

for sub in SUBMOD_NAMES:
    ok((SCRIPTS_DIR / f"{sub}.py").is_file(), f"TC-MOD-01 子模块 {sub}.py 存在")

_layer1_jobs = []
for label, order in [
    ("正向", SUBMOD_NAMES + ["review"]),
    ("逆向", list(reversed(SUBMOD_NAMES)) + ["review"]),
]:
    code = (
        "import sys; sys.path.insert(0, " + repr(str(SCRIPTS_DIR)) + "); "
        + "; ".join(f"import {m}" for m in order)
        + "; import review; print('OK', len(review._SUBMODS))"
    )
    _layer1_jobs.append(("mod02", label, code))

for sub in SUBMOD_NAMES:
    _layer1_jobs.append(("mod03", sub, f"import sys; sys.path.insert(0, {str(SCRIPTS_DIR)!r}); import {sub}"))

with ThreadPoolExecutor(max_workers=7) as _ex1:
    _l1_futs = [(kind, tag, _ex1.submit(
        subprocess.run, [sys.executable, "-c", code],
        capture_output=True, text=True, encoding="utf-8",
    )) for kind, tag, code in _layer1_jobs]

for kind, tag, fut in _l1_futs:
    pr = fut.result()
    if kind == "mod02":
        ok(pr.returncode == 0 and "OK 5" in pr.stdout, f"TC-MOD-02 {tag}导入零循环依赖", pr.stderr[:200])
    else:
        ok(pr.returncode == 0, f"TC-MOD-03 单独导入 {tag} 无顶层依赖错误", pr.stderr[:200])

missing_syms = []
sig_mismatch = []
for name, meta in BASELINE_SYMBOLS.items():
    obj = getattr(R, name, None)
    if obj is None:
        missing_syms.append(name)
        continue
    want_params = meta.get("params")
    if want_params is not None:
        try:
            got_params = [[p.name, str(p.kind)] for p in inspect.signature(obj).parameters.values()]
        except (TypeError, ValueError) as e:
            sig_mismatch.append((name, repr(e)))
            continue
        if got_params != want_params:
            sig_mismatch.append((name, got_params, want_params))

ok(not missing_syms, f"TC-MOD-04 全部 {len(BASELINE_SYMBOLS)} 个 v2.4.19 符号均在 review 门面暴露", missing_syms[:10])
ok(not sig_mismatch, f"TC-MOD-05 全部 {len(BASELINE_SYMBOLS)} 个函数/类参数签名 100% 一致", sig_mismatch[:5])

import sr_updater  # noqa: E402
import sr_gateway  # noqa: E402
import sr_space    # noqa: E402
import sr_gate     # noqa: E402
import sr_report   # noqa: E402

_orig_mp = {
    "space_call": R.space_call,
    "load_config": R.load_config,
    "whoami": R.whoami,
    "ledger_path": R.ledger_path,
    "_open": R._open,
    "save_partial": R.save_partial,
    "_GATE_DB": R._GATE_DB,
    "_GATE_ROWS": R._GATE_ROWS,
    "_CFG_REF": R._CFG_REF,
    "_REPORTS_MUTED": R._REPORTS_MUTED,
}
try:
    _stub = lambda *a, **k: "STUB_OK"
    R.space_call = _stub
    R.load_config = _stub
    R.whoami = _stub
    R.ledger_path = _stub
    R._open = _stub
    R.save_partial = _stub
    R._GATE_DB = "mock_gate_db_2420"
    R._GATE_ROWS = [{"k": 1}]
    R._CFG_REF = {"_test_2420": True}
    R._REPORTS_MUTED = True

    ok(sr_space.space_call is _stub and sr_gate.space_call is _stub,
       "TC-MOD-06a R.space_call 赋值双向同步到 sr_space 与 sr_gate")
    ok(sr_updater.load_config is _stub and sr_gateway.load_config is _stub and sr_space.load_config is _stub,
       "TC-MOD-06b R.load_config 赋值双向同步到跨模块调用方")
    ok(sr_space.whoami is _stub and sr_gate.whoami is _stub and sr_gate.ledger_path is _stub,
       "TC-MOD-06c R.whoami / R.ledger_path 双向同步")
    ok(sr_gateway._open is _stub and sr_gateway.save_partial is _stub,
       "TC-MOD-06d R._open / R.save_partial 双向同步到 sr_gateway")
    ok(sr_gate._GATE_DB == "mock_gate_db_2420" and R._GATE_DB == "mock_gate_db_2420"
       and sr_gate._GATE_ROWS == [{"k": 1}] and R._GATE_ROWS == [{"k": 1}],
       "TC-MOD-06e _OWNED_MUTABLES (_GATE_DB / _GATE_ROWS) 读写双向穿透")
    ok(sr_space._CFG_REF == {"_test_2420": True} and sr_gate._CFG_REF == {"_test_2420": True}
       and sr_space._REPORTS_MUTED is True and R._REPORTS_MUTED is True,
       "TC-MOD-06f _CFG_REF 与 _REPORTS_MUTED 同步到子模块")
finally:
    for _k, _v in _orig_mp.items():
        setattr(R, _k, _v)

ok(sr_space.space_call is _orig_mp["space_call"] and R._REPORTS_MUTED is _orig_mp["_REPORTS_MUTED"],
   "TC-MOD-06g 桩点还原后全模块彻底恢复")


# =====================================================================
# Layer 2: 15 个受签文件完整性 + 逐个 sr_*.py 防篡改演练
# =====================================================================
print("\n== Layer 2: 15 个受签文件完整性与逐模块防篡改 ==")

st, bun, why = policy_guard.load_and_verify(SRC)
ok(st == "ok", f"TC-SIG-01 policy.bundle 验签通过（status={st}）", why)
integ = (bun or {}).get("integrity") or {}
want_signed = {f"scripts/{s}.py" for s in SUBMOD_NAMES} | {
    "scripts/review.py", "scripts/ed25519.py", "scripts/policy_guard.py",
    "scripts/envutil.py", "scripts/yamlmini.py", "scripts/flows.py",
    "scripts/netutil.py", "scripts/sr_tasks.py", "gateway/server.py", "gateway/gateway.yaml", "SKILL.md",
}
ok(set(integ.keys()) == want_signed and len(integ) == 16,
   f"TC-SIG-02 受签清单覆盖全部 16 个文件（含 6 个 sr_*.py）", sorted(integ.keys()))
ok_int, bad_int = policy_guard.verify_integrity(bun, SRC)
ok(ok_int and not bad_int, "TC-SIG-03 当前 16 个文件 SHA-256 全部匹配", bad_int)

with tempfile.TemporaryDirectory(prefix="sr-tamper-") as _td:
    troot = Path(_td) / "skill"
    troot.mkdir(parents=True, exist_ok=True)
    for item in ["SKILL.md", "config.example.yaml", "sample.json", "scripts", "policy", "rubrics", "rules", "gateway"]:
        s = SRC / item
        d = troot / item
        if s.is_dir():
            shutil.copytree(s, d, ignore=shutil.ignore_patterns("__pycache__", "*.pyc", "*.db", "*.jsonl", "gateway-usage.json"))
        elif s.is_file():
            d.write_bytes(s.read_bytes())
    for sub in SUBMOD_NAMES + ["sr_tasks"]:
        rel = f"scripts/{sub}.py"
        tp = troot / rel
        orig_bytes = tp.read_bytes()
        tp.write_bytes(orig_bytes + b"# tampered\n")
        _ok, _bad = policy_guard.verify_integrity(bun, troot)
        ok((not _ok) and (rel in _bad), f"TC-SIG-04 篡改 {rel} 1 字节立即被完整性校验抓出", _bad)
        tp.write_bytes(orig_bytes)


# =====================================================================
# Layer 3: 跨工作目录真实 CLI 子进程冒烟矩阵
# =====================================================================
print("\n== Layer 3: 跨工作目录 (cwd=tempdir) 真实 CLI 子进程冒烟 ==")

with tempfile.TemporaryDirectory(prefix="sr-cli-smoke-") as _cd:
    cpath = Path(_cd)
    fake_home = cpath / "home"
    fake_home.mkdir()
    ws = cpath / "ws"
    env = dict(os.environ)
    env["HOME"] = str(fake_home)
    env["USERPROFILE"] = str(fake_home)
    env["PYTHONIOENCODING"] = "utf-8"

    def run_cli(*argv):
        return subprocess.run(
            [sys.executable, str(SCRIPTS_DIR / "review.py"), *argv],
            cwd=str(cpath), env=env, capture_output=True, text=True, encoding="utf-8", errors="replace",
        )

    r_init = run_cli("init", "--workspace", str(ws))
    ok(r_init.returncode == 0 and (ws / "reports").is_dir(),
       "TC-CLI-05 init 在隔离工作区完成初始化", r_init.stderr[:200])

    sample_md = cpath / "sample_rep.md"
    sample_md.write_text("# 测试报告\n\n## 一、整体结论\n\n通过。总分92/100。\n" + "正文内容。\n" * 40, encoding="utf-8")
    topic_doc = cpath / "测试选题稿.txt"
    topic_doc.write_text("《测试选题》\n第一场：女主在雨夜当场拆穿反派阴谋，冲突爆发。\n" * 80, encoding="utf-8")
    apply_doc = cpath / "申报表_霸总.txt"
    apply_doc.write_text("项目申报表：十套一卡入口与11-200共线规划。\n" + "设定说明。\n" * 120, encoding="utf-8")
    card1_doc = cpath / "第01套一卡《测试200集》.txt"
    card1_doc.write_text("第1集\n开篇强冲突。\n" * 180, encoding="utf-8")

    with ThreadPoolExecutor(max_workers=8) as _ex3:
        f_help = _ex3.submit(run_cli, "--help")
        f_pol = _ex3.submit(run_cli, "policy", "info", "--workspace", str(ws))
        f_menu = _ex3.submit(run_cli, "menu", "--workspace", str(ws))
        f_show = _ex3.submit(run_cli, "menu", "--show", "海外200集一卡", "--workspace", str(ws))
        f_peek = _ex3.submit(run_cli, "peek", "--file", str(sample_md))
        f_m2d = _ex3.submit(run_cli, "md2docx", "--file", str(sample_md), "--check-only")
        f_mock1 = _ex3.submit(run_cli, "audit", "--mock", "--no-records", "--offline", "--flow", "国外选题",
                              "--script", str(topic_doc), "--workspace", str(ws))
        f_mock2 = _ex3.submit(run_cli, "audit", "--mock", "--no-records", "--offline", "--flow", "海外200集一卡",
                              "--script", str(card1_doc), "--base", str(apply_doc), "--workspace", str(ws))

        r_help = f_help.result()
        ok(r_help.returncode == 0 and "audit" in r_help.stdout, "TC-CLI-01 --help 跨目录正常退出", r_help.stderr[:200])
        r_pol = f_pol.result()
        cur_ver = R.agent_version()
        ok(r_pol.returncode == 0 and cur_ver in r_pol.stdout and "16 个文件" in r_pol.stdout,
           f"TC-CLI-02 policy info 显示 v{cur_ver} 与 16 个受签文件", r_pol.stdout[:200])
        r_menu = f_menu.result()
        ok(r_menu.returncode == 0 and "海外200集" in r_menu.stdout and "16" in r_menu.stdout,
           "TC-CLI-03 menu 展示 16 个流程与海外200集分组", r_menu.stderr[:200])
        r_show = f_show.result()
        ok(r_show.returncode == 0 and "s200_card1" in r_show.stdout and "overseas-200-card1.md" in r_show.stdout,
           "TC-CLI-04 menu --show 海外200集一卡 正常展示", r_show.stderr[:200])
        r_peek = f_peek.result()
        ok(r_peek.returncode == 0 and "测试报告" in r_peek.stdout, "TC-CLI-06 peek 读取报告正常", (r_peek.stdout + r_peek.stderr)[:200])
        r_m2d = f_m2d.result()
        ok(r_m2d.returncode in (0, 2) and "unrecognized" not in r_m2d.stderr,
           "TC-CLI-06b md2docx CLI 路由正常", (r_m2d.returncode, r_m2d.stderr[:200]))
        r_mock1 = f_mock1.result()
        mds1 = list((ws / "reports").glob("*.md"))
        htmls1 = list((ws / "reports").glob("*.html"))
        ok(r_mock1.returncode == 0 and len(mds1) >= 1 and len(htmls1) >= 1,
           "TC-CLI-07 audit --mock --flow 国外选题 跨目录落盘 .md/.html 正常", r_mock1.stderr[:300])
        r_mock2 = f_mock2.result()
        ok(r_mock2.returncode == 0 and len(list((ws / "reports").glob("*s200_card1*.md"))) >= 1,
           "TC-CLI-08 audit --mock --flow 海外200集一卡 --base 落盘正常", r_mock2.stderr[:300])


# =====================================================================
# Layer 4: 真实生产自动升级端到端模拟（v2.4.19.zip -> v2.4.20.zip 双路径）
# =====================================================================
print("\n== Layer 4: 真实自动升级端到端模拟（v2.4.19 -> v2.4.20 双路径）==")

_z19 = SRC / "build" / "dist" / "script-review-v2.4.19.zip"
_z20 = SRC / "build" / "dist" / "script-review-v2.4.20.zip"
if _z19.is_file() and _z20.is_file():
    def _run_upgrade_sim(mode):
        with tempfile.TemporaryDirectory(prefix=f"sr-upg-{mode}-") as _ud:
            up = Path(_ud)
            uhome = up / "home"
            uhome.mkdir()
            uenv = dict(os.environ)
            uenv["HOME"] = str(uhome)
            uenv["USERPROFILE"] = str(uhome)
            uenv["MARKET_TOKEN"] = "ghp_mock_upgrade_2420"
            uenv["PYTHONIOENCODING"] = "utf-8"

            inst_parent = up / "install"
            with zipfile.ZipFile(_z19, "r") as z:
                z.extractall(inst_parent)
            skill_root = inst_parent / "script-review"
            if not (skill_root / "scripts" / "review.py").is_file():
                skill_root = inst_parent

            # 模拟真实已安装用户的默认配置（cmd_update 收尾 ensure_gateway 会读 ~/.script-review/config.yaml）
            sr_home = uhome / ".script-review"
            sr_home.mkdir(parents=True, exist_ok=True)
            cfg_ex = skill_root / "config.example.yaml"
            if cfg_ex.is_file():
                (sr_home / "config.yaml").write_bytes(cfg_ex.read_bytes())

            pc = skill_root / "scripts" / "__pycache__"
            pc.mkdir(parents=True, exist_ok=True)
            (pc / "stale.pyc").write_bytes(b"stale")

            harness = f"""
import io, json, os, sys
from pathlib import Path
from types import SimpleNamespace

skill_root = Path({str(skill_root)!r})
sys.path.insert(0, str(skill_root / "scripts"))
import review as old_rev  # v2.4.19

z20_bytes = Path({str(_z20)!r}).read_bytes()
rels_json = json.dumps([{{
    "tag_name": "v2.4.20",
    "draft": False,
    "assets": [{{"name": "script-review-v2.4.20.zip", "size": len(z20_bytes), "url": "https://api.github.com/mock/asset/2420"}}]
}}]).encode("utf-8")

class FakeResp:
    def __init__(self, data):
        self._buf = io.BytesIO(data)
    def __enter__(self): return self
    def __exit__(self, *a): return False
    def read(self, n=-1): return self._buf.read(n)

def fake_open_url(req, proxy=None, timeout=20, **kw):
    url = getattr(req, "full_url", str(req))
    if "releases?" in url:
        return FakeResp(rels_json)
    return FakeResp(z20_bytes)

old_rev.netutil.open_url = fake_open_url
old_rev.netutil.choose = lambda *a, **k: ("", "direct")
old_rev.stop_gateway = lambda: (0, "mock stopped")
old_rev.ensure_gateway = lambda cfg: (True, "mock started")
old_rev._rubrics_update = lambda *a, **k: 0

if {mode!r} == "fallback":
    _orig_rename = os.rename
    def _fail_skill_rename(src, dst):
        if Path(src).resolve() == skill_root.resolve():
            raise PermissionError("模拟 Windows 目录被占用，触发 swopped=False 降级替换")
        return _orig_rename(src, dst)
    os.rename = _fail_skill_rename

rc = old_rev.cmd_update(SimpleNamespace(force=False, check=False, config=None, workspace=str(Path({str(up)!r}) / "ws")))
sys.exit(rc)
"""
            pr = subprocess.run([sys.executable, "-c", harness], cwd=str(skill_root), env=uenv,
                                capture_output=True, text=True, encoding="utf-8", errors="replace")
            has_ok_msg = ("落地版本 v2.4.20" in pr.stdout) and ("安装完成：v2.4.19 -> v2.4.20" in pr.stdout)
            has_all_mods = all((skill_root / "scripts" / f"{s}.py").is_file() for s in SUBMOD_NAMES)
            bak_ok = len(list((uhome / ".script-review" / "backups").glob("script-review-*"))) >= 1
            no_stale_pyc = not (skill_root / "scripts" / "__pycache__" / "stale.pyc").exists()

            post_pol = subprocess.run(
                [sys.executable, str(skill_root / "scripts" / "review.py"), "policy", "info",
                 "--workspace", str(up / "ws")],
                cwd=str(up), env=uenv, capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            _scr = up / "probe.txt"
            _scr.write_text("第一场 测试\n主角强冲突推进剧情。\n" * 120, encoding="utf-8")
            post_env = dict(uenv)
            post_env.pop("MARKET_TOKEN", None)
            post_aud = subprocess.run(
                [sys.executable, str(skill_root / "scripts" / "review.py"), "audit", "--mock", "--no-records",
                 "--offline", "--flow", "国外选题", "--script", str(_scr), "--workspace", str(up / "ws")],
                cwd=str(up), env=post_env, capture_output=True, text=True, encoding="utf-8", errors="replace",
            )
            return {
                "rc": pr.returncode,
                "stdout": pr.stdout,
                "stderr": pr.stderr,
                "has_ok_msg": has_ok_msg,
                "has_all_mods": has_all_mods,
                "bak_ok": bak_ok,
                "no_stale_pyc": no_stale_pyc,
                "post_pol_ok": post_pol.returncode == 0 and "2.4.20" in post_pol.stdout and "15 个文件" in post_pol.stdout,
                "post_aud_ok": post_aud.returncode == 0,
            }

    with ThreadPoolExecutor(max_workers=2) as _ex4:
        _fa = _ex4.submit(_run_upgrade_sim, "atomic")
        _fb = _ex4.submit(_run_upgrade_sim, "fallback")
        res_a = _fa.result()
        res_b = _fb.result()
    ok(res_a["rc"] == 0 and res_a["has_ok_msg"],
       "TC-UPG-A1 v2.4.19 -> v2.4.20 原子 rename 升级成功且自检通过",
       (res_a["rc"], res_a["stdout"][-300:], res_a["stderr"][-200:]))
    ok(res_a["has_all_mods"] and res_a["bak_ok"] and res_a["no_stale_pyc"],
       "TC-UPG-A2 5 个 sr_*.py 全部落地、备份已建、旧 __pycache__ 已清")
    ok(res_a["post_pol_ok"] and res_a["post_aud_ok"],
       "TC-UPG-A3 升级后全新子进程 policy info (15 files) + audit --mock 全通过")

    ok(res_b["rc"] == 0 and res_b["has_ok_msg"] and "逐条替换" in res_b["stdout"],
       "TC-UPG-B1 os.rename 失败降级 swopped=False 逐条替换升级成功",
       (res_b["rc"], res_b["stdout"][-300:], res_b["stderr"][-200:]))
    ok(res_b["has_all_mods"] and res_b["post_pol_ok"] and res_b["post_aud_ok"],
       "TC-UPG-B2 降级路径 5 个 sr_*.py 完整落地且升级后子进程可用")
else:
    print("  SKIP  Layer 4 真实升级 zip 模拟（无 build/dist 双 zip，属分发包或打包前环境）")


# =====================================================================
# Layer 6: 不可变红线与 CRLF 终检
# =====================================================================
print("\n== Layer 6: 不可变红线与换行符终检 ==")

bad_imm = []
for rel, want_sha in IMMUTABLE_HASHES.items():
    p = SRC / rel
    got_sha = hashlib.sha256(p.read_bytes()).hexdigest() if p.is_file() else "MISSING"
    if got_sha != want_sha:
        bad_imm.append((rel, got_sha, want_sha))
ok(not bad_imm, "TC-RED-01 18 份审核词哈希与 v2.4.19 一字未差", bad_imm)

for rel in ["SKILL.md", "scripts/review.py", "scripts/flows.py"]:
    raw = (SRC / rel).read_bytes()
    lf_only = raw.count(b"\n") - raw.count(b"\r\n")
    ok(b"\r\n" in raw and lf_only == 0, f"TC-RED-02 {rel} 严格保持 CRLF（无裸 LF）", lf_only)

rev_lines = len((SRC / "scripts" / "review.py").read_text(encoding="utf-8").splitlines())
ok(rev_lines < 3500, f"TC-RED-03 scripts/review.py 已收敛至 {rev_lines} 行（< 3500）", rev_lines)

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
