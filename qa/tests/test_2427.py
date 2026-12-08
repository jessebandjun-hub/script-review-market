# -*- coding: utf-8 -*-
"""v2.4.27 回归：audit --append 原生拼接、200集 quota_key 无书名号兜底与 2026-12-08 误拆额度恢复。"""
import os
import subprocess
import sys
import tempfile
from datetime import datetime
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
SCRIPTS_DIR = SRC / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import review as R  # noqa: E402
import sr_gate as G  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


print("== 1. quota_key() 剥离无书名号 200 集分段/一卡/合并后缀且严格幂等 ==")
cases_same = [
    "天黑以后-海外200集一卡02-第1至11集-合并送审.txt",
    "天黑以后-海外200集一卡03-第1至11集-合并送审.txt",
    "天黑以后-海外200集11-30集.docx",
    "天黑以后-一卡02.docx",
    "天黑以后#02",
]
qkeys = [R.quota_key(c) for c in cases_same]
ok(all(k == "天黑以后" for k in qkeys) and all(R.quota_key(k) == k for k in qkeys),
   "TC-2427-01a 无书名号 200 集一卡/分段/合并后缀全部收敛为同一剧名且幂等", qkeys)

q_book = R.quota_key("【海外200集】《天黑以后，别请我进门》11-30集 赵昕彤.docx")
q_nonempty = R.quota_key("海外200集一卡02.docx")
ok(q_book == "《天黑以后，别请我进门》" and bool(q_nonempty),
   "TC-2427-01b 带书名号保持《剧名》，纯后缀文件名永不返空", (q_book, q_nonempty))


print("\n== 2. 2026-12-08 历史误拆额度代码层恢复（含跨日失效边界） ==")


class _FakeDateTime(datetime):
    @classmethod
    def now(cls, tz=None):
        return cls(2026, 12, 8, 15, 30, 0)


