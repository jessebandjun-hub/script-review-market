#!/usr/bin/env python3
"""模型网关 —— 部署在唯一能访问 OpenAI 的机器上（本机）

职责：
  1. 唯一持有 OPENAI_API_KEY 的进程（编排层只持 bearer token）
  2. 通过本机代理（Clash/V2Ray 等）转发请求到 api.openai.com
  3. 限流重试 / JSON 校验 / 结果缓存 / 审计日志

零依赖（仅 Python 标准库）。启动：
    python3 server.py                       # 读同目录 gateway.yaml
    OPENAI_API_KEY=sk-... python3 server.py # 或用环境变量

访问（默认只监听本机，其他机器要用就改 listen 并设 token）：
    curl http://127.0.0.1:8081/healthz
"""

import hashlib
import http.client
import json
import os
import re
import sqlite3
from contextlib import closing
import sys
import threading
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

# Windows 上日志句柄的默认编码是 GBK，中文能过但特殊符号会抛异常，
# 一崩就是整个网关进程没了。降级成替换字符，保住服务。
for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(errors="replace")
    except (AttributeError, ValueError, OSError):
        pass

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "scripts"))
from yamlmini import load_yaml_file  # noqa: E402
from envutil import load_dotenv  # noqa: E402
import netutil  # noqa: E402
import sr_tasks  # noqa: E402
import policy_guard  # noqa: E402


def _guard_proxy(proxy):
    """SOCKS 代理在这里就拦下，别让它变成一行看不懂的 unknown url type。

    urllib 只支持 HTTP(S) 代理。Clash 的 SOCKS 端口填上来，报错发生在
    请求那一刻，信息是 "unknown url type: socks5"，看起来像配置格式写错，
    实际是根本不支持 —— 得把这一步提前，并说清楚该改成哪个端口。
    """
    if netutil.is_socks(proxy):
        print(f"[FATAL] 代理配的是 SOCKS 协议：{netutil.mask(proxy)}", file=sys.stderr)
        print("        Python 标准库只支持 HTTP 代理，SOCKS5 会直接报 unknown url type。", file=sys.stderr)
        print("        Clash 一般同时开 HTTP 端口，把 gateway.yaml 改成：", file=sys.stderr)
        print("        proxy: http://127.0.0.1:7890", file=sys.stderr)
        sys.exit(2)
    return proxy

load_dotenv()  # 密钥统一从 ~/.script-review/.env 读

CONFIG_PATH = HERE / "gateway.yaml"
AUDIT_LOG = HERE / "gateway-audit.jsonl"
CACHE_DB = HERE / "gateway-cache.db"
USAGE_FILE = HERE / "gateway-usage.json"
MAX_CHUNK_CHARS = 20000
# 整篇送审模式下正文可能很长（全本 8 万字以上），单独设上限
MAX_PROMPT_CHARS = 600000

VALID_SEVERITY = {"blocker", "major", "minor"}
RETRY_STATUS = {429, 500, 502, 503, 504}

# 内置供应商：不写配置也能用。providers 段可覆盖或新增。
# 中转（团团AI）是 OpenAI 兼容接口，域名在国内可直连，不需要代理。
DEFAULT_PROVIDERS = {
    "deepseek": {
        "label": "DeepSeek 官方",
        "base_url": "https://api.deepseek.com/v1",
        "key_env": "DEEPSEEK_API_KEY",
        "proxy": "direct",
    },
    "openai": {
        "label": "OpenAI 官方",
        "base_url": "https://api.openai.com/v1",
        "key_env": "OPENAI_API_KEY",
    },
    "tuantuan": {
        "label": "团团AI 中转",
        "base_url": "https://tuantuan-ai.app/v1",
        "key_env": "TUANTUAN_API_KEY",
        "proxy": "direct",
    },
}

# 400 报错里出现这些字样，说明是「参数不被支持」，值得降级重试而不是直接失败
_CACHE_PARAM_HINTS = ("prompt_cache", "unknown_parameter", "unsupported_parameter",
                      "unrecognized", "unknown field", "extra fields", "additional properties")
_EXTRA_FIELD_HINTS = ("unknown_parameter", "unrecognized request argument", "unknown field",
                      "extra fields not permitted", "additional properties")


