# -*- coding: utf-8 -*-
"""发布方运维归档脚本 build/ops_archive.py 纯离线单测（不进分发包）。"""
import contextlib
import importlib.util
import io
import json
import os
import sys
import threading
import time
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

OPS_PATH = Path(__file__).resolve().parents[1] / "ops_archive.py"
if not OPS_PATH.is_file():
    print(f"  SKIP  无 ops_archive.py（分发端目录无需测试发布方运维脚本）：{OPS_PATH}")
    sys.exit(0)

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(SRC / "scripts"))

_spec = importlib.util.spec_from_file_location("ops_archive_mod", str(OPS_PATH))
ops = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(ops)

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


tz8 = timezone(timedelta(hours=8))

# TC-OPS-01 时间闸精确边界（北京时间 UTC+8）
ok((not ops.is_night_window(datetime(2026, 12, 8, 21, 59, 59, tzinfo=tz8)))
   and ops.is_night_window(datetime(2026, 12, 8, 22, 0, 0, tzinfo=tz8))
   and ops.is_night_window(datetime(2026, 12, 8, 5, 59, 59, tzinfo=tz8))
   and (not ops.is_night_window(datetime(2026, 12, 8, 6, 0, 0, tzinfo=tz8))),
   "TC-OPS-01 北京时间 22:00–06:00 时间闸边界精确")

# TC-OPS-02 parse_sample_title 解析 __r_<report_id>、时间戳与 createdAt 回退
p_tag = ops.parse_sample_title("《星光陨落》一卡-20261208-141022__r_gEEvRM3MDnskGTBQKO0l0e.txt")
p_old = ops.parse_sample_title("《老客户端剧》二卡-20261207-091500")
p_fb = ops.parse_sample_title("无时间戳散稿.txt", created_at_ms=1796707489276)
ok(p_tag["report_id"] == "gEEvRM3MDnskGTBQKO0l0e"
   and p_tag["had_report_tag"] is True
   and p_tag["clean_title"] == "《星光陨落》一卡-20261208-141022"
   and p_tag["day"] == "2026-12-08"
   and p_tag["script_stem"] == "《星光陨落》一卡"
   and p_old["report_id"] == "" and not p_old["had_report_tag"] and p_old["day"] == "2026-12-07"
   and p_fb["day"].startswith("202"),
   "TC-OPS-02 parse_sample_title 精确解析 __r_<report_id> / 日期 / 干净文件名与 createdAt 回退",
   (p_tag, p_old, p_fb))

# TC-OPS-03 match_master_row：优先精确 report_id，兼容老客户端时间窗回退
master_rows = [
    {
        "使用者": "Alice", "流程": "国内一卡", "得分": 93, "结论": "直接通过",
        "剧本文件": "《星光陨落》一卡.docx", "审核时间": "2026-12-08T06:08:00Z", "耗时秒": "140",
        "报告链接": [{"text": "《星光陨落》一卡.docx", "link": "https://www.workbuddy.cn/space/d/gEEvRM3MDnskGTBQKO0l0e"}],
    },
    {
        "使用者": "Bob", "流程": "国外二卡", "得分": 88, "结论": "修改后复审",
        "剧本文件": "《老客户端剧》二卡.docx", "审核时间": "2026-12-07T01:13:00Z", "耗时秒": "118",
        "报告链接": [{"text": "《老客户端剧》二卡.docx", "link": "https://www.workbuddy.cn/space/d/OldRepNode1234"}],
    },
]
m_exact = ops.match_master_row(p_tag, master_rows)
m_legacy = ops.match_master_row(p_old, master_rows)
m_meta_pend = ops.match_master_row(
    ops.parse_sample_title("《迟到主表》-20261208-142000__r_WaitMaster9999"), master_rows
)
m_pend = ops.match_master_row(ops.parse_sample_title("《全无记录》-20261208-142500"), master_rows)
ok(m_exact["status"] == "已关联" and m_exact["user"] == "Alice" and m_exact["score"] == 93
   and m_legacy["status"] == "已关联" and "OldRepNode1234" in m_legacy["report_url"]
   and m_meta_pend["status"] == "待补元数据" and "WaitMaster9999" in m_meta_pend["report_url"]
   and m_pend["status"] == "待补链" and m_pend["report_url"] == "",
   "TC-OPS-03 match_master_row 支持精确 report_id、老客户端时间窗匹配与待补状态分级",
   (m_exact, m_legacy, m_meta_pend, m_pend))

