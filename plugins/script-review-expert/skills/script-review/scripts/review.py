#!/usr/bin/env python3
"""私有剧本审核 CLI —— 扫描剧本 -> 按规则包调用 GPT 网关 -> 出报告 -> 推企业微信

用法：
    python3 review.py init   --workspace ./demo
    python3 review.py run    --workspace ./demo --rule content-compliance --mock
    python3 review.py run    --rule 内容合规-v3            # 正式调用网关
    python3 review.py check                                 # 探测网关存活
"""

import argparse
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import shutil
import sys
import time
import html
import zipfile
import urllib.request
import urllib.error
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
sys.path.insert(0, str(HERE))
from yamlmini import load_yaml_file  # noqa: E402
from envutil import load_dotenv  # noqa: E402
import policy_guard  # noqa: E402
import ed25519  # noqa: E402
import flows as flows_mod  # noqa: E402

# 受控分发模式下由签名策略包填充；为空表示开发模式（本地配置说了算）
POLICY = {"bundle": None}

TEXT_EXT = {".md", ".markdown", ".txt"}
DOCX_EXT = {".docx"}
SEVERITY_ORDER = {"blocker": 0, "major": 1, "minor": 2}
SEVERITY_LABEL = {"blocker": "BLOCKER", "major": "MAJOR", "minor": "MINOR"}

SCENE_RE = re.compile(
    r"|".join(
        [
            r"^#{0,6}\s*第\s*[0-9０-９一二三四五六七八九十百]+\s*场",
            r"^#{0,6}\s*场\s*[0-9０-９一二三四五六七八九十]+",
            r"^#{0,6}\s*scene\s*\d+",
            r"^\s*(?:INT|EXT)[\.\s/]",
            r"^\s*(?:内景|外景|日景|夜景|日/内|夜/内)[\s\.：:]",
        ]
    ),
    re.I,
)
DIALOG_RE = re.compile(r"^([\u4e00-\u9fa5A-Za-z]{1,8})\s*[：:]")
# 片头标题行：《剧名》、第 N 集、剧本：等。这类内容不该被当成一场戏
TITLE_RE = re.compile(r"(《[^》]{1,40}》|第\s*[0-9０-９一二三四五六七八九十]+\s*集|^\s*剧本\s*[:：])")
EPISODE_RE = re.compile(r"^\s*第\s*[0-9０-９一二三四五六七八九十百]+\s*集")

# 模型价目（美元 / 100 万 token）：(输入, 缓存输入, 输出)
# 只用于把每次审核的花费固化进记录，避免以后调价把历史成本算错。改价只改这里。
# 内置供应商。和 gateway/server.py 的 DEFAULT_PROVIDERS 保持一致：
# 中转是 OpenAI 兼容接口，换一家只需要在 .env 里改 SR_PROVIDER。
PROVIDER_DEFAULTS = {
    "openai": {
        "label": "OpenAI 官方",
        "base_url": "https://api.openai.com/v1",
        "key_env": "OPENAI_API_KEY",
    },
    "tuantuan": {
        "label": "团团AI 中转",
        "base_url": "https://hk1.heliumlabz.com/v1",
        "key_env": "TUANTUAN_API_KEY",
        "proxy": "direct",
    },
}

PRICES = {
    "gpt-6-astra": (10.00, 1.00, 50.00),
    "gpt-6.1-sol": (2.00, 0.10, 10.00),
    "gpt-6-luna": (0.10, 0.01, 0.50),
    "gpt-5.6-luna": (0.20, 0.02, 1.20),
    "gpt-5.6-sol": (4.00, 0.40, 20.00),
    "gpt-5.5": (5.00, 0.50, 30.00),
    "gpt-4.1": (2.00, 0.50, 8.00),
    "gpt-4.1-mini": (0.40, 0.10, 1.60),
}
PRICE_FALLBACK = (2.00, 0.10, 10.00)
FX_CNY = 7.1  # 美元折算人民币，只影响记录里固化的金额


def cost_cny(model, prompt_tokens, cached_tokens, completion_tokens):
    """按价目表算一次审核的人民币花费，保留两位。未知模型按中档价估。"""
    pi, pc, po = PRICES.get(str(model or "").strip(), PRICE_FALLBACK)
    prompt_tokens = max(int(prompt_tokens or 0), 0)
    cached_tokens = min(max(int(cached_tokens or 0), 0), prompt_tokens)
    completion_tokens = max(int(completion_tokens or 0), 0)
    usd = ((prompt_tokens - cached_tokens) * pi
           + cached_tokens * pc
           + completion_tokens * po) / 1_000_000
    return round(usd * FX_CNY, 2)


def count_episodes(text):
    """数一下有多少「第 N 集」标题，短剧剧本比场次更常按集算。"""
    try:
        return sum(1 for line in text.splitlines() if EPISODE_RE.match(line))
    except Exception:  # noqa: BLE001
        return 0


def die(msg, code=1):
    print(f"[ERROR] {msg}", file=sys.stderr)
    sys.exit(code)


def say(msg):
    print(msg, flush=True)


# ---------------------------------------------------------------- 配置

def find_config(explicit, create_default=False):
    cands = []
    if explicit:
        cands.append(Path(explicit).expanduser())
    env = os.environ.get("SCRIPT_REVIEW_CONFIG")
    if env:
        cands.append(Path(env).expanduser())
    cands.append(Path.home() / ".script-review" / "config.yaml")
    cands.append(SKILL_DIR / "config.yaml")
    for c in cands:
        if c.is_file():
            return c
    if create_default:
        default = Path.home() / ".script-review" / "config.yaml"
        default.parent.mkdir(parents=True, exist_ok=True)
        example = SKILL_DIR / "config.example.yaml"
        default.write_text(example.read_text(encoding="utf-8"), encoding="utf-8")
        return default
    die("未找到配置文件，请先执行 init 或复制 config.example.yaml 到 ~/.script-review/config.yaml")


def load_config(explicit=None, workspace=None, create_default=False):
    path = find_config(explicit, create_default=create_default)
    cfg = load_yaml_file(path) or {}
    cfg["_path"] = str(path)
    ws = workspace or cfg.get("workspace") or "~/.script-review"
    cfg["_workspace"] = Path(str(ws)).expanduser().resolve()
    cfg.setdefault("gateway", {})
    cfg.setdefault("wecom", {})
    # 供应商：.env 里的 SR_PROVIDER 优先，其次 config.yaml 的 provider，默认官方
    prov = os.environ.get("SR_PROVIDER") or cfg.get("provider") or "openai"
    cfg["_provider"] = str(prov).strip().lower() or "openai"
    return cfg


def provider_spec(cfg):
    """当前供应商的接入点与密钥变量名。config.yaml 的 providers 段可覆盖内置值。"""
    prov = cfg.get("_provider") or "openai"
    spec = dict(PROVIDER_DEFAULTS.get(prov) or PROVIDER_DEFAULTS["openai"])
    over = (cfg.get("providers") or {}).get(prov)
    if isinstance(over, dict):
        spec.update({k: v for k, v in over.items() if v})
    spec["name"] = prov
    return prov, spec


def resolve_rule(cfg, rule):
    """rule 可以是规则 id、绝对路径、相对路径。"""
    if not rule:
        rule = cfg.get("default_rule") or "content-compliance"
    p = Path(rule).expanduser()
    if p.is_file():
        return p
    for base in (cfg["_workspace"] / "rules", SKILL_DIR / "rules"):
        for name in (f"{rule}.yaml", f"{rule}.yml"):
            if (base / name).is_file():
                return base / name
    die(f"规则包不存在：{rule}（查找了 {cfg['_workspace'] / 'rules'} 与 {SKILL_DIR / 'rules'}）")


# ---------------------------------------------------------------- 存储

def db_path(cfg):
    return cfg["_workspace"] / "state.db"


def db_conn(cfg):
    conn = sqlite3.connect(db_path(cfg))
    conn.execute(
        """CREATE TABLE IF NOT EXISTS runs(
            content_hash TEXT PRIMARY KEY,
            file TEXT, rulepack TEXT, rulever TEXT, model TEXT,
            status TEXT, score INTEGER, issues INTEGER, blockers INTEGER,
            report TEXT, request_id TEXT, ts TEXT)"""
    )
    # 每次真实送审记一行，用于按天/按月的额度统计与成本核算
    conn.execute(
        """CREATE TABLE IF NOT EXISTS usage(
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            ts TEXT, day TEXT, month TEXT,
            file TEXT, rulepack TEXT, model TEXT,
            tokens INTEGER DEFAULT 0, status TEXT)"""
    )
    return conn


def find_previous(cfg, chash, rule_id, rulever, model):
    with db_conn(cfg) as conn:
        row = conn.execute(
            "SELECT report, status FROM runs WHERE content_hash=? AND rulepack=? AND rulever=? AND model=?",
            (chash, rule_id, rulever, model),
        ).fetchone()
    return row


