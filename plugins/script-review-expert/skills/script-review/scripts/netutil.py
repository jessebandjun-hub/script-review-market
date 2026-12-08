# -*- coding: utf-8 -*-
"""网络出口统一策略：谁走代理、谁直连、读不到代理怎么办。

这个模块存在的理由，是同一个坑踩了三次：

1. 系统代理会把 `127.0.0.1:8081` 一起接走。网关明明活着，客户端报 502，
   看起来像网关崩了，实际是请求被代理转走了。
2. macOS 的「系统代理」改的是 SystemConfiguration，**不写 shell 环境变量**。
   从访达/程序坞启动的应用继承不到终端里 export 的 HTTPS_PROXY，只看环境变量
   会得出「没有代理」的结论 —— 换成官方 api.openai.com 时就是一路超时。
3. urllib 不认 `socks5://`。Clash 默认的 SOCKS 端口填上去，报的是
   `unknown url type: socks5`，看着像配置写错，其实是根本不支持。

所以这里只做三件事：判断目标是不是本机、按优先级找出该用哪个代理、
在协议不支持时把话说清楚。判断逻辑集中在一处，网关和 CLI 共用。
"""

import os
import re
import sys
import time

# 本机地址的几种写法。带不带端口都要认，所以只比对 hostname。
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1", "0.0.0.0", "[::1]"}

# 明确的直连暗号。用户可能写在 yaml 里，也可能写在环境变量里。
_DIRECT_WORDS = {"direct", "none", "off", "no", "false", "0"}

# 「用系统里配的那个」的暗号。注意它和 direct 相反：direct 是明确拒绝代理，
# 这些词是明确要代理但让工具自己去找。搞混了会把 env 当成主机名。
_PASSTHROUGH_WORDS = {"env", "system", "auto", "yes", "on", "true", "1"}

# 环境变量的读法，顺序即优先级。ALL_PROXY 放最后：它常被 socks 占用。
_ENV_KEYS = ("https_proxy", "HTTPS_PROXY", "http_proxy", "HTTP_PROXY", "ALL_PROXY", "all_proxy")


def is_loopback(host):
    """host 可能是 '127.0.0.1'、'localhost:8081'、'[::1]' 或完整 URL。"""
    if not host:
        return False
    h = str(host).strip().lower()
    if "://" in h:
        import urllib.parse
        h = urllib.parse.urlparse(h).hostname or ""
    h = h.split("//")[-1].split("/")[0]
    if "@" in h:
        h = h.rsplit("@", 1)[-1]
    if h.startswith("["):
        h = h[: h.find("]") + 1]
    elif h.count(":") == 1:
        h = h.split(":")[0]
    return h in LOOPBACK_HOSTS or h.endswith(".local")


def is_socks(proxy):
    return str(proxy or "").lower().startswith(("socks5://", "socks5h://", "socks4://", "socks://"))


def normalize(proxy):
    """补协议前缀；把 direct / env 之类的词归一成空串。"""
    p = str(proxy or "").strip()
    low = p.lower()
    if not p or low in _DIRECT_WORDS or low in _PASSTHROUGH_WORDS:
        return ""
    if "://" not in p:
        p = "http://" + p
    return p


def mask(proxy):
    """带账号密码的代理不能原样打进日志和报告。"""
    p = str(proxy or "")
    if not p:
        return ""
    return re.sub(r"//[^/@]+@", "//***@", p)


def from_env():
    for k in _ENV_KEYS:
        v = os.environ.get(k)
        if v and v.strip():
            return normalize(v), f"环境变量 {k}"
    return "", ""