# TC-OPS-04..06 archive_staging_samples + backfill + refresh_day_briefs + archive_expired
orig_sc = ops.review.space_call
orig_df = ops.review.date_folder
orig_sqa = ops.review.space_query_all
orig_rs = ops.review.record_settings
orig_ss = ops.review.sample_settings
orig_ssn = ops.review.sample_staging_nodes

calls = []
index_rows_store = [
    {
        "_id": "rec_pend_1",
        "日期": "2026-12-08",
        "送审时间": "2026-12-08 14:09:58",
        "使用者": "",
        "流程": "",
        "剧本名": "《先到原稿》一卡",
        "结论": "",
        "原稿链接": {"link": "https://www.workbuddy.cn/space/d/smpOldPend", "text": "《先到原稿》一卡"},
        "关联状态": "待补链",
        "原稿ID": "smpOldPend",
        "原稿文件名": "《先到原稿》一卡-20261208-140958",
    }
]
master_store = list(master_rows) + [
    {
        "使用者": "Carol", "流程": "海外一卡", "得分": 96, "结论": "直接通过",
        "剧本文件": "《先到原稿》一卡.docx", "审核时间": "2026-12-08T06:08:20Z", "耗时秒": "95",
        "报告链接": [{"text": "《先到原稿》一卡.docx", "link": "https://www.workbuddy.cn/space/d/LateReport8888"}],
    }
]

