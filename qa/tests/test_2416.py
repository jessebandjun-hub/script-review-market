# -*- coding: utf-8 -*-
"""v2.4.16 回归：cache_prefix_key 静态化（模型+流程+轮次+词集版本+静态前缀指纹）。

来源：2026-12-03 缓存 TTL 实测与方案。旧 key = sr|{model}|{flow}|sha256(system 全文)[:12]，
system 尾部拼了 length_facts_text（每次正文统计都变）/material_rule_text（基稿份数）/
coverage_rule_text（首审复查）/format_rule_text → 同流程多个 key → server.py:693 注释
写明 key 是路由键 → 请求散到不同上游机器、各自冷启动。

方案：key 改为 sr|{model}|{flow}@{round}|rv{ver}|{静态前缀指纹}[:12]，指纹只取审核词
+gates_doc（不含 recheck_doc 与四段动态文本），由 review.py 显式传入；server.py 优先用
新字段，老调用方回退旧算法。prompt 内容一字不改，审核标准/90 分线不动。

测试分四层：
  A–G 纯函数：key 构成、回退、长度、审计字段
  H   请求体：monkeypatch _fetch_completion，核对发出的 prompt_cache_key 与 messages
  I   本地结果缓存：cache_key 不受新字段影响、不同正文仍隔离
  J   端到端 payload：review.py 的 cache_static_sig 组装后传给网关，指纹一致
  K   旁路安全：map 模式 key 不漂移、缺字段不抛异常

全程离线：拦掉 _fetch_completion 与 audit 写盘，不调真实上游、不写账本、不扣额度、不推群。
"""
import hashlib
import importlib.util
import json
import os
import sys
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
sys.path.insert(0, str(SRC / "gateway"))

import review as R  # noqa: E402
import server as S  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


MODEL = "gpt-6.1-terra"
FLOW = "card2_cn"
VER = "2026-11-12.8"
SIG = "9f3a1c2d4e5f"
SYS_A = "审核词全文甲\n\n---\n\n关卡附录乙"
SYS_B = SYS_A + "\n\n---\n\n【篇幅｜脚本已核验的事实】总字数 42000"
SYS_C = SYS_A + "\n\n---\n\n【材料角色｜脚本已核验的事实】本次提供 2 份基准稿"


def p(**kw):
    base = {"request_id": "req-2416", "model": MODEL, "mode": "prompt", "flow": FLOW,
            "system": SYS_A, "user": "本次正文甲",
            "cache_sig": SIG, "rubric_ver": VER, "recheck": False}
    base.update(kw)
    return base


def key(**kw):
    return S.cache_prefix_key(p(**kw))


print("== TC-CPK-A 同流程不同正文／篇幅／基稿份数 → key 相同 ==")
k_a = key(system=SYS_A, user="正文甲")
k_b = key(system=SYS_B, user="正文乙")   # length_facts 数字变了
k_c = key(system=SYS_C, user="正文丙")   # 基稿份数变了
ok(k_a == k_b == k_c, "A1 动态段漂移不改 key（核心断言）", (k_a, k_b, k_c))
ok(k_a.endswith(SIG), "A2 sig 段是显式指纹而非 system 全文哈希", k_a)

print("== TC-CPK-B 轮次位区分首审／复查，各自稳定 ==")
k_first = key(recheck=False)
k_first2 = key(recheck=False, system=SYS_B, user="另一个正文")
k_re = key(recheck=True)
ok(k_first != k_re, "B1 首审与复查 key 不同", (k_first, k_re))
ok(k_first == k_first2, "B2 同为首审、正文不同仍同 key", (k_first, k_first2))
ok("card2_cn@1" in k_first and "card2_cn@2" in k_re, "B3 轮次位写在 flow 段",
   (k_first, k_re))

print("== TC-CPK-C 词集版本／审核词全文变化 → key 变 ==")
ok(key() != key(rubric_ver="2026-11-13.1"), "C1 版本变 key 变")
ok(key() != key(cache_sig="abcdef012345"), "C2 审核词全文变（指纹变）key 变")

s1 = R.cache_static_sig("审核词全文", "关卡附录")
s2 = R.cache_static_sig("审核词全文", "关卡附录")
s3 = R.cache_static_sig("审核词改了", "关卡附录")
s4 = R.cache_static_sig("审核词全文", "关卡附录改了")
ok(s1 == s2 and s1 != s3 and s1 != s4, "C3 静态指纹只看审核词+gates",
   (s1, s2, s3, s4))
