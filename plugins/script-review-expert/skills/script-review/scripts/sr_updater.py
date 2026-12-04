# -*- coding: utf-8 -*-
"""自更新、版本闸门与审核词独立更新通道（由 review.py 门面协调）。"""

import argparse
import atexit
import hashlib
import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
import zipfile
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import flows as flows_mod  # noqa: E402
import netutil  # noqa: E402
import policy_guard  # noqa: E402

UPDATE_REPO = "jessebandjun-hub/script-review-market"
# v2.0.17 及以前的资产名是 script-review-expert-vX.zip；v2.1.0 起改用
# script-review-vX.zip。只认旧前缀会让「停在 2.0.x 的机器」永远看不到新包——
# 它会报「发现 vX，但没有可安装的分发 zip」然后卡死，自己爬不出来。
_UPDATE_ASSET_PREFIX = "script-review-expert-v"
_UPDATE_ASSET_PREFIX_ALT = "script-review-v"


def _pick_update_asset(rel, tag):
    """从 release 里挑可安装的 zip：两套命名都认，优先与 tag 同号的那份。"""
    assets = [a for a in (rel.get("assets") or [])
              if str(a.get("name", "")).endswith(".zip")
              and str(a.get("name", "")).startswith(
                  (_UPDATE_ASSET_PREFIX, _UPDATE_ASSET_PREFIX_ALT))]
    if not assets:
        return None
    ver = str(tag or "").lstrip("vV").strip()
    if ver:
        for a in assets:
            if ver in str(a.get("name", "")):
                return a
    return assets[0]


def _ver_tuple(v):
    """'v1.3.25' / '1.3.25' -> (1, 3, 25)，纯数字比较，避免字符串序错判。"""
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


def _safe_rmtree(path):
    """删目录，删不掉也不抛。

    WorkBuddy 宿主的 sitecustomize 会把 shutil.rmtree 重定向到回收站，回收站
    操作失败时直接抛 OSError（实测 12641 在 update 时就是这个：备份已完成、
    替换没开始，技能目录半坏）。这里降级为逐文件删；仍不行就返回 False，
    交给 copytree(dirs_exist_ok=True) 覆盖。
    """
    p = Path(path)
    try:
        shutil.rmtree(p)
        return True
    except OSError:
        pass
    for child in sorted(p.rglob("*"), key=lambda x: len(x.parts), reverse=True):
        try:
            if child.is_dir() and not child.is_symlink():
                child.rmdir()
            else:
                child.unlink()
        except OSError:
            pass
    try:
        p.rmdir()
    except OSError:
        pass
    return not p.exists()


AUDIT_LOCK = Path.home() / ".script-review" / "audit.lock"

# 审核活动锁的来由（v2.3.5）：审核跑到一半，agent 顺手 update 了，技能目录被
# 整体 rename 走 → 正在跑的进程读不到 rubrics、网关也被停掉，这轮审核直接废；
# agent 再重跑时往往丢了 --recheck，复查就变成首审（2026-11-16 编剧反馈）。
# 两处一起堵：审核期间写好锁，update 看到就拒绝；要更新就等这一轮出完报告。


def _pid_alive(pid):
    """pid 还活着吗。Windows 用 tasklist 判，POSIX 用 kill(pid, 0)。"""
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return False
    if pid <= 0:
        return False
    if sys.platform == "win32":
        try:
            out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                 capture_output=True, text=True, timeout=10)
            return str(pid) in (out.stdout or "")
        except (OSError, subprocess.SubprocessError):
            # 判不出来就当活着：宁可让这次更新等一下，也别在别人审核时替换目录
            return True
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _lock_read(path):
    """读锁文件，返回 dict（pid/ts/...）。坏了、读不到一律返回空 dict。"""
    try:
        raw = Path(path).read_text(encoding="utf-8", errors="ignore").strip()
    except OSError:
        return {}
    if not raw:
        return {}
    if raw.startswith("{"):
        try:
            d = json.loads(raw)
            return d if isinstance(d, dict) else {}
        except json.JSONDecodeError:
            return {}
    parts = raw.split("|")
    out = {}
    if parts and parts[0].strip().isdigit():
        out["pid"] = int(parts[0].strip())
    if len(parts) > 1:
        try:
            out["ts"] = float(parts[1])
        except ValueError:
            pass
    return out


def _audit_running():
    """有没有审核正在跑。返回 (pid, 说明, 已跑分钟) 或 None。

    锁里的 pid 已经不在（崩溃/被 kill）就当没有——一次异常退出不能把后面的
    更新永久挡死。
    """
    d = _lock_read(AUDIT_LOCK)
    pid = int(d.get("pid") or 0)
    ts = float(d.get("ts") or 0)
    if not pid or not ts or (time.time() - ts) >= 4 * 3600:
        return None
    if pid != os.getpid() and not _pid_alive(pid):
        return None
    mins = max(int((time.time() - ts) / 60), 0)
    return pid, str(d.get("label") or "").strip(), mins


_AUDIT_LOCK_HELD = False


def _audit_lock_release():
    """只删自己写的那把锁，别误删下一个审核进程的。"""
    global _AUDIT_LOCK_HELD
    if not _AUDIT_LOCK_HELD:
        return
    _AUDIT_LOCK_HELD = False
    try:
        if int(_lock_read(AUDIT_LOCK).get("pid") or 0) == os.getpid():
            AUDIT_LOCK.unlink(missing_ok=True)
    except OSError:
        pass