try:
    ops._INDEX_DB_CACHE.clear()
    ops.review.record_settings = lambda cfg=None: {"database_id": "MASTER_DB"}
    ops.review.sample_settings = lambda cfg=None: {"enabled": True, "space_id": ops.SOURCE_SPACE, "folder_id": "STG"}
    ops.review.sample_staging_nodes = lambda cfg, sc=None: [
        {"id": "smpNew1", "kind": "drive", "title": "《星光陨落》一卡-20261208-141022__r_gEEvRM3MDnskGTBQKO0l0e", "createdAt": 1796707489276},
        {"id": "smpOldPend", "kind": "drive", "title": "《先到原稿》一卡-20261208-140958"},  # 验证原稿ID去重
    ]
    ops.review.date_folder = lambda cfg, sid, name: f"{sid}:{name}"

    def _mock_sc(api_name, body, timeout=60, cfg=None):
        calls.append((api_name, dict(body)))
        if api_name == "space.workspace.list-nodes":
            sid = body.get("spaceId")
            pid = body.get("parentNodeId")
            if sid == ops.SAMPLE_SPACE and not pid:
                return {"nodes": [
                    {"id": "IDX_DB", "kind": "database", "title": ops.INDEX_DB_TITLE, "createdAt": 1},
                    {"id": "ROOT", "kind": "folder", "title": ops.SAMPLE_ROOT_FOLDER},
                ]}
            if sid == ops.SAMPLE_SPACE and pid == "ROOT":
                return {"nodes": [{"id": "DAY_1208", "kind": "folder", "title": "2026-12-08"}]}
            if sid == ops.SAMPLE_SPACE and pid == "DAY_1208":
                return {"nodes": [{"id": "DOC_BRIEF_1208", "kind": "doc", "title": f"{ops.DAY_BRIEF_PREFIX}2026-12-08"}]}
            if sid == ops.SOURCE_SPACE and not pid:
                return {"nodes": [
                    {"id": "f22", "kind": "folder", "title": "2026-11-22"},
                    {"id": "f23", "kind": "folder", "title": "2026-11-23"},
                    {"id": "fiss", "kind": "folder", "title": "使用问题汇总"},
                    {"id": "doc_old", "kind": "doc", "title": "2026-11-01"},
                ]}
        if api_name == "space.database.batch-add-records":
            for rec in body.get("records") or []:
                f = rec.get("fields") if isinstance(rec.get("fields"), dict) else rec
                index_rows_store.append({
                    "_id": f"rec_new_{len(index_rows_store)}",
                    **{k: (v.get("text") if isinstance(v, dict) and "text" in v
                           else (v.get("number") if isinstance(v, dict) and "number" in v
                                 else (v.get("url") if isinstance(v, dict) and "url" in v else v)))
                       for k, v in f.items()},
                })
            return {"results": [{"success": True} for _ in (body.get("records") or [])]}
        if api_name == "space.database.batch-update-records":
            for rec in body.get("records") or []:
                for row in index_rows_store:
                    if row.get("_id") == rec.get("id"):
                        for k, v in (rec.get("fields") or {}).items():
                            row[k] = (v.get("text") if isinstance(v, dict) and "text" in v
                                      else (v.get("number") if isinstance(v, dict) and "number" in v
                                            else (v.get("url") if isinstance(v, dict) and "url" in v else v)))
        return {}

    ops.review.space_call = _mock_sc
    ops.review.space_query_all = lambda cfg, db_id, keep_last=None, timeout=60: (
        list(master_store) if db_id == "MASTER_DB" else list(index_rows_store)
    )

    m_cnt, m_fail, days = ops.archive_staging_samples(cfg={})
    moves = [b for api, b in calls if api == "space.workspace.move-node"]
    renames = [b for api, b in calls if api == "space.workspace.rename-node"]
    adds = [b for api, b in calls if api == "space.database.batch-add-records"]
    ok(m_cnt == 2 and m_fail == 0 and days == {"2026-12-08"}
       and all(mv["targetSpaceId"] == ops.SAMPLE_SPACE and mv["targetParentId"] == "DAY_1208" for mv in moves)
       and renames == [{"nodeId": "smpNew1", "title": "《星光陨落》一卡-20261208-141022"}]
       and len(adds) == 1 and len(adds[0]["records"]) == 1
       and "fields" not in adds[0]["records"][0],
       "TC-OPS-04 新原稿直入可用备份空间「原稿与报告对照/YYYY-MM-DD/」分区、剥离标签重命名并按原稿ID去重记账",
       (m_cnt, m_fail, moves, renames, adds))

    bf_days, patched = ops.backfill_pending_links(cfg={}, index_db="IDX_DB")
    up_cnt = ops.refresh_day_briefs(cfg={}, index_db="IDX_DB", touched_days=days | bf_days)
    doc_calls = [b for api, b in calls if api == "space.importer.create-doc"]
    ok(patched == 1 and bf_days == {"2026-12-08"} and up_cnt == 1
       and len(doc_calls) == 1 and doc_calls[0].get("nodeBlockId") == "DOC_BRIEF_1208"
       and "LateReport8888" in doc_calls[0]["markdown"]
       and "gEEvRM3MDnskGTBQKO0l0e" in doc_calls[0]["markdown"]
       and "smpNew1" in doc_calls[0]["markdown"],
       "TC-OPS-05 自动回填待补链记录，并在当天文件夹原地更新对照清单 Doc（含双链）",
       (patched, up_cnt, doc_calls))

    # TC-OPS-06 archive_expired 严格早于 today - 7 天搬入旧备份空间 过期报告合集/
    calls.clear()
    em, ef = ops.archive_expired(cfg={}, today=date(2026, 11, 30))
    exp_moves = [b for api, b in calls if api == "space.workspace.move-node"]
    ok(em == 1 and ef == 0 and len(exp_moves) == 1 and exp_moves[0]["nodeId"] == "f22"
       and exp_moves[0]["targetSpaceId"] == ops.LEGACY_BACKUP_SPACE
       and exp_moves[0]["targetParentId"] == f"{ops.LEGACY_BACKUP_SPACE}:{ops.EXPIRED_FOLDER}",
       "TC-OPS-06 超 7 天过期日期夹仍归档进旧备份空间 过期报告合集/（其余不动）", exp_moves)

    # TC-OPS-07 列目录失败安全中止（ensure_index_db 不建重表）
    ops._INDEX_DB_CACHE.clear()
    ops.review.space_call = lambda *a, **k: (_ for _ in ()).throw(ops.review.SpaceError("net", "timeout"))
    ok(ops.ensure_index_db(cfg={}) == "",
       "TC-OPS-07 列目录失败时 ensure_index_db 返回空串，绝不误建重复台账表")
finally:
    ops._INDEX_DB_CACHE.clear()
    ops.review.space_call = orig_sc
    ops.review.date_folder = orig_df
    ops.review.space_query_all = orig_sqa
    ops.review.record_settings = orig_rs
    ops.review.sample_settings = orig_ss
    ops.review.sample_staging_nodes = orig_ssn

# TC-OPS-08 --daytime-only 夜间静默零调用
orig_load = ops.review.load_config
load_hit = []
try:
    ops.review.load_config = lambda *a, **k: load_hit.append(1) or {}
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf):
        rc = ops.run_once(daytime_only=True, quiet_idle=True, now=datetime(2026, 12, 8, 23, 0, tzinfo=tz8))
    ok(rc == 0 and buf.getvalue().strip() == "本轮无新稿" and not load_hit,
       "TC-OPS-08 夜间时间闸零配置加载/零 API 调用，只回「本轮无新稿」", (rc, buf.getvalue()))