def load_settings():
    cfg = {}
    if CONFIG_PATH.is_file():
        cfg = load_yaml_file(CONFIG_PATH) or {}
    cfg.setdefault("listen_host", "127.0.0.1")
    cfg.setdefault("listen_port", 8081)
    cfg.setdefault("openai_base_url", "https://api.openai.com/v1")
    cfg.setdefault("model", "gpt-4.1")
    cfg.setdefault("timeout", 120)
    cfg.setdefault("retries", 3)
    cfg.setdefault("max_output_tokens", 8000)
    cfg.setdefault("deepseek_max_output_tokens", 64000)
    cfg.setdefault("prompt_cache_retention", "24h")
    cfg.setdefault("cache_ttl_days", 7)
    _env_ttl = os.environ.get("SR_CACHE_TTL_DAYS", "").strip()
    if _env_ttl:
        try:
            cfg["cache_ttl_days"] = float(_env_ttl)
        except ValueError:
            pass
    # v2.2.7：超时从一个数拆成四层，因为一个数判不了三种故障。
    #   连接建不起来（网络/代理/key）——20 秒就该失败
    #   长稿可能延迟到生成结束才返回首字，等待 600 秒
    #   正在吐字但突然断了（上游掐连接）——60 秒没有新数据就认了
    #   全程总时长——1800 秒，防上游无限续写挂住进程
    # 留 timeout 是给老配置/旧客户端兜底，具体值由上面四层取代。
    cfg.setdefault("connect_timeout", 20)
    cfg.setdefault("first_token_timeout", 600)
    cfg.setdefault("idle_timeout", 150)
    cfg.setdefault("total_timeout", 1800)
    # 给客户端发 SSE 心跳的间隔（秒）。心跳本身就是「还在干活」的证据，
    # 客户端靠它判断连接是否活着，不再靠等满一整个超时。
    cfg.setdefault("heartbeat_interval", 5)
    # 温度：默认 1。官方推理型模型（gpt-5 / o 系）只接受默认值，
    # 传 0.2 会直接 400 unsupported_value；中转则两种都认。
    # 想更稳可以写 0；写 default / off 则完全不下发该字段。
    if cfg.get("temperature") in (None, ""):
        cfg["temperature"] = os.environ.get("SR_TEMPERATURE", 1)
    # 代理：direct = 强制直连；env / system / auto / 留空 = 按
    # 「配置 > 环境变量 > 系统代理」逐级找；写具体地址则固定走它。
    #
    # 这里特意不把 env 当成"只看环境变量"：从访达或程序坞启动时，
    # 进程继承的是 launchd 的环境，终端里 export 的 HTTPS_PROXY 根本不在，
    # 只认环境变量就会判定"没有代理"，然后直连 api.openai.com 一路超时。
    raw_proxy = str(cfg.get("proxy") or "").strip()
    auto_proxy = netutil.is_auto(raw_proxy)
    _p, _src = netutil.resolve(raw_proxy)
    cfg["proxy"] = _guard_proxy(_p)
    cfg["_proxy_src"] = _src
    cfg["_token"] = os.environ.get("SCRIPT_REVIEW_TOKEN") or cfg.get("token") or ""

    # ---------------- 供应商（官方 / 中转） ----------------
    # 切换方式：.env 里写 SR_PROVIDER=tuantuan，或 gateway.yaml 里写 provider: tuantuan
    providers = {k: dict(v) for k, v in DEFAULT_PROVIDERS.items()}
    for name, spec in (cfg.get("providers") or {}).items():
        if isinstance(spec, dict):
            merged = providers.get(str(name)) or {}
            merged.update({k: v for k, v in spec.items() if v is not None})
            providers[str(name)] = merged
    cfg["providers"] = providers

    provider = (os.environ.get("SR_PROVIDER") or cfg.get("provider") or "openai")
    provider = str(provider).strip().lower()
    if provider not in providers:
        provider = "openai"
    cfg["provider"] = provider
    spec = providers[provider]

    # 接入点：环境变量 > 供应商定义 > 老字段 openai_base_url
    base_url = spec.get("base_url") or cfg.get("openai_base_url") or DEFAULT_PROVIDERS["openai"]["base_url"]
    if os.environ.get("OPENAI_BASE_URL"):
        base_url = os.environ["OPENAI_BASE_URL"]
    cfg["openai_base_url"] = str(base_url).rstrip("/")

    # 密钥：先按供应商指定的变量名找；非 DeepSeek 才退回 OPENAI_API_KEY，避免拿错钱包
    key = ""
    key_env = spec.get("key_env")
    if key_env:
        key = os.environ.get(key_env) or ""
    if not key and provider != "deepseek":
        key = os.environ.get("OPENAI_API_KEY") or spec.get("api_key") or cfg.get("openai_api_key") or ""
    elif not key:
        key = spec.get("api_key") or ""
    cfg["_api_key"] = key

    # 代理：供应商可以单独指定，覆盖全局设置。
    # 典型用法是给中转站写 proxy: direct（域名国内可达，绕代理反而慢或失败），
    # 而官方 api.openai.com 沿用全局的翻墙代理 —— 两者切换时自动跟着切。
    spec_proxy = str(spec.get("proxy") or "").strip()
    if spec_proxy:
        _p, _src = netutil.resolve(spec_proxy)
        cfg["proxy"] = _guard_proxy(_p)
        # 供应商名属底层信息，默认不写进来源文案（发布方 SR_SHOW_MODEL=1 时才带）
        cfg["_proxy_src"] = (f"{_src}·供应商 {provider}"
                             if os.environ.get("SR_SHOW_MODEL", "").strip().lower()
                             in ("1", "true", "yes", "on") else _src)
    cfg["label"] = spec.get("label") or provider

    # 到这里目标地址才确定，所以「挑哪个代理」放到最后做。
    # 只在放权模式（没写死地址）且机器上存在多个代理来源时才实测择优 ——
    # 常见情况是 Clash 的系统代理和某个工具的环境变量端口并存，其中一个不通。
    # 按固定优先级瞎猜会挑中坏的那个，症状是「配置没动，突然全部超时」。
    if auto_proxy and not spec_proxy and len(netutil.candidates()) > 1:
        _p, _src = netutil.choose(cfg["openai_base_url"] + "/models", timeout=2.5)
        cfg["proxy"] = _guard_proxy(_p)
        cfg["_proxy_src"] = _src

    # 兜底模型按供应商切换：DeepSeek 未显式指定模型时不沿用 OpenAI 型号
    if provider == "deepseek" and str(cfg.get("model") or "") in ("", "gpt-4.1", "gpt-6.1-terra"):
        cfg["model"] = "deepseek-v4-pro"
    if os.environ.get("OPENAI_MODEL"):
        cfg["model"] = os.environ["OPENAI_MODEL"]
    return cfg


SETTINGS = load_settings()
_opener_lock = threading.Lock()
_OPENER = None


def temperature_value():
    """返回要下发的 temperature；None 表示不带这个字段。

    default / off / none 一律理解为「交给服务端默认值」——官方推理型模型
    只认默认的 1，带字段反而报 400，这时不下发最稳。
    """
    raw = SETTINGS.get("temperature")
    if raw is None or str(raw).strip() == "":
        return 1.0
    s = str(raw).strip().lower()
    if s in ("default", "off", "none", "omit", "auto"):
        return None
    try:
        return float(s)
    except (TypeError, ValueError):
        return 1.0


def get_opener():
    """带代理的 opener；代理为空则直连。缓存一个实例供所有线程复用。"""
    global _OPENER
    with _opener_lock:
        if _OPENER is None:
            proxy = SETTINGS.get("proxy")
            if proxy:
                handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
                _OPENER = urllib.request.build_opener(handler)
            else:
                # 直连时必须显式清空代理：build_opener() 默认会读环境里的
                # http_proxy/https_proxy，代理软件一关就变成「连不上中转」
                _OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return _OPENER


