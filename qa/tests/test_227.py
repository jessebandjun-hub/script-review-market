# -*- coding: utf-8 -*-
"""v2.2.7 回归：网关改流式 + 四层超时 + 心跳，客户端按能力分流。

11-12 国内一卡卡死的根因不是上游坏了：网关非流式、生成期间 socket 一个字节
都没有，只能用「总时长 900 秒」一刀切；而上游实测会慢 3—4 倍
（24 字/秒 vs 67—82 字/秒），慢过 900 秒就必挂，且和真卡死无法区分。
本版把判据换成「多久没收到任何字节」，并让客户端看得见进度。

覆盖 TC-TMO-01..14（网关四层超时与流式解析）、TC-SSE-01..10（客户端分流与心跳）。
全程离线：上游用假响应对象，网关用本地 HTTP 桩。
"""
import json
import os
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
sys.path.insert(0, str(SRC / "gateway"))
import review as R          # noqa: E402
import server as G          # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


# ---------------------------------------------------------------- 上游假响应
class FakeResp:
    """模拟一次上游响应：可迭代、带 headers，能在第 N 行抛指定异常。"""

    def __init__(self, lines, ctype="text/event-stream", fail_at=None, fail_exc=None,
                 delay=0.0):
        self.headers = {"Content-Type": ctype}
        self._lines = lines
        self._fail_at = fail_at
        self._fail_exc = fail_exc
        self._delay = delay
        self._n = 0

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def __iter__(self):
        return self

    def __next__(self):
        if self._delay:
            time.sleep(self._delay)
        if self._fail_at is not None and self._n == self._fail_at:
            raise self._fail_exc
        if self._n >= len(self._lines):
            raise StopIteration
        line = self._lines[self._n]
        self._n += 1
        return (line + "\n").encode()

    def read(self):
        return "".join(l + "\n" for l in self._lines).encode()


def chunk(text):
    return 'data: ' + json.dumps({"choices": [{"delta": {"content": text}}]},
                                 ensure_ascii=False)


DONE = "data: [DONE]"


# ---------------------------------------------------------------- 网关侧
print("\n[TC-TMO] 网关：流式解析与四层超时")

text, usage = G._read_completion(
    FakeResp([chunk("第一段"), chunk("第二段"), DONE]), time.time(), 60, 1800)
ok(text == "第一段第二段", "TC-TMO-01 正常事件流拼出完整正文", text)

usage_line = 'data: ' + json.dumps({"choices": [{"delta": {"content": "尾"}}],
                                    "usage": {"total_tokens": 1234}})
_, u2 = G._read_completion(FakeResp([usage_line, DONE]), time.time(), 60, 1800)
ok(u2.get("total_tokens") == 1234, "TC-TMO-02 末帧 usage 能读到（成本统计不断档）", u2)

try:
    G._read_completion(FakeResp([DONE], fail_at=0, fail_exc=TimeoutError("read timed out")),
                       time.time(), 60, 1800)
    ok(False, "TC-TMO-03 首字前超时归为 first_token")
except G.UpstreamTimeout as e:
    ok(e.phase == "first_token" and not e.partial,
       "TC-TMO-03 首字前超时归为 first_token", f"{e.phase}/{e.partial!r}")

try:
    G._read_completion(FakeResp([chunk("已写一半")], fail_at=1,
                                fail_exc=TimeoutError("read timed out")),
                       time.time(), 60, 1800)
    ok(False, "TC-TMO-04 生成中断归为 streaming 且带回已生成正文")
except G.UpstreamTimeout as e:
    ok(e.phase == "streaming" and e.partial == "已写一半",
       "TC-TMO-04 生成中断归为 streaming 且带回已生成正文",
       f"{e.phase}/{e.partial!r}")

try:
    G._read_completion(FakeResp([chunk("超时前一刻"), chunk("不该读到这里")],
                                delay=0.08),
                       time.time(), 60, 0.1)
    ok(False, "TC-TMO-05 总时长超限归为 total")
except G.UpstreamTimeout as e:
    ok(e.phase == "total" and e.partial == "超时前一刻",
       "TC-TMO-05 总时长超限归为 total 且保留正文", f"{e.phase}/{e.partial!r}")