ok(len(s1) == 12, "C4 静态指纹 12 位", s1)
ok(bool(R.cache_static_sig("审核词", "")) and bool(R.cache_static_sig("", "附录")),
   "C5 审核词或附录单独为空也能算指纹")

print("== TC-CPK-D 换模型 → key 变 ==")
ok(key() != key(model="gpt-5.1"), "D1 模型变 key 变")

print("== TC-CPK-E 老调用方回退 ==")
old = {"model": MODEL, "mode": "prompt", "flow": FLOW,
       "system": SYS_A, "user": "正文甲"}
old_expected = "sr|%s|%s|%s" % (MODEL, FLOW,
                               hashlib.sha256(SYS_A.encode("utf-8")).hexdigest()[:12])
ok(S.cache_prefix_key(old) == old_expected, "E1 不传新字段时与旧算法逐字相同",
   (S.cache_prefix_key(old), old_expected))
ok(S.cache_prefix_key({**old, "rubric_ver": VER}) == old_expected,
   "E2 只给版本、无指纹仍回退旧样")

print("== TC-CPK-F 长度与截断 ==")
long_k = key(model="gpt-6.1-terra-long-model-name-xxxxx",
             flow="card2_cn_very_long_flow_name",
             rubric_ver="2026-11-12.8-extra-long-suffix")
ok(len(long_k) <= 64, "F1 超长字段 key 不超 64", (len(long_k), long_k))
short_k = key()
ok(short_k.endswith(SIG) and len(short_k.split("|")[-1]) == 12,
   "F2 正常长度下 12 位指纹完整未被截断", short_k)

print("== TC-CPK-G 审计字段 ==")
src = (SRC / "gateway" / "server.py").read_text(encoding="utf-8")
ok("rubric_ver" in src and "cache_static_sig" in src,
   "G1 prompt.ok 审计带版本与静态指纹字段")

print("== TC-CPK-H 请求体（拦 _fetch_completion，不发网络）==")
captured = {"body": None, "audits": []}
_orig_fetch, _orig_audit = S._fetch_completion, S.audit
_orig_key = S.SETTINGS.get("_api_key")


def fake_fetch(req, started, on_progress=None):
    captured["body"] = json.loads(req.data.decode("utf-8"))
    return "一、审核范围\n【一卡总分】90／100分\n", {
        "total_tokens": 100, "prompt_tokens": 80, "completion_tokens": 20,
        "prompt_tokens_details": {"cached_tokens": 40}}


def fake_audit(rec):
    captured["audits"].append(dict(rec))


S._fetch_completion = fake_fetch
S.audit = fake_audit
S.SETTINGS["_api_key"] = "offline-test-key"
try:
    text, usage = S.call_openai(p())
finally:
    S._fetch_completion, S.audit = _orig_fetch, _orig_audit
    if _orig_key is None:
        S.SETTINGS.pop("_api_key", None)
    else:
        S.SETTINGS["_api_key"] = _orig_key

body = captured["body"] or {}
ok(body.get("prompt_cache_key") == k_a, "H1 请求体带的 key 就是静态化 key",
   (body.get("prompt_cache_key"), k_a))
msgs = body.get("messages") or []
ok(len(msgs) == 2 and msgs[0]["content"] == SYS_A and msgs[1]["content"] == "本次正文甲",
   "H2 送进模型的 system/user 逐字未改", msgs)
ok(not any(x in body for x in ("cache_sig", "rubric_ver", "recheck")),
   "H3 新字段只做元数据，不混进请求体顶层", list(body))
ok(body.get("prompt_cache_retention") == "24h", "H4 retention 参数仍在",
   body.get("prompt_cache_retention"))
ok(usage.get("cached_tokens") == 40 and usage.get("prompt_tokens") == 80,
   "H5 命中量统计照常透传", usage)
ok(any(a.get("event") == "prompt.ok" and a.get("cache_static_sig") == SIG
       and a.get("rubric_ver") == VER for a in captured["audits"]),
   "H6 审计真的落了版本与指纹字段", captured["audits"])

from io import BytesIO
from urllib.error import HTTPError
from unittest.mock import patch