def _audit_lock_acquire(flow="", project="", label=""):
    """标记「本机正在审核」，返回上一次没跑完的残留信息（有则 dict）。

    atexit 兜住所有正常/异常退出路径；被 kill 或断电时锁会留下，正好当
    「上次这一轮没审完」的证据。
    """
    global _AUDIT_LOCK_HELD
    stale = None
    old = _lock_read(AUDIT_LOCK)
    if old:
        opid = int(old.get("pid") or 0)
        ots = float(old.get("ts") or 0)
        if (opid and opid != os.getpid() and ots
                and (time.time() - ots) < 86400 and not _pid_alive(opid)):
            stale = {"pid": opid, "ts": ots, "label": str(old.get("label") or ""),
                     "flow": str(old.get("flow") or ""),
                     "project": str(old.get("project") or "")}
    try:
        AUDIT_LOCK.parent.mkdir(parents=True, exist_ok=True)
        AUDIT_LOCK.write_text(json.dumps({
            "pid": os.getpid(), "ts": time.time(), "cmd": "audit",
            "flow": flow, "project": project, "label": label,
        }, ensure_ascii=False), encoding="utf-8")
        _AUDIT_LOCK_HELD = True
        atexit.register(_audit_lock_release)
    except OSError:
        pass          # 写不了锁不能拦着审核，只是这道保护失效
    return stale


def _wait_update_idle(limit=90.0):
    """审核开跑前先等更新收尾（更新通常 10—30 秒），最多等 limit 秒。"""
    end = time.time() + limit
    said = False
    lock = Path.home() / ".script-review" / "update.lock"
    while time.time() < end:
        d = _lock_read(lock)
        pid = int(d.get("pid") or 0)
        ts = float(d.get("ts") or 0)
        alive = bool(pid and ts and (time.time() - ts) < 1800
                     and (pid == os.getpid() or _pid_alive(pid)))
        if not alive:
            return True
        if not said:
            say(f"[版本] 另一个更新正在进行（PID {pid}），等它收尾再开始审核…")
            said = True
        time.sleep(1.0)
    return False


def _update_lock():
    """抢占更新锁，返回锁文件路径；已有活的更新在跑则返回 False。

    两个人同时 update 会互相踩：一个还在复制，另一个已经在 _safe_rmtree，
    结果是目录里新旧混杂。锁里记 pid + 时间戳，超过 30 分钟视为崩溃留下的死锁。
    """
    p = Path.home() / ".script-review" / "update.lock"
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        if p.is_file():
            parts = p.read_text(encoding="utf-8", errors="ignore").strip().split("|")
            pid = int(parts[0]) if parts and parts[0].strip().isdigit() else 0
            ts = 0.0
            if len(parts) > 1:
                try:
                    ts = float(parts[1])
                except ValueError:
                    ts = 0.0
            fresh = (time.time() - ts) < 1800
            alive = False
            if pid and fresh and pid != os.getpid():
                if sys.platform == "win32":
                    try:
                        out = subprocess.run(["tasklist", "/FI", f"PID eq {pid}", "/NH"],
                                             capture_output=True, text=True, timeout=10)
                        alive = str(pid) in (out.stdout or "")
                    except (OSError, subprocess.SubprocessError):
                        alive = True
                else:
                    try:
                        os.kill(pid, 0)
                        alive = True
                    except OSError:
                        alive = False
            if alive:
                say(f"[更新] 另一个更新正在进行（PID {pid}），本次放弃。"
                    f"确认没有在跑就删掉 {p} 再试")
                return False
        p.write_text(f"{os.getpid()}|{time.time():.0f}", encoding="utf-8")
        return p
    except OSError as e:  # noqa: BLE001  建不了锁也允许更新，只是不防并发
        say(f"[更新] 建锁失败（继续，但别同时在别处跑更新）：{e}")
        return p


def _update_unlock(p):
    """释放锁。只删自己写的那把，别误删后一个更新进程的锁。"""
    try:
        if p and Path(p).is_file():
            raw = Path(p).read_text(encoding="utf-8", errors="ignore").strip()
            if raw.split("|")[0].strip() == str(os.getpid()):
                Path(p).unlink()
    except OSError:
        pass


