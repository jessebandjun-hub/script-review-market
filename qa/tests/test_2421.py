# -*- coding: utf-8 -*-
"""v2.4.21 回归：取消卡流程字数限制、报告原样输出规则、HTTPError/401 分类与旧域名提示。"""
import importlib.util
import io
import json
import os
import sys
import urllib.error
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
SCRIPTS_DIR = SRC / "scripts"
sys.path.insert(0, str(SCRIPTS_DIR))

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


import review as R  # noqa: E402

print("== 1. 字数限制全部放行 ==")
ok(R._MIN_BODY_CHARS == 0, "TC-2421-01 _MIN_BODY_CHARS 已归零（不再按 1500 字拦送审）", R._MIN_BODY_CHARS)
ok(R.material_sanity("极短一句测试正文", R.flows_mod.FLOWS["card2"], []) is None,
   "TC-2421-02 极短非空正文通过 material_sanity")
ok(R._PROMPT_MAX == 0, "TC-2421-03a _PROMPT_MAX 已归零", R._PROMPT_MAX)

long_prompt = "用户原话要求按海外标准严格逐场核对。" * 120  # > 2000 字
app_txt = R.user_prompt_appendix(long_prompt, source="typed")
ok(long_prompt in app_txt and "已截断" not in app_txt,
   "TC-2421-03b 超长 --user-prompt 原话完整保留不被截断", len(app_txt))

print("\n== 2. SKILL.md 与专家人设防压缩/去 8000 字限制 ==")
skill_txt = (SRC / "SKILL.md").read_text(encoding="utf-8")
ok("8000" not in skill_txt and "全文逐字原样贴进对话" in skill_txt and "50–70 行" in skill_txt,
   "TC-2421-04 SKILL.md 已取消 8000 字截断并明确覆盖宿主 50-70 行限制")

agent_md = SRC / "plugins" / "script-review-expert" / "agents" / "script-review-expert.md"
if agent_md.is_file():
    agent_txt = agent_md.read_text(encoding="utf-8")
    ok("8000" not in agent_txt and "不设字数或行数上限" in agent_txt and "50–70 行" in agent_txt,
       "TC-2421-05 script-review-expert.md 已取消 8000 字截断并锁定全文原样输出")
else:
    ok(True, "TC-2421-05 分发包无 plugins 目录，跳过代理定义检查")

gw_src = (SRC / "gateway" / "server.py").read_text(encoding="utf-8")
ok("guard.too_large" not in gw_src and "guard.large_input" in gw_src,
   "TC-2421-06 gateway/server.py 取消字符数 400 硬拒收，改为 guard.large_input 审计放行")

print("\n== 3. HTTPError / 401 快速提示、去重前缀与旧域名指引 ==")
_spec = importlib.util.spec_from_file_location(
    "gw_server_2421", str(SRC / "gateway" / "server.py")
)
gw = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(gw)

orig_opener = gw.get_opener
orig_key = gw.SETTINGS.get("_api_key")
orig_base = gw.SETTINGS.get("openai_base_url")
calls = {"n": 0}


class _FakeOpener:
    def open(self, req, timeout=None):
        calls["n"] += 1
        raise urllib.error.HTTPError(
            req.full_url, 401, "Unauthorized", {},
            io.BytesIO(b'{"error":{"message":"Incorrect API key provided"}}'),
        )


try:
    gw.SETTINGS["_api_key"] = "sk-test-invalid"
    gw.SETTINGS["openai_base_url"] = "https://mock.local/v1"
    gw.get_opener = lambda: _FakeOpener()
    try:
        gw.call_openai({"mode": "prompt", "system": "rubric", "user": "body", "model": "gpt-test"})
        ok(False, "TC-2421-07 401 应直接抛出上游鉴权失败 RuntimeError")
    except RuntimeError as e:
        msg = str(e)
        ok("上游鉴权失败（HTTP 401）" in msg and "连不上上游" not in msg,
           "TC-2421-07 _fetch_completion 放行 HTTPError 且 401 给出清晰鉴权提示", msg)
        ok(calls["n"] == 1, "TC-2421-08 401 快速失败不无效重试 3 次", calls["n"])
finally:
    gw.get_opener = orig_opener
    if orig_key is None:
        gw.SETTINGS.pop("_api_key", None)
    else:
        gw.SETTINGS["_api_key"] = orig_key
    if orig_base is not None:
        gw.SETTINGS["openai_base_url"] = orig_base


class _FakeResp:
    def __init__(self, lines):
        self._lines = [ln.encode("utf-8") for ln in lines]

    def __iter__(self):
        return iter(self._lines)


err_ev = json.dumps({"phase": "connect", "error": "连不上上游：timed out"}, ensure_ascii=False)
try:
    R._consume_sse({"paths": {}}, _FakeResp([f"data: {err_ev}\n"]), {}, 0.0)
    ok(False, "TC-2421-09 _consume_sse 应抛出错误")
except RuntimeError as e:
    msg = str(e)
    ok("连不上上游：连不上上游" not in msg and msg.startswith("连不上上游："),
       "TC-2421-09 _consume_sse 不再叠加重复「连不上上游：」前缀", msg)

rev_src = (SCRIPTS_DIR / "review.py").read_text(encoding="utf-8")
ok("heliumlabz.com" in rev_src and 'if "上游鉴权失败" in str(e):' in rev_src,
   "TC-2421-10 cmd_doctor 识别 heliumlabz.com 旧域名且 cmd_audit 友好退出鉴权失败")

print(f"\n结果：{PASS} 通过 / {FAIL} 失败")
sys.exit(1 if FAIL else 0)
