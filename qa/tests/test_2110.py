# -*- coding: utf-8 -*-
"""v2.1.10 回归：中转接入点域名迁移（hk1.heliumlabz.com -> tuantuan-ai.app）。

覆盖 TC-PRV-09 ~ TC-PRV-12（见 docs/测试用例-script-review.md 的 PRV 域）。
纯离线：不打印密钥、不发网络请求；只有最后一条会真的起一次子进程读配置。
"""
import os, re, subprocess, sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
sys.path.insert(0, str(SRC / "gateway"))
import review as R
import server as S

NEW = "https://tuantuan-ai.app/v1"
OLD = "hk1.heliumlabz.com"

PASS, FAIL = 0, 0
def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))

print("== 1. TC-PRV-09 内置接入点两处常量一致且指向新域名 ==")
r_url = R.PROVIDER_DEFAULTS["tuantuan"]["base_url"]
s_url = S.DEFAULT_PROVIDERS["tuantuan"]["base_url"]
ok(r_url == NEW, "review.PROVIDER_DEFAULTS 指向新域名", r_url)
ok(s_url == NEW, "server.DEFAULT_PROVIDERS 指向新域名", s_url)
ok(r_url == s_url, "编排层与网关层地址一致", f"{r_url} vs {s_url}")

print("== 2. TC-PRV-12 换域名不能把别的字段换坏 ==")
for label, a, b in (
    ("key_env", R.PROVIDER_DEFAULTS["tuantuan"]["key_env"], S.DEFAULT_PROVIDERS["tuantuan"]["key_env"]),
    ("proxy", R.PROVIDER_DEFAULTS["tuantuan"].get("proxy"), S.DEFAULT_PROVIDERS["tuantuan"].get("proxy")),
):
    ok(a == b, f"{label} 两层一致（{a}）", f"{a} vs {b}")
ok(R.PROVIDER_DEFAULTS["tuantuan"]["key_env"] == "TUANTUAN_API_KEY", "key_env 仍是 TUANTUAN_API_KEY")
ok(R.PROVIDER_DEFAULTS["tuantuan"].get("proxy") == "direct", "中转仍强制直连（不绕本地代理）")
ok("团团" in R.PROVIDER_DEFAULTS["tuantuan"]["label"], "label 仍是团团AI 中转",
   R.PROVIDER_DEFAULTS["tuantuan"]["label"])
ok(R.PROVIDER_DEFAULTS["openai"]["base_url"] == "https://api.openai.com/v1",
   "官方供应商地址未被误改", R.PROVIDER_DEFAULTS["openai"]["base_url"])

print("== 3. TC-PRV-11 地址写法规范 ==")
ok(r_url.startswith("https://"), "必须是 https")
ok(r_url.endswith("/v1"), "必须以 /v1 结尾（OpenAI 兼容前缀）")
ok(not r_url.endswith("/v1/"), "不要多余的尾斜杠")
ok("//" not in r_url.split("://", 1)[1], "路径里没有双斜杠", r_url)

print("== 4. TC-PRV-10 全目录无旧域名残留 ==")
hits = []
for p in sorted(SRC.rglob("*")):
    if p.is_dir() or "__pycache__" in p.parts or p.suffix in (".zip", ".pyc"):
        continue
    # qa/ 是仓库侧的用例文档与测试副本（历史记录里必然提到旧域名，且副本无法
    # 像本测试一样跳过自己），不属于分发包内容，不参与残留扫描
    rel = p.relative_to(SRC).as_posix()
    if rel.startswith("qa/") or rel.startswith("build/dist/"):
        continue
    # 本测试自己必须写出旧域名才能断言「它消失了」，跳过自身
    if p.resolve() == Path(__file__).resolve():
        continue
    try:
        text = p.read_text(encoding="utf-8", errors="ignore")
    except OSError:
        continue
    if OLD in text:
        hits.append(p.relative_to(SRC).as_posix())
ok(not hits, "除测试自身外零残留", hits)

# 用户可见/受签的几处必须带新域名（防止漏改某一份副本）
for rel in ("scripts/review.py", "gateway/server.py", "gateway/gateway.yaml",
            "config.example.yaml", "SKILL.md"):
    p = SRC / rel
    ok(p.is_file() and NEW in p.read_text(encoding="utf-8", errors="ignore"),
       f"{rel} 已写入新域名")

print("== 5. gateway.yaml 的 providers 段覆盖值也要新域名 ==")
gy = (SRC / "gateway" / "gateway.yaml").read_text(encoding="utf-8", errors="ignore")
m = re.search(r"^\s*tuantuan:\s*$([\s\S]{0,300})", gy, re.M)
block = m.group(1) if m else ""
ok(NEW in block, "providers.tuantuan.base_url 是新域名",
   block.strip().splitlines()[:3])
ok("proxy: direct" in block, "providers.tuantuan 仍写 proxy: direct")

print("== 6. 讲人话的一层：provider 命令输出跟着走（真起子进程）==")
try:
    out = subprocess.run(
        [sys.executable, str(SRC / "scripts" / "review.py"), "provider",
         "--provider", "tuantuan"],
        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
        cwd=str(SRC),
    )
    text = (out.stdout or "") + (out.stderr or "")
    ok(out.returncode == 0, "provider 命令退出码 0", out.returncode)
    ok("tuantuan-ai.app" in text, "输出里显示新域名")
    ok(OLD not in text, "输出里不出现旧域名")
    ok("TUANTUAN_API_KEY 已配置" in text or "未配置" in text,
       "仍然只报「已配置/未配置」，不打印密钥本身")
except subprocess.TimeoutExpired:
    ok(False, "provider 命令超时（120s）")

print(f"\n结果: {PASS} 通过, {FAIL} 失败")
sys.exit(0 if FAIL == 0 else 1)