import http.client  # noqa: E402
try:
    G._read_completion(FakeResp([chunk("断前")], fail_at=1,
                                fail_exc=http.client.IncompleteRead(b"")),
                       time.time(), 60, 1800)
    ok(False, "TC-TMO-06 上游掐连接（IncompleteRead）不再整次报废")
except G.UpstreamTimeout as e:
    ok(e.phase == "streaming" and e.partial == "断前",
       "TC-TMO-06 上游掐连接（IncompleteRead）不再整次报废", f"{e.phase}/{e.partial!r}")

json_body = json.dumps({"choices": [{"message": {"content": "整段返回"}}],
                        "usage": {"total_tokens": 7}})
t2, u3 = G._read_completion(FakeResp([json_body], ctype="application/json"),
                            time.time(), 60, 1800)
ok(t2 == "整段返回" and u3.get("total_tokens") == 7,
   "TC-TMO-07 上游忽略 stream 直接回 JSON 也能读（兼容老中转）", t2)

import urllib.error  # noqa: E402
import urllib.request  # noqa: E402
_dead = urllib.request.Request("http://127.0.0.1:9/v1/chat/completions",
                               data=b"{}", method="POST")
G.SETTINGS["retries"] = 1
_orig_get_opener = G.get_opener


class _RefusedOpener:
    def open(self, req, timeout=None):
        raise urllib.error.URLError(ConnectionRefusedError(10061, "Connection refused"))


G.get_opener = lambda: _RefusedOpener()
try:
    G._fetch_completion(_dead, time.time())
    ok(False, "TC-TMO-08 连不上归为 connect 而不是排队")
except G.UpstreamTimeout as e:
    ok(e.phase == "connect", "TC-TMO-08 连不上归为 connect 而不是排队", e.phase)
finally:
    G.get_opener = _orig_get_opener
    G.SETTINGS["retries"] = 3

ok(G.SETTINGS["idle_timeout"] >= 120,
   "TC-TMO-09 等下一个字的判死线已放宽到 120s 以上（v2.4.0 由 60 提到 150："
   "60 秒在上游限流时段会误杀写到一半的长报告）", G.SETTINGS["idle_timeout"])
ok(G.SETTINGS["idle_timeout"] < 180,
   "TC-TMO-09b 网关的无数据线必须短于客户端 stall_timeout(180)："
   "网关先判，才能带着残稿回去交给结构校验", G.SETTINGS["idle_timeout"])
ok(G.SETTINGS["total_timeout"] >= 1200,
   "TC-TMO-10 总时长上限放宽到 20 分钟以上", G.SETTINGS["total_timeout"])
ok("sse" in G.Handler.__dict__ or hasattr(G, "Heartbeat"),
   "TC-TMO-11 心跳类已就位")


