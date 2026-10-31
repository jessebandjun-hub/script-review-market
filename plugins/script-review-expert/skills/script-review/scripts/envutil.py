"""密钥与运行时配置加载 —— 编排层与网关共用

优先级：进程环境变量 > ~/.script-review/.env > gateway.yaml 明文
这样密钥只需要在一处（.env，权限 600）维护，两个进程都能读到。
"""

import os
from pathlib import Path

ENV_FILE = Path.home() / ".script-review" / ".env"


def load_dotenv(path=None, override=False):
    """把 .env 里的 KEY=VALUE 读进 os.environ。已存在的环境变量默认不覆盖。"""
    p = Path(path).expanduser() if path else ENV_FILE
    if not p.is_file():
        return {}
    loaded = {}
    for raw in p.read_text(encoding="utf-8").splitlines():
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