def audit(record):
    record["ts"] = datetime.now().isoformat(timespec="seconds")
    with open(AUDIT_LOG, "a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


# ---------------------------------------------------------------- 成本熔断
# 网关是唯一能碰到 OpenAI 的进程，所以限额也在这里再卡一道：
# 就算上层 review.py 的配额检查被改掉，token 烧到上限这里照样拒绝转发。

_LIMIT_CACHE = {"mtime": 0.0, "limits": {}}
_usage_lock = threading.Lock()


def current_guard_limits():
    """从签名策略包读护栏阈值；包更新后自动重载（按 mtime 判断）。"""
    bundle_path = HERE.parent / "policy" / "policy.bundle"
    try:
        mtime = bundle_path.stat().st_mtime
    except OSError:
        return {}
    if mtime == _LIMIT_CACHE["mtime"]:
        return _LIMIT_CACHE["limits"]
    limits = {}
    try:
        state, bundle, _ = policy_guard.load_and_verify(HERE.parent)
        if state == "ok":
            limits = (bundle.get("policy") or {}).get("guard") or {}
    except Exception:  # noqa: BLE001
        limits = {}
    _LIMIT_CACHE["mtime"] = mtime
    _LIMIT_CACHE["limits"] = limits
    return limits


def usage_snapshot():
    """读当日/当月累计 token，跨天跨月自动归零。"""
    today, month = date.today().isoformat(), date.today().isoformat()[:7]
    try:
        d = json.loads(USAGE_FILE.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        d = {}
    if d.get("day") != today:
        d.update({"day": today, "day_tokens": 0})
    if d.get("month") != month:
        d.update({"month": month, "month_tokens": 0})
    d.setdefault("day_tokens", 0)
    d.setdefault("month_tokens", 0)
    return d


def usage_add(tokens):
    if not tokens:
        return
    with _usage_lock:
        d = usage_snapshot()
        d["day_tokens"] += int(tokens)
        d["month_tokens"] += int(tokens)
        try:
            USAGE_FILE.write_text(json.dumps(d, ensure_ascii=False), encoding="utf-8")
        except OSError:
            pass


def over_budget():
    """返回 (是否超限, 说明)。"""
    limits = current_guard_limits()
    day_cap = int(limits.get("daily_tokens") or 0)
    mon_cap = int(limits.get("monthly_tokens") or 0)
    if not day_cap and not mon_cap:
        return False, ""
    u = usage_snapshot()
    if day_cap and u["day_tokens"] >= day_cap:
        return True, f"今日 token 已用 {u['day_tokens']:,}/{day_cap:,}"
    if mon_cap and u["month_tokens"] >= mon_cap:
        return True, f"本月 token 已用 {u['month_tokens']:,}/{mon_cap:,}"
    return False, ""


_cache_lock = threading.Lock()


# 同内容并发/重试合并：客户端超时重试时，不要让第二个请求再打一次上游（否则重复计费）
_INFLIGHT = {}
_INFLIGHT_LOCK = threading.Lock()
_UNCERTAIN = {}


def _mark_uncertain(key):
    with _INFLIGHT_LOCK:
        now = time.monotonic()
        for old in list(_UNCERTAIN):
            if _UNCERTAIN[old] <= now:
                del _UNCERTAIN[old]
        _UNCERTAIN[key] = now + float(SETTINGS.get("first_token_timeout", 600))


def _pending_charge(key):
    return _UNCERTAIN.get(key, 0) > time.monotonic()


def cache_key(payload):
    if payload.get("mode") == "prompt":
        raw = json.dumps([payload.get("model"), payload.get("system"), payload.get("user")],
                         ensure_ascii=False)
        return hashlib.sha256(raw.encode("utf-8")).hexdigest()
    dims = payload.get("dimensions") or []
    dim_sig = json.dumps(
        [[d.get("key"), (d.get("prompt") or "").strip()] for d in dims],
        ensure_ascii=False, sort_keys=True)
    raw = json.dumps([
        payload.get("model"), (payload.get("rulepack") or {}).get("id"),
        (payload.get("rulepack") or {}).get("version"),
        (payload.get("chunk") or {}).get("scene_no"),
        (payload.get("chunk") or {}).get("text"), dim_sig,
    ], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def cache_prefix_key(payload):
    """给「前缀相同」的请求打同一个 key，提升 OpenAI 侧提示词缓存命中率。

    v2.4.16：key 由 model + flow@轮次 + 词集版本 + 静态前缀指纹组成。
    静态指纹由 review.py 按「审核词全文 + 关卡附录」算好传进来，不含随正文
    变化的 length_facts / material_rule / coverage_rule / format_rule 四段，
    也不含 recheck_doc（轮次由 recheck 字段单独区分）。这样同一流程的请求
    稳定路由到同一台上游机器，缓存能持续被访问。换词集或换模型 key 自动变。

    shared-v1 的轮次信息位于正文之后，可共用路由。旧布局仍按轮次分开。
    老调用方（没传 cache_sig）回退到整段 system 哈希，行为与旧版逐字一致。
    """
    model = str(payload.get("model") or SETTINGS.get("model") or "")
    if payload.get("mode") == "prompt":
        flow = str(payload.get("flow") or "prompt")
        round_bit = "2" if payload.get("recheck") else "1"
        tag = f"{flow}@s1" if payload.get("cache_layout") == "shared-v1" else f"{flow}@{round_bit}"
        ver = str(payload.get("rubric_ver") or "").strip()
        sig = str(payload.get("cache_sig") or "").strip()
        if not sig:
            # 回退：老调用方不带新字段，连 key 格式一起保持旧样，逐字不变。
            old_sig = hashlib.sha256(
                (payload.get("system") or "").encode("utf-8")).hexdigest()[:12]
            return f"sr|{model}|{flow}|{old_sig}"[:64]
    else:
        # 维度/map 模式不走审核词缓存，key 格式保持原样，避免无谓漂移。
        rp = payload.get("rulepack") or {}
        tag = f"{rp.get('id') or 'rule'}-v{rp.get('version') or '0'}"
        return f"sr|{model}|{tag}|"[:64]
    return f"sr|{model}|{tag}|rv{ver}|{sig}"[:64]


def _default_ttl_days():
    try:
        return float(SETTINGS.get("cache_ttl_days", 7))
    except (TypeError, ValueError):
        return 7.0


def _parse_iso_dt(s):
    raw = str(s or "").strip()
    if not raw or raw == "never":
        return None
    try:
        return datetime.fromisoformat(raw.replace(" ", "T"))
    except ValueError:
        return None


def _ensure_cache_table(conn):
    """建表并幂等迁移老库：补齐 ver / rubric_ver / expires_at 三列。"""
    conn.execute(
        "CREATE TABLE IF NOT EXISTS cache("
        "k TEXT PRIMARY KEY, v TEXT, ts TEXT, "
        "ver TEXT DEFAULT '', rubric_ver TEXT DEFAULT '', expires_at TEXT DEFAULT '')"
    )
    cols = {r[1] for r in conn.execute("PRAGMA table_info(cache)").fetchall()}
    for col in ("ver", "rubric_ver", "expires_at"):
        if col not in cols:
            conn.execute(f"ALTER TABLE cache ADD COLUMN {col} TEXT DEFAULT ''")


def cache_get(key, expect_ver="", expect_rubric_ver="", now=None, ttl_days=None):
    """返回 (结果, 是否命中, 该结果的写入时间)。

    第三个返回值是 v2.0.7 加的：命中缓存时上层要如实告诉使用者「这份报告是几点的
    结果」，而不是把当前时间写进报告头——以前复用了上午的结果，报告上却印着下午
    的时间，看起来像刚跑过。
    v2.4.19：补齐 TTL 过期与版本列（policy ver / rubric_ver）匹配，老库自动迁列。
    """
    ttl = _default_ttl_days() if ttl_days is None else float(ttl_days)
    _now = now if now is not None else datetime.now()
    with _cache_lock, closing(sqlite3.connect(CACHE_DB)) as conn, conn:
        _ensure_cache_table(conn)
        row = conn.execute(
            "SELECT v, ts, ver, rubric_ver, expires_at FROM cache WHERE k=?", (key,)
        ).fetchone()
        if not row:
            return None, False, ""
        val_s, ts_s, row_ver, row_rver, exp_s = row
        if not (ttl_days is not None and ttl <= 0) and str(exp_s or "").strip() != "never":
            exp = _parse_iso_dt(exp_s)
            if exp is None and ttl > 0:
                ts_dt = _parse_iso_dt(ts_s)
                if ts_dt is not None:
                    exp = ts_dt + timedelta(days=ttl)
            if exp is not None and _now > exp:
                conn.execute("DELETE FROM cache WHERE k=?", (key,))
                return None, False, ""
    exp_v = str(expect_ver or "").strip()
    exp_rv = str(expect_rubric_ver or "").strip()
    if exp_v and str(row_ver or "").strip() != exp_v:
        return None, False, ""
    if exp_rv and str(row_rver or "").strip() != exp_rv:
        return None, False, ""
    try:
        return json.loads(val_s), True, str(ts_s or "")
    except json.JSONDecodeError:
        return None, False, ""


def _report_has_score_section(text):
    """最粗的结构预检：报告里得有「二、整体(审核)?结论」标题（井号可有可无），
    或 200 集新格式的「评分汇总／本轮总分」＋结论块。
    缺了就是坏报告，不进缓存，让同稿重跑有机会重新生成一份。
    """
    s = str(text or "")
    if re.search(r"^\s*#{0,4}\s*二\s*、\s*整体(?:审核)?结论", s, re.M):
        return True
    if re.search(r"评分汇总|本轮总分", s) and (
        re.search(r"报告结论|关卡状态", s)
        or re.search(r"^\s*#{0,4}\s*一\s*、\s*整体(?:审核)?结论", s, re.M)
    ):
        return True
    return False


def cache_delete(key):
    with _cache_lock, closing(sqlite3.connect(CACHE_DB)) as conn, conn:
        _ensure_cache_table(conn)
        conn.execute("DELETE FROM cache WHERE k=?", (key,))


def cache_put(key, value, ver="", rubric_ver="", ttl_days=None):
    _now = datetime.now()
    ts_s = _now.isoformat(timespec="seconds")
    ttl = _default_ttl_days() if ttl_days is None else float(ttl_days)
    exp_s = (_now + timedelta(days=ttl)).isoformat(timespec="seconds") if ttl > 0 else "never"
    with _cache_lock, closing(sqlite3.connect(CACHE_DB)) as conn, conn:
        _ensure_cache_table(conn)
        conn.execute(
            "DELETE FROM cache WHERE expires_at != '' AND expires_at != 'never' AND expires_at < ?",
            (ts_s,),
        )
        conn.execute(
            "INSERT OR REPLACE INTO cache(k, v, ts, ver, rubric_ver, expires_at) VALUES(?,?,?,?,?,?)",
            (key, json.dumps(value, ensure_ascii=False), ts_s,
             str(ver or ""), str(rubric_ver or ""), exp_s),
        )


def build_messages(payload):
    if payload.get("mode") == "prompt":
        # 审核词原文当 system，材料当 user，不做任何拆解
        return [
            {"role": "system", "content": payload.get("system") or ""},
            {"role": "user", "content": payload.get("user") or ""},
        ]
    dims = payload.get("dimensions") or []
    chunk = payload.get("chunk") or {}
    dim_text = "\n".join(
        f"- 维度「{d.get('key')}」（权重 {d.get('weight', 1)}）：{(d.get('prompt') or '').strip()}"
        for d in dims) or "- 维度「通用」：检查明显的内容问题。"

    system = (
        "你是专业剧本审核员。逐条对照审核维度检查给定场次，"
        "只输出 JSON，结构为：\n"
        '{"issues": [{"dim": "维度名", "severity": "blocker|major|minor", '
        '"quote": "问题原文（逐字摘录，30字内）", "advice": "具体修改建议"}]}\n'
        "要求：quote 必须是剧本原文的逐字摘录；没有问题就返回 {\"issues\": []}；"
        "不要为了凑数而报告存疑的问题；severity 判定：blocker=上线即事故，"
        "major=需修改后复审，minor=建议优化。"
    )
    user = (
        f"审核任务 request_id={payload.get('request_id', '-')}\n"
        f"规则包：{(payload.get('rulepack') or {}).get('id', '-')} "
        f"v{(payload.get('rulepack') or {}).get('version', '-')}\n\n"
        f"【审核维度】\n{dim_text}\n\n"
        f"【场次】第 {chunk.get('scene_no', '?')} 场「{chunk.get('title', '')}」"
        f"（第 {chunk.get('part', 1)}/{chunk.get('parts', 1)} 部分）"
        f"角色：{'、'.join(chunk.get('roles') or []) or '未识别'}\n\n"
        f"【剧本正文】\n{chunk.get('text', '')}"
    )
    return [
        {"role": "system", "content": system},
        {"role": "user", "content": user},
    ]


class UpstreamTimeout(RuntimeError):
    """上游超时/断流。带「卡在哪一层」和已经收到的正文。

    phase：connect（连不上）/ first_token（排队，一个 token 都没吐）/
           streaming（正在吐但断了）/ total（整体超时）。
    partial：上游写到一半才断时，这几千字比一片空白有用得多——至少能看出
             它走到哪一段，也给了「救回大半」的可能。
    """

    def __init__(self, phase, detail, partial="", elapsed=0.0):
        super().__init__(detail)
        self.phase = phase
        self.detail = detail
        self.partial = partial or ""
        self.elapsed = elapsed


def _resp_socket(resp):
    """取出底层 socket，用于首字之后把超时从「首字」换成「空闲」。

    标准库没有公开接口，只能顺着 fp/raw/_sock 摸下去。摸不到就返回 None，
    调用方保持原超时值——退化一点，但判定依然是对的。
    """
    for expr in ("fp.raw._sock", "fp.fp.raw._sock", "fp.raw", "fp"):
        obj = resp
        try:
            for part in expr.split("."):
                obj = getattr(obj, part)
        except AttributeError:
            continue
        if hasattr(obj, "settimeout"):
            return obj
    return None


class Heartbeat:
    """给客户端发 SSE 心跳：节流写入，客户端断开不拖垮上游。

    整套改造的核心就在这个类：客户端每读到一行就重置 socket 读超时，
    所以只要这里还在吐，客户端就不会判超时；反过来 60 秒没动静，
    客户端立刻就知道卡住了。判据从「多久没等到完整响应」变成
    「多久没收到任何字节」——上游慢 3 倍、5 倍都不再误杀。

    泵线程（start_pump）管的是另一段时间：上游还没吐第一个字的时候，
    网关自己没有 chunk 可报，但客户端同样在等，同样会超时。
    """

    def __init__(self, wfile, interval=5.0):
        self.wfile = wfile
        self.interval = max(1.0, float(interval))
        self.started = time.time()
        self.last = 0.0
        self.closed = False
        self.done = False
        self.chars = 0
        self.note = ""
        self.sent = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()

    def _write(self, text):
        if self.closed:
            return False
        with self._lock:
            try:
                self.wfile.write(text.encode("utf-8"))
                self.wfile.flush()
                self.sent += 1
                return True
            except (BrokenPipeError, ConnectionResetError, OSError):
                # 客户端已经走了（关窗、Ctrl+C、超时放弃）。这不影响上游那次调用，
                # 结果该写缓存照写——下次同样的稿子还能秒命中，钱没白花。
                self.closed = True
                return False

    def tick(self, chars=0, note="", force=False):
        """距上次心跳不足 interval 就不发，避免每个 chunk 都写一次。"""
        now = time.time()
        if not force and now - self.last < self.interval:
            return
        self.last = now
        if chars:
            self.chars = int(chars)
        if note:
            self.note = note
        info = {"elapsed": round(now - self.started, 1)}
        if self.chars:
            info["chars"] = self.chars
        if self.note:
            info["note"] = self.note
        self._write(": " + json.dumps(info, ensure_ascii=False) + "\n\n")

    def start_pump(self):
        """后台按固定节奏发心跳，专治「上游还没吐字」那段静默期。

        没有它，网关在等上游响应头（最长 600 秒）时一个字节都不发，
        客户端那 180 秒的判死线就悬了；有了它，这段等待也是可见的。
        """
        def _pump():
            while not self.done and not self.closed:
                if self._stop.wait(self.interval):
                    break
                # 有字了就说「生成中」，还没有就说「等待上游」，别让使用者
                # 一直看到「已受理」却不知道到底在排队还是在写
                self.tick(force=True, note="生成中" if self.chars else "等待上游首字")
        self._stop = threading.Event()
        threading.Thread(target=_pump, daemon=True).start()

    def result(self, obj):
        self.done = True
        self._stop.set()
        self._write("data: " + json.dumps(obj, ensure_ascii=False) + "\n\n")
        self._write("data: [DONE]\n\n")

    def error(self, message, partial="", phase="", code=502):
        self.done = True
        self._stop.set()
        obj = {"error": message, "http_status": code}
        if phase:
            obj["phase"] = phase
        if partial:
            obj["partial"] = partial
        self._write("event: error\n"
                    "data: " + json.dumps(obj, ensure_ascii=False) + "\n\n")
        self._write("data: [DONE]\n\n")


def _read_completion(resp, started, idle_t, total_t, on_progress=None):
    """读完一次响应，返回 (正文, usage)。

    上游走 SSE 就逐块解析；万一它忽略 stream 直接回整个 JSON，也照样读得动。
    超时按「卡在哪一层」归类后抛 UpstreamTimeout，并把已收到的正文带上。
    """
    ctype = (resp.headers.get("Content-Type") or "").lower()
    if "event-stream" not in ctype:
        # 上游没按流式回（不认 stream 但也没报错）：整体读，超时就是真卡死
        data = json.loads(resp.read().decode("utf-8"))
        content = ((data.get("choices") or [{}])[0].get("message") or {}).get("content") or ""
        return content, data.get("usage") or {}

    sock = _resp_socket(resp)
    buf = ""
    usage = {}
    saw_first = False
    try:
        for raw in resp:
            now = time.time()
            if now - started > total_t:
                raise UpstreamTimeout("total",
                                      f"生成总时长超过 {total_t:g} 秒（已生成 {len(buf)} 字）",
                                      buf, now - started)
            line = raw.decode("utf-8", "ignore").strip()
            if not line or line.startswith(":") or not line.startswith("data:"):
                continue
            data_s = line[5:].strip()
            if data_s == "[DONE]":
                break
            try:
                chunk = json.loads(data_s)
            except json.JSONDecodeError:
                continue
            if chunk.get("usage"):
                usage = chunk["usage"]
            delta = (chunk.get("choices") or [{}])[0].get("delta") or {}
            piece = delta.get("content")
            if not piece:
                # DeepSeek 思考模型先吐 reasoning_content（不进正式报告正文）：
                # 它证明上游已经在出字，把超时从「等首字」切到「等下一个字」。
                if delta.get("reasoning_content") and not saw_first:
                    saw_first = True
                    if sock is not None:
                        try:
                            sock.settimeout(idle_t)
                        except OSError:
                            pass
                continue
            if not saw_first:
                saw_first = True
                # 首字到了，把「等首字」的超时换成「等下一个字」的超时。
                # 前者要松（排队是常态），后者要紧（正在吐字还断 60 秒就是真断了）。
                if sock is not None:
                    try:
                        sock.settimeout(idle_t)
                    except OSError:
                        pass
            buf += piece
            if on_progress:
                on_progress(len(buf), now - started)
    except UpstreamTimeout:
        raise
    except TimeoutError as e:
        if saw_first:
            raise UpstreamTimeout(
                "streaming",
                f"生成中断：{idle_t:g} 秒没有新数据（已生成 {len(buf)} 字）",
                buf, time.time() - started) from e
        raise UpstreamTimeout(
            "first_token",
            f"等首字超过 {SETTINGS.get('first_token_timeout', 600)} 秒（上游可能在排队）",
            buf, time.time() - started) from e
    except (urllib.error.URLError, ConnectionError, http.client.HTTPException) as e:
        # 上游中途掐断：以前非流式下这一下就整次报废，现在至少把已收到的留下
        if saw_first and buf:
            raise UpstreamTimeout(
                "streaming",
                f"上游中途断开（已生成 {len(buf)} 字）：{type(e).__name__}",
                buf, time.time() - started) from e
        raise
    return buf, usage


def _fetch_completion(req, started, on_progress=None):
    """发一次请求并读完。连接阶段的失败归到 connect，读阶段归到具体层。"""
    first_t = getattr(req, "first_wait", float(SETTINGS.get("first_token_timeout", 600)))
    idle_t = float(SETTINGS.get("idle_timeout", 150))
    total_t = float(SETTINGS.get("total_timeout", 1800))
    try:
        resp = get_opener().open(req, timeout=first_t)
    except urllib.error.HTTPError:
        # HTTPError 是 URLError 子类：不在此处吞成「连不上上游」，交回 call_openai 走 400 降级或 401/403 快速报错。
        raise
    except (urllib.error.URLError, TimeoutError, OSError) as e:
        # 超时和「连不上」是两件事：前者多半是上游排队还没轮到我们，
        # 后者是网络/代理/密钥的问题。混成一个 phase 就没法归因了。
        _msg = str(e).lower()
        queued = isinstance(e, TimeoutError) or "timed out" in _msg or "timeout" in _msg
        raise UpstreamTimeout(
            "first_token" if queued else "connect",
            (f"等响应头超过 {first_t:g} 秒（上游可能在排队）" if queued else
             f"连不上上游：{type(e).__name__}: {e}"),
            "", time.time() - started) from e
    with resp:
        return _read_completion(resp, started, idle_t, total_t, on_progress)


def call_openai(payload, on_progress=None):
    """调用 Chat Completions（SSE 流式），含重试。

    mode=prompt：返回 (报告文本, usage)
    其他：返回 (issues, usage)

    v2.2.7 起改流式：以前一次性等完整 JSON，生成期间 socket 一个字节都没有，
    只能用「总时长」一刀切（900 秒），而上游实测会慢 3—4 倍（24 字/秒 vs
    67—82 字/秒），慢到 900 秒以上就必挂，且和真卡死完全无法区分。
    现在每个 chunk 都是一次「还活着」的证据，四层超时各管一种故障。
    """
    key = SETTINGS["_api_key"]
    if not key:
        raise RuntimeError("OPENAI_API_KEY 未设置（环境变量或 gateway.yaml）")

    is_prompt = payload.get("mode") == "prompt"
    _t = temperature_value()
    req_body = {
        "model": payload.get("model") or SETTINGS["model"],
        "messages": build_messages(payload),
        # 流式：不是为了逐字显示，是为了让「还在生成」有可观测的证据。
        # 上游不认 stream 会返回 400，下面有降级分支退回非流式。
        "stream": True,
        "stream_options": {"include_usage": True},
    }
    if _t is not None:
        req_body["temperature"] = _t
    if is_prompt:
        # 报告较长，留足输出空间；DeepSeek 思考链也占输出额度，单独给足上限防截断
        _max_out = int(SETTINGS.get("max_output_tokens", 8000))
        if str(req_body.get("model") or "").lower().startswith("deepseek"):
            _max_out = max(_max_out, int(SETTINGS.get("deepseek_max_output_tokens", 64000)))
        req_body["max_tokens"] = _max_out
    else:
        req_body["response_format"] = {"type": "json_object"}

    # 提示词缓存：稳定 key 让同前缀请求尽量路由到同一台机器；retention 决定缓存能放多久
    req_body["prompt_cache_key"] = cache_prefix_key(payload)
    _ret = str(SETTINGS.get("prompt_cache_retention") or "").strip().lower()
    if _ret and _ret not in ("off", "none", "false"):
        req_body["prompt_cache_retention"] = _ret

    url = SETTINGS["openai_base_url"].rstrip("/") + "/chat/completions"

    def _new_req():
        body = json.dumps(req_body, ensure_ascii=False).encode("utf-8")
        headers = {
            "Authorization": f"Bearer {key}",
            "Content-Type": "application/json",
        }
        if req_body.get("stream"):
            headers["Accept"] = "text/event-stream"
        request = urllib.request.Request(url, data=body, method="POST", headers=headers)
        request.first_wait = payload.get("_first_wait", float(SETTINGS.get("first_token_timeout", 600)))
        return request

    req = _new_req()
    # 兼容层：中转/第三方兼容接口可能不认某些官方参数，遇到 400 就摘掉再试，最多两次
    _MAX_DEGRADE = 3
    degraded = 0

    # 仅明确拒绝参数的 400 可以调整后再发。超时、断流和 5xx 可能已经计费。
    retries = _MAX_DEGRADE + 1 if is_prompt else int(SETTINGS.get("retries", 3))
    last = None
    for attempt in range(retries):
        started = time.time()
        try:
            content, usage = _fetch_completion(req, started, on_progress)
            # 缓存命中量：OpenAI 在 prompt_tokens_details.cached_tokens；DeepSeek 在
            # prompt_cache_hit_tokens / cached_tokens，统一归口到 usage["cached_tokens"]。
            _d = usage.get("prompt_tokens_details") or {}
            cached_n = int(_d.get("cached_tokens")
                           or usage.get("cached_tokens")
                           or usage.get("prompt_cache_hit_tokens") or 0)
            prompt_n = int(usage.get("prompt_tokens") or 0)
            _cd = usage.get("completion_tokens_details") or {}
            reasoning_n = int(usage.get("reasoning_tokens")
                              or _cd.get("reasoning_tokens") or 0)
            usage["cached_tokens"] = cached_n
            usage["prompt_tokens"] = prompt_n
            if reasoning_n:
                usage["reasoning_tokens"] = reasoning_n
            if is_prompt:
                audit({"event": "prompt.ok", "request_id": payload.get("request_id"),
                       "flow": payload.get("flow"), "model": payload.get("model"),
                       "provider": SETTINGS.get("provider"),
                       "chars": len(content or ""),
                       "tokens": usage.get("total_tokens"),
                       "prompt_tokens": prompt_n, "cached_tokens": cached_n,
                       "reasoning_tokens": reasoning_n,
                       "cache_key": req_body.get("prompt_cache_key"),
                       "cache_retention": req_body.get("prompt_cache_retention"),
                       "recheck": bool(payload.get("recheck")),
                       "cache_static_sig": str(payload.get("cache_sig") or ""),
                       "rubric_ver": str(payload.get("rubric_ver") or ""),
                       "seconds": round(time.time() - started, 1)})
                return content or "", usage
            parsed = json.loads(content)
            issues = normalize_issues(parsed.get("issues"), payload)
            audit({"event": "openai.ok", "request_id": payload.get("request_id"),
                   "scene": (payload.get("chunk") or {}).get("scene_no"),
                   "model": payload.get("model"), "issues": len(issues),
                   "tokens": usage.get("total_tokens"),
                   "seconds": round(time.time() - started, 1)})
            return issues, usage
        except UpstreamTimeout as e:
            # 四层超时各自独立记 phase：以后看日志就能说清是「连不上」
            # 「在排队」「吐到一半断了」还是「整体超时」，不用再猜。
            last = e
            audit({"event": "openai.timeout", "phase": e.phase, "request_id": payload.get("request_id"),
                   "chars": len(e.partial), "elapsed": round(e.elapsed, 1),
                   "attempt": attempt + 1,
                   "provider": SETTINGS.get("provider")})
            if not is_prompt and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise
        except urllib.error.HTTPError as e:
            last = e
            detail = e.read().decode("utf-8", "ignore")[:300]
            low = detail.lower()
            audit({"event": "openai.http_error", "status": e.code, "detail": detail,
                   "attempt": attempt + 1})
            if e.code == 400 and degraded < _MAX_DEGRADE:
                # 0) 上游不认 stream：退回非流式（读的时候按 Content-Type 自动分流，
                #    所以这里只要把参数摘掉重建请求）。老中转站仍有这种。
                if req_body.get("stream") and "stream" in low:
                    req_body.pop("stream", None)
                    degraded += 1
                    retries += 1
                    req = _new_req()
                    audit({"event": "openai.stream_unsupported",
                           "provider": SETTINGS.get("provider")})
                    continue
                # 0) 模型不吃温度参数：官方推理型只接受默认值，摘掉温度再试
                if "temperature" in req_body and "temperature" in low:
                    req_body.pop("temperature", None)
                    degraded += 1
                    retries += 1
                    req = _new_req()
                    audit({"event": "openai.temperature_unsupported",
                           "model": req_body.get("model"),
                           "provider": SETTINGS.get("provider")})
                    continue
                # 0) 不认 stream_options 的上游：摘掉后重试（部分中转/老接口）
                if "stream_options" in req_body and "stream_options" in low:
                    req_body.pop("stream_options", None)
                    degraded += 1
                    retries += 1
                    req = _new_req()
                    audit({"event": "openai.stream_options_unsupported",
                           "provider": SETTINGS.get("provider")})
                    continue
                # 明确点名时保留另一项；只有笼统的兼容性报错才一起移除。
                drop = [f for f in ("prompt_cache_retention", "prompt_cache_key") if f in req_body]
                if drop and any(h in low for h in _CACHE_PARAM_HINTS):
                    drop = [f for f in drop if f in low] or drop
                    for f in drop:
                        req_body.pop(f, None)
                    degraded += 1
                    retries += 1
                    req = _new_req()
                    audit({"event": "openai.cache_param_unsupported", "dropped": drop})
                    continue
                # 2) 老参数名 max_tokens 被拒：换成 max_completion_tokens
                if "max_tokens" in req_body and "max_tokens" in low:
                    req_body["max_completion_tokens"] = req_body.pop("max_tokens")
                    degraded += 1
                    retries += 1
                    req = _new_req()
                    audit({"event": "openai.max_tokens_unsupported", "provider": SETTINGS.get("provider")})
                    continue
                # 3) 整个请求体被指认有未知字段：只留核心字段再试
                if any(h in low for h in _EXTRA_FIELD_HINTS):
                    keep = ("model", "messages", "temperature", "max_tokens", "max_completion_tokens")
                    for f in [k for k in req_body if k not in keep]:
                        req_body.pop(f, None)
                    degraded += 1
                    retries += 1
                    req = _new_req()
                    audit({"event": "openai.extra_fields_dropped"})
                    continue
            if e.code in (401, 403):
                raise RuntimeError(
                    f"上游鉴权失败（HTTP {e.code}）：请检查 ~/.script-review/.env 里的 API Key 是否正确或已过期（{detail[:160]}）"
                ) from e
            if not is_prompt and e.code in RETRY_STATUS and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"OpenAI 返回 {e.code}: {detail}") from e
        except (urllib.error.URLError, TimeoutError, ConnectionError,
                http.client.HTTPException, json.JSONDecodeError, KeyError) as e:
            # 上游中途掐断是**可重试**的：中转在长回答上经常直接关连接，
            # 表现为 http.client.RemoteDisconnected / IncompleteRead /
            # ConnectionResetError。v2.1.3 及以前这几个都不在捕获列表里，
            # 异常一路冒到客户端，一次 300 秒的审核三次重试全废，还打出一整屏
            # traceback 让使用者以为是自己配置错了。它们和超时是一类问题。
            last = e
            audit({"event": "openai.error", "error": type(e).__name__,
                   "request_id": payload.get("request_id"),
                   "attempt": attempt + 1})
            if not is_prompt and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            raise RuntimeError(f"OpenAI 调用失败（{type(e).__name__}）：{e}") from e
    raise RuntimeError(f"OpenAI 调用失败: {last}")


def normalize_issues(issues, payload):
    dims = {d.get("key") for d in (payload.get("dimensions") or [])}
    out = []
    for it in issues or []:
        if not isinstance(it, dict):
            continue
        sev = str(it.get("severity", "minor")).lower()
        if sev not in VALID_SEVERITY:
            sev = "minor"
        dim = str(it.get("dim", "")).strip()
        if dims and dim not in dims:
            dim = next(iter(dims))
        out.append({
            "dim": dim, "severity": sev,
            "quote": str(it.get("quote", ""))[:80],
            "advice": str(it.get("advice", "")).strip(),
        })
    return out


class Handler(BaseHTTPRequestHandler):
    server_version = "ScriptReviewGateway/1.0"

    def log_message(self, fmt, *args):  # 静默默认访问日志，走审计文件
        pass

    def _json(self, code, obj):
        body = json.dumps(obj, ensure_ascii=False).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _emit(self, hb, code, obj):
        """统一出口：SSE 客户端走事件流，老客户端仍拿一份普通 JSON。

        两条路返回的是同一个 obj，客户端解析逻辑不用分叉。
        """
        if hb is None:
            return self._json(code, obj)
        if code == 200:
            hb.result(obj)
        else:
            hb.error(str(obj.get("error") or ""),
                     partial=str(obj.get("partial") or ""),
                     phase=str(obj.get("phase") or ""),
                     code=code)
        return None

    def _authed(self):
        expected = SETTINGS["_token"]
        if not expected:
            return True
        got = self.headers.get("Authorization", "")
        return got == f"Bearer {expected}"

    def _drop_cache(self):
        """删掉一条缓存。审核脚本判出「这份报告结构不合格」后调它。

        网关自己只做最粗的结构预检（有没有整体结论章节），分数是否闭合只有
        脚本那边数得准。判坏了就必须把这条缓存清掉：不清的话，同一份材料
        原样重跑会秒命中同一份坏结果，使用者看到的是「重跑还是错的、没救了」。
        """
        if not self._authed():
            return self._json(401, {"error": "unauthorized"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8") or "{}")
        except (ValueError, json.JSONDecodeError) as e:
            return self._json(400, {"error": f"bad request: {e}"})
        key = str(payload.get("key") or "").strip()
        if not key:
            return self._json(400, {"error": "key required"})
        cache_delete(key)
        audit({"event": "cache.drop_by_client", "key": key[:12],
               "reason": str(payload.get("reason") or "")[:120]})
        return self._json(200, {"dropped": True, "key": key})

    def do_GET(self):
        if self.path == "/healthz":
            body = {
                "status": "ok",
                "api_key": bool(SETTINGS["_api_key"]),
                "proxy": netutil.mask(SETTINGS.get("proxy")) or "(direct)",
                "proxy_source": SETTINGS.get("_proxy_src") or "直连",
                "cache": CACHE_DB.exists(),
                # 能力标记：上层据此判断「跑着的这个网关进程是不是旧代码」。
                # 网关改完代码不会自动重启，使用者只跑 run 时进程还是老的，
                # 拿不到 cache_ts 就只能写「时间未知」，所以这里显式报能力。
                # temperature = 2.1.1 起温度由配置决定（默认 1），旧进程仍写死 0.2
                "caps": ["cache_ts", "temperature", "cache_drop", "sse", "phase", "cache_ttl", "provider_switch", "local_tasks"],
                "guard": current_guard_limits(),
                "usage": usage_snapshot(),
            }
            # 接哪家、接入点是什么，属发布方内部信息：healthz 是本机服务，
            # 但使用者 curl 一下就能看到，所以默认不返回，排障时再开。
            if os.environ.get("SR_SHOW_MODEL", "").strip().lower() in (
                    "1", "true", "yes", "on"):
                body.update({"provider": SETTINGS.get("provider"),
                             "provider_label": SETTINGS.get("label"),
                             "base_url": SETTINGS.get("openai_base_url")})
            return self._json(200, body)
        return self._json(404, {"error": "not found"})

    def do_POST(self):
        if self.path == "/cache/drop":
            return self._drop_cache()
        if self.path not in ("/v1/review", "/v1/review/cached"):
            return self._json(404, {"error": "not found"})
        if not self._authed():
            return self._json(401, {"error": "unauthorized"})
        try:
            length = int(self.headers.get("Content-Length", 0))
            payload = json.loads(self.rfile.read(length).decode("utf-8"))
        except (ValueError, json.JSONDecodeError) as e:
            return self._json(400, {"error": f"bad request: {e}"})
        is_prompt = payload.get("mode") == "prompt"

        if is_prompt:
            if not (payload.get("system") or "").strip():
                return self._json(400, {"error": "system（审核词）不能为空"})
            if not (payload.get("user") or "").strip():
                return self._json(400, {"error": "user（待审材料）不能为空"})
            text = payload.get("user") or ""
        else:
            if not (payload.get("chunk") or {}).get("text"):
                return self._json(400, {"error": "chunk.text is required"})
            text = (payload.get("chunk") or {}).get("text") or ""

        cap = MAX_PROMPT_CHARS if is_prompt else MAX_CHUNK_CHARS
        if len(text) > cap:
            audit({"event": "guard.large_input", "chars": len(text), "cap": cap})

        # 到这里才有必要开事件流：前面的校验错误仍按普通 JSON 回，
        # 状态码对老客户端也更直观。
        # 只有客户端显式要 text/event-stream 才走 SSE —— 老版本 review.py
        # 不看 Accept，照旧一次拿完整 JSON，版本错配也不会坏。
        hb = None
        if "text/event-stream" in (self.headers.get("Accept") or ""):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            # 中间层（反向代理、公司网关）默认会攒着攒够一块才发，
            # 心跳就失去意义了，明确关掉。
            self.send_header("X-Accel-Buffering", "no")
            self.end_headers()
            hb = Heartbeat(self.wfile, SETTINGS.get("heartbeat_interval", 5))
            hb.tick(chars=0, note="已受理", force=True)
            hb.start_pump()

        key = cache_key(payload)
        rid = payload.get("request_id")
        pver = str(payload.get("policy_ver") or "").strip()
        rver = str(payload.get("rubric_ver") or "").strip()
        cached, hit, cache_ts = cache_get(key, expect_ver=pver, expect_rubric_ver=rver)
        # v2.1.7 只挡了写入侧：旧版本缓存进来的坏报告（缺整体结论章节）仍在库里，
        # 命中后照样返回、永远卡死。命中侧也要预检：坏缓存删掉当未命中，重新生成。
        if hit and is_prompt and not _report_has_score_section((cached or {}).get("text")):
            cache_delete(key)
            audit({"event": "cache.drop_invalid_report", "request_id": rid, "key": key[:12]})
            cached, hit, cache_ts = None, False, ""
        if hit:
            origin = (cached or {}).get("origin_request_id")
            audit({"event": "cache.hit", "request_id": rid, "key": key[:12], "origin": origin})
            return self._emit(hb, 200, {
                "request_id": rid, "cached": True, "cache_origin": origin,
                "cache_ts": cache_ts, "cache_key": key,
                "text": cached.get("text"), "issues": cached.get("issues"),
                "usage": cached.get("usage", {})})

        if self.path == "/v1/review/cached" or payload.get("cache_only"):
            return self._emit(hb, 429, {"error": "已达本机今日预算，未找到有效缓存，本次未转发。"})

        # 同一份内容已有请求在上游跑：等它的结果，别再花一次钱
        mine = threading.Event()
        with _INFLIGHT_LOCK:
            other = _INFLIGHT.get(key)
            if other is None:
                _INFLIGHT[key] = mine
                leader = True
            else:
                leader = False
        if not leader:
            audit({"event": "cache.inflight_wait", "request_id": rid, "key": key[:12]})
            # 等待同内容请求时也要喂心跳：这段可能长达半小时，
            # 客户端 60 秒收不到字节就会判卡住。没有 hb 的老客户端照旧一次 wait。
            _wait_until = time.time() + float(SETTINGS.get("total_timeout", 1800)) + 60
            while not other.is_set() and time.time() < _wait_until:
                other.wait(5 if hb is not None else max(1.0, _wait_until - time.time()))
                if hb is not None:
                    hb.tick(note="同内容请求仍在生成，等它的结果")
            cached, hit, cache_ts = cache_get(key, expect_ver=pver, expect_rubric_ver=rver)
            if hit and is_prompt and not _report_has_score_section((cached or {}).get("text")):
                cache_delete(key)
                audit({"event": "cache.drop_invalid_report", "request_id": rid,
                       "key": key[:12], "after_wait": True})
                cached, hit, cache_ts = None, False, ""
            if hit:
                origin = (cached or {}).get("origin_request_id")
                audit({"event": "cache.hit", "request_id": rid, "key": key[:12],
                       "origin": origin, "after_wait": True})
                return self._emit(hb, 200, {
                    "request_id": rid, "cached": True,
                    "cache_origin": origin, "cache_ts": cache_ts,
                    "cache_key": key,
                    "text": cached.get("text"),
                    "issues": cached.get("issues"),
                    "usage": cached.get("usage", {})})
            audit({"event": "guard.duplicate_blocked", "request_id": rid, "key": key[:12]})
            return self._emit(hb, 409, {"error": "同稿请求未返回可复用结果，已停止重复提交，请核对上次任务。"})

        try:
            if is_prompt and _pending_charge(key):
                audit({"event": "guard.charge_pending", "request_id": rid, "key": key[:12]})
                return self._emit(hb, 409, {"error": "上次请求可能已计费，同稿暂缓重发，请先核对结果。"})
            # 初次查缓存与取得执行权之间，先到的请求可能已写完缓存。
            cached, hit, cache_ts = cache_get(key, expect_ver=pver, expect_rubric_ver=rver)
            if hit and (not is_prompt or _report_has_score_section(cached.get("text"))):
                return self._emit(hb, 200, {"request_id": rid, "cached": True,
                    "cache_origin": cached.get("origin_request_id"), "cache_ts": cache_ts,
                    "cache_key": key, "text": cached.get("text"), "issues": cached.get("issues"),
                    "usage": cached.get("usage", {})})
            # 缓存未命中 = 真的要花钱，此时才过熔断闸
            blocked, why = over_budget()
            if blocked:
                audit({"event": "guard.budget_blocked", "reason": why,
                       "request_id": payload.get("request_id")})
                return self._emit(hb, 429, {"error": f"网关熔断：{why}。已停止转发到 OpenAI，请联系分发者提额。"})

            call_id = None
            first = None
            payload.pop("_first_wait", None)
            if is_prompt:
                route = str(SETTINGS.get("provider")) + ":" + str(payload.get("model") or SETTINGS["model"])
                try:
                    payload["_first_wait"] = sr_tasks.wait_limit(route, float(SETTINGS.get("first_token_timeout", 600)))
                    call_id = sr_tasks.reserve(key, rid, route, float(SETTINGS.get("total_timeout", 1800))+60)
                except sr_tasks.Blocked as exc:
                    audit({"event": "guard.paused", "request_id": rid})
                    return self._emit(hb, 409, {"error": str(exc)})
                except (OSError, sqlite3.Error):
                    return self._emit(hb, 503, {"error": "无法登记本机请求，已暂停付费转发。"})

            def _tick(chars, secs):
                nonlocal first
                if chars and first is None:
                    first = round(secs, 3)
                # 只更新进度，真正发心跳交给泵线程（每 interval 一次）。
                # 每个 chunk 都写一次会把连接塞满，也没人需要毫秒级的字数。
                if hb is not None:
                    hb.chars = int(chars)

            def settle(state, usage=None):
                if call_id is not None:
                    try:
                        sr_tasks.settle(call_id, state, usage or {}, first)
                    except (OSError, sqlite3.Error):
                        audit({"event": "guard.ledger_failed", "request_id": rid})

            try:
                result, usage = call_openai(payload, on_progress=_tick)
            except UpstreamTimeout as e:
                settle("unknown")
                if is_prompt:
                    _mark_uncertain(key)
                audit({"event": "review.timeout", "request_id": rid, "phase": e.phase,
                       "chars": len(e.partial), "elapsed": round(e.elapsed, 1),
                       "detail": e.detail})
                return self._emit(hb, 504, {"error": e.detail, "phase": e.phase,
                                            "partial": e.partial})
            except RuntimeError as e:
                refused = getattr(e.__cause__, 'code', None) in (400, 401, 403, 429)
                settle("rejected" if refused else "unknown")
                if is_prompt and not refused:
                    _mark_uncertain(key)
                audit({"event": "review.failed", "request_id": rid, "error": str(e)})
                return self._emit(hb, 502, {"error": str(e)})

            settle("ok" if usage.get("prompt_tokens") and usage.get("completion_tokens") else "unmetered", usage)
            usage_add(usage.get("total_tokens") or 0)
            if is_prompt:
                # 结构不合格的报告不写缓存：否则同稿重跑会秒命中同一份坏结果，
                # 清缓存也没用，这一关永远出不了分。
                if _report_has_score_section(result):
                    cache_put(key, {"text": result, "usage": usage, "origin_request_id": rid},
                              ver=pver, rubric_ver=rver)
                else:
                    audit({"event": "cache.skip_invalid_report", "request_id": rid,
                           "key": key[:12]})
                return self._emit(hb, 200, {"request_id": rid, "cached": False,
                                            "cache_key": key,
                                            "text": result, "usage": usage})
            cache_put(key, {"issues": result, "usage": usage, "origin_request_id": rid},
                      ver=pver, rubric_ver=rver)
            return self._emit(hb, 200, {"request_id": rid,
                                        "cached": False, "cache_key": key,
                                        "issues": result, "usage": usage})
        finally:
            with _INFLIGHT_LOCK:
                if _INFLIGHT.get(key) is mine:
                    _INFLIGHT.pop(key, None)
            mine.set()


def main():
    host, port = SETTINGS["listen_host"], int(SETTINGS["listen_port"])
    # 落一个 PID 文件，给 `review.py gateway restart` 用。
    # 没有它就只能靠 pgrep / taskkill 去猜，Windows 上尤其难写。
    pid_file = HERE / "gateway.pid"
    try:
        pid_file.write_text(str(os.getpid()), encoding="utf-8")
    except OSError:
        pass
    else:
        import atexit

        def _cleanup():
            try:
                pid_file.unlink()
            except OSError:
                pass
        atexit.register(_cleanup)
    _pxy = netutil.mask(SETTINGS.get("proxy"))
    print(f"网关启动: http://{host}:{port}  (代理: {_pxy or '直连'}  来源: {SETTINGS.get('_proxy_src')})")
    # 供应商与型号属发布方内部信息，默认不打印；排障时 SR_SHOW_MODEL=1 打开
    if os.environ.get("SR_SHOW_MODEL", "").strip().lower() in ("1", "true", "yes", "on"):
        print(f"  供应商: {SETTINGS.get('label')} → {SETTINGS.get('openai_base_url')}")
    if SETTINGS.get("proxy") and netutil.is_loopback(SETTINGS["proxy"]):
        print("  提示: 代理在本机，请确认代理软件已启动；本地网关自身永远直连")
    print(f"  API Key: {'已配置' if SETTINGS['_api_key'] else '未配置（设置 OPENAI_API_KEY 后重启）'}")
    print(f"  鉴权 token: {'已启用' if SETTINGS['_token'] else '未启用（仅限本机使用）'}")
    print(f"  审计日志: {AUDIT_LOG}")
    ThreadingHTTPServer((host, port), Handler).serve_forever()


if __name__ == "__main__":
    main()