def cmd_update(args):
    """自更新：查 GitHub Releases -> 下载 -> 用当前受信代码验签 -> 备份替换。

    token 放 .env 的 MARKET_TOKEN（使用者市场链接里 oauth2: 与 @ 之间那串，只读）。
    安全设计：新包必须先通过「当前已装 skill 内置公钥」的签名 + 完整性校验，
    任何一步不过就整体放弃，现有版本原样保留 —— 更新通道被劫持也装不进坏代码。
    注意：程序化下载必须走 assets API + Accept: application/octet-stream，
    releases/download 直链会 302 到 S3，Authorization 头冲突拿到的只有 Not Found。
    """
    import tempfile
    local_ver = agent_version()
    # 审核正在跑就别动目录：替换会把 rubrics 换掉、网关停掉，这一轮审核直接废，
    # 而且重跑的人十有八九丢 --recheck，复查就变成首审（v2.3.5）。
    # 放在 token / 网络之前：本地就能判，不必先跑一趟远端。
    if not getattr(args, "check", False):
        held = _audit_running()
        if held:
            pid, label, mins = held
            say(f"[更新] 有审核正在进行中（PID {pid}，{label or '未知剧本'}，已跑 {mins} 分钟），"
                f"本次不更新。")
            say("       现在替换技能目录会打断它、网关也会被停掉，那一轮审核直接作废。"
                "等它出完报告再更新，命令照原样重跑即可。")
            return 1
    token = (os.environ.get("MARKET_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if not token:
        say("[更新] 未配置市场 token：在 ~/.script-review/.env 加一行 "
            "MARKET_TOKEN=github_pat_...（市场链接里 oauth2: 与 @ 之间那串，只读）")
        return 1

    # 代码版本不认 releases/latest：审核词包也是 Release，latest 可能指向 rubrics-*。
    # 只从 tag 形如 v2.0.0 的发布里挑最大的那个；per_page=15 缩小响应体，防直连断流。
    api = f"https://api.github.com/repos/{UPDATE_REPO}/releases?per_page=15"
    hdr = {"Authorization": f"Bearer {token}",
           "Accept": "application/vnd.github+json",
           "User-Agent": "script-review-updater"}
    proxy, why = netutil.choose("https://api.github.com")
    try:
        rels = _gh_fetch_json(api, hdr, proxy, timeout=20, tries=3)
        cands = [x for x in (rels or [])
                 if str(x.get("tag_name", "")).startswith("v") and not x.get("draft")]
        if not cands:
            say("[更新] 仓库里没有代码版本 Release（token 失效/过期，或仓库不可见）")
            return 1
        cands.sort(key=lambda x: _ver_tuple(x["tag_name"]))
        rel = cands[-1]
    except urllib.error.HTTPError as e:
        if e.code == 404:
            say("[更新] 查不到最新 release：token 失效/过期，或仓库不可见。请找分发者换新链接。")
        else:
            say(f"[更新] 检查失败：HTTP {e.code}（代理 {netutil.mask(proxy) or '直连'}）")
        return 1
    except Exception as e:  # noqa: BLE001
        say(f"[更新] 检查失败：{e}（代理 {netutil.mask(proxy) or '直连'}）")
        return 1

    tag = str(rel.get("tag_name") or "").strip()
    force = bool(getattr(args, "force", False))
    tv, lv = _ver_tuple(tag), _ver_tuple(local_ver)
    if tv <= lv and not force:
        if tv < lv:
            # 本机比远端还新：发布方发版前就是这样，但普通使用者遇到说明远端出问题
            say(f"[更新] 本机 v{local_ver} 高于远端最新 {tag or '未知'}，不降级、未做任何改动。"
                f"本机是发布方时属正常（发版前本地领先）；否则说明远端还没收到新版本，"
                f"请找分发者确认。要按远端重装：python3 review.py update --force")
        else:
            say(f"[更新] 已是最新版本 v{local_ver}（远端 {tag}）。"
                f"想验证安装包可加 --force 重装一遍")
        return 0
    asset = _pick_update_asset(rel, tag)
    if not asset:
        say(f"[更新] 发现 {tag}，但没有可安装的分发 zip（请发布方确认资产已上传）")
        return 1
    if tv <= lv:
        if tv < lv:
            say(f"[更新] 强制重装：v{local_ver} -> {tag}（远端更低，装完等于降级；"
                f"原版本已备份在 ~/.script-review/backups）")
        else:
            say(f"[更新] 强制重装同版本 {tag}（用于验证安装包是否完好）")
    else:
        say(f"[更新] 发现新版本 {tag}（当前 v{local_ver}）")
    if getattr(args, "check", False):
        say("[更新] 仅检查模式未安装；执行 python3 review.py update 开始更新")
        return 2

    lock = _update_lock()
    if lock is False:
        return 1
    new_ver = ""
    tmp = Path(tempfile.mkdtemp(prefix="sr-update-"))
    try:
        zpath = tmp / "update.zip"
        say(f"[更新] 下载 {asset['name']}（约 {int(asset.get('size', 0) / 1024)} KB）…")
        req = urllib.request.Request(asset["url"], headers={
            "Authorization": f"Bearer {token}",
            "Accept": "application/octet-stream",
            "User-Agent": "script-review-updater"})
        _dl_err = None
        for _dl_try in range(3):
            try:
                with netutil.open_url(req, proxy=proxy, timeout=180) as r, open(zpath, "wb") as f:
                    while True:
                        chunk = r.read(65536)
                        if not chunk:
                            break
                        f.write(chunk)
                _dl_err = None
                break
            except (http.client.IncompleteRead, http.client.HTTPException,
                    urllib.error.URLError, TimeoutError, ConnectionError, OSError) as e:
                _dl_err = e
                if _dl_try < 2:
                    time.sleep(1 + _dl_try)
        if _dl_err is not None:
            e = _dl_err
            # 网络抖动是常态（GitHub 在大陆经常一顿一顿）。这里必须收成一句话：
            # 抛堆栈给使用者只会让人以为「更新把技能弄坏了」，其实目录一个字没动。
            say(f"[更新] 下载失败（{type(e).__name__}: {e}）。当前版本未动，稍后重试即可。"
                f"反复失败可让分发者直接发 zip，手工解压覆盖 {SKILL_DIR}")
            return 1
        try:
            with zipfile.ZipFile(zpath) as z:
                if z.testzip() is not None:
                    say("[更新] 下载的 zip 已损坏，放弃安装（当前版本未动）")
                    return 1
                z.extractall(tmp / "unzipped")
        except zipfile.BadZipFile:
            say("[更新] 下载下来的不是有效 zip（多半被网络截断了），放弃安装（当前版本未动）")
            return 1
        roots = [p.parent for p in (tmp / "unzipped").rglob("SKILL.md")
                 if (p.parent / "scripts" / "review.py").is_file()]
        if not roots:
            say("[更新] 分发包里找不到技能目录，放弃安装（当前版本未动）")
            return 1
        new_root = roots[0]

        # ---- 验签：用当前受信代码核新包 ----
        state, bundle, reason = policy_guard.load_and_verify(new_root)
        if state != "ok":
            say(f"[更新] 新包签名校验失败，放弃安装（当前版本未动）：{reason}")
            return 1
        ok, bad = policy_guard.verify_integrity(bundle, new_root)
        if not ok:
            say(f"[更新] 新包完整性校验失败，放弃安装（当前版本未动）：{', '.join(bad)}")
            return 1
        new_ver = str((bundle.get("policy") or {}).get("version")
                      or bundle.get("version") or "")
        if _ver_tuple(new_ver) != _ver_tuple(tag):
            say(f"[更新] 新包版本 {new_ver or '?'} 与 release {tag} 不一致，放弃安装（当前版本未动）")
            return 1

        # ---- 备份与换位 ----
        # 备份不能放在 skills/ 目录里：客户端会把任何含 SKILL.md 的子目录都当技能，
        # 几个 .bak-* 并列就是同名技能出现多次，扫描顺序一变就可能跑回旧代码。
        #
        # 也不能「先删后拷」：Windows 上 cwd 停在安装目录里、或某个文件被占用时，
        # 删除会半途失败，留下「policy/ 已删、scripts/ 还在」的半坏目录（2.0.x 实测踩过，
        # 策略包一丢就退化成开发模式）。改成整体换位：同盘 rename 是原子的，
        # 任何时刻磁盘上都只有一份完整安装。
        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        bdir = Path.home() / ".script-review" / "backups"
        backup = bdir / f"{SKILL_DIR.name}-{stamp}"
        try:
            bdir.mkdir(parents=True, exist_ok=True)
        except OSError:
            pass

        # cwd 绝不能留在安装目录里：Windows 不允许重命名/删除当前工作目录（WinError 32）
        try:
            os.chdir(tempfile.gettempdir())
        except OSError:
            pass

        swopped = False          # True = 旧目录已整体移到 backups，磁盘上没有半成品
        bak_ok = False
        try:
            os.rename(SKILL_DIR, backup)
            swopped = bak_ok = True
            say(f"[更新] 旧版本已备份：{backup}")
        except OSError as e:
            # 跨盘、被占用、权限不足都会走到这里：退回「复制一份备份 + 逐条替换」
            say(f"[更新] 无法整体移走旧目录（{type(e).__name__}: {e}），改用逐条替换")
            try:
                shutil.copytree(SKILL_DIR, backup,
                                ignore=shutil.ignore_patterns("__pycache__", "._*"))
                bak_ok = True
                say(f"[更新] 旧版本已备份：{backup}")
            except OSError as e2:  # noqa: BLE001  备份失败不该挡住升级，但要让人知道
                say(f"[更新] 备份失败（继续安装，但装坏就回不去了）：{e2}")

        def _rollback(reason):
            """还原成安装前的样子：换位过的用 rename 换回，否则从备份拷回。"""
            if swopped:
                say(f"[更新] {reason}，正在换回旧版本…")
                try:
                    _safe_rmtree(SKILL_DIR)
                    os.rename(backup, SKILL_DIR)
                    say(f"[更新] 已换回 v{local_ver}（旧目录 {backup}）")
                    return True
                except Exception as e2:  # noqa: BLE001
                    say(f"[更新] 换回失败：{e2}\n"
                        f"  完整旧版本在 {backup}，把它重命名回 {SKILL_DIR} 即可")
                    return False
            if not bak_ok:
                say(f"[更新] {reason}。没有可用备份，无法自动还原——"
                    f"请把分发包解压后手工覆盖 {SKILL_DIR}")
                return False
            say(f"[更新] {reason}，正在从备份还原…")
            try:
                for item in SKILL_DIR.iterdir():
                    if item.is_dir() and not item.is_symlink():
                        _safe_rmtree(item)
                    else:
                        try:
                            item.unlink()
                        except OSError:
                            pass
                shutil.copytree(backup, SKILL_DIR, dirs_exist_ok=True)
                say(f"[更新] 已还原到 v{local_ver}（备份 {backup}）")
                return True
            except Exception as e2:  # noqa: BLE001
                say(f"[更新] 还原也失败：{e2}\n  请手工把 {backup} 整个目录复制回 {SKILL_DIR}")
                return False

        # ---- 先停网关 ----
        # 网关是常驻进程，持有 gateway.log / gateway.pid。Windows 上被占用的文件删不掉，
        # 替换会停在半路（变成「版本号是新的、文件是新旧混合」）。所以先停，装完再拉起。
        try:
            _n, gw_msg = stop_gateway()
            say(f"[网关] {gw_msg}")
        except Exception as e:  # noqa: BLE001
            say(f"[网关] 停止失败（继续尝试安装）：{e}")

        # ---- 落地：换位过的直接拷成正式目录；否则逐条替换（每步失败都要抛）----
        try:
            if swopped:
                shutil.copytree(new_root, SKILL_DIR,
                                ignore=shutil.ignore_patterns("__pycache__"))
            else:
                managed = {p.name for p in new_root.iterdir() if p.name != "__pycache__"}
                stuck = []
                for item in SKILL_DIR.iterdir():
                    if item.name in managed:
                        if item.is_dir():
                            if not _safe_rmtree(item):
                                stuck.append(item.name)
                        else:
                            try:
                                item.unlink()
                            except OSError:
                                stuck.append(item.name)
                if stuck:
                    # 删不掉就绝不能继续拷：那正是「先删后拷」变成半坏目录的入口
                    raise OSError(f"旧文件被占用删不掉：{'、'.join(sorted(set(stuck)))}"
                                  f"（多半是有终端/编辑器停在该目录里）")
                for item in new_root.iterdir():
                    if item.name == "__pycache__":
                        continue
                    dest = SKILL_DIR / item.name
                    if item.is_dir():
                        shutil.copytree(item, dest, dirs_exist_ok=True)
                    else:
                        shutil.copy2(item, dest)
            for cache in SKILL_DIR.rglob("__pycache__"):
                shutil.rmtree(cache, ignore_errors=True)
        except Exception as e:  # noqa: BLE001
            _rollback(f"替换中途失败（{type(e).__name__}: {e}）")
            return 1

        # ---- 自检：复制没报错不等于装好了 ----
        # _safe_rmtree / unlink 失败会被静默跳过，可能出现「版本号新了、文件是旧的」，
        # 那种状态要等下一次审核才报完整性失败，那时已经离现场很远了。
        ck_state, ck_bundle, ck_why = policy_guard.load_and_verify(SKILL_DIR)
        ck_bad = []
        if ck_state == "ok":
            ck_ok, ck_bad = policy_guard.verify_integrity(ck_bundle, SKILL_DIR)
        else:
            ck_ok = False
        if ck_state != "ok" or not ck_ok:
            why = ck_why if ck_state != "ok" else f"完整性不符：{', '.join(ck_bad)}"
            _rollback(f"新版本落地自检未通过（{why}）")
            return 1
        landed_ver = str((ck_bundle.get("policy") or {}).get("version")
                         or ck_bundle.get("version") or new_ver)
        say(f"[更新] 自检通过：签名有效 · 受保护文件齐全 · 落地版本 v{landed_ver}")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
        _update_unlock(lock)

    say(f"[更新] 安装完成：v{local_ver} -> v{new_ver}")
    # 版本探测缓存里还记着「远端更新」，不清掉的话紧接着那次审核会被自己拦下
    # （报「本机 v新 最新 v新」，看起来像坏了）。version_gate 里另有一道兜底比对，
    # 两处都做：这里清文件，那边按实版本再核一次。
    try:
        UPDATE_CACHE.unlink(missing_ok=True)
    except OSError:
        pass
    try:
        cfg = load_config(getattr(args, "config", None), getattr(args, "workspace", None))
        ok, msg2 = ensure_gateway(cfg)
        say(f"[网关] {msg2}")
    except Exception as e:  # noqa: BLE001
        say(f"[网关] 启动失败（不影响已装的新版本，手工执行 review.py gateway restart）：{e}")
    # 代码更新完顺手对一次审核词：新代码可能要求更高的最低版本。
    # 这一步失败必须说出来——否则使用者之后每次审核都被拦「审核词过旧」，
    # 而 update 显示「安装完成」，查半天查不到原因。
    before_rb = str(rubrics_set().get("version") or "")
    try:
        rc = _rubrics_update(None, quiet=True)
        after_rb = str(rubrics_set().get("version") or "")
        if after_rb and after_rb != before_rb:
            say(f"[审核词] 已同步：{before_rb or '(内置)'} -> {after_rb}")
        elif rc != 0:
            say(f"[审核词] 同步未完成（第 {rc} 步失败），当前仍为 {after_rb or '(内置)'}。"
                f"若审核时被拦「审核词过旧」，执行 python3 review.py rubrics update 重试")
        else:
            say(f"[审核词] 已是最新：{after_rb or '(内置)'}")
    except Exception as e:  # noqa: BLE001
        say(f"[审核词] 同步失败：{e}（可手工执行 review.py rubrics update）")
    return 0


# ── 版本闸门：不是最新就拒绝运行（v2.0.14）────────────────────────────
# 背景：v1.3.26 起「每次会话先 update --check」只写在 SKILL.md 里，靠 agent 自觉，
# 三个断点都在模型身上（audit 从不看版本 / --check 是两步 / 超时被规定放弃）。
# v2.0.13 改成审核前查一次、报告出完自动装——还是不够：查不到或装不上时，旧版
# 照样继续出报告。2026-11-02 一天里三个人踩同一类问题（模型索要账本、不出分），
# 全是停在旧代码上导致的，而他们自己看不出版本有问题。
# 所以改成硬闸：run / audit 一开跑就校验，远端有更新直接拒绝运行，必须先拉最新。
# 查不到远端（网络 / token / 异常）放行并在输出里标注——网络抖动不该让所有人停工。
UPDATE_CACHE = Path.home() / ".script-review" / "update-check.json"
UPDATE_CHECK_TTL = 180           # 秒：拦得及时，又不至于每次审核都多等一个超时


def _remote_latest_code(token):
    """查远端最新的 v* 代码版本 tag。失败抛异常，由调用方吞掉。"""
    api = f"https://api.github.com/repos/{UPDATE_REPO}/releases?per_page=15"
    hdr = {"Authorization": f"Bearer {token}",
           "Accept": "application/vnd.github+json",
           "User-Agent": "script-review-updater"}
    proxy, _ = netutil.choose("https://api.github.com")
    rels = _gh_fetch_json(api, hdr, proxy, timeout=15, tries=3)
    cands = [x for x in (rels or [])
             if str(x.get("tag_name", "")).startswith("v") and not x.get("draft")]
    if not cands:
        return ""
    cands.sort(key=lambda x: _ver_tuple(x["tag_name"]))
    return str(cands[-1].get("tag_name") or "")


def check_latest_code():
    """返回 (state, tag)。state: newer=有更新 / current=已最新 / unknown=查不到。

    结果落盘缓存 UPDATE_CHECK_TTL 秒（含 unknown）——查不到时也要缓存，
    否则网络不通的机器每次审核都先等 15 秒超时。
    """
    now = time.time()
    try:
        if UPDATE_CACHE.is_file():
            d = json.loads(UPDATE_CACHE.read_text(encoding="utf-8")) or {}
            if now - float(d.get("ts") or 0) < UPDATE_CHECK_TTL:
                c_state = str(d.get("state") or "unknown")
                c_tag = str(d.get("tag") or "")
                # 缓存说「远端更新」，但本机已经追平了——说明刚 update 完（v2.0.17）。
                # 不处理的话，使用者点完更新立刻重跑，会被自己刚才那条缓存拦住，
                # 报出「本机 v2.0.16 最新 v2.0.16」这种自相矛盾的话，看起来像坏了。
                if (c_state == "newer" and c_tag
                        and _ver_tuple(c_tag) <= _ver_tuple(agent_version())):
                    return "current", c_tag
                return c_state, c_tag
    except (OSError, ValueError, json.JSONDecodeError):
        pass
    state, tag = "unknown", ""
    try:
        token = (os.environ.get("MARKET_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
        if token:
            tag = _remote_latest_code(token)
            if tag:
                state = ("newer" if _ver_tuple(tag) > _ver_tuple(agent_version())
                         else "current")
    except Exception:  # noqa: BLE001
        state, tag = "unknown", ""
    try:
        UPDATE_CACHE.parent.mkdir(parents=True, exist_ok=True)
        UPDATE_CACHE.write_text(json.dumps({"ts": now, "state": state, "tag": tag}),
                                encoding="utf-8")
    except OSError:
        pass
    return state, tag


def _auto_update(args):
    """替用户跑一次 update，返回退出码。绝不抛异常打断审核流程。"""
    ns = argparse.Namespace(force=False, check=False,
                            config=getattr(args, "config", None),
                            workspace=getattr(args, "workspace", None))
    try:
        return int(cmd_update(ns) or 0)
    except SystemExit as e:                # cmd_update 内部若走 die
        return int(getattr(e, "code", 1) or 0)
    except Exception as e:                 # noqa: BLE001
        say(f"[版本] 自动更新出错（{type(e).__name__}: {e}）")
        return 1


def _restart_self():
    """更新完用新代码重跑同一条命令（不返回）。参数原样带走，--recheck 不会丢。

    不用 os.execv：Windows 上它是「起新进程 + 退旧的」，宿主（比如 juben 那边
    靠子进程 stdout 找报告）会以为进程提前结束、判定失败。subprocess 继承
    stdio 最稳，退出码原样透传。
    """
    argv = [sys.executable, str(HERE / "review.py")] + list(sys.argv[1:])
    env = dict(os.environ)
    env["SR_AUTO_UPDATED"] = "1"
    try:
        rc = subprocess.call(argv, env=env)
    except OSError as e:                   # noqa: BLE001
        die(f"更新完了但没能自动重跑（{e}）。\n"
            f"  手工再执行一次刚才那条命令即可，参数照原样（尤其 --recheck / --prev-report）")
        return
    sys.exit(rc)


def version_gate(args):
    """run / audit 开跑前的版本闸（v2.3.5：先报版本 → 自动更新 → 接着跑原命令）。

    返回值：True/"ok" = 直接跑；"restart" = 已更新，要用新代码重跑同一条命令。

    为什么不再「拒绝运行、让人自己 update」：那一步要靠 agent 手动补一刀，
    重跑时最容易把 --recheck 丢掉——2026-11-16 有位编剧的复查就是这样被当成
    首审重跑了一遍。现在更新由脚本自己做、原参数自动带过去，这条路就不存在了。

    例外（放行并说明）：
      --mock / --dry-run   本地试跑，不产生正式报告
      --offline            明确要求不联网（发布方复现问题用）
      --allow-outdated     明确要求用当前版本（发布方调试用）
    查不到远端一律放行：判定不了就不能拦，否则网络一抖全员停工。
    """
    if getattr(args, "mock", False) or getattr(args, "dry_run", False):
        say(f"[版本] 当前 v{agent_version()}（本地试跑，不校验最新版本）")
        return "ok"
    cur = agent_version()
    if getattr(args, "allow_outdated", False):
        say(f"[版本] 当前 v{cur}　已按 --allow-outdated 跳过校验")
        return "ok"
    if getattr(args, "offline", False):
        say(f"[版本] 当前 v{cur}　已按 --offline 跳过校验")
        return "ok"
    if not _wait_update_idle():
        die("另一个更新还没结束，本次不开始审核（目录刚被替换到一半时最容易出怪问题）。\n"
            "  等它打完「[更新] 安装完成」再重跑本命令，参数照原样")
    state, tag = check_latest_code()
    if state == "current":
        if tag and _ver_tuple(tag) < _ver_tuple(cur):
            # 发布方本机领先于远端（发版前就是这样），别让「当前 vX 最新 vY」看起来像坏了
            say(f"[版本] 当前 v{cur}　远端最新 {tag}（本机版本更新，尚未发布）")
        else:
            say(f"[版本] 当前 v{cur}　最新 {tag or ('v' + cur)}（已是最新）")
        return "ok"
    if state == "unknown":
        say(f"[版本] 当前 v{cur}　最新：查不到（网络或市场 token 问题）")
        say("[版本] 判定不了就不拦，本次照常审核；结果异常时先确认是不是版本旧了")
        return "ok"
    if os.environ.get("SR_AUTO_UPDATED", "").strip() == "1":
        die(f"已经自动更新过一次，版本仍对不上，本次不审核。\n"
            f"  本机 v{cur}　远端 {tag}\n"
            f"  这多半是分发包里的版本号与 Release tag 不一致，把这两行发给发布方。\n"
            f"  急着用当前这版：加 --allow-outdated")
    say(f"[版本] 当前 v{cur}　最新 {tag}　→ 有新版本，先自动更新（约 10—30 秒，失败会自动还原）")
    rc = _auto_update(args)
    if rc != 0:
        die(f"自动更新没成功（返回 {rc}），本次不审核。\n"
            f"  旧版跑出来的报告可能对应已经修掉的问题，宁可先停一下别出废成绩。\n"
            "  手工重试：python3 review.py update\n"
            f"  确认要用现在这一版：加 --allow-outdated")
    say("[版本] 更新完成，用新版本接着跑原来那条命令（参数不变）")
    return "restart"


# ── 审核词包：独立更新通道（v2.0.0 起）────────────────────────────────
# 审核词改一个字的频率远高于改代码，两者版本解耦：
#   代码包  v2.0.0        —— 改代码/流程才升
#   审核词集 rubrics-2026-11-02 —— 每次改审核词就发一个新的
# 审核词包用同一把私钥签 rubrics/manifest.json，逐文件 sha256；低版本会被
# policy.bundle 里的 rubrics_min 拦下，使用者回滚旧标准等于装不上。
_RUBRICS_TAG_PREFIX = "rubrics-"
_RUBRICS_CACHE = Path.home() / ".script-review" / "rubrics-check.json"
_RUBRICS_BACKUP = Path.home() / ".script-review" / "rubrics-backup"
RUBRICS_CHECK_TTL = 600          # 秒：同一台机器 10 分钟内不重复探版本


def rubrics_set():
    """当前生效的审核词集：版本、来源（包/内置）、文件数、最低要求。"""
    return policy_guard.rubrics_status(SKILL_DIR, POLICY.get("bundle") or {})


def apply_rubrics_versions():
    """把审核词集版本灌进流程表。推送、菜单、报告里显示的审核词版本都取这里。"""
    ver = str(rubrics_set().get("version") or "").strip()
    if not ver:
        return ""
    for f in flows_mod.FLOWS.values():
        f["rubric_ver"] = ver
    return ver


def cache_static_sig(rubric, gates=""):
    """上游提示词缓存的稳定指纹：只取审核词全文 + 关卡附录，12 位十六进制。

    不含 recheck_doc，也不含 format/coverage/material/length 四段动态文本——
    它们随本次正文、基稿份数、首审复查而变，进指纹会让同一流程散出多个 key，
    server.py 按 key 路由后各自冷启动。轮次由 payload 的 recheck 单独区分。
    """
    raw = f"{rubric or ''}\n\n---\n\n{gates or ''}".encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:12]


def _gh_fetch_json(url, headers, proxy, timeout=20, tries=3):
    """拉取 GitHub JSON：直连大包偶发 IncompleteRead 时退避重试，避免升级反复中止。"""
    last = None
    for i in range(max(1, int(tries))):
        req = urllib.request.Request(url, headers=headers)
        try:
            with netutil.open_url(req, proxy=proxy, timeout=timeout) as r:
                return json.loads(r.read().decode("utf-8"))
        except (http.client.IncompleteRead, http.client.RemoteDisconnected,
                ConnectionError, TimeoutError, urllib.error.URLError) as e:
            last = e
            if i < tries - 1:
                time.sleep(1 + i)
    raise last


def _gh_json(url, token, timeout=20):
    hdr = {"Authorization": f"Bearer {token}",
           "Accept": "application/vnd.github+json",
           "User-Agent": "script-review-rubrics"}
    proxy, _ = netutil.choose("https://api.github.com")
    return _gh_fetch_json(url, hdr, proxy, timeout=timeout, tries=3)


def _latest_rubrics_release(token):
    """在所有 Release 里找 tag 形如 rubrics-YYYY-MM-DD 的最新一个。"""
    rels = _gh_json(f"https://api.github.com/repos/{UPDATE_REPO}/releases?per_page=15", token)
    cands = [r for r in rels
             if str(r.get("tag_name", "")).startswith(_RUBRICS_TAG_PREFIX)
             and not r.get("draft")]
    if not cands:
        return None
    cands.sort(key=lambda r: _ver_tuple(r["tag_name"][len(_RUBRICS_TAG_PREFIX):]))
    return cands[-1]


def _rubrics_update(args=None, quiet=False):
    """拉取并安装最新审核词包。quiet=True 时不打印过程（审核前的自动检查用）。"""
    def out(msg):
        if not quiet:
            say(msg)

    bundle = POLICY.get("bundle") or {}
    st = rubrics_set()
    local_ver = str(st.get("version") or "")
    token = (os.environ.get("MARKET_TOKEN") or os.environ.get("GITHUB_TOKEN") or "").strip()
    if not token:
        out("[审核词] 未配置市场 token（.env 的 MARKET_TOKEN），跳过自动更新")
        return 1
    try:
        rel = _latest_rubrics_release(token)
    except Exception as e:  # noqa: BLE001
        if quiet:
            return 1
        say(f"[审核词] 查版本失败：{e}")
        return 1
    if not rel:
        out("[审核词] 远端还没有审核词包（只有随代码包内置的版本）")
        return 0

    tag = str(rel.get("tag_name"))
    remote_ver = tag[len(_RUBRICS_TAG_PREFIX):]
    if _ver_tuple(remote_ver) <= _ver_tuple(local_ver) and not getattr(args, "force", False):
        out(f"[审核词] 已是最新：{local_ver or '内置'}")
        return 0
    if getattr(args, "check", False):
        say(f"[审核词] 发现新审核词集 {remote_ver}（当前 {local_ver or '内置'}），"
            "执行 python3 review.py rubrics update 安装")
        return 2

    asset = next((a for a in (rel.get("assets") or [])
                  if str(a.get("name", "")).endswith(".zip")
                  and str(a.get("name", "")).startswith(_RUBRICS_TAG_PREFIX)), None)
    if not asset:
        out(f"[审核词] {tag} 没有可安装的 zip，请联系分发者")
        return 1

    out(f"[审核词] 发现 {remote_ver}（当前 {local_ver or '内置'}），下载中…")
    tmp = Path(tempfile.mkdtemp(prefix="sr-rubrics-"))
    try:
        zpath = tmp / "rubrics.zip"
        hdr = {"Authorization": f"Bearer {token}",
               "Accept": "application/octet-stream",
               "User-Agent": "script-review-rubrics"}
        proxy, _ = netutil.choose("https://api.github.com")
        req = urllib.request.Request(asset["url"], headers=hdr)
        with netutil.open_url(req, proxy=proxy, timeout=180) as r, open(zpath, "wb") as f:
            while True:
                chunk = r.read(65536)
                if not chunk:
                    break
                f.write(chunk)
        with zipfile.ZipFile(zpath) as z:
            if z.testzip() is not None:
                out("[审核词] 下载的包已损坏，放弃安装")
                return 1
            z.extractall(tmp / "u")
        roots = [p.parent.parent for p in (tmp / "u").rglob("manifest.json")
                 if p.parent.name == "rubrics"]
        if not roots:
            out("[审核词] 包里找不到 rubrics/manifest.json，放弃安装")
            return 1
        root = roots[0]
        rstate, man, rwhy = policy_guard.load_rubrics_manifest(root)
        if rstate != "ok":
            out(f"[审核词] 校验失败，放弃安装：{rwhy}")
            return 1
        ok, bad, ver, _ = policy_guard.verify_rubrics(root, bundle, man)
        if not ok:
            out(f"[审核词] 校验失败，放弃安装：{', '.join(bad)}")
            return 1

        stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
        backup = _RUBRICS_BACKUP / f"{local_ver or 'builtin'}-{stamp}"
        try:
            backup.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(SKILL_DIR / "rubrics", backup, dirs_exist_ok=True)
        except OSError:
            backup = None

        src = root / "rubrics"
        for item in sorted(src.iterdir()):
            if item.is_file():
                shutil.copy2(item, SKILL_DIR / "rubrics" / item.name)
        apply_rubrics_versions()
        out(f"[审核词] 安装完成：{local_ver or '内置'} → {ver}"
            + (f"（旧版已备份到 {backup.name}）" if backup else ""))
        return 0
    except Exception as e:  # noqa: BLE001
        if quiet:
            return 1
        say(f"[审核词] 更新失败：{e}")
        return 1
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def maybe_refresh_rubrics():
    """审核前自动对一次审核词：10 分钟内只查一次，任何失败都不影响审核。

    返回「本次刚更新到的版本号」，没更新返回空串。
    """
    try:
        now = time.time()
        last = 0.0
        if _RUBRICS_CACHE.is_file():
            try:
                last = float(json.loads(_RUBRICS_CACHE.read_text(encoding="utf-8")).get("ts") or 0)
            except (OSError, ValueError, json.JSONDecodeError):
                last = 0.0
        if now - last < RUBRICS_CHECK_TTL:
            return ""
        _RUBRICS_CACHE.parent.mkdir(parents=True, exist_ok=True)
        _RUBRICS_CACHE.write_text(json.dumps({"ts": now}), encoding="utf-8")
        before = str(rubrics_set().get("version") or "")
        rc = _rubrics_update(None, quiet=True)
        after = str(rubrics_set().get("version") or "")
        return after if (rc == 0 and after and after != before) else ""
    except Exception:  # noqa: BLE001
        return ""


def cmd_rubrics(args):
    action = getattr(args, "action", None) or "status"
    st = rubrics_set()
    if action in ("status", "info"):
        src = "独立审核词包" if st["source"] == "package" else "随代码包内置"
        say(f"审核词集：{st['version'] or '未知'}　来源：{src}"
            f"　文件 {st['files']} 个　最低要求 {st['min'] or '未设'}")
        state, man, why = policy_guard.load_rubrics_manifest(SKILL_DIR)
        if state == "ok":
            for name, m in (man.get("files") or {}).items():
                say(f"  {name:22s} {m.get('label', ''):12s} {m.get('bytes', 0):>7,} 字节"
                    f"  {m.get('sha256', '')[:12]}")
            say(f"  签发：{man.get('issued_at', '?')}　版本 {man.get('version')}")
        else:
            say(f"  {why}")
        return 0
    return _rubrics_update(args)