for rejected, retained in [("prompt_cache_retention", "prompt_cache_key"),
                           ("prompt_cache_key", "prompt_cache_retention")]:
    requests = []
    captured["audits"].clear()

    def reject_once(req, started, on_progress=None):
        requests.append(json.loads(req.data))
        if len(requests) == 1:
            raise HTTPError(req.full_url, 400, "bad request", {},
                            BytesIO(("unsupported_parameter: " + rejected).encode()))
        return fake_fetch(req, started, on_progress)

    with patch.object(S, "_fetch_completion", reject_once), patch.object(S, "audit", fake_audit), \
            patch.dict(S.SETTINGS, _api_key="offline-test-key"):
        S.call_openai(p(recheck=True))
    ok(len(requests) == 2 and rejected not in requests[1] and retained in requests[1]
       and requests[1]["messages"] == requests[0]["messages"],
       "H7 只移除被拒参数 " + rejected)
    ok(any(a.get("event") == "prompt.ok" and a.get("recheck") is True
           and a.get("cache_retention") == requests[-1].get("prompt_cache_retention")
           and a.get("cache_key") == requests[-1].get("prompt_cache_key")
           for a in captured["audits"]), "H8 记录实际发送的缓存选项与审核轮次")

print("== TC-CPK-I 本地结果缓存隔离 ==")
payload_new = p()
payload_old = {k: v for k, v in payload_new.items()
               if k not in ("cache_sig", "rubric_ver", "recheck")}
ok(S.cache_key(payload_new) == S.cache_key(payload_old),
   "I1 新字段不改变本地结果缓存 key（旧报告不被误失效）")
expect_ck = hashlib.sha256(json.dumps(
    [MODEL, SYS_A, "本次正文甲"], ensure_ascii=False).encode("utf-8")).hexdigest()
ok(S.cache_key(payload_new) == expect_ck, "I2 本地 key 仍只由 model/system/user 决定")
ok(S.cache_key(p(user="另一个正文")) != S.cache_key(payload_new),
   "I3 不同正文本地缓存仍隔离（不会串报告）")
ok(S.cache_prefix_key(p(user="另一个正文")) == k_a,
   "I4 上游 key 相同、本地 key 不同：两层职责不混")

print("== TC-CPK-J 端到端 payload（review.py 真函数）==")
ok(R.cache_static_sig("审核词全文", "关卡附录")
   == hashlib.sha256("审核词全文\n\n---\n\n关卡附录".encode("utf-8")).hexdigest()[:12],
   "J1 静态指纹算法与预期一致")
real_sig = R.cache_static_sig("审核词全文", "关卡附录")
real = p(cache_sig=real_sig, recheck=True, system="审核词全文\n\n---\n\n关卡附录")
ok(S.cache_prefix_key(real).endswith(real_sig),
   "J2 端到端：review 指纹 → 网关 key 末段就是该指纹")
ok("card2_cn@2" in S.cache_prefix_key(real), "J3 端到端：复查轮次位生效")
ok(S.cache_prefix_key(p(cache_sig=real_sig, recheck=False))
   != S.cache_prefix_key(real), "J4 端到端：首审与复查不会混用 key")
# 真实 payload 组装点确实传了三个新字段（防止只改了函数、忘了调用处）
assembly = (SRC / "scripts" / "review.py").read_text(encoding="utf-8")
ok('"cache_sig": cache_static_sig(rubric, _gdoc)' in assembly
   and '"rubric_ver": flow.get("rubric_ver") or ""' in assembly
   and '"recheck": bool(recheck)' in assembly,
   "J5 review.py 调用处真的把新字段塞进 payload")

print("== TC-CPK-K 旁路安全 ==")
map_payload = {"model": MODEL, "mode": "map",
               "rulepack": {"id": "dim", "version": "3"},
               "dimensions": [], "chunk": {}}
mk = S.cache_prefix_key(map_payload)
ok(mk == f"sr|{MODEL}|dim-v3|", "K1 map 模式 key 格式未漂移", mk)
ok(S.cache_prefix_key({**map_payload, "cache_sig": SIG, "rubric_ver": VER}) == mk,
   "K2 map 模式带冗余字段也不改 key")
try:
    mk2 = S.cache_prefix_key({"mode": "prompt", "flow": FLOW, "system": SYS_A})
    ok(isinstance(mk2, str) and mk2.startswith("sr|"),
       "K3 无模型、无版本、无指纹也不抛异常", mk2)
except Exception as e:
    ok(False, "K3 无模型、无版本、无指纹也不抛异常", repr(e))

print()
print(f"结果：PASS={PASS} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