finally:
    ops.review.load_config = orig_load

# TC-OPS-09 默认 run_once 跳过老中转、仅处理过期日期夹；quiet-idle 无变更时仅输出一行 本轮无新稿
orig_ass = ops.archive_staging_samples
orig_eid = ops.ensure_index_db
orig_bpl = ops.backfill_pending_links
orig_ae = ops.archive_expired
staging_hit = []
try:
    ops.review.load_config = lambda *a, **k: {}
    ops.archive_staging_samples = lambda cfg=None, dry_run=False: (staging_hit.append(1) or (0, 0, set()))
    ops.ensure_index_db = lambda cfg, sid=ops.SAMPLE_SPACE: "IDX_DB"
    ops.backfill_pending_links = lambda cfg, db, dry_run=False: (set(), 0)
    ops.archive_expired = lambda cfg=None, dry_run=False: (0, 0)
    buf2 = io.StringIO()
    with contextlib.redirect_stdout(buf2):
        rc2 = ops.run_once(daytime_only=False, quiet_idle=True)
    ok(rc2 == 0 and buf2.getvalue().strip() == "本轮无新稿" and not staging_hit,
       "TC-OPS-09 默认 run_once 跳过老中转且 quiet-idle 无变更时只回「本轮无新稿」",
       (rc2, buf2.getvalue(), staging_hit))
finally:
    ops.review.load_config = orig_load
    ops.archive_staging_samples = orig_ass
    ops.ensure_index_db = orig_eid
    ops.backfill_pending_links = orig_bpl
    ops.archive_expired = orig_ae

# TC-OPS-10 确认 ops_archive.py 与新空间 ID 不进分发包/受签列表/sample.json
build_dir = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(build_dir))
import policy_tool  # noqa: E402
import release_pipeline  # noqa: E402

shipped_sample = json.loads((SRC / "sample.json").read_text(encoding="utf-8"))
ok(all("ops_archive" not in s for s in policy_tool.SIGNED_FILES)
   and "build" not in release_pipeline.PACK_ITEMS
   and ops.SAMPLE_SPACE not in (shipped_sample.get("space_id"), shipped_sample.get("folder_id"),
                                shipped_sample.get("upload_url"), shipped_sample.get("upload_token"))
   and not any(k in shipped_sample for k in ("hook_cmd", "hook_url", "hook_token", "upload_url", "upload_token")),
   "TC-OPS-10 ops_archive.py、归档目标空间与门铃/CloudBase 凭据绝不进分发包与客户端配置")

# TC-OPS-11 HookTriggerCoalescer 并发门铃单飞合并（零重叠建重夹）
active = [0]
max_active = [0]
c_lock = threading.Lock()


def _slow_runner():
    with c_lock:
        active[0] += 1
        max_active[0] = max(max_active[0], active[0])
    time.sleep(0.05)
    with c_lock:
        active[0] -= 1


coal = ops.HookTriggerCoalescer(runner=_slow_runner)
for _ in range(10):
    coal.trigger()
done_ok = coal.wait_idle(timeout=5.0)
ok(done_ok and max_active[0] == 1 and 1 <= coal.run_count <= 2,
   "TC-OPS-11 HookTriggerCoalescer 高并发门铃单飞串行并自动合并为最多 2 轮",
   (done_ok, max_active[0], coal.run_count))

# TC-OPS-12 --watch --legacy-sample-flush 把中转整理开关传给默认 run_once
orig_run_once = ops.run_once
orig_sleep = ops.time.sleep
watch_kw = []
try:
    def _stop_run_once(**kw):
        watch_kw.append(kw)
        raise KeyboardInterrupt()

    ops.run_once = _stop_run_once
    ops.time.sleep = lambda *a, **k: None
    try:
        ops.watch_loop(interval=180, daytime_only=True, quiet_idle=True, legacy_sample_flush=True)
    except KeyboardInterrupt:
        pass
    ok(len(watch_kw) == 1 and watch_kw[0].get("legacy_sample_flush") is True
       and watch_kw[0].get("daytime_only") is True and watch_kw[0].get("quiet_idle") is True,
       "TC-OPS-12 watch_loop 定时轮询透传 legacy_sample_flush（中转文稿定时 mv + 整理）",
       watch_kw)
finally:
    ops.run_once = orig_run_once
    ops.time.sleep = orig_sleep

