# -*- coding: utf-8 -*-
"""script-review 回归测试总入口 —— 发版卡门用。

用法：
    python build/tests/run_all.py                     # 跑开发源（本文件所在技能目录）
    python build/tests/run_all.py --target <dir>      # 跑指定目录（分发包解压 / 本机安装版）
    python build/tests/run_all.py --target <dir> -v   # 失败脚本也打印全部输出
    python build/tests/run_all.py --only 217 2110     # 只跑指定版本段的脚本

约定：
- 测试脚本文件名 `test_<版本号去点>.py`，如 test_2110.py 对应 v2.1.10 的修复点。
- 每个脚本独立进程跑，互不污染；任何脚本非 0 退出 → 整体失败（退出码 1）。
- 同一条用例在三处环境各跑一遍：开发源、分发包解压目录、本机安装版。
"""
import argparse
import os
import re
import subprocess
import sys
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_TARGET = HERE.parents[1]          # build/tests -> build -> 技能根

PASS_RE = re.compile(r"^\s*(?:OK|PASS)\b", re.M)
FAIL_RE = re.compile(r"^\s*FAIL\b", re.M)


def discover(only):
    scripts = sorted(HERE.glob("test_*.py"))
    if only:
        keys = {o.strip() for o in only}
        scripts = [s for s in scripts if any(k in s.stem for k in keys)]
    return scripts


def run_one(script, target, verbose):
    env_target = str(target)
    started = time.time()
    proc = subprocess.run(
        [sys.executable, str(script)],
        cwd=str(HERE),
        env={**__import__("os").environ, "SR_TARGET": env_target, "PYTHONIOENCODING": "utf-8"},
        capture_output=True, text=True, encoding="utf-8", errors="replace",
    )
    out = (proc.stdout or "") + (proc.stderr or "")
    elapsed = time.time() - started
    passed = len(PASS_RE.findall(out))
    failed = len(FAIL_RE.findall(out))
    # 脚本自己非 0 退出但一条用例都没数出来（比如 import 就崩了）也要算失败
    crashed = proc.returncode != 0 and passed == 0 and failed == 0
    return {
        "script": script.name, "rc": proc.returncode, "out": out,
        "pass": passed, "fail": failed, "crashed": crashed, "sec": elapsed,
    }


def run_target(target, scripts, jobs, verbose):
    if not (target / "scripts" / "review.py").is_file():
        print(f"[错误] 目标目录不像技能根：{target}（缺 scripts/review.py）")
        return 1, 0, 0

    print(f"被测目录：{target}")
    print(f"用例脚本：{', '.join(s.name for s in scripts)}\n")

    wall_t0 = time.perf_counter()
    results = []
    workers = max(1, min(jobs, len(scripts)))

    def _report(r):
        status = "OK  " if (r["rc"] == 0 and not r["crashed"]) else "FAIL"
        print(f"[{status}] {r['script']:<14} {r['pass']:>3} 通过"
              f"{r['fail']:>4} 失败{r['sec']:>7.1f}s", flush=True)
        if status == "FAIL":
            tail = r["out"].splitlines()
            shown = tail if verbose else tail[-25:]
            print("  " + "\n  ".join(shown), flush=True)

    if workers > 1:
        with ThreadPoolExecutor(max_workers=workers) as pool:
            futs = {pool.submit(run_one, s, target, verbose): s for s in scripts}
            for fut in as_completed(futs):
                r = fut.result()
                results.append(r)
                _report(r)
        order = {s.name: i for i, s in enumerate(scripts)}
        results.sort(key=lambda r: order.get(r["script"], 9999))
    else:
        for s in scripts:
            r = run_one(s, target, verbose)
            results.append(r)
            _report(r)

    wall = time.perf_counter() - wall_t0
    serial_sum = sum(r["sec"] for r in results)
    total_pass = sum(r["pass"] for r in results)
    total_fail = sum(r["fail"] for r in results)
    bad = [r["script"] for r in results if r["rc"] != 0 or r["crashed"]]
    print(f"\n合计：{total_pass} 通过，{total_fail} 失败；"
          f"{len(results) - len(bad)}/{len(results)} 个脚本全绿；"
          f"墙钟耗时：{wall:.1f}s（串行累计 {serial_sum:.1f}s，并发 {workers}）")
    if bad:
        print("未通过：" + "、".join(bad))
        return 1, total_pass, total_fail
    print("全部通过")
    return 0, total_pass, total_fail


def main():
    default_jobs = min(8, os.cpu_count() or 4)
    ap = argparse.ArgumentParser()
    ap.add_argument("--target", default=str(DEFAULT_TARGET),
                    help="被测的技能目录（默认：本文件所在技能根）")
    ap.add_argument("--targets", nargs="+",
                    help="依次跑多个被测目录（指定后覆盖 --target）")
    ap.add_argument("--only", nargs="+", help="只跑名字含这些片段的脚本，如 217 2110")
    ap.add_argument("-j", "--jobs", type=int, default=default_jobs,
                    help=f"并发线程数（默认 {default_jobs}，设为 1 退回串行）")
    ap.add_argument("-v", "--verbose", action="store_true", help="失败脚本打印完整输出")
    args = ap.parse_args()

    scripts = discover(args.only)
    if not scripts:
        print("[错误] 没找到 test_*.py")
        return 1

    raw_targets = args.targets if args.targets else [args.target]
    targets = [Path(t).expanduser().resolve() for t in raw_targets]
    jobs = max(1, int(args.jobs))

    overall_rc = 0
    for idx, target in enumerate(targets):
        if idx > 0:
            print("\n" + "=" * 60 + "\n")
        rc, _, _ = run_target(target, scripts, jobs, args.verbose)
        if rc != 0:
            overall_rc = 1
    return overall_rc


if __name__ == "__main__":
    sys.exit(main())
