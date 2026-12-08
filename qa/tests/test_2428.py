# -*- coding: utf-8 -*-
"""v2.4.28 回归：剧本名称与《剧名》一致性审前硬拦截 + 专家人设命名红线。"""
import os
import subprocess
import sys
import tempfile
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
SCRIPTS_DIR = SRC / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

import review as R  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


print("== 1. flow_material_guard() 剧本名称与《剧名》审前硬拦截 ==")

g_missing_title = R.flow_material_guard(
    "s200_card1", {"name": "海外200集一卡"},
    "天黑以后-海外200集一卡02.txt",
    ["【海外200集】《天黑以后，别请我进门》申报表.docx"],
)
ok(bool(g_missing_title) and "文件名缺少剧名" in g_missing_title and "--append" in g_missing_title,
   "TC-2428-01 拦住 --script 丢书名号而 --base 含《剧名》", g_missing_title)

g_merge_tmp = R.flow_material_guard(
    "s200_card1", {"name": "海外200集一卡"},
    "天黑以后-海外200集一卡02-第1至11集-合并送审.txt",
    [],
)
ok(bool(g_merge_tmp) and "临时合并文件名缺少《剧名》" in g_merge_tmp and "--append" in g_merge_tmp,
   "TC-2428-02 未传 --base 时也拦住无书名号临时合并文件", g_merge_tmp)

g_truncated = R.flow_material_guard(
    "s200_30", {"name": "海外200集11-30集"},
    "《天黑以后》11-30集.docx",
    ["【海外200集】《天黑以后，别请我进门》一卡02.docx"],
)
ok(bool(g_truncated) and "剧本名称不一致" in g_truncated,
   "TC-2428-03a 拦住剧名截断或与基稿《剧名》不一致", g_truncated)

g_punct_ok = R.flow_material_guard(
    "s200_30", {"name": "海外200集11-30集"},
    "《天黑以后,别请我进门》11-30集.docx",
    ["【海外200集】《天黑以后，别请我进门》一卡02.docx"],
)
g_plain_ok = R.flow_material_guard(
    "s200_card1", {"name": "海外200集一卡"},
    "02一卡.docx",
    ["申报表.docx"],
)
ok(g_punct_ok is None and g_plain_ok is None,
   "TC-2428-03b 全半角标点差异及双方均无书名号普通文件正常放行", (g_punct_ok, g_plain_ok))


print("\n== 2. 子进程端到端验证：丢书名号合并文件审前被拦且 --force 可显式放行 ==")
_sub_env = {**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
with tempfile.TemporaryDirectory(prefix="sr-2428-cli-", ignore_cleanup_errors=True) as td:
    td_path = Path(td)
    ws = td_path / "ws"
    ws.mkdir()
    cfg_file = td_path / "config.yaml"
    cfg_file.write_text(f"workspace: {ws.as_posix()}\nuser:\n  name: TestUser\n", encoding="utf-8")

    apply_doc = td_path / "【海外200集】《天黑以后，别请我进门》申报表.txt"
    apply_doc.write_text("项目申报表：主角设定与核心钩子说明。" * 40, encoding="utf-8")

    bad_merged = td_path / "天黑以后-海外200集一卡02-第1至11集-合并送审.txt"
    bad_merged.write_text("第1集\n正文片段。\n" * 60, encoding="utf-8")

    pr_block = subprocess.run(
        [
            sys.executable, str(SCRIPTS_DIR / "review.py"), "audit",
            "--flow", "海外200集一卡",
            "--script", str(bad_merged),
            "--base", str(apply_doc),
            "--mock", "--no-records", "--no-push", "--offline",
            "--config", str(cfg_file),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_sub_env,
    )
    out_block = (pr_block.stdout or "") + (pr_block.stderr or "")
    ok(pr_block.returncode != 0 and "文件名缺少剧名" in out_block and "--append" in out_block,
       "TC-2428-04a audit 传入无书名号临时合并文件在审前被硬拦（不生成报告）", out_block[-300:])

    pr_force = subprocess.run(
        [
            sys.executable, str(SCRIPTS_DIR / "review.py"), "audit",
            "--flow", "海外200集一卡",
            "--script", str(bad_merged),
            "--base", str(apply_doc),
            "--force", "--mock", "--no-records", "--no-push", "--offline",
            "--config", str(cfg_file),
        ],
        capture_output=True, text=True, encoding="utf-8", errors="replace", env=_sub_env,
    )
    ok(pr_force.returncode == 0,
       "TC-2428-04b 加 --force 可显式放行", (pr_force.stdout or "")[-200:] + (pr_force.stderr or "")[-200:])


print("\n== 3. 专家人设红线与 CRLF 终检 ==")
expert_md = SRC / "plugins" / "script-review-expert" / "agents" / "script-review-expert.md"
if expert_md.is_file():
    exp_txt = expert_md.read_text(encoding="utf-8")
    ok("--append" in exp_txt and "文件名与《剧名》保真" in exp_txt and "严禁删去书名号" in exp_txt,
       "TC-2428-05a 专家人设已锁定 --append 与《剧名》保真红线")
else:
    print("  SKIP  TC-2428-05a 分发包目录不含 plugins/script-review-expert/agents/script-review-expert.md")

bad_crlf = []
for rel in ("SKILL.md", "scripts/review.py", "scripts/flows.py"):
    raw = (SRC / rel).read_bytes()
    lf_only = raw.count(b"\n") - raw.count(b"\r\n")
    if lf_only != 0 or b"\r\n" not in raw:
        bad_crlf.append((rel, lf_only))
ok(not bad_crlf, "TC-2428-05b SKILL.md / review.py / flows.py 严格保持 CRLF", bad_crlf)

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