# TC-OPS-13 main('--watch','--legacy-sample-flush') 把开关传给 watch_loop
orig_watch = ops.watch_loop
main_kw = []
try:
    def _stop_watch(**kw):
        main_kw.append(kw)
        raise KeyboardInterrupt()

    ops.watch_loop = _stop_watch
    try:
        ops.main(["--watch", "--legacy-sample-flush", "--interval", "180"])
    except KeyboardInterrupt:
        pass
    ok(len(main_kw) == 1 and main_kw[0].get("legacy_sample_flush") is True
       and main_kw[0].get("interval") == 180,
       "TC-OPS-13 main 将 --legacy-sample-flush 透传给 --watch",
       main_kw)
finally:
    ops.watch_loop = orig_watch

# TC-OPS-14 备份空间超 100 节点分页时，同名分区按 createdAt 取最早且不重复建空壳
orig_sc14 = ops.review.space_call
paged_calls = []
try:
    big_nodes = [{"id": f"noise_{i}", "kind": "drive", "title": f"noise_{i}", "createdAt": 1} for i in range(120)]
    big_nodes.append({"id": "ROOT_EARLY", "kind": "folder", "title": ops.SAMPLE_ROOT_FOLDER, "createdAt": 100})
    big_nodes.append({"id": "ROOT_LATE", "kind": "folder", "title": ops.SAMPLE_ROOT_FOLDER, "createdAt": 200})
    ops.review.space_call = lambda api, body, **kw: (
        paged_calls.append((api, dict(body)))
        or ({"nodes": big_nodes[body.get("offset", 0):body.get("offset", 0) + 100],
             "hasMore": body.get("offset", 0) + 100 < len(big_nodes),
             "offset": body.get("offset", 0), "total": len(big_nodes)}
            if api == "space.workspace.list-nodes" else {})
    )
    rid = ops._sample_root_folder(cfg={}, sample_space=ops.SAMPLE_SPACE)
    creates = [b for a, b in paged_calls if a == "space.importer.create-doc"]
    ok(rid == "ROOT_EARLY" and not creates and any(b.get("offset") == 100 for a, b in paged_calls),
       "TC-OPS-14 分页拉全空间节点并按创建时间复用最早分区，绝不重复建空壳",
       (rid, creates, len(paged_calls)))
finally:
    ops.review.space_call = orig_sc14

# TC-OPS-15 batch-add-records HTTP 200 但 results[].success=False 时必须计入失败
orig_sc15 = ops.review.space_call
orig_ss15 = ops.review.sample_settings
orig_snodes15 = ops.review.sample_staging_nodes
orig_load15 = ops._load_master_rows
orig_ass15 = ops._sample_root_folder
orig_day15 = ops._sample_day_folder
orig_idx15 = ops.ensure_index_db
orig_qidx15 = ops._query_index_rows
try:
    ops.review.sample_settings = lambda cfg=None: {"enabled": True, "space_id": ops.SOURCE_SPACE, "folder_id": "STG"}
    ops.review.sample_staging_nodes = lambda cfg, sc=None: [
        {"id": "smpReject", "kind": "drive", "title": "《拒收》一卡-20261208-141022", "createdAt": 1796707489276}]
    ops._load_master_rows = lambda cfg=None: []
    ops._sample_root_folder = lambda cfg, sid, dry_run=False: "ROOT"
    ops._sample_day_folder = lambda cfg, sid, day, root_id, dry_run=False: "DAY"
    ops.ensure_index_db = lambda cfg, sid=ops.SAMPLE_SPACE: "IDX_DB"
    ops._query_index_rows = lambda cfg, db: []
    ops.review.space_call = lambda api, body, **kw: (
        {"results": [{"success": False, "error": "invalid fields"}]}
        if api == "space.database.batch-add-records" else {})
    buf15 = io.StringIO()
    with contextlib.redirect_stdout(buf15):
        moved15, failed15, _ = ops.archive_staging_samples(cfg={})
    ok(moved15 == 1 and failed15 == 1 and "被拒" in buf15.getvalue(),
       "TC-OPS-15 台账写入被拒（HTTP 200/success=False）计入失败并告警",
       (moved15, failed15, buf15.getvalue()[:200]))
finally:
    ops.review.space_call = orig_sc15
    ops.review.sample_settings = orig_ss15
    ops.review.sample_staging_nodes = orig_snodes15
    ops._load_master_rows = orig_load15
    ops._sample_root_folder = orig_ass15
    ops._sample_day_folder = orig_day15
    ops.ensure_index_db = orig_idx15
    ops._query_index_rows = orig_qidx15

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