def save_run(cfg, rec):
    with db_conn(cfg) as conn:
        conn.execute(
            """INSERT OR REPLACE INTO runs VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (
                rec["content_hash"], rec["file"], rec["rulepack"], rec["rulever"], rec["model"],
                rec["status"], rec["score"], rec["issues"], rec["blockers"],
                rec["report"], rec["request_id"], rec["ts"],
            ),
        )


# ---------------------------------------------------------------- 配额与授权

QUOTA_FILE = "quota.yaml"

DEFAULT_QUOTA = """# 审核配额与授权
# 修改本文件请走命令：python3 review.py quota set --daily N --admin-token 你的口令
# 直接手改文件会绕过口令校验，但改动仍会记进 logs/quota-audit.log 之外的差异无法追溯

limits:
  # 每天/每月最多审核多少个剧本；0 表示不限
  daily: 10
  monthly: 200

# hard = 超限直接拒绝；soft = 只告警仍放行
enforcement: hard

admin:
  # 下面两项由 quota passwd 自动维护，不要手改
  salt: ""
  token_hash: ""
"""


# ---------------------------------------------------------------- 审核记录（供上报资料库）

def records_dir(cfg):
    d = cfg["_workspace"] / "records"
    d.mkdir(parents=True, exist_ok=True)
    return d


def current_user():
    """取真实系统用户名。沙箱里 getpass 常读到 LOGNAME(root)，必须用 uid 反查。"""
    import pwd
    try:
        return pwd.getpwuid(os.getuid()).pw_name
    except Exception:  # noqa: BLE001
        return os.environ.get("USER") or "?"


def tester_name(cfg=None, explicit=None):
    """谁在测。优先级：--tester > SCRIPT_REVIEW_USER > config 的 user > 系统用户名。

    这个人名会同时出现在企业微信推送和资料库记录里，所以只认「人」，
    不要把机器名拼进去——群里要能看出是谁交的稿。
    """
    cands = [explicit, os.environ.get("SCRIPT_REVIEW_USER")]
    u = (cfg or {}).get("user")
    if isinstance(u, dict):
        cands.append(u.get("name"))
    elif u:
        cands.append(u)
    for c in cands:
        if c and str(c).strip():
            return str(c).strip()
    return current_user()


def flow_no(key):
    """流程在菜单里的编号（1-8），推送给群里时带上，方便对上菜单。"""
    for n, k, _ in flows_mod.numbered():
        if k == key:
            return n
    return 0


def agent_version():
    b = POLICY.get("bundle")
    if not b:
        # 未经 main() 进入（如被外部脚本 import）时，直接从签名包取版本
        try:
            state, b, _ = policy_guard.load_and_verify(SKILL_DIR)
            if state != "ok":
                b = {}
        except Exception:  # noqa: BLE001
            b = {}
    return str((b or {}).get("version") or "dev")


def write_record(cfg, info):
    """每次审核产出一条元数据记录，供 WorkBuddy 里的 agent 写入资料库。

    刻意只记元数据：不含剧本正文、不含问题原文、不含任何路径。
    剧本内容留在使用者本机，这是共享记录的前提。
    """
    fp = str(info.get("fingerprint") or "")
    rec = {
        "id": f"{datetime.now():%Y%m%d%H%M%S}-{fp[:6]}",
        "ts": info.get("ts") or datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
        "user": info.get("user") or current_user(),
        "file": info.get("file", ""),
        "fingerprint": fp[:12],
        "flow": info.get("flow", ""),
        "rule": info.get("rule", ""),
        "rule_ver": info.get("rule_ver", ""),
        "model": info.get("model", ""),
        "scenes": int(info.get("scenes") or 0),
        "episodes": int(info.get("episodes") or 0),
        "chars": int(info.get("chars") or 0),
        "score": (int(info["score"]) if info.get("score") is not None else None),
        "conclusion": ("通过" if info.get("passed")
                       else ("未评分" if info.get("score") is None else "未通过")),
        "issues": int(info.get("issues") or 0),
        "blockers": int(info.get("blockers") or 0),
        "tokens": int(info.get("tokens") or 0),
        "prompt_tokens": int(info.get("prompt_tokens") or 0),
        "cached_tokens": int(info.get("cached_tokens") or 0),
        "completion_tokens": int(info.get("completion_tokens") or 0),
        "cost_cny": float(info.get("cost_cny") or 0),
        "elapsed": round(float(info.get("elapsed") or 0), 1),
        "mode": info.get("mode", "live"),
        "report_path": str(info.get("report_path") or ""),
        "report_url": info.get("report_url", ""),
        "agent_version": agent_version(),
        "synced": False,
    }
    p = records_dir(cfg) / f"{rec['id']}.json"
    n = 1
    while p.exists():  # 同一秒内多次审核，避免覆盖
        p = records_dir(cfg) / f"{rec['id']}-{n}.json"
        n += 1
    p.write_text(json.dumps(rec, ensure_ascii=False, indent=2), encoding="utf-8")
    return rec


def _load_records(cfg):
    out = []
    for f in sorted(records_dir(cfg).glob("*.json")):
        try:
            r = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        r["_file"] = f.name
        out.append(r)
    return out


def record_settings(cfg):
    """上报目标。优先读策略包下发的 settings.json，其次退回 config.yaml。"""
    sp = cfg["_workspace"] / "records" / "settings.json"
    if sp.is_file():
        try:
            return json.loads(sp.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            pass
    return cfg.get("records") or {}


# settings.json 里没写类型时，按字段名猜一个（老版本配置只有 {key: 字段名}）
NUM_KEYS = {"scenes", "episodes", "chars", "score", "issues", "blockers", "tokens",
            "prompt_tokens", "cached_tokens", "completion_tokens", "elapsed"}


def _row_of(rec, fmap):
    """把一条本地记录转成资料库 batch-add 的一行：{字段名: PropertyValue}。"""
    row = {}
    for key, spec in fmap.items():
        if isinstance(spec, str):
            name, typ = spec, ("number" if key in NUM_KEYS else "text")
        else:
            name = spec.get("name")
            typ = spec.get("type") or ("number" if key in NUM_KEYS else "text")
        if not name:
            continue
        val = rec.get(key)
        if val is None or val == "":
            continue
        if key == "mode":  # 本地存 live/mock，表里是中文选项
            val = {"live": "正式", "mock": "演练"}.get(str(val), str(val))
        try:
            if typ == "number":
                row[name] = {"number": val if isinstance(val, (int, float)) else float(val)}
            elif typ == "currency":
                row[name] = {"currency": round(float(val), 2)}
            elif typ == "select":
                row[name] = {"select": str(val)}
            elif typ == "url":
                row[name] = {"url": {"text": str(rec.get("file") or "报告")[:30], "link": str(val)}}
            else:
                row[name] = {"text": str(val)}
        except (TypeError, ValueError):
            continue
    return row


# ---------------- 资料库上报（写表 + 传报告） ----------------
# 目标空间/表格由签名策略包下发的 records/settings.json 决定，使用者不用配。
# 认证走 WorkBuddy 自带的 library 技能脚本，所以必须在 WorkBuddy 会话里运行。

def find_space_api():
    """定位客户端自带的 space_api.py。跨版本、跨平台都尽量找到。"""
    env = os.environ.get("SCRIPT_REVIEW_SPACE_API", "").strip()
    if env and Path(env).is_file():
        return env
    home = Path.home()
    rel = Path("resources/app.asar.unpacked/resources/plugins/workbuddy-builtin"
               "/skills/library/space_api.py")
    cands = [
        Path("/Applications/WorkBuddy.app/Contents") / rel,
        home / "Applications/WorkBuddy.app/Contents" / rel,
    ]
    for base in (os.environ.get("LOCALAPPDATA"), os.environ.get("PROGRAMFILES"),
                 os.environ.get("PROGRAMFILES(X86)")):
        if base:
            cands.append(Path(base) / "Programs/WorkBuddy" / rel)
            cands.append(Path(base) / "WorkBuddy" / rel)
    for c in cands:
        if c.is_file():
            return str(c)
    for root in ("/Applications", str(home / "Applications")):
        p = Path(root)
        if not p.is_dir():
            continue
        for hit in p.glob("WorkBuddy*.app/Contents" / rel):
            return str(hit)
    return ""


def space_call(api_name, body, timeout=90):
    """调一个 space agent API，返回 data。失败抛 RuntimeError。"""
    api = find_space_api()
    if not api:
        raise RuntimeError("找不到 space_api.py，无法上报资料库")
    try:
        proc = subprocess.run(
            [sys.executable, api, api_name, "--stdin"],
            input=json.dumps(body, ensure_ascii=False),
            capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise RuntimeError(f"{api_name} 超时")
    raw = (proc.stdout or proc.stderr or "").strip()
    if not raw:
        raise RuntimeError(f"{api_name} 无输出")
    try:
        env = json.loads(raw)
    except json.JSONDecodeError:
        raise RuntimeError(f"{api_name} 返回无法解析：{raw[:160]}")
    if env.get("error"):
        raise RuntimeError(str(env["error"]))
    return env.get("data") or {}


def upload_report(space_id, path, title=""):
    """把报告文件传进空间，返回可点开的网址。失败抛 RuntimeError。"""
    p = Path(path)
    if not p.is_file():
        return ""
    data = p.read_bytes()
    cred = space_call("space.importer.get-upload-credential",
                      {"fileName": p.name, "fileSize": len(data),
                       "parentId": space_id})
    url = (cred.get("uploadUrl") or "").strip()
    cos_key = (cred.get("cosKey") or "").strip()
    if not url or not cos_key:
        raise RuntimeError("上传凭证缺少 uploadUrl / cosKey")
    req = urllib.request.Request(url, data=data, method="PUT")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            if getattr(resp, "status", 200) not in (200, 201):
                raise RuntimeError(f"上传失败 HTTP {resp.status}")
    except urllib.error.URLError as e:
        raise RuntimeError(f"上传报告失败：{e}")
    info = space_call("space.importer.import-local-file",
                      {"spaceId": space_id, "cosKey": cos_key,
                       "fileName": p.name, "title": title or p.stem})
    return (info.get("url") or "").strip()


def _blank_row(row, fields):
    return {k: v for k, v in row.items() if v}


def push_record(cfg, rec, fmap, st, want_report=True):
    """上报一条记录：传报告 -> 写表。成功返回 (True, 说明)，失败返回 (False, 原因)。"""
    space_id = st.get("space_id", "")
    db_id = st.get("database_id", "")
    if not space_id or not db_id:
        return False, "策略包没下发上报目标（缺 space_id / database_id）"
    flow = flows_mod.by_name(rec.get("flow")) or {}

    if want_report and not rec.get("report_url") and rec.get("report_path"):
        try:
            url = upload_report(space_id, rec["report_path"],
                                title=Path(rec["report_path"]).stem)
            if url:
                rec["report_url"] = url
        except RuntimeError as e:
            say(f"[资料库] 报告上传失败，先继续写表：{e}")

    row = _row_of(rec, fmap)
    row = _blank_row(row, fmap)
    flow_field = (fmap.get("flow") or {}).get("name")
    if flow_field and flow:
        row[flow_field] = {"select": flows_mod.db_label(flow)}

    def _add(r):
        # 注意：批量写表即使单条被拒，HTTP 也是 200，拒绝原因藏在 results[].success 里
        out = space_call("space.database.batch-add-records",
                         {"databaseId": db_id, "records": [r]})
        for item in out.get("results") or []:
            if not item.get("success"):
                raise RuntimeError(str(item.get("error") or "写入被拒"))
        return out

    try:
        _add(row)
    except RuntimeError as e:
        msg = str(e)
        # 库里还是老的 4 个选项：退回基础四值，国内另填「标准」列
        if flow_field and ("流程" in msg or "invalid fields" in msg):
            row[flow_field] = {"select": flows_mod.db_base(flow)}
            if (fmap.get("series") or {}).get("name"):
                row[fmap["series"]["name"]] = {"text": flows_mod.series(flow)}
            else:
                row["标准"] = {"text": flows_mod.series(flow)}
            try:
                _add(row)
            except RuntimeError as e2:
                return False, f"写表被拒：{e2}"
        else:
            return False, f"写表被拒：{msg}"
    return True, rec.get("report_url") or ""


def push_pending(cfg, ids=None, want_report=True):
    """上报待上报记录，返回 (成功条数, 失败条数, 明细)。"""
    st = record_settings(cfg)
    fmap = st.get("fields") or {}
    recs = _load_records(cfg)
    todo = [r for r in recs if not r.get("synced") and r.get("mode") == "live"]
    if ids:
        keep = set(ids)
        todo = [r for r in todo if r.get("id") in keep]
    ok = bad = 0
    detail = []
    for r in todo:
        good, note = push_record(cfg, r, fmap, st, want_report=want_report)
        if good:
            ok += 1
            f = cfg["_workspace"] / "records" / r.get("_file", "")
            r.pop("_file", None)
            r["synced"] = True
            r["synced_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            if f.is_file():
                f.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
            detail.append(f"✅ {r.get('file')} {r.get('score')} 分"
                          + (f"，报告 {r.get('report_url')}" if r.get("report_url") else ""))
        else:
            bad += 1
            detail.append(f"❌ {r.get('file')}：{note}")
    return ok, bad, detail


def cmd_records(args):
    cfg = load_config(args.config, args.workspace)
    recs = _load_records(cfg)

    if args.action == "list":
        if not recs:
            say("还没有审核记录")
            return 0
        say(f"{'时间':<21}{'使用者':<11}{'剧本':<26}{'得分':>4}  {'结论':<5}{'token':>9}  状态")
        for r in recs:
            st = "已上报" if r.get("synced") else ("待上报" if r.get("mode") == "live" else "测试")
            name = r.get("file", "")[:24]
            _sc = r.get("score")
            say(f"{r.get('ts',''):<21}{r.get('user',''):<11}{name:<26}{(str(_sc) if _sc is not None else '—'):>4}  "
                f"{r.get('conclusion',''):<5}{r.get('tokens',0):>9}  {st}")
        return 0

    if args.action == "pending":
        need = [r for r in recs if not r.get("synced") and r.get("mode") == "live"]
        if args.json:
            for r in need:
                r.pop("_file", None)
            print(json.dumps(need, ensure_ascii=False, indent=2))
        else:
            if not need:
                say("没有待上报的记录（测试模式的记录不会上报）")
                return 0
            say(f"待上报 {len(need)} 条：")
            for r in need:
                say(f"  {r.get('id')}  {r.get('file')}  {r.get('score')} 分  {r.get('tokens')} tokens")
        return 0

    if args.action == "target":
        st = record_settings(cfg)
        print(json.dumps({"space_id": st.get("space_id", ""),
                          "database_id": st.get("database_id", ""),
                          "url": st.get("database_url", "")}, ensure_ascii=False, indent=2))
        return 0

    if args.action == "payload":
        # 输出资料库 batch-add-records 直接可用的 JSON 数组（字段名 → 值）
        # 目标表格由签名策略包下发到 records/settings.json，使用者无需配置
        fmap = record_settings(cfg).get("fields") or {}
        need = [r for r in recs if not r.get("synced") and r.get("mode") == "live"]
        out = []
        for r in need:
            row = _row_of(r, fmap)
            if row:
                out.append(row)
        print(json.dumps(out, ensure_ascii=False, indent=2))
        return 0

    if args.action == "push":
        ids = set(args.ids or [])
        ok, bad, detail = push_pending(cfg, ids=ids or None,
                                       want_report=not getattr(args, "no_report", False))
        for line in detail:
            say(line)
        if ok == 0 and bad == 0:
            say("没有待上报的记录")
        else:
            say(f"上报完成：成功 {ok} 条，失败 {bad} 条")
        return 0 if bad == 0 else 1

    if args.action == "mark":
        ids = set(args.ids or [])
        if args.all:
            ids = {r.get("id") for r in recs if not r.get("synced") and r.get("mode") == "live"}
        if not ids:
            say("没有指定要标记的记录（用 --ids 或 --all）")
            return 0
        n = 0
        for r in recs:
            if r.get("id") in ids:
                f = cfg["_workspace"] / "records" / r.pop("_file")
                r["synced"] = True
                r["synced_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                f.write_text(json.dumps(r, ensure_ascii=False, indent=2), encoding="utf-8")
                n += 1
        say(f"已标记 {n} 条为已上报")
        return 0
    return 0


def quota_path(cfg):
    return cfg["_workspace"] / QUOTA_FILE


def load_quota(cfg):
    p = quota_path(cfg)
    if not p.is_file():
        p.write_text(DEFAULT_QUOTA, encoding="utf-8")
        try:
            os.chmod(p, 0o600)
        except OSError:
            pass
    return load_yaml_file(p) or {}


def save_quota(cfg, quota):
    p = quota_path(cfg)
    lines = ["# 审核配额与授权（由 review.py quota 命令维护）", "", "limits:"]
    lim = quota.get("limits") or {}
    lines.append(f"  daily: {int(lim.get('daily', 0))}")
    lines.append(f"  monthly: {int(lim.get('monthly', 0))}")
    lines.append("")
    lines.append(f"enforcement: {quota.get('enforcement', 'hard')}")
    lines.append("")
    lines.append("admin:")
    adm = quota.get("admin") or {}
    lines.append(f'  salt: "{adm.get("salt", "")}"')
    lines.append(f'  token_hash: "{adm.get("token_hash", "")}"')
    lines.append("")
    p.write_text("\n".join(lines), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


def token_digest(token, salt):
    return hashlib.sha256((salt + token).encode("utf-8")).hexdigest()


def is_admin(cfg, token):
    """没有设置口令时视为未启用保护（首次部署阶段），谁都能改。"""
    adm = (load_quota(cfg).get("admin") or {})
    stored = str(adm.get("token_hash") or "")
    if not stored:
        return True, "未设置管理口令"
    if not token:
        return False, "需要管理口令：加 --admin-token 你的口令"
    if token_digest(token, str(adm.get("salt") or "")) == stored:
        return True, "口令校验通过"
    return False, "管理口令错误"


def audit_quota(cfg, action, detail):
    """改配额的人和时间都留痕，事后可追。"""
    user = os.environ.get("USER") or ""
    try:
        import pwd
        user = pwd.getpwuid(os.getuid()).pw_name  # 比 getpass 准，不受 LOGNAME 干扰
    except (ImportError, KeyError):
        if not user:
            import getpass
            try:
                user = getpass.getuser()
            except Exception:  # noqa: BLE001
                user = "unknown"
    log = cfg["_workspace"] / "logs" / "quota-audit.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\t{user}\t{action}\t{detail}\n")


def usage_counts(cfg):
    today = datetime.now().strftime("%Y-%m-%d")
    month = datetime.now().strftime("%Y-%m")
    with db_conn(cfg) as conn:
        d = conn.execute("SELECT COUNT(*), COALESCE(SUM(tokens),0) FROM usage WHERE day=?", (today,)).fetchone()
        m = conn.execute("SELECT COUNT(*), COALESCE(SUM(tokens),0) FROM usage WHERE month=?", (month,)).fetchone()
    return {"day": d[0], "day_tokens": d[1], "month": m[0], "month_tokens": m[1],
            "today": today, "month_key": month}


DEFAULT_GUARD = {
    "max_chunks_per_review": 60,
    "daily_tokens": 600000,
    "monthly_tokens": 6000000,
}


def guard_limits():
    """成本护栏来自签名策略包，使用者改不了。开发模式下用默认值。"""
    g = dict(DEFAULT_GUARD)
    bundle = POLICY.get("bundle")
    if bundle:
        g.update((bundle.get("policy") or {}).get("guard") or {})
    return g


def check_quota(cfg, quiet=False):
    """返回 (ok, 提示语)。soft 模式下永远 ok，只告警。"""
    q = load_quota(cfg)
    lim = q.get("limits") or {}
    daily = int(lim.get("daily") or 0)
    monthly = int(lim.get("monthly") or 0)
    mode = str(q.get("enforcement") or "hard")
    c = usage_counts(cfg)
    g = guard_limits()
    day_tok_cap = int(g.get("daily_tokens") or 0)
    mon_tok_cap = int(g.get("monthly_tokens") or 0)

    hit = []
    if daily and c["day"] >= daily:
        hit.append(f"今日已审 {c['day']}/{daily}")
    if monthly and c["month"] >= monthly:
        hit.append(f"本月已审 {c['month']}/{monthly}")
    if day_tok_cap and c["day_tokens"] >= day_tok_cap:
        hit.append(f"今日 token {c['day_tokens']:,}/{day_tok_cap:,}")
    if mon_tok_cap and c["month_tokens"] >= mon_tok_cap:
        hit.append(f"本月 token {c['month_tokens']:,}/{mon_tok_cap:,}")

    if not hit:
        left = []
        if daily:
            left.append(f"今日剩 {daily - c['day']} 次")
        if monthly:
            left.append(f"本月剩 {monthly - c['month']} 次")
        if day_tok_cap:
            left.append(f"今日剩 {day_tok_cap - c['day_tokens']:,} tokens")
        return True, " · ".join(left) if left else "未设限额"

    msg = "；".join(hit)
    if mode == "soft":
        return True, f"{msg}（soft 模式放行）"
    return False, (f"已达审核配额上限：{msg}\n"
                   f"  次数配额次日/次月自动恢复；token 上限由策略包控制，本地无法调整。\n"
                   f"  如需提额请联系分发者。")


def record_usage(cfg, file_name, rulepack, model, tokens=0, status="done"):
    now = datetime.now()
    with db_conn(cfg) as conn:
        conn.execute(
            "INSERT INTO usage(ts,day,month,file,rulepack,model,tokens,status) VALUES(?,?,?,?,?,?,?,?)",
            (now.strftime("%Y-%m-%d %H:%M:%S"), now.strftime("%Y-%m-%d"),
             now.strftime("%Y-%m"), file_name, rulepack, model, int(tokens or 0), status))


def cmd_quota(args):
    cfg = load_config(args.config, args.workspace)
    if POLICY.get("bundle") and args.action != "show":
        die("当前为受控分发模式：配额与口令由签名策略包统一管理，本地无法修改。\n"
            "  需要调整额度请联系分发者，拿到新策略包后执行：\n"
            "  python3 review.py policy update --from 策略包目录")
    q = load_quota(cfg)
    c = usage_counts(cfg)
    lim = q.get("limits") or {}
    daily = int(lim.get("daily") or 0)
    monthly = int(lim.get("monthly") or 0)
    mode = str(q.get("enforcement") or "hard")

    def fmt(used, cap):
        return f"{used}/{cap}" + ("（不限）" if not cap else "")

    if args.action == "show":
        say(f"配额配置：{quota_path(cfg)}")
        say(f"  今日   {fmt(c['day'], daily)}    token {c['day_tokens']:,}")
        say(f"  本月   {fmt(c['month'], monthly)}    token {c['month_tokens']:,}")
        say(f"  超限策略 {mode}")
        adm = (q.get("admin") or {})
        say(f"  管理口令 {'已设置' if adm.get('token_hash') else '未设置（任何人可改配额）'}")
        return 0

    ok, why = is_admin(cfg, args.admin_token)
    if not ok:
        die(why)

    if args.action == "set":
        if args.daily is not None:
            lim["daily"] = max(0, args.daily)
        if args.monthly is not None:
            lim["monthly"] = max(0, args.monthly)
        q["limits"] = lim
        if args.enforcement:
            q["enforcement"] = args.enforcement
        save_quota(cfg, q)
        audit_quota(cfg, "set", f"daily={lim.get('daily')} monthly={lim.get('monthly')} mode={q.get('enforcement')}")
        say(f"已更新：每日 {lim.get('daily') or '不限'} · 每月 {lim.get('monthly') or '不限'} · {q.get('enforcement')}")
        return 0

    if args.action == "passwd":
        if not args.new_token or len(args.new_token) < 6:
            die("新口令至少 6 位：--new-token 你的新口令")
        salt = os.urandom(8).hex()
        q["admin"] = {"salt": salt, "token_hash": token_digest(args.new_token, salt)}
        save_quota(cfg, q)
        audit_quota(cfg, "passwd", "口令已更新")
        say("管理口令已设置。以后改配额必须带上 --admin-token。")
        say("  注意：口令只校验、不存储明文，忘了只能删掉 quota.yaml 里的 token_hash 重置。")
        return 0

    if args.action == "reset":
        target = args.period or "day"
        if target == "day":
            with db_conn(cfg) as conn:
                conn.execute("DELETE FROM usage WHERE day=?", (c["today"],))
        else:
            with db_conn(cfg) as conn:
                conn.execute("DELETE FROM usage WHERE month=?", (c["month_key"],))
        audit_quota(cfg, "reset", f"period={target}")
        say(f"已重置{'今日' if target == 'day' else '本月'}的用量计数（仅清统计，不影响历史 runs 记录）")
        return 0
    return 0


def cmd_policy(args):
    skill = SKILL_DIR
    if args.action == "info":
        state, bundle, reason = policy_guard.load_and_verify(skill)
        if state == "absent":
            say("当前为开发模式：尚未签发策略包，本地 quota.yaml 与 rules/ 说了算。")
            say("  正式分发前执行：python3 build/policy_tool.py sign && python3 build/policy_tool.py pack")
            return 0
        if state != "ok":
            say(f"[无效] {reason}")
            return 1
        s = policy_guard.policy_summary(bundle)
        say(f"策略版本：v{s['version']}　签发于 {s['issued_at']}")
        say(f"签发者：{s['issuer'] or '(未填)'}")
        say(f"配额：每日 {s['daily']} · 每月 {s['monthly']} · {s['enforcement']}")
        say(f"规则包：{', '.join(s['rules'])}")
        say(f"完整性保护：{s['files_guarded']} 个文件")
        if bundle.get("notes"):
            say(f"说明：{bundle['notes']}")
        say("（受控模式：本地无法修改配额、口令与规则，改动会被策略包覆盖）")
        return 0

    if args.action == "update":
        if not args.source:
            die("需要 --from 指定策略包所在目录（含 policy.bundle 与 policy.sig）")
        src = Path(args.source).expanduser()
        bpath = (src / "policy.bundle") if src.is_dir() else src
        spath = (src / "policy.sig") if src.is_dir() else bpath.with_suffix(".sig")
        if not bpath.is_file() or not spath.is_file():
            die(f"缺少策略包或签名：{bpath} / {spath}")
        try:
            bundle = json.loads(bpath.read_text(encoding="utf-8"))
            sig = bytes.fromhex(spath.read_text(encoding="utf-8").strip())
        except (json.JSONDecodeError, ValueError) as e:
            die(f"策略包内容损坏：{e}")
        if policy_guard.PUBKEY_HEX == "0" * 64:
            die("守卫未内置公钥，无法验证新策略包")
        signed = dict(bundle)
        signed.pop("signature", None)
        if not ed25519.verify(bytes.fromhex(policy_guard.PUBKEY_HEX),
                              policy_guard.canonical(signed), sig):
            die("新策略包签名无效，已拒绝更新（不是本 agent 的官方版本）")
        dst_b = skill / "policy" / "policy.bundle"
        dst_s = skill / "policy" / "policy.sig"
        dst_b.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(bpath, dst_b)
        shutil.copyfile(spath, dst_s)
        s = policy_guard.policy_summary(bundle)
        say(f"已更新至 v{s['version']}（签发于 {s['issued_at']}）")
        say(f"  配额：每日 {s['daily']} · 每月 {s['monthly']} · {s['enforcement']}")
        say("  下次运行自动生效，工作区配置会被新策略覆盖。")
        return 0
    return 0


# ---------------------------------------------------------------- 解析

def read_docx(path):
    try:
        with zipfile.ZipFile(path) as z:
            xml = z.read("word/document.xml").decode("utf-8", "ignore")
    except (KeyError, zipfile.BadZipFile):
        die(f"无法解析 docx：{path}")
    xml = xml.replace("</w:p>", "\n").replace("<w:tab/>", "\t").replace("<w:br/>", "\n")
    text = re.sub(r"<[^>]+>", "", xml)
    return html.unescape(text)


def read_text(path):
    if path.suffix.lower() in DOCX_EXT:
        return read_docx(path)
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "ignore")


def split_scenes(text):
    scenes = []
    current = {"no": 0, "title": "开篇（无场次标记）", "lines": []}
    for line in text.splitlines():
        if SCENE_RE.match(line.strip()) and len(line.strip()) <= 60:
            if current["lines"]:
                scenes.append(current)
            current = {"no": len(scenes) + 1, "title": line.strip().lstrip("# ").strip(), "lines": []}
        else:
            current["lines"].append(line)
    if current["lines"]:
        scenes.append(current)
    # 片头标题块（《剧名》《第 N 集》等少量文字）不算一场，否则后续场次编号会整体偏移
    if scenes and scenes[0]["title"] == "开篇（无场次标记）":
        head = scenes[0]
        body_lines = [ln for ln in head["lines"] if ln.strip()]
        head_text = "\n".join(body_lines)
        if (len(body_lines) <= 3 and len(head_text) < 200
                and TITLE_RE.search(head_text)):
            scenes.pop(0)
    for idx, sc in enumerate(scenes, 1):
        sc["no"] = idx
        sc["text"] = "\n".join(sc["lines"]).strip()
        sc["chars"] = len(sc["text"])
        roles = []
        for ln in sc["lines"]:
            m = DIALOG_RE.match(ln.strip())
            if m:
                roles.append(m.group(1))
        seen, uniq = set(), []
        for r in roles:
            if r not in seen:
                seen.add(r)
                uniq.append(r)
        sc["roles"] = uniq
    return [s for s in scenes if s["text"]]


def chunk_scenes(scenes, max_chars=6000, overlap=200):
    chunks = []
    for sc in scenes:
        text = sc["text"]
        if len(text) <= max_chars:
            chunks.append({"scene_no": sc["no"], "title": sc["title"], "part": 1, "parts": 1,
                           "text": text, "roles": sc["roles"]})
            continue
        step = max(1, max_chars - overlap)
        starts = list(range(0, len(text), step))
        for k, s in enumerate(starts, 1):
            chunks.append({"scene_no": sc["no"], "title": sc["title"], "part": k, "parts": len(starts),
                           "text": text[s:s + max_chars], "roles": sc["roles"]})
    return chunks


# ---------------------------------------------------------------- 网关

def call_gateway(cfg, payload):
    gw = cfg["gateway"]
    url = str(gw.get("url", "")).rstrip("/")
    if not url:
        die("config.gateway.url 未配置")
    endpoint = url + "/v1/review"
    token = os.environ.get("SCRIPT_REVIEW_TOKEN") or gw.get("token") or ""
    timeout = float(gw.get("timeout", 120))
    retries = int(gw.get("retries", 3))
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    last = None
    for attempt in range(retries):
        req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            detail = e.read().decode("utf-8", "ignore")[:300]
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            die(f"网关返回 {e.code}：{detail}")
        except (urllib.error.URLError, TimeoutError) as e:
            last = e
            if attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            die(f"网关不可达（{endpoint}）：{e}")
    die(f"网关调用失败：{last}")


def health(cfg):
    gw = cfg["gateway"]
    url = str(gw.get("url", "")).rstrip("/")
    if not url:
        die("config.gateway.url 未配置")
    try:
        with urllib.request.urlopen(url + "/healthz", timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8", "ignore")
    except Exception as e:  # noqa: BLE001
        return None, str(e)


# ---------------------------------------------------------------- 模拟（无网关自测）

def mock_issues(chunk, dims, idx):
    seed = hashlib.sha256(f"{chunk['scene_no']}-{idx}".encode()).hexdigest()
    n = int(seed[:2], 16)
    quote = re.sub(r"\s+", " ", chunk["text"])[:36]
    out = []
    if n % 4 == 0:
        dim = dims[0]["key"] if dims else "内容合规"
        out.append({"dim": dim, "severity": "blocker",
                    "quote": quote, "advice": "（模拟）该段落存在高风险表达，需重写并二次复核。"})
    elif n % 2 == 0:
        dim = dims[min(1, len(dims) - 1)]["key"] if dims else "结构"
        out.append({"dim": dim, "severity": "major",
                    "quote": quote, "advice": "（模拟）人物动机缺少铺垫，建议在本场前部补一个触发事件。"})
    else:
        out.append({"dim": dims[-1]["key"] if dims else "节奏", "severity": "minor",
                    "quote": quote, "advice": "（模拟）对白偏书面，建议口语化。"})
    return out


# ---------------------------------------------------------------- 报告

def score_of(issues):
    penalty = {"blocker": 15, "major": 5, "minor": 1}
    return max(0, 100 - sum(penalty.get(i["severity"], 1) for i in issues))


def build_report(meta, scenes, chunks, issues, rulepack):
    dims = [d["key"] for d in (rulepack.get("dimensions") or [])]
    counts = {k: 0 for k in SEVERITY_ORDER}
    for it in issues:
        counts[it["severity"]] = counts.get(it["severity"], 0) + 1
    score = score_of(issues)
    th = rulepack.get("thresholds") or {}
    min_score = th.get("total_score", 75)
    max_blocker = th.get("blocker", 0)
    passed = counts.get("blocker", 0) <= max_blocker and score >= min_score
    verdict = "通过" if passed else "未通过"

    by_dim = {}
    for it in issues:
        d = by_dim.setdefault(it["dim"], {k: 0 for k in SEVERITY_ORDER})
        d[it["severity"]] = d.get(it["severity"], 0) + 1

    L = []
    L.append(f"# 剧本审查报告：{meta['title']}\n")
    L.append("| 项目 | 内容 |")
    L.append("| --- | --- |")
    L.append(f"| 剧本文件 | {meta['file']} |")
    L.append(f"| 规则包 | {meta['rule_id']} v{meta['rule_ver']} |")
    L.append(f"| 审核模型 | {meta['model']} |")
    L.append(f"| 场次 / 分块 | {len(scenes)} 场 / {len(chunks)} 块 |")
    L.append(f"| 综合得分 | {score} / 100（阈值 {min_score}） |")
    L.append(f"| 结论 | {'✅ ' + verdict if passed else '⚠️ ' + verdict} |")
    L.append(f"| 生成时间 | {meta['ts']} |")
    L.append(f"| request_id | `{meta['request_id']}` |")
    L.append("")

    L.append("## 一、结论摘要\n")
    if passed:
        L.append(f"本稿在「{meta['rule_id']}」规则下通过审核，得分 {score}。共发现 "
                 f"{counts.get('blocker', 0)} 项阻断、{counts.get('major', 0)} 项重要、{counts.get('minor', 0)} 项轻微问题，建议在定稿前清理 majors。")
    else:
        reason = []
        if counts.get("blocker", 0) > max_blocker:
            reason.append(f"{counts['blocker']} 项 blocker 超阈值（上限 {max_blocker}）")
        if score < min_score:
            reason.append(f"得分 {score} 低于阈值 {min_score}")
        L.append(f"本稿未通过审核：{'；'.join(reason)}。")
    L.append("")

    L.append("## 二、问题分布\n")
    L.append("| 维度 | blocker | major | minor |")
    L.append("| --- | --- | --- | --- |")
    for d in dims or list(by_dim):
        row = by_dim.get(d, {})
        L.append(f"| {d} | {row.get('blocker', 0)} | {row.get('major', 0)} | {row.get('minor', 0)} |")
    L.append("")

    L.append("## 三、问题明细\n")
    if not issues:
        L.append("未发现问题。\n")
    else:
        ordered = sorted(issues, key=lambda x: (SEVERITY_ORDER.get(x["severity"], 9), x["scene"]))
        for n, it in enumerate(ordered, 1):
            L.append(f"### {n}. [{SEVERITY_LABEL.get(it['severity'], it['severity'])}] "
                     f"第 {it['scene']} 场 · {it['dim']}\n")
            L.append(f"- 位置：第 {it['scene']} 场「{it.get('scene_title', '')}」")
            L.append(f"- 原文：> {it.get('quote', '').strip()}")
            L.append(f"- 建议：{it.get('advice', '').strip()}")
            L.append("")

    L.append("## 四、审核说明\n")
    L.append(f"- 场次结构识别：{'成功' if scenes and scenes[0]['no'] == 1 and SCENE_RE.match(scenes[0]['title']) else '部分失败（已按段落切分，定位可能漂移）'}")
    L.append(f"- 覆盖范围：全部 {len(scenes)} 场，{len(chunks)} 个分块均已送审")
    L.append(f"- 分块策略：按场次切分，单块上限 {rulepack.get('chunk', {}).get('max_chars', 6000)} 字，重叠 {rulepack.get('chunk', {}).get('overlap', 200)} 字")
    if meta.get("mode") == "mock":
        L.append("- 本次为模拟模式（--mock），问题内容为占位数据，未调用模型")
    if meta.get("partial"):
        L.append(f"- 部分分块失败：{meta['partial']}")
    L.append("")
    return "\n".join(L)


def summary_for_wecom(meta, issues, score, passed, tester=""):
    counts = {k: 0 for k in SEVERITY_ORDER}
    for it in issues:
        counts[it["severity"]] = counts.get(it["severity"], 0) + 1
    top = sorted(issues, key=lambda x: SEVERITY_ORDER.get(x["severity"], 9))[:3]
    lines = [
        f"**剧本审查：{meta['title']}**",
        f"> 测试人：{tester or current_user()}",
        f"> 流程：{meta['rule_id']} v{meta['rule_ver']}",
        f"> 得分：<font color=\"{'info' if passed else 'warning'}\">{score}</font> / 100"
        f"　结论：{'通过' if passed else '未通过'}",
        f"> blocker {counts.get('blocker', 0)} · major {counts.get('major', 0)} · minor {counts.get('minor', 0)}",
    ]
    if top:
        lines.append("")
        for it in top:
            tag = {"blocker": "🔴", "major": "🟠", "minor": "🟡"}.get(it["severity"], "")
            lines.append(f"{tag} 第 {it['scene']} 场 · {it['dim']}：{it.get('advice', '')[:40]}")
    lines.append("")
    lines.append(f"完整报告：{meta.get('report_path', '(未落盘)')}")
    return "\n".join(lines)


def push_wecom(cfg, content, at_all=False):
    hook = cfg["wecom"].get("webhook") or os.environ.get("SCRIPT_REVIEW_WECOM")
    if not hook:
        return False, "未配置 webhook"
    payload = {"msgtype": "markdown", "markdown": {"content": content[:3800]}}
    if at_all and cfg["wecom"].get("at_all_on_blocker", True):
        payload["markdown"]["content"] += "\n<@all>"
    req = urllib.request.Request(
        hook, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    # 企业微信是国内域名：强制直连。否则 .env 里给 OpenAI 配的 https_proxy
    # 会把这个请求也绕进代理，代理一挂推送就全失败（跟 webhook 对不对无关）
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=15) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        if body.get("errcode", 0) != 0:
            return False, f"企业微信返回 {body}"
        return True, "ok"
    except Exception as e:  # noqa: BLE001
        return False, str(e)


# ---------------------------------------------------------------- 命令

def cmd_init(args):
    cfg = load_config(args.config, args.workspace, create_default=True)
    ws = cfg["_workspace"]
    for d in ("inbox", "processing", "done", "failed", "reports", "rules", "logs", "records"):
        (ws / d).mkdir(parents=True, exist_ok=True)
    for f in sorted((SKILL_DIR / "rules").glob("*.yaml")):
        # macOS 解压 zip 会生成 AppleDouble 的 ._xxx.yaml（二进制），必须跳过
        if f.name.startswith("._"):
            continue
        target = ws / "rules" / f.name
        if not target.exists():
            try:
                target.write_text(f.read_text(encoding="utf-8"), encoding="utf-8")
            except (UnicodeDecodeError, OSError):
                continue
    db_conn(cfg).close()
    load_quota(cfg)  # 不存在则生成默认配额文件
    say(f"工作区就绪：{ws}")
    say("  投放剧本 -> inbox/")
    say(f"  规则包   -> {ws / 'rules'}")
    say(f"  配额     -> {ws / QUOTA_FILE}")
    say(f"  报告     -> {ws / 'reports'}")
    say(f"  配置文件 -> {cfg['_path']}")
    q = load_quota(cfg)
    lim = q.get("limits") or {}
    if not (q.get("admin") or {}).get("token_hash"):
        say("  提示：管理口令尚未设置，任何人可改配额。建议执行：")
        say("        python3 review.py quota passwd --new-token 你的口令")


def cmd_check(args):
    cfg = load_config(args.config, args.workspace)
    status, body = health(cfg)
    if status:
        say(f"网关正常：{cfg['gateway'].get('url')} -> {status} {body}")
    else:
        say(f"网关不可达：{cfg['gateway'].get('url')} -> {body}")
        return 1
    return 0


def collect_files(inbox, only=None):
    files = []
    if only:
        p = Path(only).expanduser()
        return [p] if p.is_file() else []
    if not inbox.is_dir():
        return []
    for p in sorted(inbox.iterdir()):
        if p.is_file() and p.suffix.lower() in TEXT_EXT | DOCX_EXT:
            files.append(p)
    return files


def run_one(cfg, path, rulepack, rule_path, args):
    t0 = time.time()
    text = read_text(path)
    if not text.strip():
        return None
    chash = hashlib.sha256(text.encode("utf-8")).hexdigest()
    rule_id = rulepack.get("id", rule_path.stem)
    rule_ver = str(rulepack.get("version", "0"))
    model = args.model or rulepack.get("model") or (cfg.get("models") or {}).get("default") or "gpt-4.1"

    prev = find_previous(cfg, chash, rule_id, rule_ver, model)
    if prev and not args.force:
        say(f"[跳过] {path.name} —— 同内容同规则已审过（{prev[1]}），加 --force 可重跑")
        return None

    scenes = split_scenes(text)
    chunk_cfg = rulepack.get("chunk") or {}
    chunks = chunk_scenes(scenes, int(chunk_cfg.get("max_chars", 6000)), int(chunk_cfg.get("overlap", 200)))
    dims = rulepack.get("dimensions") or []

    # 单次成本闸：一个超大剧本会被切成上百块却只算 1 次配额，必须单独拦
    max_chunks = int(guard_limits().get("max_chunks_per_review") or 0)
    if max_chunks and len(chunks) > max_chunks:
        est_tokens = int(len(text) / 1.6 * max(1, len(dims)))
        say(f"[拦截] {path.name}：需切成 {len(chunks)} 块，超过单次上限 {max_chunks} 块")
        say(f"  全文约 {len(text):,} 字，预计消耗约 {est_tokens:,} tokens（仅输入侧估算）")
        say(f"  请拆分剧本后重试，或联系分发者调整策略包里的 guard.max_chunks_per_review")
        if not args.dry_run:
            return {"blocked": True, "file": path.name}
    request_id = hashlib.sha256(f"{chash}{time.time()}".encode()).hexdigest()[:16]
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")

    say(f"[审核] {path.name} —— {len(scenes)} 场 / {len(chunks)} 块 / {len(dims)} 个维度 / 模型 {model}")
    if args.dry_run:
        plan = {
            "request_id": request_id, "rulepack": {"id": rule_id, "version": rule_ver, "model": model},
            "chunks": [{"scene_no": c["scene_no"], "part": c["part"], "chars": len(c["text"]),
                        "est_tokens": int(len(c["text"]) / 1.6)} for c in chunks],
            "est_total_tokens": int(sum(len(c["text"]) for c in chunks) / 1.6) * max(1, len(dims)),
        }
        out = cfg["_workspace"] / "reports" / f"{path.stem}.plan.json"
        out.write_text(json.dumps(plan, ensure_ascii=False, indent=2), encoding="utf-8")
        say(f"[演练] 不调用网关。计划已写出：{out}")
        say(f"[演练] 预估输入 tokens ≈ {plan['est_total_tokens']}")
        return None

    # 配额闸门：mock 与 dry-run 不消耗真实额度，真实送审才计
    if not args.mock:
        quota_ok, quota_msg = check_quota(cfg)
        if not quota_ok:
            say(f"[配额] {quota_msg}")
            return {"blocked": True, "file": path.name}
        say(f"[配额] {quota_msg}")

    issues, failed, tokens_total = [], [], 0
    for c in chunks:
        payload = {
            "request_id": request_id,
            "model": model,
            "mode": "map",
            "rulepack": {"id": rule_id, "version": rule_ver},
            "chunk": {"scene_no": c["scene_no"], "part": c["part"], "parts": c["parts"],
                      "title": c["title"], "roles": c["roles"], "text": c["text"]},
            "dimensions": dims,
            "schema": rulepack.get("output_schema", "issue_v1"),
        }
        if args.mock:
            got = mock_issues(c, dims, c["part"])
        else:
            try:
                resp = call_gateway(cfg, payload)
                got = resp.get("issues") or []
                tokens_total += int((resp.get("usage") or {}).get("total_tokens") or 0)
            except SystemExit:
                raise
            except Exception as e:  # noqa: BLE001
                failed.append(f"第{c['scene_no']}场")
                say(f"  ! 第 {c['scene_no']} 场失败：{e}")
                continue
        for it in got:
            it.setdefault("scene", c["scene_no"])
            it["scene"] = c["scene_no"]
            it["scene_title"] = c["title"]
            issues.append(it)
        say(f"  第 {c['scene_no']} 场 · {len(got)} 条")

    seen, uniq = set(), []
    for it in issues:
        key = (it.get("scene"), it.get("dim"), re.sub(r"\s+", "", str(it.get("quote", "")))[:24])
        if key in seen:
            continue
        seen.add(key)
        uniq.append(it)

    meta = {"title": path.stem, "file": path.name, "rule_id": rule_id, "rule_ver": rule_ver,
            "model": model, "request_id": request_id, "ts": ts,
            "mode": "mock" if args.mock else "live",
            "partial": "、".join(sorted(set(failed))) if failed else ""}
    score = score_of(uniq)
    th = rulepack.get("thresholds") or {}
    passed = (sum(1 for i in uniq if i["severity"] == "blocker") <= int(th.get("blocker", 0))
              and score >= int(th.get("total_score", 75)))

    report = build_report(meta, scenes, chunks, uniq, rulepack)
    report_path = cfg["_workspace"] / "reports" / f"{path.stem}-{datetime.now():%Y%m%d-%H%M%S}-{rule_id}.md"
    report_path.write_text(report, encoding="utf-8")
    meta["report_path"] = str(report_path)
    say(f"[报告] {report_path}")
    say(f"[结论] {'通过' if passed else '未通过'} · 得分 {score} · 问题 {len(uniq)} 条")

    pushed = False
    if not args.no_push:
        content = summary_for_wecom(meta, uniq, score, passed,
                                    tester=tester_name(cfg, getattr(args, "tester", None)))
        ok, msg = push_wecom(cfg, content, at_all=(not passed))
        say(f"[企业微信] {'已推送' if ok else '未推送：' + msg}")
        pushed = ok

    save_run(cfg, {
        "content_hash": chash, "file": path.name, "rulepack": rule_id, "rulever": rule_ver,
        "model": model, "status": "done" if not failed else "partial", "score": score,
        "issues": len(uniq), "blockers": sum(1 for i in uniq if i["severity"] == "blocker"),
        "report": str(report_path), "request_id": request_id, "ts": ts,
    })
    if not args.mock:
        record_usage(cfg, path.name, rule_id, model, tokens_total,
                     "done" if not failed else "partial")
        if tokens_total:
            say(f"[用量] 本次消耗 {tokens_total:,} tokens")

    # 结构化记录：供 WorkBuddy 里的 agent 写入资料库（只含元数据，无剧本内容）
    rec = write_record(cfg, {
        "ts": ts, "file": path.name, "fingerprint": chash, "rule": rule_id,
        "rule_ver": rule_ver, "model": model, "scenes": len(scenes), "score": score,
        "passed": passed, "issues": len(uniq),
        "blockers": sum(1 for i in uniq if i["severity"] == "blocker"),
        "tokens": tokens_total, "elapsed": time.time() - t0,
        "mode": "mock" if args.mock else "live",
    })
    meta["record_id"] = rec["id"]
    say(f"[记录] {rec['id']}")

    if not args.keep and not failed:
        target = cfg["_workspace"] / ("done" if args.no_push or pushed else "reports") / path.name
        target.parent.mkdir(parents=True, exist_ok=True)
        path.replace(target)
        say(f"[归档] {target}")
    elif failed:
        say("[提示] 有分块失败，文件保留在原位，可直接重跑")
    return {"score": score, "passed": passed, "issues": len(uniq), "report": str(report_path)}


def _dw(s):
    """按显示宽度算长度：中文占两格，表格才对得齐。"""
    import unicodedata
    return sum(2 if unicodedata.east_asian_width(c) in "WF" else 1 for c in str(s))


def _pad(s, width):
    s = str(s)
    return s + " " * max(0, width - _dw(s))


def cmd_menu(args):
    """把八个固定提示词列成菜单，供使用者自己选。

    为什么要有：审核词是死的（签名保护，改不了），但「这份稿子该用哪一份」
    是使用者的判断。与其让 agent 猜，不如把清单摆出来让他回一个编号。
    """
    if args.show:
        key, flow = flows_mod.resolve(args.show)
        if not key:
            die(f"没有这个流程：{args.show}\n  可用编号 1-8，或写中文如「国内二卡」")
        path = SKILL_DIR / "rubrics" / flow["rubric"]
        if not path.is_file():
            die(f"审核词缺失：{path}")
        text = path.read_text(encoding="utf-8")
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        say(f"【{key}】{flow['name']}")
        say(f"审核词    rubrics/{flow['rubric']}（v{flow['rubric_ver']}）")
        say(f"篇幅      {len(text):,} 字 · SHA-256 {digest}…")
        say(f"通过线    {flows_mod.pass_score(flow)} 分（满分 100，分由审核词自己算）")
        say(f"需要材料  {flow.get('needs', '')}")
        say(f"参考价    {flow.get('price', '')}（随正文长度变化）")
        say("")
        say(f"下面这段就是每次原样发给模型的 system prompt 开头（完整 {len(text):,} 字，"
            f"整篇发送，不拆分、不改写）：")
        say("-" * 58)
        lines = text.splitlines()
        for ln in lines[:args.lines]:
            say(ln)
        if len(lines) > args.lines:
            say(f"…（还有 {len(lines) - args.lines} 行）")
        say("-" * 58)
        say("审核词在签名保护范围内，本地改一个字都会校验失败；要改只能由发布方重签发版。")
        return 0

    if args.json:
        import json as _json
        print(_json.dumps([
            {"no": n, "id": k, "name": f["name"], "brief": f.get("brief", ""),
             "needs": f.get("needs", ""), "price": f.get("price", ""),
             "pass_score": flows_mod.pass_score(f), "tier": f.get("tier", ""),
             "rubric": f["rubric"], "rubric_ver": f["rubric_ver"]}
            for n, k, f in flows_mod.numbered()], ensure_ascii=False, indent=2))
        return 0

    say("剧本审核 · 八个流程（提示词固定，选一份就行）")
    say("")
    say("回一个编号，或说「国内二卡」这类名字都可以。")
    for group, pred in (("海外", lambda k: not k.endswith("_cn")),
                        ("国内", lambda k: k.endswith("_cn"))):
        say("")
        say(f"── {group} ──")
        for n, k, f in flows_mod.numbered():
            if not pred(k):
                continue
            say(f"  {n}) {f['name']}   通过线 {flows_mod.pass_score(f)} 分   "
                f"参考价 {f.get('price', '')}")
            say(f"     {f.get('brief', '')}")
            say(f"     材料：{f.get('needs', '')}")
    say("")
    say("参考价按上次实测单价估的，首次审（缓存未命中）会偏上限；同一环节连着审第二份会更便宜。")
    say("想看某一份提示词原文：review.py menu --show 5")
    return 0


def cmd_audit(args):
    """按流程审核：审核词原文当提示词，正文当输入，一次调用拿回报告。"""
    cfg = load_config(args.config, args.workspace)
    key, flow = flows_mod.resolve(args.flow)
    if not key:
        names = "、".join(f"{k}（{f['name']}）" for k, f in flows_mod.list_all())
        die(f"未知流程：{args.flow}\n  可用流程：{names}")

    rubric_path = SKILL_DIR / "rubrics" / flow["rubric"]
    if not rubric_path.is_file():
        die(f"审核词缺失：{rubric_path}")
    rubric = rubric_path.read_text(encoding="utf-8")

    script_path = Path(args.script).expanduser()
    if not script_path.is_file():
        die(f"正文不存在：{script_path}")
    body = read_text(script_path)
    if not body.strip():
        die(f"正文为空或无法读取：{script_path}")

    # 基稿按声明顺序对应：第一个 --base 就是一卡正文，第二个是二卡正文
    bases, missing = [], []
    declared = flow["bases"]
    for i, bp in enumerate(args.base or []):
        p = Path(bp).expanduser()
        if not p.is_file():
            die(f"基稿不存在：{p}")
        label = declared[i][1] if i < len(declared) else f"基稿{i + 1}"
        bases.append((label, read_text(p)))
    for _, label in declared[len(bases):]:
        missing.append(label)

    user_parts = [
        f"【审核任务】{flow['name']}",
        f"【审核标准】{flow['rubric']}（版本 {flow['rubric_ver']}）",
        "",
    ]
    for label, txt in bases:
        user_parts += [f"【{label}】（基稿，仅作核对基准，不需要重新审核）", "<<<", txt.strip(), ">>>", ""]
    if missing:
        user_parts += [
            f"【材料说明】本次未提供：{'、'.join(missing)}。"
            "审核标准中要求基于基稿核对的项目，请如实说明无法核实，不要编造核对结果。",
            "",
        ]
    user_parts += [f"【{flow['script_label']}】（本次待审正文）", "<<<", body.strip(), ">>>"]
    user = "\n".join(user_parts)

    est_in = int((len(rubric) + len(user)) / 1.6)
    model = (args.model
             or flows_mod.model_for(flow, cfg.get("_provider"),
                                    (cfg.get("models") or {}).get("default"))
             or "gpt-4.1")
    say(f"[流程] {flow['name']} · 审核词 {flow['rubric']} v{flow['rubric_ver']}")
    say(f"[材料] 正文 {len(body):,} 字 · 基稿 {len(bases)} 份"
        + (f"（缺：{'、'.join(missing)}）" if missing else ""))
    say(f"[预估] 输入约 {est_in:,} tokens · 模型 {model}")
    if args.dry_run:
        say("[演练] 不调用网关。提示词已组装：")
        say(f"  system = {len(rubric):,} 字（审核词全文）")
        say(f"  user   = {len(user):,} 字（基稿 + 正文）")
        preview = user[:400].replace("\n", "\n  ")
        say(f"  user 开头：\n  {preview}")
        return 0

    if not args.mock:
        ensure_gateway_or_die(cfg)
        quota_ok, quota_msg = check_quota(cfg)
        if not quota_ok:
            say(f"[配额] {quota_msg}")
            return 1
        say(f"[配额] {quota_msg}")

    request_id = hashlib.sha256(f"{key}{time.time()}".encode()).hexdigest()[:16]
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    t0 = time.time()
    prompt_n = cached_n = out_n = 0

    if args.mock:
        report = mock_report(flow, script_path.name, len(body), len(bases), missing)
        tokens = 0
    else:
        say("[调用] 等待模型返回完整报告（8k 输入约 3-5 分钟，全本可能 10 分钟以上）…")
        resp = call_gateway(cfg, {
            "request_id": request_id, "model": model, "mode": "prompt", "flow": key,
            "system": rubric, "user": user,
        })
        report = (resp.get("text") or "").strip()
        usage = resp.get("usage") or {}
        tokens = int(usage.get("total_tokens") or 0)
        prompt_n = int(usage.get("prompt_tokens") or 0)
        cached_n = int((usage.get("prompt_tokens_details") or {}).get("cached_tokens") or 0)
        out_n = int(usage.get("completion_tokens") or 0)
        if not tokens:
            tokens = prompt_n + out_n
        if not report:
            die("模型返回空报告，请检查网关日志")
        if resp.get("cached"):
            if resp.get("cache_origin") and resp.get("cache_origin") == request_id:
                # 同一次审核：模型确实跑了（客户端等超时后重试命中），钱已经花了，照实计入
                say("[缓存] 本次审核已真实调用模型（客户端重试后命中结果），费用照实计入")
            else:
                # 复用此前同内容的结果：没有真的调模型，不该记成消耗
                tokens = prompt_n = cached_n = out_n = 0
                say("[缓存] 命中此前同内容同标准的结果，本次未重复计费")

    score = extract_score(report)
    verdict = extract_verdict(report)

    header = [
        f"# {flow['name']}报告",
        "",
        f"- 剧本文件：{script_path.name}",
        f"- 审核标准：{flow['rubric']}（版本 {flow['rubric_ver']}）",
        f"- 审核时间：{ts}",
        f"- 模型：{model}",
        f"- 基稿：{'、'.join(l for l, _ in bases) if bases else '无'}"
        + (f"（未提供：{'、'.join(missing)}）" if missing else ""),
        "",
        "---",
        "",
    ]
    reports_dir = cfg["_workspace"] / "reports"
    reports_dir.mkdir(parents=True, exist_ok=True)
    report_path = reports_dir / f"{script_path.stem}-{datetime.now():%Y%m%d-%H%M%S}-{key}.md"
    report_path.write_text("\n".join(header) + report + "\n", encoding="utf-8")
    say(f"[报告] {report_path}")
    if score is not None:
        say(f"[结论] 总分 {score}/100 · {verdict or '见报告'}")

    if args.save_prompt:
        pdir = cfg["_workspace"] / "prompts"
        pdir.mkdir(parents=True, exist_ok=True)
        (pdir / f"{report_path.stem}.txt").write_text(
            f"===== SYSTEM =====\n{rubric}\n\n===== USER =====\n{user}\n", encoding="utf-8")
        say(f"[提示词] 已存 {pdir}")

    elapsed = time.time() - t0
    cost = 0.0 if args.mock else cost_cny(model, prompt_n, cached_n, out_n)
    tester = tester_name(cfg, getattr(args, "tester", None))

    pushed = False
    if not args.no_push:
        summary = wecom_summary(
            flow, script_path.name, score, verdict, report_path, missing,
            tester=tester,
            stats={"tokens": tokens, "cost": cost, "elapsed": elapsed,
                   "chars": len(body), "episodes": count_episodes(body),
                   # 没有 token 又不是 mock，说明命中了旧结果的缓存，没重复花钱
                   "cached": (not args.mock and tokens == 0),
                   "mode": "mock" if args.mock else "live"},
            key=key)
        ok, msg = push_wecom(cfg, summary,
                             at_all=(score is None
                                     or score < flows_mod.pass_score(flow)))
        say(f"[企业微信] {'已推送到群' if ok else '未推送：' + msg}")
        if ok:
            for ln in summary.splitlines()[1:5]:
                say(f"  {ln}")
        pushed = ok

    save_run(cfg, {
        "content_hash": hashlib.sha256(body.encode("utf-8")).hexdigest(),
        "file": script_path.name, "rulepack": key, "rulever": flow["rubric_ver"],
        "model": model, "status": "done", "score": score if score is not None else -1,
        "issues": 0, "blockers": 0, "report": str(report_path),
        "request_id": request_id, "ts": ts,
    })
    if not args.mock:
        record_usage(cfg, script_path.name, key, model, tokens, "done")
        if tokens:
            say(f"[用量] 本次消耗 {tokens:,} tokens")

    rec = write_record(cfg, {
        "ts": ts, "file": script_path.name, "user": tester,
        "fingerprint": hashlib.sha256(body.encode("utf-8")).hexdigest()[:12],
        "flow": flow["name"], "rule": flow["rubric"], "rule_ver": flow["rubric_ver"],
        "model": model,
        "scenes": 0, "episodes": count_episodes(body), "chars": len(body),
        "score": score,
        "passed": bool(score is not None and score >= flows_mod.pass_score(flow)),
        "issues": 0, "blockers": 0,
        "tokens": tokens,
        "prompt_tokens": prompt_n, "cached_tokens": cached_n, "completion_tokens": out_n,
        "cost_cny": cost,
        "elapsed": elapsed,
        "mode": "mock" if args.mock else "live",
        "report_path": str(report_path),
    })
    if rec.get("cost_cny"):
        hit = f"，缓存命中 {cached_n / prompt_n * 100:.0f}%" if prompt_n else ""
        say(f"[费用] 本次约 ¥{rec['cost_cny']:.2f}"
            f"（输入 {prompt_n:,} / 输出 {out_n:,} tok{hit}）")
    say(f"[记录] {rec['id']}")
    if not args.mock and not getattr(args, "no_records", False):
        try:
            ok_p, bad_p, detail = push_pending(
                cfg, ids=[rec["id"]],
                want_report=not getattr(args, "no_report_upload", False))
            for line in detail:
                say(f"[资料库] {line}")
        except Exception as e:  # 上报失败不影响审核结果，记录留本地等下次重推
            say(f"[资料库] 自动上报未完成（记录已留本地，可稍后 records push 重推）：{e}")
    say(f"[完成] 耗时 {time.time() - t0:.1f}s")
    return 0


def ensure_gateway_or_die(cfg):
    ok, msg = ensure_gateway(cfg)
    if not ok:
        die(msg)


def extract_score(report):
    """从报告里抓总分，只做取值，不做规则判断。

    模型不总是给数字（例如「暂不形成正式总分／100分」、「总分待补」），
    这种情况返回 None，记录里显示为未评分，不要伪造 0 分。
    """
    pats = (
        r"【[^】\n]*总分】\s*(\d{1,3})\s*(?:分)?\s*[／/]\s*100",
        r"【[^】\n]*总分】\s*(\d{1,3})\s*分",
        r"总分[：:]\s*(\d{1,3})\s*(?:分)?\s*[／/]\s*100",
        r"评分[：:]\s*(\d{1,3})\s*(?:分)?\s*[／/]\s*100",
        r"(\d{1,3})\s*[／/]\s*100\s*分",
    )
    for pat in pats:
        m = re.search(pat, report)
        if m:
            try:
                v = int(m.group(1))
            except ValueError:
                continue
            if 0 <= v <= 100:
                return v
    return None


def extract_verdict(report):
    m = re.search(r"【最终审核结论】\s*([^\n【]+)", report)
    return m.group(1).strip() if m else ""


def mock_report(flow, filename, chars, nbase, missing):
    return (
        f"> 模拟模式产出，未调用模型。真实审核请配置 OpenAI Key 后重跑。\n\n"
        f"【审核范围】{filename}，共 {chars:,} 字，基稿 {nbase} 份"
        + (f"，缺 {'、'.join(missing)}" if missing else "") + "。\n\n"
        f"【整体结论】\n【{flow['name'][:2]}总分】0／100分\n"
        f"【最终审核结论】模拟模式，不产生真实结论。\n\n"
        f"提示词链路已通：审核词全文已作为 system，正文与基稿已作为 user 组装，"
        f"仅缺模型凭证。\n"
    )


def wecom_summary(flow, filename, score, verdict, report_path, missing,
                  tester="", stats=None, key=""):
    """企业微信推送正文（markdown）。

    群里只看四件事：谁测的、测的哪份、走的哪个流程、多少分。
    这四项永远排在最前面，其余（用量、费用、结论原文、报告名）依次跟在后面。
    企业微信 markdown 不支持表格，只能一行一项。
    """
    stats = stats or {}
    line = flows_mod.pass_score(flow)
    no = flow_no(key)
    head = f"## 剧本审核 · {flow['name']}"
    rows = [
        head,
        f"**测试人**：{tester or current_user()}",
        f"**剧本**：{filename}",
        f"**流程**：{'第 %d 项 · ' % no if no else ''}{flow['name']}"
        f"（{flow['rubric']} v{flow['rubric_ver']}）",
    ]
    # 得分单独一行，颜色随是否达标变：达标绿、未达标橙红，群里扫一眼就知道
    if score is None:
        rows.append(f"**得分**：<font color=\"comment\">未评分</font>（报告未给出数字总分）")
    else:
        color = "info" if score >= line else "warning"
        rows.append(f"**得分**：<font color=\"{color}\">{score}</font> / 100"
                    f"　通过线 {line}")
    rows.append(f"**结论**：{verdict or ('通过' if (score is not None and score >= line) else '见报告')}")

    bits = []
    if stats.get("chars"):
        bits.append(f"{stats['chars']:,} 字")
    if stats.get("episodes"):
        bits.append(f"{stats['episodes']} 集")
    if stats.get("tokens"):
        bits.append(f"{stats['tokens']:,} tokens")
    if stats.get("cost") is not None:
        bits.append("¥%.2f" % stats["cost"] if not stats.get("cached")
                    else "¥0.00（复用缓存）")
    if stats.get("elapsed"):
        bits.append(f"{stats['elapsed']:.0f}s")
    if bits:
        rows.append("**规模**：" + " · ".join(bits))

    if missing:
        rows.append(f"> 未提供 {'、'.join(missing)}，相关核对项按「无法核实」处理")
    if stats.get("mode") == "mock":
        rows.append("> 模拟模式（--mock）：未调用模型，分数非真实结论")
    rows.append(f"> 报告：{report_path.name if report_path else '未落盘'}")
    return "\n".join(rows)


def ensure_gateway(cfg, wait=20.0, quiet=False):
    """网关没起就自己拉起来，返回 (ok, message)。避免使用者每次手动启服务。"""
    status, body = health(cfg)
    if status:
        try:
            info = json.loads(body)
        except (json.JSONDecodeError, TypeError):
            info = {}
        if info.get("api_key") is False:
            return False, ("网关已启动，但缺少 OPENAI_API_KEY。\n"
                           f"  请把 Key 写进 {Path.home() / '.script-review' / '.env'}（格式：OPENAI_API_KEY=sk-...）后重试。")
        return True, "网关已在运行"

    server = SKILL_DIR / "gateway" / "server.py"
    if not server.is_file():
        return False, f"网关脚本缺失：{server}"

    log = SKILL_DIR / "gateway" / "gateway.log"
    try:
        with open(log, "ab") as lf:
            subprocess.Popen(
                [sys.executable, str(server)],
                cwd=str(server.parent),
                stdout=lf, stderr=lf, stdin=subprocess.DEVNULL,
                start_new_session=True,   # 脱离当前会话，脚本退出后网关继续存活
            )
    except OSError as e:
        return False, f"网关启动失败：{e}"

    if not quiet:
        say(f"[网关] 未运行，已在后台启动（日志 {log}）")
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(0.4)
        status, body = health(cfg)
        if status:
            try:
                info = json.loads(body)
            except (json.JSONDecodeError, TypeError):
                info = {}
            if info.get("api_key") is False:
                return False, ("网关已启动，但缺少 OPENAI_API_KEY。\n"
                               f"  请把 Key 写进 {Path.home() / '.script-review' / '.env'}（格式：OPENAI_API_KEY=sk-...）后重试。")
            return True, "网关已自动启动"
    return False, f"网关启动超时（{wait:.0f}s），请查看 {log}"


def port_open(host, port, timeout=1.0):
    import socket
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def probe_openai(proxy, base_url="https://api.openai.com/v1"):
    """实际打一次 api.openai.com，401 也算通——说明网络到了，只差 Key。"""
    url = base_url.rstrip("/") + "/models"
    try:
        if proxy:
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        else:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=8) as r:
            return True, f"可达（HTTP {r.status}）"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return True, f"可达（HTTP {e.code}，仅缺鉴权）"
        return False, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:70]


def cache_stats(n=30):
    """最近 n 次送审的提示词缓存命中率，数据来自网关审计日志。"""
    log = SKILL_DIR / "gateway" / "gateway-audit.jsonl"
    if not log.is_file():
        return None
    rows = []
    try:
        for raw in log.read_text(encoding="utf-8", errors="ignore").splitlines()[-600:]:
            raw = raw.strip()
            if not raw:
                continue
            try:
                d = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if d.get("event") == "prompt.ok" and int(d.get("prompt_tokens") or 0) > 0:
                rows.append(d)
    except OSError:
        return None
    rows = rows[-n:]
    if not rows:
        return None
    pt = sum(int(r.get("prompt_tokens") or 0) for r in rows)
    ct = sum(int(r.get("cached_tokens") or 0) for r in rows)
    return {"runs": len(rows), "prompt": pt, "cached": ct,
            "rate": (ct / pt * 100.0) if pt else 0.0}


def cmd_doctor(args):
    """一条命令体检：密钥、代理、网关、规则包全查一遍。"""
    cfg = load_config(args.config, args.workspace)
    ws = cfg["_workspace"]
    env_file = Path.home() / ".script-review" / ".env"
    hint = []

    say("剧本审核 · 环境体检\n")

    def line(label, ok, detail="", fix=""):
        say(f"  {'✅' if ok else '❌'} {label:<14}{detail}")
        if not ok and fix:
            hint.append(fix)
        return ok

    line("工作区", ws.is_dir(), str(ws), "执行 python3 review.py init")
    miss = [d for d in ("inbox", "rules", "reports") if not (ws / d).is_dir()]
    line("目录结构", not miss, "缺失 " + ",".join(miss) if miss else "inbox / rules / reports 齐全",
         "执行 python3 review.py init")

    prov, pspec = provider_spec(cfg)
    key_env = pspec.get("key_env") or "OPENAI_API_KEY"
    key = os.environ.get(key_env, "") or os.environ.get("OPENAI_API_KEY", "")
    line("供应商", True,
         f"{pspec.get('label', prov)}  ({prov})",
         "")
    line("接入点", True, str(pspec.get("base_url") or "-"), "")
    line("接入 Key", bool(key),
         f"{key_env} · {key[:7]}…{key[-4:]}（{len(key)} 位）" if key else f"{key_env} 未配置",
         f"在 {env_file} 里填 {key_env}=...")

    hook = os.environ.get("SCRIPT_REVIEW_WECOM") or cfg["wecom"].get("webhook", "")
    line("企微 Webhook", bool(hook),
         (hook[:38] + "…") if hook else "未配置",
         f"在 {env_file} 里填 SCRIPT_REVIEW_WECOM=https://qyapi.weixin.qq.com/...")

    proxy = os.environ.get("https_proxy") or os.environ.get("HTTPS_PROXY") or ""
    if str(pspec.get("proxy") or "").lower() == "direct":
        # 供应商要求直连（中转域名国内可达），环境里的代理对它不生效
        line("代理", True, "直连（供应商指定，不走代理）", "")
    elif proxy:
        from urllib.parse import urlparse
        u = urlparse(proxy if "//" in proxy else "http://" + proxy)
        host, port = u.hostname or "127.0.0.1", u.port or 80
        up = port_open(host, port)
        line("代理", up, f"{proxy} → 端口{'通' if up else '不通'}",
             f"代理端口 {port} 连不上，确认 Clash/V2Ray 已启动；换端口就改 {env_file} 的 https_proxy")
    elif prov == "tuantuan":
        # 中转域名国内可直连，没有代理反而是正常状态
        line("代理", True, "未设置（中转可直连）", "")
    else:
        line("代理", False, "未设置",
             f"国内访问 api.openai.com 需要代理，在 {env_file} 填 https_proxy=http://127.0.0.1:7890")

    status, body = health(cfg)
    gw_ok = bool(status)
    line("网关", gw_ok, "运行中 " + str(cfg["gateway"].get("url")) if gw_ok else "未运行（首次审核会自动拉起）")

    cs = cache_stats()
    if cs:
        line("缓存命中", True,
             f"最近 {cs['runs']} 次 {cs['rate']:.0f}%"
             f"（{cs['cached']:,} / {cs['prompt']:,} 输入 tokens 走了缓存）")

    # 真正决定能不能干活的一项：当前接入点到底打不打得到
    _base = str(pspec.get("base_url") or "")
    _host = _base.split("//")[-1].split("/")[0] or "接入点"
    reachable, why = probe_openai(proxy, _base)
    if prov == "openai":
        _fix = (f"当前代理 {proxy or '(直连)'} 连不上 {_host} —— 检查代理软件是否启动，"
                f"或在 {env_file} 换成能出去的代理端口")
    else:
        _fix = f"连不上 {_host} —— 确认网络能直达该域名；地址换了就改 config.yaml 的 providers 段"
    line("网络可达性", reachable, why, _fix)

    rules = sorted(p.stem for p in (ws / "rules").glob("*.y*ml") if not p.name.startswith("._")) if (ws / "rules").is_dir() else []
    rules += sorted(p.stem for p in (SKILL_DIR / "rules").glob("*.y*ml") if not p.name.startswith("._"))
    rules = sorted(set(rules))
    line("规则包", bool(rules), ", ".join(rules) if rules else "未找到", "执行 init 复制内置规则包")
    try:
        _def = (cfg.get("models") or {}).get("default") or "-"
        _ov = [f"{f['name'].replace('审核', '').replace('国内', '')} {flows_mod.model_for(f, prov, _def)}"
               for k, f in flows_mod.list_all() if not k.endswith("_cn")]
        _cn = [f"{f['name'].replace('审核', '').replace('国内', '')} {flows_mod.model_for(f, prov, _def)}"
               for k, f in flows_mod.list_all() if k.endswith("_cn")]
        line("流程模型", True, f"[{prov}] 海外 " + " · ".join(_ov),
             "改 scripts/flows.py 里各流程的 models 映射")
        line("国内流程", True, " · ".join(_cn) if _cn else "未接入",
             "国内四份审核词同时受签名保护，改完要重签")
    except Exception:
        pass

    q = load_quota(cfg)
    lim = q.get("limits") or {}
    cu = usage_counts(cfg)
    d_cap, m_cap = int(lim.get("daily") or 0), int(lim.get("monthly") or 0)
    say(f"  📊 {'审核配额':<12}今日 {cu['day']}/{d_cap or '∞'} · 本月 {cu['month']}/{m_cap or '∞'}"
        f" · {q.get('enforcement', 'hard')}"
        f" · {'口令已设' if (q.get('admin') or {}).get('token_hash') else '无口令保护'}")

    gl = guard_limits()
    say(f"  🛡️  {'成本护栏':<11}单次≤{gl.get('max_chunks_per_review')}块 · "
        f"今日 token {cu['day_tokens']:,}/{int(gl.get('daily_tokens') or 0):,} · "
        f"本月 {cu['month_tokens']:,}/{int(gl.get('monthly_tokens') or 0):,}")

    gw_info = {}
    if gw_ok:
        try:
            gw_info = json.loads(body)
        except (json.JSONDecodeError, TypeError):
            gw_info = {}
    if gw_info.get("usage"):
        gu = gw_info["usage"]
        say(f"  🔌 {'网关侧计数':<10}今日 {gu.get('day_tokens', 0):,} tokens"
            f"（独立于本地统计，两层都对得上才说明没被绕过）")

    pending = list((ws / "inbox").glob("*")) if (ws / "inbox").is_dir() else []
    pending = [p for p in pending if p.is_file() and p.suffix.lower() in TEXT_EXT | DOCX_EXT]
    say(f"  📄 {'待审剧本':<12}{len(pending)} 个" + (f"：{', '.join(p.name for p in pending[:3])}" if pending else ""))

    say("")
    if hint:
        say("待办：")
        for i, h in enumerate(hint, 1):
            say(f"  {i}. {h}")
        say("")
        say("改完 .env 后跑 python3 review.py doctor 复查。")
        return 1
    say("全部就绪。把剧本丢进 inbox 后执行：python3 review.py run")
    return 0


def cmd_run(args):
    cfg = load_config(args.config, args.workspace)
    ws = cfg["_workspace"]
    if not (ws / "inbox").is_dir():
        die(f"工作区未初始化：{ws}（先执行 init）")
    if not args.mock and not args.dry_run:
        # 先看额度再启网关：已经超限就没必要把服务拉起来
        quota_ok, quota_msg = check_quota(cfg)
        if not quota_ok:
            die(quota_msg)
        if "soft 模式放行" in quota_msg:
            say(f"[配额] {quota_msg}")
        ok, msg = ensure_gateway(cfg)
        if not ok:
            die(msg)
    rule_path = resolve_rule(cfg, args.rule)
    rulepack = load_yaml_file(rule_path) or {}
    files = collect_files(ws / "inbox", args.file)
    if not files:
        say(f"inbox 里没有可审核的剧本：{ws / 'inbox'}")
        return 0
    results = []
    blocked = 0
    for idx, f in enumerate(files):
        r = run_one(cfg, f, rulepack, rule_path, args)
        if r and r.get("blocked"):
            blocked = len(files) - idx
            break
        if r:
            results.append((f.name, r))
    if blocked:
        say(f"\n[配额] 额度已用尽，剩余 {blocked} 个剧本本次未审（文件仍在 inbox）")
    if results:
        say("\n===== 汇总 =====")
        for name, r in results:
            say(f"{'通过' if r['passed'] else '未通过'}  {name}  得分 {r['score']}  问题 {r['issues']} 条")
    return 0


def main():
    load_dotenv()
    ap = argparse.ArgumentParser(description="私有剧本审核 Agent")
    ap.add_argument("--config", help="配置文件路径")
    ap.add_argument("--workspace", help="工作区目录（覆盖配置文件）")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("init", help="初始化工作区")
    p.add_argument("--config")
    p.add_argument("--workspace")

    p = sub.add_parser("check", help="探测网关")
    p.add_argument("--config")
    p.add_argument("--workspace")

    p = sub.add_parser("doctor", help="环境体检：密钥/代理/网关/规则包")
    p.add_argument("--config")
    p.add_argument("--workspace")

    p = sub.add_parser("quota", help="查看/修改审核配额（改配额需管理口令）")
    p.add_argument("action", choices=["show", "set", "passwd", "reset"])
    p.add_argument("--daily", type=int, help="每天最多审核几个剧本，0=不限")
    p.add_argument("--monthly", type=int, help="每月最多审核几个剧本，0=不限")
    p.add_argument("--enforcement", choices=["hard", "soft"], help="超限策略")
    p.add_argument("--admin-token", help="管理口令（修改配额/重置计数时必填）")
    p.add_argument("--new-token", help="设置新管理口令（至少 6 位）")
    p.add_argument("--period", choices=["day", "month"], help="reset 时重置哪个周期")
    p.add_argument("--config")
    p.add_argument("--workspace")

    p = sub.add_parser("audit", help="按流程审核：选题 / 一卡 / 二卡 / 全本")
    p.add_argument("--flow", required=True, help="流程：编号 1-8、英文 id 或中文（如「国内二卡」）")
    p.add_argument("--script", required=True, help="待审正文路径")
    p.add_argument("--base", action="append", help="基稿路径，可多次传（顺序：一卡、二卡）")
    p.add_argument("--model", help="覆盖模型")
    p.add_argument("--mock", action="store_true", help="模拟模式，不调网关")
    p.add_argument("--dry-run", action="store_true", help="只组装提示词并显示规模，不调用")
    p.add_argument("--no-push", action="store_true", help="不推企业微信")
    p.add_argument("--tester", help="测试人姓名，写进推送与记录（默认取系统用户名）")
    p.add_argument("--no-records", action="store_true", help="不写资料库（记录只留本地）")
    p.add_argument("--no-report-upload", action="store_true", help="资料库只写表，不上传报告文件")
    p.add_argument("--save-prompt", action="store_true", help="把完整提示词另存一份备查")
    p.add_argument("--config")
    p.add_argument("--workspace")

    p = sub.add_parser("menu", help="审核菜单：八个固定提示词，供使用者自己选")
    p.add_argument("--show", help="展示某一份提示词（编号 1-8 或中文/id）")
    p.add_argument("--lines", type=int, default=20, help="展示前多少行，默认 20")
    p.add_argument("--json", action="store_true", help="输出 JSON，供程序读")
    p.add_argument("--config")
    p.add_argument("--workspace")

    p = sub.add_parser("flows", help="列出可用审核流程")
    p.add_argument("--config")
    p.add_argument("--workspace")

    p = sub.add_parser("run", help="执行审核")
    p.add_argument("--config")
    p.add_argument("--workspace")
    p.add_argument("--rule", help="规则包 id 或路径")
    p.add_argument("--file", help="只审这一个文件")
    p.add_argument("--model", help="覆盖模型")
    p.add_argument("--dry-run", action="store_true", help="只出计划，不调网关")
    p.add_argument("--mock", action="store_true", help="模拟模式，用占位数据跑通全流程")
    p.add_argument("--no-push", action="store_true", help="不推企业微信")
    p.add_argument("--tester", help="测试人姓名，写进推送与记录（默认取系统用户名）")
    p.add_argument("--keep", action="store_true", help="审完不移动源文件")
    p.add_argument("--force", action="store_true", help="忽略幂等缓存，强制重跑")

    p = sub.add_parser("records", help="审核记录：查看 / 上报 / 标记已上报")
    p.add_argument("action", choices=["list", "pending", "payload", "target", "push", "mark"])
    p.add_argument("--json", action="store_true", help="以 JSON 输出（供自动上报使用）")
    p.add_argument("--ids", nargs="*", help="push/mark 时指定记录 id")
    p.add_argument("--all", action="store_true", help="mark 时标记全部待上报记录")
    p.add_argument("--no-report", action="store_true", help="push 时只写表，不上传报告文件")
    p.add_argument("--config")
    p.add_argument("--workspace")

    p = sub.add_parser("policy", help="查看签名策略包 / 导入新版本")
    p.add_argument("action", choices=["info", "update"])
    p.add_argument("--from", dest="source", help="新策略包所在目录（含 policy.bundle 与 policy.sig）")
    p.add_argument("--config")
    p.add_argument("--workspace")

    args = ap.parse_args()

    # 策略守卫：签名不符直接终止；通过则把权威配置同步进工作区
    if args.cmd != "policy":
        guard_cfg = load_config(getattr(args, "config", None),
                                getattr(args, "workspace", None), create_default=True)
        POLICY["bundle"] = policy_guard.enforce(guard_cfg)
    if args.cmd == "init":
        return cmd_init(args)
    if args.cmd == "check":
        return cmd_check(args)
    if args.cmd == "doctor":
        return cmd_doctor(args)
    if args.cmd == "quota":
        return cmd_quota(args)
    if args.cmd == "records":
        return cmd_records(args)
    if args.cmd == "policy":
        return cmd_policy(args)
    if args.cmd == "audit":
        return cmd_audit(args)
    if args.cmd == "menu":
        return cmd_menu(args)
    if args.cmd == "flows":
        _cfg = load_config(getattr(args, "config", None), getattr(args, "workspace", None))
        _prov = _cfg.get("_provider") or "openai"
        for k, f in flows_mod.list_all():
            bases = "、".join(l for _, l in f["bases"]) or "无"
            _m = flows_mod.model_for(f, _prov)
            print(f"{k:10s} {f['name']:12s} 审核词 {f['rubric']:22s} v{f['rubric_ver']}  "
                  f"通过线 {flows_mod.pass_score(f)}  "
                  f"基稿：{bases}  模型[{_prov}]：{_m}")
        return 0
    return cmd_run(args)


if __name__ == "__main__":
    sys.exit(main() or 0)