# ---------------------------------------------------------------- 网关 HTTP 桩
class Stub(BaseHTTPRequestHandler):
    mode = "sse_ok"
    seen = {}

    def log_message(self, *a):
        pass

    def do_GET(self):
        body = {"status": "ok",
                "caps": ["cache_ts", "sse"] if self.mode != "old" else ["cache_ts"]}
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_POST(self):
        n = int(self.headers.get("Content-Length", 0))
        self.rfile.read(n)
        Stub.seen["accept"] = self.headers.get("Accept") or ""
        if self.mode == "old":
            raw = json.dumps({"text": "老网关整段返回", "usage": {}, "cached": False}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.end_headers()

        def w(s):
            self.wfile.write(s.encode())
            self.wfile.flush()

        if self.mode == "sse_ok":
            w(': {"elapsed": 0.1, "note": "已受理"}\n\n')
            w(': {"elapsed": 1.2, "chars": 800}\n\n')
            w('data: ' + json.dumps({"text": "心很跳的报告", "usage": {"total_tokens": 9},
                                     "cached": False}, ensure_ascii=False) + "\n\n")
            w("data: [DONE]\n\n")
        elif self.mode == "sse_err":
            w(': {"elapsed": 0.1, "note": "已受理"}\n\n')
            w(': {"elapsed": 2.0, "chars": 3000}\n\n')
            w("event: error\n")
            w('data: ' + json.dumps({"error": "生成中断：60 秒没有新数据（已生成 3000 字）",
                                     "phase": "streaming", "partial": "三千字的残稿"},
                                    ensure_ascii=False) + "\n\n")
            w("data: [DONE]\n\n")
        elif self.mode == "sse_empty":
            w(': {"elapsed": 0.1}\n\n')
            w("data: [DONE]\n\n")


def serve(mode):
    Stub.mode = mode
    srv = ThreadingHTTPServer(("127.0.0.1", 0), Stub)
    threading.Thread(target=srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
    return srv, f"http://127.0.0.1:{srv.server_address[1]}"


tmpdir = Path(tempfile.mkdtemp(prefix="sr227-"))


def mkcfg(url):
    return {"gateway": {"url": url, "retries": 1}, "_workspace": tmpdir}


print("\n[TC-SSE] 客户端：按能力分流、心跳解析、残稿落盘")

srv, url = serve("sse_ok")
try:
    cfg = mkcfg(url)
    ok("sse" in (R.gateway_caps(cfg) or set()), "TC-SSE-01 能识别网关支持心跳")
    resp = R.call_gateway(cfg, {"mode": "prompt", "flow": "card1", "request_id": "rid-1"})
    ok(resp.get("text") == "心很跳的报告", "TC-SSE-02 事件流里能取回结果", resp)
    ok("text/event-stream" in Stub.seen.get("accept", ""),
       "TC-SSE-03 支持心跳时请求头带 Accept（网关才知道要发事件流）",
       Stub.seen.get("accept"))
finally:
    srv.shutdown()
    srv.server_close()

srv, url = serve("sse_err")
try:
    cfg = mkcfg(url)
    try:
        R.call_gateway(cfg, {"mode": "prompt", "flow": "card2", "request_id": "rid-2"})
        ok(False, "TC-SSE-04 网关报错时抛异常")
    except RuntimeError as e:
        msg = str(e)
        ok("生成中途断了" in msg, "TC-SSE-04 报错带中文阶段标签，不只丢一句英文", msg[:60])
    parts = list((tmpdir / "reports").glob("_partial-*.md"))
    ok(len(parts) >= 1 and "三千字的残稿" in parts[-1].read_text(encoding="utf-8"),
       "TC-SSE-05 中断时把已生成的部分落盘（不再一无所获）", [p.name for p in parts])
    ok(all(p.name.startswith("_partial-") for p in parts),
       "TC-SSE-06 残稿用 _partial- 前缀，不会被账本/复查当成正式报告")
finally:
    srv.shutdown()
    srv.server_close()

srv, url = serve("sse_empty")
try:
    try:
        R.call_gateway(mkcfg(url), {"mode": "prompt", "flow": "card1"})
        ok(False, "TC-SSE-07 事件流没有结果帧要明确报错")
    except RuntimeError as e:
        ok("没有返回结果" in str(e), "TC-SSE-07 事件流没有结果帧要明确报错", str(e)[:50])
finally:
    srv.shutdown()
    srv.server_close()

srv, url = serve("old")
try:
    cfg = mkcfg(url)
    ok("sse" not in (R.gateway_caps(cfg) or set()), "TC-SSE-08 老网关识别为不支持心跳")
    resp = R.call_gateway(cfg, {"mode": "prompt", "flow": "card1"})
    ok(resp.get("text") == "老网关整段返回", "TC-SSE-09 老网关照旧拿整段 JSON（不逼人同时升级）")
    ok("text/event-stream" not in Stub.seen.get("accept", ""),
       "TC-SSE-10 老网关不请求事件流，两边版本可以不一致")
finally:
    srv.shutdown()
    srv.server_close()

ok(R.gateway_alive({"gateway": {"url": "http://127.0.0.1:9"}}, timeout=0.05) is False,
   "TC-SSE-11 网关卡死时能立刻判死（重试前探活）")
_orig_r_open = R._open
R._open = lambda req, timeout=None: _orig_r_open(req, timeout=0.05)
try:
    ok(R.gateway_caps({"gateway": {"url": "http://127.0.0.1:9"}}) is None,
       "TC-SSE-12 探测失败返回 None 而不是抛异常（探测不该把审核弄挂）")
finally:
    R._open = _orig_r_open
ok(R.save_partial({"gateway": {}, "_workspace": tmpdir}, {"flow": "x"}, "") is None,
   "TC-SSE-13 空残稿不写文件（不留垃圾）")

print(f"\n合计：{PASS} 通过，{FAIL} 失败")
sys.exit(1 if FAIL else 0)