def from_macos_system():
    """读 macOS「系统设置 → 网络 → 代理」。

    先从 _scproxy 拿（CPython 自带，最准），失败再解析 scutil。
    只认 HTTP/HTTPS：SOCKS 交给调用方报错，别假装能用。
    """
    if sys.platform != "darwin":
        return "", ""
    # 1) CPython 的 sysconf 通道。它和 getproxies_environment 是两个独立函数，
    #    这里必须单独调，不能走 getproxies()——那个是 or 关系，环境变量有值就
    #    不读系统设置了，正好漏掉我们想知道的这一半。
    import urllib.request
    fn = getattr(urllib.request, "getproxies_macosx_sysconf", None)
    if fn is not None:
        try:
            got = fn() or {}
            for k in ("https", "http"):
                v = got.get(k)
                if v:
                    return normalize(v), "macOS 系统代理"
        except Exception:  # noqa: BLE001  _scproxy 在某些沙箱里会直接抛
            pass
    # 2) 退路：解析 scutil --proxy
    import subprocess
    try:
        out = subprocess.run(["scutil", "--proxy"], capture_output=True,
                             text=True, encoding="utf-8", errors="replace",
                             timeout=4).stdout
    except (OSError, subprocess.SubprocessError):
        return "", ""
    def field(name):
        m = re.search(rf"{name}\s*:\s*(\S+)", out)
        return m.group(1) if m else ""
    for scheme, flag in (("https", "HTTPS"), ("http", "HTTP")):
        if field(flag + "Enable") == "1":
            host, port = field(flag + "Proxy"), field(flag + "Port")
            if host:
                return normalize(f"{host}:{port}" if port else host), "macOS 系统代理"
    return "", ""


def from_system():
    """按平台读系统代理设置。

    macOS 走 SystemConfiguration，Windows 走注册表 —— 两边都不经过环境变量，
    这正是「从桌面启动的进程看不到终端 export」的根源。
    """
    if sys.platform == "darwin":
        return from_macos_system()
    if sys.platform != "win32":
        return "", ""
    return from_windows_registry()


def from_windows_registry():
    """Windows「Internet 选项 → 连接 → 局域网设置」。

    ProxyEnable 是总开关，ProxyServer 可能是单个 host:port，也可能是
    `http=...;https=...;ftp=...` 这种多协议串，两种都得认。
    """
    try:
        import winreg
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            r"Software\Microsoft\Windows\CurrentVersion\Internet Settings")
    except (ImportError, OSError):
        return "", ""
    with key:
        def val(name):
            try:
                return winreg.QueryValueEx(key, name)[0]
            except OSError:
                return None

        try:
            enabled = int(val("ProxyEnable") or 0)
        except (TypeError, ValueError):
            enabled = 0
        server = str(val("ProxyServer") or "").strip()
        pac = str(val("AutoConfigURL") or "").strip()

    if enabled and server:
        if "=" in server:
            parts = dict(p.split("=", 1) for p in server.split(";") if "=" in p)
            server = parts.get("https") or parts.get("http") or ""
        if server:
            return normalize(server), "Windows 系统代理"
    if pac:
        # PAC 是一段 JS，标准库算不出该走哪个代理。与其静默当成"没有代理"，
        # 不如把这件事说出来 —— 否则表现为「明明开了代理，工具却不用」。
        return "", f"检测到 PAC 自动配置脚本（{pac}），无法自动解析，请手动填代理地址"
    return "", ""


def resolve(explicit=None, allow_system=True):
    """按优先级定代理：显式地址 > 环境变量 > 系统代理 > 直连。

    返回 (proxy_url, 来源说明)。proxy_url 为空表示直连。
    explicit 传 direct 才是"别用代理"，传 env/system/auto 等于没传。
    """
    raw = str(explicit or "").strip()
    low = raw.lower()
    if low in _PASSTHROUGH_WORDS:
        raw = ""                     # 让下面按环境变量 → 系统代理的顺序去找
    elif low in _DIRECT_WORDS:
        return "", "配置指定直连"
    elif raw:
        return normalize(raw), "配置"
    p, why = from_env()
    if p:
        return p, why
    if allow_system:
        p, why = from_system()
        if p:
            return p, why
        if why:
            # 拿不到地址但有话要说（典型的 PAC 脚本），把原因带出去让上层显示
            return "", why
    return "", "未检测到代理，直连"


def is_auto(value):
    """这个值是不是「让工具自己去找代理」。

    只有显式给了地址或 direct 才算用户拿定主意，其余都算放权。
    """
    raw = str(value or "").strip().lower()
    return not raw or raw in _PASSTHROUGH_WORDS


def candidates():
    """所有能拿到的代理来源，按优先级去重，跳过 SOCKS。

    去重很重要：环境和系统设置经常指向同一个端口，重复探测纯属浪费。
    """
    out, seen = [], set()
    for getter in (from_env, from_system):
        try:
            p, why = getter()
        except Exception:  # noqa: BLE001
            continue
        if p and p not in seen and not is_socks(p):
            seen.add(p)
            out.append((p, why))
    return out