with tempfile.TemporaryDirectory(prefix="sr-2427-quota-", ignore_cleanup_errors=True) as td:
    td_path = Path(td)
    ws = td_path / "ws"
    ws.mkdir()
    cfg = {
        "_workspace": ws,
        "user": {"name": "HUAWEI"},
        "records": {},
        "quota": {},
    }
    orig_dt = G.datetime
    orig_load_quota = G.load_quota
    orig_usage_counts = G.usage_counts
    orig_remote = G.remote_day_scripts
    orig_mirror_path = G.mirror_path
    orig_guard_limits = G.guard_limits
    try:
        G.datetime = _FakeDateTime
        G.load_quota = lambda _c: {
            "limits": {"total": 0, "daily_scripts": 2, "count_mode": "script", "daily": 20, "monthly": 200},
            "enforcement": "hard",
            "admin": {},
        }
        G.usage_counts = lambda _c: {"day": 2, "month": 2, "day_tokens": 0, "month_tokens": 0,
                                     "today": "2026-12-08", "month_key": "2026-12"}
        G.guard_limits = lambda: {"max_chunks_per_review": 60, "daily_tokens": 10000000, "monthly_tokens": 100000000}
        G.mirror_path = lambda: td_path / "mirror.json"
        G.remote_day_scripts = lambda *_a, **_kw: {
            G._quota_day_key("天黑以后-海外200集一卡02-第1至11集-合并送审.txt", "2026-12-08"),
            G._quota_day_key("天黑以后-海外200集一卡03-第1至11集-合并送审.txt", "2026-12-08"),
        }

        with G.db_conn(cfg) as conn:
            for fname in ("天黑以后-海外200集一卡02-第1至11集-合并送审.txt",
                          "天黑以后-海外200集一卡03-第1至11集-合并送审.txt"):
                conn.execute(
                    "INSERT INTO usage(ts,day,month,file,rulepack,model,tokens,status,user,stem)"
                    " VALUES(?,?,?,?,?,?,?,?,?,?)",
                    ("2026-12-08 00:05:00", "2026-12-08", "2026-12",
                     fname, "overseas-200-card1.md", "gpt-6.1-terra", 1000, "done", "HUAWEI", R.script_stem(fname)),
                )

        st = G.quota_state(cfg, "HUAWEI")
        ok(st["scripts_today"] == ["《天黑以后，别请我进门》"] and st["remote_today"] == ["《天黑以后，别请我进门》"],
           "TC-2427-02a 2026-12-08 本地+远端一卡02/03 归并回唯一剧名《天黑以后，别请我进门》（仅占 1/2）",
           (st["scripts_today"], st["remote_today"]))

        ok_11_30, msg_11_30 = G.check_quota(
            cfg, user="HUAWEI",
            stem=R.quota_key("【海外200集】《天黑以后，别请我进门》11-30集 赵昕彤.docx"),
        )
        ok_new2, _ = G.check_quota(cfg, user="HUAWEI", stem="《第二部测试剧》")
        ok(ok_11_30 and "剩 1/2" in msg_11_30 and ok_new2,
           "TC-2427-02b 送审《天黑以后，别请我进门》11-30集 与 第 2 部新剧 均放行", (ok_11_30, msg_11_30, ok_new2))

        with G.db_conn(cfg) as conn:
            conn.execute(
                "INSERT INTO usage(ts,day,month,file,rulepack,model,tokens,status,user,stem)"
                " VALUES(?,?,?,?,?,?,?,?,?,?)",
                ("2026-12-08 15:40:00", "2026-12-08", "2026-12",
                 "《第二部测试剧》一卡.docx", "overseas-card1.md", "gpt-6.1-terra", 1000, "done", "HUAWEI", "《第二部测试剧》"),
            )
        ok_new3, msg_new3 = G.check_quota(cfg, user="HUAWEI", stem="《第三部测试剧》")
        ok(not ok_new3 and "今日剧本额度已用完" in msg_new3,
           "TC-2427-02c 用满 2 个真新剧后第 3 部仍被硬拦", (ok_new3, msg_new3))

        day_next = G._quota_day_key("天黑以后-海外200集一卡02-第1至11集-合并送审.txt", "2026-12-09")
        ok(day_next == "天黑以后",
           "TC-2427-02d 跨日（2026-12-09）自动失效不再重映射", day_next)
    finally:
        G.datetime = orig_dt
        G.load_quota = orig_load_quota
        G.usage_counts = orig_usage_counts
        G.remote_day_scripts = orig_remote
        G.mirror_path = orig_mirror_path
        G.guard_limits = orig_guard_limits


