"""密钥与运行时配置加载 —— 编排层与网关共用

优先级：进程环境变量 > ~/.script-review/.env > gateway.yaml 明文
这样密钥只需要在一处（.env，权限 600）维护，两个进程都能读到。
"""

import os
from pathlib import Path

ENV_FILE = Path.home() / ".script-review" / ".env"


def _read_text_any(p):
    """Windows 上 .env 常被记事本存成带 BOM 的 UTF-8，或按系统区域存成 GBK。

    带 BOM 时用 utf-8 读不报错，但第一行的键名会变成 `\\ufeffOPENAI_API_KEY`，
    表现为「明明填了 Key，工具说没配置」——比直接报错难查得多。
    """
    raw = Path(p).read_bytes()
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            pass
    for enc in ("utf-8-sig", "gb18030"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", "replace")


def load_dotenv(path=None, override=False):
    """把 .env 里的 KEY=VALUE 读进 os.environ。已存在的环境变量默认不覆盖。"""
    p = Path(path).expanduser() if path else ENV_FILE
    if not p.is_file():
        return {}
    loaded = {}
    for raw in _read_text_any(p).splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        k = k.strip()
        v = v.strip().strip('"').strip("'")
        if not k:
            continue
        loaded[k] = v
        if override or k not in os.environ:
            os.environ[k] = v
    # 只有 .env 里给了代理，才让 urllib 自动认这套变量
    if loaded.get("https_proxy") or loaded.get("HTTPS_PROXY"):
        os.environ.setdefault("http_proxy", loaded.get("https_proxy") or loaded.get("HTTPS_PROXY", ""))
        os.environ.setdefault("HTTP_PROXY", os.environ["http_proxy"])
    return loaded