def choose(probe_url, timeout=3.0):
    """多个来源时，挑一个真能到达目标的。

    机器上同时存在两套代理很常见：Clash 开了系统代理，某个工具又往环境变量里
    塞了自己的端口。两者的可用性经常不一致 —— 实测这台机器就是环境变量那个
    连 api.openai.com 超时、系统代理那个 1.2 秒就回来了。按固定优先级瞎猜会
    挑中坏的那个，而且症状是「什么都没改，突然全部超时」。

    只有一个候选时直接返回，一次网络请求都不发。
    """
    cands = candidates()
    if not cands:
        return "", "未检测到代理，直连"
    if len(cands) == 1:
        return cands[0]
    for p, why in cands:
        ok, _detail, _ms = probe(probe_url, proxy=p, timeout=timeout)
        if ok:
            return p, f"{why}（实测可达）"
    # 全都不通就按原优先级来，让正式请求把真实错误报出来，而不是假装直连
    return cands[0]


def make_opener(proxy=""):
    """空代理时显式传 {} —— 不是多余。

    build_opener() 不带参数会自动挂上读环境变量的 ProxyHandler，
    那样「我想直连」这个意图会被环境变量推翻。
    """
    import urllib.request
    p = normalize(proxy)
    if p:
        handler = urllib.request.ProxyHandler({"http": p, "https": p})
    else:
        handler = urllib.request.ProxyHandler({})
    return urllib.request.build_opener(handler)


def open_url(target, data=None, headers=None, method=None,
             proxy=None, timeout=30):
    """统一出口。target 可以是 URL 字符串或已构造的 Request。

    回环地址强制直连；proxy 显式传入则完全按它来；否则按 resolve() 的优先级。
    """
    import urllib.parse
    import urllib.request
    if isinstance(target, urllib.request.Request):
        req, url = target, target.full_url
    else:
        url = str(target)
        req = urllib.request.Request(url, data=data, headers=headers or {}, method=method)
    host = urllib.parse.urlparse(url).hostname or ""
    if is_loopback(host):
        chosen = ""
    elif proxy is not None:
        chosen = normalize(proxy)
    else:
        chosen = resolve()[0]
    return make_opener(chosen).open(req, timeout=timeout)


def probe(url, proxy=None, timeout=5.0):
    """连通性探测。返回 (ok, 说明, 耗时毫秒)。

    关键约定：4xx 算**通**。能返回 401/403，说明 DNS、TCP、TLS 全都走通了，
    只是没带凭证 —— 这正是我们想知道的。把 401 当成失败会误判一大片。
    """
    import urllib.error
    import urllib.request
    if proxy is None:
        proxy = resolve()[0]
    chosen = "" if is_loopback(url) else normalize(proxy)
    t0 = time.time()
    try:
        req = urllib.request.Request(url, method="GET",
                                     headers={"User-Agent": "script-review-doctor"})
        with make_opener(chosen).open(req, timeout=timeout) as r:
            ms = int((time.time() - t0) * 1000)
            return True, f"HTTP {r.status}", ms
    except urllib.error.HTTPError as e:
        ms = int((time.time() - t0) * 1000)
        return True, f"HTTP {e.code}", ms
    except urllib.error.URLError as e:
        ms = int((time.time() - t0) * 1000)
        return False, str(getattr(e, "reason", e)), ms
    except Exception as e:  # noqa: BLE001
        ms = int((time.time() - t0) * 1000)
        return False, str(e), ms


def explain_failure(proxy, target):
    """把裸异常翻译成能照着做的建议。"""
    t = str(target or "")
    if is_socks(proxy):
        return ("代理协议是 SOCKS，但 Python 标准库不支持 SOCKS5。"
                "Clash 同时开了 HTTP 端口（一般是 7890），改用 http://127.0.0.1:7890。")
    if proxy and is_loopback(proxy):
        return (f"代理 {mask(proxy)} 本身连不上。代理软件可能没启动，"
                f"或者端口改了 —— 到代理软件里核对一下端口。")
    if "openai.com" in t:
        return ("直连 OpenAI 官方接口在国内不通。要么开代理并确认本工具读到了它，"
                "要么把供应商切回中转站。")
    if not proxy:
        return "当前判定为直连，但目标连不上。这个域名可能需要代理。"
    return "网络不通，先用 review.py doctor 看一遍代理与连通性。"