print("\n== 3. 子进程验证 audit --append 原生正文拼接与异常拦截 ==")
_sub_env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
with tempfile.TemporaryDirectory(prefix="sr-2427-cli-", ignore_cleanup_errors=True) as td:
    td_path = Path(td)
    ws = td_path / "ws"
    ws.mkdir()
    cfg_file = td_path / "config.yaml"
    cfg_file.write_text(f"workspace: {ws.as_posix()}\nuser:\n  name: TestUser\n", encoding="utf-8")

    apply_doc = td_path / "【海外200集】《天黑以后，别请我进门》申报表.txt"
    apply_doc.write_text("项目申报表：主角人设与核心钩子说明。" * 40, encoding="utf-8")

    card1_doc = td_path / "【海外200集】《天黑以后，别请我进门》一卡02.txt"
    card1_doc.write_text("第1集至第10集正文内容。\n" * 60, encoding="utf-8")

    ep11_doc = td_path / "第11集（共用）.txt"
    ep11_doc.write_text("第11集共用核心转折标记_APPEND_TOKEN_9527。\n" * 40, encoding="utf-8")

    pr_mock = subprocess.run(
        [
            sys.executable, str(SCRIPTS_DIR / "review.py"), "audit",
            "--flow", "海外200集一卡",
            "--script", str(card1_doc),
            "--append", str(ep11_doc),
            "--base", str(apply_doc),
            "--mock", "--no-records", "--no-push", "--offline",
            "--config", str(cfg_file),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_sub_env,
    )
    reports_found = list((ws / "reports").glob("*.md"))
    ok(pr_mock.returncode == 0
       and "[材料] 已将 1 份追加正文拼接至送审正文" in (pr_mock.stdout or "")
       and "第11集（共用）.txt" in (pr_mock.stdout or "")
       and "【海外200集】《天黑以后，别请我进门》一卡02.txt" in (pr_mock.stdout or "")
       and any(r.name.startswith("【海外200集】《天黑以后，别请我进门》一卡02-") for r in reports_found),
       "TC-2427-03a audit --append --mock 正常拼接并保留主文件原名与报告名",
       (pr_mock.stdout or "")[-400:] + (pr_mock.stderr or "")[-200:])

    pr_dry = subprocess.run(
        [
            sys.executable, str(SCRIPTS_DIR / "review.py"), "audit",
            "--flow", "海外200集一卡",
            "--script", str(card1_doc),
            "--append", str(ep11_doc),
            "--base", str(apply_doc),
            "--dry-run", "--offline",
            "--config", str(cfg_file),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_sub_env,
    )
    import re as _re
    combined_min_chars = len(card1_doc.read_text(encoding="utf-8").strip()) + len(ep11_doc.read_text(encoding="utf-8").strip())
    dry_out = pr_dry.stdout or ""
    _m_user = _re.search(r"user\s*=\s*([\d,]+)\s*字", dry_out)
    _user_chars = int(_m_user.group(1).replace(",", "")) if _m_user else 0
    ok(pr_dry.returncode == 0
       and "[材料] 已将 1 份追加正文拼接至送审正文" in dry_out
       and _user_chars >= combined_min_chars,
       "TC-2427-03b audit --append --dry-run 计入追加正文字数", dry_out[-400:] + (pr_dry.stderr or "")[-200:])

    empty_doc = td_path / "空追加.txt"
    empty_doc.write_text("   \n", encoding="utf-8")
    pr_missing = subprocess.run(
        [
            sys.executable, str(SCRIPTS_DIR / "review.py"), "audit",
            "--flow", "海外200集一卡",
            "--script", str(card1_doc),
            "--append", str(td_path / "missing.txt"),
            "--base", str(apply_doc),
            "--mock", "--no-records", "--no-push", "--offline",
            "--config", str(cfg_file),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_sub_env,
    )
    pr_empty = subprocess.run(
        [
            sys.executable, str(SCRIPTS_DIR / "review.py"), "audit",
            "--flow", "海外200集一卡",
            "--script", str(card1_doc),
            "--append", str(empty_doc),
            "--base", str(apply_doc),
            "--mock", "--no-records", "--no-push", "--offline",
            "--config", str(cfg_file),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_sub_env,
    )
    ok(pr_missing.returncode != 0 and "追加正文不存在" in ((pr_missing.stdout or "") + (pr_missing.stderr or ""))
       and pr_empty.returncode != 0 and "追加正文为空" in ((pr_empty.stdout or "") + (pr_empty.stderr or "")),
       "TC-2427-03c --append 传缺失文件或空文件明确报错退出")


print("\n== 4. flow_material_guard / SKILL.md / CRLF 兼容校验 ==")
guard_msg = R.flow_material_guard("s200_card1", {"name": "海外200集一卡"}, "02一卡.docx", ["第11集（共用）.docx"])
skill_txt = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok(bool(guard_msg) and "--append" in guard_msg and "合并成一个文件" in guard_msg
   and "--append" in skill_txt and "严禁去书名号" in skill_txt,
   "TC-2427-04a flow_material_guard 与 SKILL.md 同步引导 --append 及保留《剧名》")

bad_crlf = []
for rel in ("SKILL.md", "scripts/review.py", "scripts/flows.py"):
    raw = (SRC / rel).read_bytes()
    lf_only = raw.count(b"\n") - raw.count(b"\r\n")
    if lf_only != 0 or b"\r\n" not in raw:
        bad_crlf.append((rel, lf_only))
ok(not bad_crlf, "TC-2427-04b SKILL.md / review.py / flows.py 严格保持 CRLF", bad_crlf)

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
