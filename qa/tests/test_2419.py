# -*- coding: utf-8 -*-
"""v2.4.19 回归：Ed25519 射影坐标加速 + 策略包/SKILL.md 瘦身。

覆盖：
1. RFC 8032 §7.1 官方测试向量 1/2/3（public_key / sign / verify 逐字节一致）；
2. 篡改消息、篡改签名、错公钥、s >= L、非法长度的负面安全性；
3. 现存 policy.bundle / rubrics manifest 签名向后兼容校验；
4. sign / verify 性能门槛（单次 < 50ms）；
5. policy.bundle (<12 KB)、policy.yaml (<8 KB)、SKILL.md (<65 KB) 体积瘦身校验。

纯离线执行，兼容开发源与分发包解压目录。
"""
import json
import os
import sys
import time
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))

import ed25519       # noqa: E402
import policy_guard  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


print("== 1. RFC 8032 §7.1 官方测试向量 ==")
VECTORS = [
    (
        "TEST 1 (empty msg)",
        "9d61b19deffd5a60ba844af492ec2cc44449c5697b326919703bac031cae7f60",
        "d75a980182b10ab7d54bfed3c964073a0ee172f3daa62325af021a68f707511a",
        b"",
        "e5564300c360ac729086e2cc806e828a84877f1eb8e5d974d873e06522490155"
        "5fb8821590a33bacc61e39701cf9b46bd25bf5f0595bbe24655141438e7a100b",
    ),
    (
        "TEST 2 (1-byte msg)",
        "4ccd089b28ff96da9db6c346ec114e0f5b8a319f35aba624da8cf6ed4fb8a6fb",
        "3d4017c3e843895a92b70aa74d1b7ebc9c982ccf2ec4968cc0cd55f12af4660c",
        b"r",
        "92a009a9f0d4cab8720e820b5f642540a2b27b5416503f8fb3762223ebdb69da"
        "085ac1e43e15996e458f3613d0f11d8c387b2eaeb4302aeeb00d291612bb0c00",
    ),
    (
        "TEST 3 (2-byte msg)",
        "c5aa8df43f9f837bedb7442f31dcb7b166d38535076f094b85ce3a2e0b4458f7",
        "fc51cd8e6218a1a38da47ed00230f0580816ed13ba3303ac5deb911548908025",
        bytes.fromhex("af82"),
        "6291d657deec24024827e69c3abe01a30ce548a284743a445e3680d7db5ac3ac"
        "18ff9b538d16f290ae67f760984dc6594a7c15e9716ed28dc027beceea1ec40a",
    ),
]

for label, sk_hex, pk_hex, msg, sig_hex in VECTORS:
    sk = bytes.fromhex(sk_hex)
    pk = bytes.fromhex(pk_hex)
    sig = bytes.fromhex(sig_hex)
    ok(ed25519.public_key(sk) == pk, f"RFC8032 {label} public_key 逐字节一致")
    ok(ed25519.sign(sk, msg) == sig, f"RFC8032 {label} sign 逐字节一致")
    ok(ed25519.verify(pk, msg, sig) is True, f"RFC8032 {label} verify 通过")


print("== 2. 负面安全校验 ==")
_sk = bytes.fromhex(VECTORS[2][1])
_pk = bytes.fromhex(VECTORS[2][2])
_msg = VECTORS[2][3]
_sig = bytes.fromhex(VECTORS[2][4])

ok(ed25519.verify(_pk, _msg + b"\x00", _sig) is False, "篡改消息 → False")
_bad_sig = bytearray(_sig)
_bad_sig[10] ^= 0x01
ok(ed25519.verify(_pk, _msg, bytes(_bad_sig)) is False, "篡改签名 1 字节 → False")
_bad_pk = bytearray(_pk)
_bad_pk[0] ^= 0x01
ok(ed25519.verify(bytes(_bad_pk), _msg, _sig) is False, "错公钥 → False")
_high_s = _sig[:32] + ed25519.L.to_bytes(32, "little")
ok(ed25519.verify(_pk, _msg, _high_s) is False, "s >= L 拒绝（防延展性）")
ok(ed25519.verify(_pk[:31], _msg, _sig) is False, "公钥长度不足 → False")
ok(ed25519.verify(_pk, _msg, _sig[:63]) is False, "签名长度不足 → False")


print("== 3. 现存策略包与审核词签名向后兼容 ==")
_pub = bytes.fromhex(policy_guard.PUBKEY_HEX)
_bun = json.loads((SRC / "policy" / "policy.bundle").read_text(encoding="utf-8"))
_bsig = bytes.fromhex((SRC / "policy" / "policy.sig").read_text(encoding="utf-8").strip())
ok(ed25519.verify(_pub, policy_guard.canonical(_bun), _bsig) is True,
   "policy.bundle + policy.sig 验签通过")
_man = json.loads((SRC / "rubrics" / "manifest.json").read_text(encoding="utf-8"))
_msig = bytes.fromhex((SRC / "rubrics" / "rubrics.sig").read_text(encoding="utf-8").strip())
ok(ed25519.verify(_pub, policy_guard.canonical(_man), _msig) is True,
   "rubrics/manifest.json + rubrics.sig 验签通过")


print("== 4. Ed25519 性能门槛 (< 50ms) ==")
t0 = time.perf_counter()
for _ in range(5):
    ed25519.sign(_sk, _msg)
sign_ms = (time.perf_counter() - t0) * 1000 / 5

t1 = time.perf_counter()
for _ in range(5):
    ed25519.verify(_pk, _msg, _sig)
verify_ms = (time.perf_counter() - t1) * 1000 / 5

ok(sign_ms < 50.0, f"单次 sign < 50ms（实测 {sign_ms:.2f}ms）", sign_ms)
ok(verify_ms < 50.0, f"单次 verify < 50ms（实测 {verify_ms:.2f}ms）", verify_ms)


print("== 5. 策略包与文档体积瘦身 ==")
_bun_bytes = (SRC / "policy" / "policy.bundle").stat().st_size
_skill_bytes = (SRC / "SKILL.md").stat().st_size
ok(_bun_bytes < 12 * 1024, f"policy.bundle < 12 KB（实测 {_bun_bytes} B）", _bun_bytes)
ok(_skill_bytes < 65 * 1024, f"SKILL.md < 65 KB（实测 {_skill_bytes} B）", _skill_bytes)
_yaml = SRC / "policy" / "policy.yaml"
if _yaml.is_file():
    _yaml_bytes = _yaml.stat().st_size
    ok(_yaml_bytes < 8 * 1024, f"policy.yaml < 8 KB（实测 {_yaml_bytes} B）", _yaml_bytes)
else:
    print("  SKIP  分发包不含 policy.yaml，跳过 policy.yaml 体积检查")

print("== 6. 200集审核时间归一与送审日期注入（TC-TS） ==")
import review as R  # noqa: E402

_rec_fn = getattr(R, "reconcile_review_time", None)
ok(callable(_rec_fn), "TC-TS-01 reconcile_review_time 已实现")


def _rtime(txt, ts="2026-12-04 10:49:14", key="s200_card1"):
    return _rec_fn(txt, ts, key) if callable(_rec_fn) else (txt, "")


_TS = "2026-12-04 10:49:14"
_HDR = (
    "# 海外200集一卡审核报告\n\n"
    "- 剧本文件：顶不住-一卡.md\n"
    f"- 审核时间：{_TS}\n"
    "- 基稿：申报表\n"
    "- 本轮性质：第 1 次\n\n"
    "---\n\n"
)

_CASE_0717 = (
    _HDR
    + "《顶不住！黑化大佬他又疯又撩人》—一卡01—20260717\n"
    + "海外200集第二关·单套一卡审核报告（初审）\n"
    + "- 剧本文件：顶不住-一卡.md\n"
    + "- 审核时间：2026-07-17\n"
    + "评分汇总：开篇13/15；总分86/100。\n"
    + "报告结论：修改后再审\n"
    + "\n第一大项：整体结论与审核边界\n"
)
_out1, _note1 = _rtime(_CASE_0717, _TS, "s200_card1")
ok("- 审核时间：2026-12-04 10:49:14" in _out1 and "2026-07-17" not in _out1,
   "TC-TS-02 双头报告里模型自编 2026-07-17 被归一为脚本权威时间", _out1[:400])
ok(_out1.startswith(_HDR), "TC-TS-03 脚本 header 保持原样不变")
ok(bool(_note1), "TC-TS-04 发生替换时返回非空说明", _note1)
ok("—一卡01—20261204" in _out1 and "20260717" not in _out1,
   "TC-TS-05 模型标题行紧凑日期戳 20260717 同步校正为 20261204")

for _idx, (_line_in, _want_line) in enumerate([
    ("审核时间：本次对话；具体日期未提供", "审核时间：2026-12-04 10:49:14"),
    ("审核时间：待核", "审核时间：2026-12-04 10:49:14"),
    ("- **审核时间**：2026-07-17", "- **审核时间**：2026-12-04 10:49:14"),
    ("审核时间 2026-07-17", "审核时间 2026-12-04 10:49:14"),
    ("- 审核时间 〔实际日期及时间〕", "- 审核时间 2026-12-04 10:49:14"),
], start=6):
    _sample = _HDR + "《X》—第11—30集—2026-07-17\n" + _line_in + "\n评分汇总：总分91/100。\n"
    _fixed, _nt = _rtime(_sample, _TS, "s200_30")
    ok(_want_line in _fixed and "—第11—30集—2026-12-04" in _fixed and bool(_nt),
       f"TC-TS-{_idx:02d} 兼容写法「{_line_in}」与带横杠标题日期戳均归一", _fixed[:300])

_GUARD_CASE = (
    _HDR
    + "《X》—第11—30集—2026-12-04\n"
    + f"审核时间：{ _TS }\n"
    + "上次审核时间：2026-11-28 09:00:00\n"
    + "评分汇总：总分92/100。\n\n"
    + "第一大项：整体结论与审核边界\n"
    + "引用示例：审核时间：2026-07-17\n"
)
_g_out, _g_note = _rtime(_GUARD_CASE, _TS, "s200_30")
ok(_g_out == _GUARD_CASE and _g_note == "",
   "TC-TS-11 幂等：时间一致、含上次审核时间、正文大项后示例均不误改", (_g_note, _g_out != _GUARD_CASE))

_OLD_CASE = (
    _HDR
    + "## 二、整体结论\n【一卡总分】92／100分\n"
    + "审核时间：2026-07-17\n"
)
_o_out, _o_note = _rtime(_OLD_CASE, _TS, "card1_cn")
ok(_o_out == _OLD_CASE and _o_note == "",
   "TC-TS-12 老八关（card1_cn）原样放行不改动")

_no_key_new, _nk_note = _rtime(_CASE_0717, _TS, "")
ok("2026-07-17" not in _no_key_new and bool(_nk_note),
   "TC-TS-13 key='' 但命中「评分汇总/本轮总分」新格式信号时仍能归一")
_no_key_old, _nko_note = _rtime(_OLD_CASE, _TS, "")
ok(_no_key_old == _OLD_CASE and _nko_note == "",
   "TC-TS-14 key='' 且无新格式信号时原样返回")

_rev_src = "\n".join(
    p.read_text(encoding="utf-8")
    for p in [SRC / "scripts" / "review.py", *sorted((SRC / "scripts").glob("sr_*.py"))]
)
_up_start = _rev_src.find("user_parts = [")
_up_end = _rev_src.find('user = "\\n".join(user_parts)', _up_start)
_up_block = _rev_src[_up_start:_up_end] if _up_start >= 0 and _up_end > _up_start else ""
ok('if key.startswith("s200_"):' in _up_block and "审核日期：" in _up_block,
   "TC-TS-15 cmd_audit 仅对 s200_* 在送审信息注入「审核日期：YYYY-MM-DD」")
ok("{ts}" not in _up_block and "审核时间" not in _up_block,
   "TC-TS-16 user_parts 绝不注入带时分秒的 ts（保住同日本地 cache_key 幂等缓存）")
ok("reconcile_review_time(body_text, ts, key)" in _rev_src,
   "TC-TS-17 cmd_audit 落盘前接入 reconcile_review_time")

# =====================================================================
# v2.4.18 遗留 P2 + 本地结果缓存 TTL/版本列
# =====================================================================
import importlib.util  # noqa: E402
import io              # noqa: E402
import re              # noqa: E402
import sqlite3         # noqa: E402
import tempfile        # noqa: E402
from contextlib import redirect_stdout      # noqa: E402
from datetime import datetime, timedelta    # noqa: E402
from types import SimpleNamespace           # noqa: E402

import flows as F  # noqa: E402

print("\n== 7. P2-1 文案更新（16 流程）==")
_skill_txt = (SRC / "SKILL.md").read_text(encoding="utf-8")
_skill_lines = _skill_txt.splitlines()
_fm = "\n".join(_skill_lines[:10])
ok("海外200集申报表" in _fm and "海外200集一卡" in _fm
   and "海外200集11-30" in _fm and "十六个流程" in _fm,
   "TC-P2-DOC-01 SKILL.md frontmatter 含 200集关键词与十六个流程")
ok("八个流程" not in _fm and "八流程固定名" not in _fm,
   "TC-P2-DOC-02 SKILL.md frontmatter 不含八个流程旧文案")
ok("八个流程" not in _skill_txt and "八流程" not in _skill_txt,
   "TC-P2-DOC-03 SKILL.md 全文不再出现八个流程/八流程")

_menu_m = re.search(r"def cmd_menu\(.*?\n(?=def )", _rev_src, re.S)
_menu_src = _menu_m.group(0) if _menu_m else ""
_doc_m = re.search(r"def cmd_doctor\(.*?\n(?=def )", _rev_src, re.S)
_doc_src = _doc_m.group(0) if _doc_m else ""
ok("八个流程" not in _menu_src and '"海外200集"' in _menu_src,
   "TC-P2-DOC-04 cmd_menu 不含八个流程且有海外200集分组")
ok("八个流程与所需材料" not in _doc_src and "八个流程统一" not in _doc_src,
   "TC-P2-DOC-05 cmd_doctor 不再写八个流程")

_menu_buf = io.StringIO()
with redirect_stdout(_menu_buf):
    R.cmd_menu(SimpleNamespace(json=False, show=None))
_menu_out = _menu_buf.getvalue()
ok("16 个流程" in _menu_out
   and "── 国外 ──" in _menu_out
   and "── 国内 ──" in _menu_out
   and "── 海外200集 ──" in _menu_out
   and _menu_out.find("9)") > _menu_out.find("── 海外200集 ──"),
   "TC-P2-DOC-06 cmd_menu 输出 16 个流程且海外200集第9–16项独立分组",
   _menu_out[:400])

print("\n== 8. P2-2 coverage_rule_text 与 coverage_verify ==")
_cov_first_200 = R.coverage_rule_text(False, "s200_card1")
_cov_re_200 = R.coverage_rule_text(True, "s200_card1")
ok("唯一一次全量审核" in _cov_first_200 and "不得留待下轮再提" in _cov_first_200
   and all(x not in _cov_first_200 for x in ("_gates.md", "第九节", "_recheck.md", "四、5", "全量覆盖声明")),
   "TC-P2-COV-01 s200 首次 coverage_rule_text 剥除老词引用与全量覆盖声明", _cov_first_200)
ok("新问题分级" in _cov_re_200 and "仅提示" in _cov_re_200
   and all(x not in _cov_re_200 for x in ("_recheck.md", "四、5", "【必须修改】")),
   "TC-P2-COV-02 s200 复查 coverage_rule_text 剥除 _recheck.md/【必须修改】", _cov_re_200)

_cov_first_old_default = R.coverage_rule_text(False)
_cov_first_old_cn = R.coverage_rule_text(False, "card1_cn")
ok(_cov_first_old_default == _cov_first_old_cn
   and "_gates.md 第九节" in _cov_first_old_cn
   and "全量覆盖声明" in _cov_first_old_cn,
   "TC-P2-COV-03 老八关首次 coverage_rule_text 逐字不变")

_cov_re_old_default = R.coverage_rule_text(True)
_cov_re_old_topic = R.coverage_rule_text(True, "topic")
ok(_cov_re_old_default == _cov_re_old_topic
   and "_recheck.md 四、5" in _cov_re_old_topic,
   "TC-P2-COV-04 老八关复查 coverage_rule_text 逐字不变")

ok(R.coverage_verify("评分汇总：总分91/100。\n报告结论：通过\n", False, "s200_card1") == []
   and bool(R.coverage_verify("二、整体结论\n【选题总分】80／100分\n", False, "topic_cn"))
   and bool(R.coverage_verify("二、整体结论\n【选题总分】80／100分\n", False)),
   "TC-P2-COV-05 s200 首审 coverage_verify 返回空列表，老八关与2参数兼容")
ok("coverage_rule_text(True, key)" in _rev_src
   and "coverage_rule_text(False, key)" in _rev_src
   and "coverage_verify(report, bool(recheck), key)" in _rev_src,
   "TC-P2-COV-06 review.py 调用点传入 key")

print("\n== 9. P2-3 _ALLOW_RE 与 flows.series ==")
_ALW_CASES = [
    ("TC-P2-ALW-01 本关放行：否", "本关放行：否", False, True, False),
    ("TC-P2-ALW-02 是否放行：不予放行", "是否放行：不予放行", False, True, False),
    ("TC-P2-ALW-03 是否放行进入第七关：否", "是否放行进入第七关：否", False, True, False),
    ("TC-P2-ALW-04 本关放行\\t暂不放行", "本关放行\t暂不放行", False, True, False),
    ("TC-P2-ALW-05 完结放行：待核", "完结放行：待核", False, True, False),
    ("TC-P2-ALW-06 关卡状态：...不予放行",
     "关卡状态：项目《X》·海外200集·第八关·本次92分≥90分·不予放行", False, True, False),
    ("TC-P2-ALW-07 本关放行：放行", "本关放行：放行", True, False, True),
    ("TC-P2-ALW-08 完结放行：完结初审通过", "完结放行：完结初审通过", True, False, True),
    ("TC-P2-ALW-09 散文「本关放行条件是...」不误拦",
     "一、整体结论\n本关放行条件是总分≥90且无阻断项。", None, False, True),
]
for _name, _line, _exp_allow, _exp_blk, _exp_pass in _ALW_CASES:
    _txt = f"评分汇总：总分92/100。\n报告结论：通过\n{_line}\n"
    _v = R.report_verdict(_txt)
    _ok = (
        (_v["allow"] is _exp_allow if _exp_allow is not None else _v["allow"] in (None, True))
        and _v["allow_blocked"] is _exp_blk
        and R.verdict_passes(_v) is _exp_pass
    )
    ok(_ok, _name, _v)

_v_old_yes = R.report_verdict("## 二、整体结论\n【最终审核结论】直接通过\n是否允许进入下一关：是\n")
_v_old_no = R.report_verdict("## 二、整体结论\n【最终审核结论】直接通过\n是否允许进入下一关：不允许\n")
ok(_v_old_yes["allow"] is True and _v_old_yes["allow_blocked"] is False
   and _v_old_no["allow"] is False and _v_old_no["allow_blocked"] is True,
   "TC-P2-ALW-10 老八关「是否允许进入下一关」行为逐字不变", (_v_old_yes, _v_old_no))

ok(all(F.series(F.FLOWS[k]) == "海外200集" for k in F.FLOWS if k.startswith("s200_")),
   "TC-P2-ALW-11 8个 s200_* 的 flows.series 返回 海外200集")
ok(all(F.series(F.FLOWS[k]) == "国内" for k in ("topic_cn", "card1_cn", "card2_cn", "full_cn"))
   and all(F.series(F.FLOWS[k]) == "国外" for k in ("topic", "card1", "card2", "full")),
   "TC-P2-ALW-12 老八关 flows.series 返回 国内/国外 不变")

print("\n== 10. 本地结果缓存 TTL 与版本列 ==")
_gw_spec = importlib.util.spec_from_file_location(
    "sr_gw_2419", str(SRC / "gateway" / "server.py"))
_gw = importlib.util.module_from_spec(_gw_spec)
_gw_spec.loader.exec_module(_gw)

_tmp_db = Path(tempfile.mkdtemp(prefix="sr-cache-2419-")) / "c.db"
_gw.CACHE_DB = str(_tmp_db)
_now = datetime.now()
_ts_2d = (_now - timedelta(days=2)).isoformat(timespec="seconds")
_ts_10d = (_now - timedelta(days=10)).isoformat(timespec="seconds")

with sqlite3.connect(_tmp_db) as _conn:
    _conn.execute("CREATE TABLE cache(k TEXT PRIMARY KEY, v TEXT, ts TEXT)")
    _conn.execute("INSERT INTO cache VALUES(?,?,?)",
                  ("k_old_ok", json.dumps({"text": "ok2d"}), _ts_2d))
    _conn.execute("INSERT INTO cache VALUES(?,?,?)",
                  ("k_old_exp", json.dumps({"text": "exp10d"}), _ts_10d))

_got_ok, _hit_ok, _ = _gw.cache_get("k_old_ok")
_got_exp, _hit_exp, _ = _gw.cache_get("k_old_exp")
with sqlite3.connect(_tmp_db) as _conn:
    _cols = {r[1] for r in _conn.execute("PRAGMA table_info(cache)").fetchall()}
    _exp_row = _conn.execute("SELECT 1 FROM cache WHERE k='k_old_exp'").fetchone()

ok({"ver", "rubric_ver", "expires_at"} <= _cols,
   "TC-CAC-TTL-01 老表自动升级出 ver/rubric_ver/expires_at 列", _cols)
ok(_hit_ok and _got_ok.get("text") == "ok2d",
   "TC-CAC-TTL-02 2天前老记录仍在7天TTL内且命中", (_hit_ok, _got_ok))
ok((not _hit_exp) and _exp_row is None,
   "TC-CAC-TTL-03 10天前老记录超过7天TTL判未命中并清理", (_hit_exp, _exp_row))

try:
    _gw.cache_put("k_ttl", {"text": "v"}, ver="2.4.19", rubric_ver="2026-12-04", ttl_days=7)
    _h3 = _gw.cache_get("k_ttl", expect_ver="2.4.19", expect_rubric_ver="2026-12-04",
                        now=_now + timedelta(days=3))[1]
    _h8 = _gw.cache_get("k_ttl", expect_ver="2.4.19", expect_rubric_ver="2026-12-04",
                        now=_now + timedelta(days=8))[1]
    ok(_h3 is True and _h8 is False,
       "TC-CAC-TTL-04 ttl_days=7：3天命中、8天过期", (_h3, _h8))

    _gw.cache_put("k_inf", {"text": "inf"}, ver="2.4.19", rubric_ver="2026-12-04", ttl_days=0)
    ok(_gw.cache_get("k_inf", expect_ver="2.4.19", expect_rubric_ver="2026-12-04",
                     now=_now + timedelta(days=365))[1] is True,
       "TC-CAC-TTL-05 ttl_days=0 永不过期")

    _gw.cache_put("k_ver", {"text": "v1"}, ver="2.4.19", rubric_ver="2026-12-04", ttl_days=7)
    ok(_gw.cache_get("k_ver", expect_ver="2.4.19", expect_rubric_ver="2026-12-04")[1] is True,
       "TC-CAC-TTL-06 版本全匹配命中")
    ok(_gw.cache_get("k_ver", expect_ver="2.4.20", expect_rubric_ver="2026-12-04")[1] is False,
       "TC-CAC-TTL-07 policy ver 不匹配视为未命中")
    ok(_gw.cache_get("k_ver", expect_ver="2.4.19", expect_rubric_ver="2026-12-05")[1] is False,
       "TC-CAC-TTL-08 rubric_ver 不匹配视为未命中")
    ok(_gw.cache_get("k_ver")[1] is True,
       "TC-CAC-TTL-09 1参数老调用向后兼容命中")
except TypeError as _te:
    for _tc in ("TC-CAC-TTL-04", "TC-CAC-TTL-05", "TC-CAC-TTL-06",
                "TC-CAC-TTL-07", "TC-CAC-TTL-08", "TC-CAC-TTL-09"):
        ok(False, f"{_tc} 签名未扩展", repr(_te))

ok(_gw._report_has_score_section("评分汇总：总分91/100。\n报告结论：通过\n") is True
   and _gw._report_has_score_section("评分汇总：总分91/100。\n只有这一行") is False
   and _gw._report_has_score_section("## 二、整体结论\n【选题总分】90／100分") is True,
   "TC-CAC-TTL-10 _report_has_score_section 支持 s200 新格式且老格式不变")

_gwy = (SRC / "gateway" / "gateway.yaml").read_text(encoding="utf-8")
_gws = (SRC / "gateway" / "server.py").read_text(encoding="utf-8")
ok("cache_ttl_days" in _gwy and '"cache_ttl"' in _gws,
   "TC-CAC-TTL-11 gateway.yaml 含 cache_ttl_days 且 /healthz caps 含 cache_ttl")

_p_base = {"mode": "prompt", "model": "gpt-6.1-terra", "system": "S", "user": "U"}
_p_with_ver = dict(_p_base, policy_ver="2.4.19", rubric_ver="2026-12-04")
ok('"policy_ver"' in _rev_src and _gw.cache_key(_p_base) == _gw.cache_key(_p_with_ver),
   "TC-CAC-TTL-12 review.py 传 policy_ver 且不影响 cache_key 算法")

print("\n== 11. 增强版 C 方案：200集报告落盘版式重组（TC-FMT200）==")
_rfmt = getattr(R, "reformat_s200_report", None)
ok(callable(_rfmt), "TC-FMT200-01 review.py 已实现 reformat_s200_report")
if not callable(_rfmt):
    def _rfmt(t, k=""):
        return t, ""

_REAL_ZHENFENG = (
    "# 海外200集一卡报告\n\n"
    "- 剧本文件：【海外200集】《针锋相对》王桂英 一卡 01.docx\n"
    "- 审核时间：2026-12-04 14:23:03\n"
    "- 基稿：基稿1、基稿2\n"
    "- 本轮性质：第 1 次（唯一一次全量审核：本轮应一次列全所有问题）\n"
    "- 关卡状态：项目 【海外200集】《针锋相对》王桂英 一卡 01 · 海外200集线 · 一卡 · 第 1 次 · 本次 98 分\n\n"
    "---\n\n"
    "《针锋相对》—一卡01—审核时间未提供\\\n"
    "海外200集第二关·单套一卡审核报告（初审）\n\n"
    "- 剧本文件：【海外200集】《针锋相对》王桂英 一卡 01.docx\n"
    "- 审核时间：当前对话未提供可核实的审核日期。\n"
    "- 基稿：本项目申报表及第11集正文；本次以“基稿2”“基稿1”提供。\n"
    "- 本轮性质：初审；海外200集线·一卡；今日第1次。\n"
    "- 关卡准入：脚本已放行；前置申报表关卡从未测过，本次按直测入口审核。\n"
    "- 审核依据与范围：按本版审核词，审核一卡01第1—10集，并核查第10—11集承接。\n"
    "- 评分汇总：开篇15/15；框架与推进15/15；人物15/15；内部逻辑9/10；本土化与对白10/10；"
    "集尾9/10；正式卡点10/10；承接10/10；可拍性等5/5；总分98/100。\n"
    "- 通过标准：总分≥90；开篇≥10；人物≥10；正式卡点≥8；承接≥8；无阻断项。\n"
    "- 报告结论：通过；承接状态：通过。\n"
    "- 【最终审核结论】：直接通过。\n"
    "- 关卡状态：项目《针锋相对》·海外200集·第二关·一卡01·本次98分。\n"
    "- 机会及锁定状态：本次为今日第1次；余1次。\n\n"
    "## 第一大项：整体结论与审核边界\n\n"
    "项目\t审核结论\n"
    "整体判断\t本套成立，共98分。\n\n"
    "## 第二大项：九项评分\n\n"
    "审核项目\t满分\t得分\t评分依据\n"
    "开篇\t15\t15\t开篇抓人。\n"
)

_zf_out, _zf_note = _rfmt(_REAL_ZHENFENG, "s200_card1")
ok(bool(_zf_note), "TC-FMT200-01b 真实《针锋相对》样式触发版式重组返回非空说明", _zf_note)

_zf_parts = _zf_out.split("\n---\n", 1)
_zf_model_part = _zf_parts[1] if len(_zf_parts) > 1 else _zf_out
ok(_zf_out.startswith("# 海外200集一卡报告\n\n- 剧本文件：【海外200集】《针锋相对》")
   and "- 审核时间：2026-12-04 14:23:03" in _zf_parts[0]
   and all(dup not in _zf_model_part for dup in (
       "审核时间：当前对话", "关卡准入：", "机会及锁定状态：", "基稿：本项目申报表",
       "本轮性质：初审", "【最终审核结论】：直接通过")),
   "TC-FMT200-02 保留脚本头并彻底去掉模型重复元信息行", _zf_model_part[:500])

ok("## 一、审核范围" in _zf_model_part
   and "审核一卡01第1—10集，并核查第10—11集承接" in _zf_model_part
   and "## 二、整体结论（评分汇总）" in _zf_model_part
   and "【一卡总分】98／100分" in _zf_model_part
   and "【开篇】15／15分" in _zf_model_part
   and "【承接】10／10分" in _zf_model_part
   and "【可拍性等】5／5分" in _zf_model_part
   and "【通过标准】" in _zf_model_part
   and "报告结论：通过；承接状态：通过。" in _zf_model_part,
   "TC-FMT200-03 产出老风格一、审核范围 与 二、整体结论（评分汇总）及9个真实维度",
   _zf_model_part[:700])

ok("## 第一大项：整体结论与审核边界" in _zf_model_part
   and "## 第二大项：九项评分" in _zf_model_part
   and "整体判断\t本套成立，共98分。" in _zf_model_part,
   "TC-FMT200-04 正文五大项原样保留")

_zf_math = R.check_report_math(_zf_out)
_zf_vrd = R.report_verdict(_zf_out)
ok(R.extract_score(_zf_out) == 98
   and R.verdict_passes(_zf_vrd) is True
   and _zf_math["dims"] == 9 and _zf_math["total"] == 98 and _zf_math["ok"] is True
   and _gw._report_has_score_section(_zf_out) is True,
   "TC-FMT200-05 往返解析等价（score=98, pass, dims=9, math ok, cache预检True）",
   (_zf_vrd, _zf_math))

_zf_idem, _zf_idem_note = _rfmt(_zf_out, "s200_card1")
ok(_zf_idem == _zf_out and _zf_idem_note == "",
   "TC-FMT200-06 重组结果再次调用幂等不重复改动", (_zf_idem_note, _zf_idem != _zf_out))

_DINGBUZHU = (
    "# 海外200集一卡报告\n\n"
    "- 剧本文件：顶不住.docx\n- 审核时间：2026-12-04 10:49:14\n\n---\n\n"
    "# 海外200集一卡审核报告《顶不住》\n"
    "- 剧本文件：顶不住.docx\n- 审核时间：2026-12-04 10:49:14\n"
    "评分汇总：开篇13/15；框架与推进12/15；人物13/15；内部逻辑9/10；"
    "本土化与对白9/10；集尾8/10；正式卡点9/10；承接8/10；可拍性等5/5；总分86/100。\n"
    "**修改后复审。总分86/100**；本套暂不放行，不允许进入下一关。\n\n"
    "第一大项：整体结论与审核边界\n内容。\n"
)
_dbz_out, _ = _rfmt(_DINGBUZHU, "s200_card1")
_dbz_math = R.check_report_math(_dbz_out)
ok(R.extract_score(_dbz_out) == 86
   and R.verdict_passes(R.report_verdict(_dbz_out)) is False
   and _dbz_math["ok"] is True
   and "本套暂不放行" in _dbz_out,
   "TC-FMT200-07 未通过散文放行阻断样例往返等价且保留阻断说明",
   (R.extract_score(_dbz_out), R.report_verdict(_dbz_out), _dbz_math))

_PENDING_CASE = (
    "# 海外200集一卡报告\n\n"
    "- 剧本文件：缺稿.docx\n- 审核时间：2026-12-04 12:00:00\n\n---\n\n"
    "海外200集第二关·单套一卡审核报告（初审）\n"
    "- 剧本文件：缺稿.docx\n- 审核时间：2026-12-04 12:00:00\n"
    "- 评分汇总：资料缺失，总分暂不形成。\n"
    "- 报告结论：待核\n\n"
    "第一大项：整体结论与审核边界\n正文缺失。\n"
)
_pnd_out, _ = _rfmt(_PENDING_CASE, "s200_card1")
ok("【一卡总分】暂不形成（待核）" in _pnd_out
   and R.extract_score(_pnd_out) is None
   and R.verdict_passes(R.report_verdict(_pnd_out)) is False,
   "TC-FMT200-08 待核样例不伪造数字分且拦截放行", _pnd_out[:500])

_APPLY_CASE = (
    "# 海外200集申报表报告\n\n"
    "- 剧本文件：申报表.docx\n- 审核时间：2026-12-04 12:00:00\n\n---\n\n"
    "《X》海外200集第一关申报方案审核报告（初审）\n"
    "本轮总分：91／100分；过关线：90分（含）。\n"
    "送审文件／材料：申报表.docx。\n"
    "审核时间：2026-12-04 12:00:00。\n"
    "本轮性质：初审；第一关。\n"
    "本轮结论：通过\n"
    "关卡状态：项目《X》；海外200集；第一关；初审；本次91分≥90分。\n\n"
    "2.十个一卡逐项评分\n①\t3\t3\n"
)
_app_out, _ = _rfmt(_APPLY_CASE, "s200_apply")
ok("【申报表总分】91／100分" in _app_out
   and "报告结论：通过" in _app_out
   and "2.十个一卡逐项评分" in _app_out
   and R.extract_score(_app_out) == 91
   and R.verdict_passes(R.report_verdict(_app_out)) is True,
   "TC-FMT200-09 第一关申报表（本轮总分+本轮结论）重组与往返解析正确", _app_out[:500])

_S60_CASE = (
    "# 海外200集31-60集报告\n\n"
    "- 剧本文件：31-60.docx\n- 审核时间：2026-12-04 12:00:00\n\n---\n\n"
    "海外200集第四关·31-60集审核报告（初审）\n"
    "剧本文件：31-60.docx\n审核时间：2026-12-04 12:00:00\n"
    "评分汇总：主线方向与阶段推进 32/35，关键因果与剧情连续性 28/30，海外本土化一致性 19/20，节奏起伏与阶段回报 13/15。总分 92/100\n"
    "报告结论：通过\n\n"
    "第一大项：整体结论与审核边界\n内容。\n"
)
_s60_out, _ = _rfmt(_S60_CASE, "s200_60")
_s60_math = R.check_report_math(_s60_out)
ok("【31-60集总分】92／100分" in _s60_out
   and _s60_math["dims"] == 4 and _s60_math["total"] == 92 and _s60_math["ok"] is True,
   "TC-FMT200-10 中段4维度关卡保留真实4维度且加总自洽", (_s60_math, _s60_out[:400]))

_RECHK_CASE = (
    "# 海外200集一卡报告（复查）\n\n"
    "- 剧本文件：一卡v2.docx\n- 审核时间：2026-12-04 12:00:00\n\n---\n\n"
    "【复查对照】\n1. 已修复\n\n"
    "评分汇总：开篇14/15；总分92/100。\n报告结论：通过\n"
)
_rc_out, _rc_note = _rfmt(_RECHK_CASE, "s200_card1")
ok(_rc_out == _RECHK_CASE and _rc_note == "" and "【复查对照】" in _rc_out,
   "TC-FMT200-11 复查【复查对照】打头时不破坏原有结构")

_OLD_CARD1 = (
    "# 国外一卡报告\n\n- 剧本文件：old.docx\n- 审核时间：2026-12-04 12:00:00\n\n---\n\n"
    "## 二、整体结论\n【一卡总分】92／100分\n【最终审核结论】直接通过\n"
)
_old_out, _old_note = _rfmt(_OLD_CARD1, "card1")
ok(_old_out == _OLD_CARD1 and _old_note == "",
   "TC-FMT200-12 老八关（card1）逐字不变")

ok("reformat_s200_report(body_text, key)" in _rev_src
   and _rev_src.find("reconcile_review_time(body_text, ts, key)")
   < _rev_src.find("reformat_s200_report(body_text, key)")
   < _rev_src.find("report_path.write_text(body_text"),
   "TC-FMT200-13 cmd_audit 在 reconcile_review_time 之后、落盘之前接入 reformat_s200_report")

_sec_slice = R._score_section(_zf_out)
ok("【一卡总分】98／100分" in _sec_slice and "第一大项" not in _sec_slice,
   "TC-FMT200-14 _score_section 在第一大项处干净截断", _sec_slice[:300])

print("\n== 12. 关卡账本防改名刷次数与三线隔离（TC-GATE200）==")
os.environ["SR_NO_LEDGER_SYNC"] = "1"
R._CFG_REF = {}

ok(R._norm_line("海外200集") == "海外200集",
   "TC-GATE200-01 _norm_line 独立识别 海外200集，不再折成 国外", R._norm_line("海外200集"))
ok(R._norm_line("国内") == "国内" and R._norm_line("国外") == "国外" and R._norm_line("海外") == "国外",
   "TC-GATE200-02 _norm_line 国内/国外/海外 老口径不变")

_gpk = getattr(R, "gate_project_key", None)
ok(callable(_gpk), "TC-GATE200-03 review.py 已实现 gate_project_key")
if not callable(_gpk):
    def _gpk(n, g=""):
        return R.script_stem(n)

ok(_gpk("【海外选题申报】+《酒吧女郎》编剧：王桂英", "topic") == "《酒吧女郎》"
   and _gpk("【海外选题申报】+《酒吧女郎》+（王桂英+11.2终版）", "topic") == "《酒吧女郎》"
   and _gpk("【海外200集】申报表+《针锋相对》王桂英", "s200_apply") == "《针锋相对》",
   "TC-GATE200-04 老八关与200集非一卡关均按《剧名》收敛")

ok(_gpk("《顶不住！黑化大佬他又疯又撩人》01", "s200_card1") == "《顶不住！黑化大佬他又疯又撩人》#01"
   and _gpk("【海外200集】《顶不住！黑化大佬他又疯又撩人》吴子臣 一卡 01-v2", "s200_card1") == "《顶不住！黑化大佬他又疯又撩人》#01"
   and _gpk("《顶不住！黑化大佬他又疯又撩人》02", "s200_card1") == "《顶不住！黑化大佬他又疯又撩人》#02"
   and _gpk("《顶不住！黑化大佬他又疯又撩人》#01", "s200_card1") == "《顶不住！黑化大佬他又疯又撩人》#01",
   "TC-GATE200-05 s200_card1 同套01跨前缀作者版本同桶且幂等，01与02分桶隔离",
   (_gpk("《顶不住！黑化大佬他又疯又撩人》01", "s200_card1"),
    _gpk("【海外200集】《顶不住！黑化大佬他又疯又撩人》吴子臣 一卡 01-v2", "s200_card1")))

ok(_gpk("【海外200集】一卡《顶不住！黑化大佬他又疯又撩人》吴子臣20261204", "s200_card1") == "《顶不住！黑化大佬他又疯又撩人》"
   and _gpk("【海外200集一卡审核】《顶不住！黑化大佬他又疯又撩人》吴子臣1204", "s200_card1") == "《顶不住！黑化大佬他又疯又撩人》"
   and _gpk("【海外200集】《顶不住》1-10集 v2 12.04", "s200_card1") == "《顶不住》",
   "TC-GATE200-06 日期1204/20261204/12.04与集数1-10集不误判成一卡编号",
   (_gpk("【海外200集】一卡《顶不住！黑化大佬他又疯又撩人》吴子臣20261204", "s200_card1"),
    _gpk("【海外200集一卡审核】《顶不住！黑化大佬他又疯又撩人》吴子臣1204", "s200_card1"),
    _gpk("【海外200集】《顶不住》1-10集 v2 12.04", "s200_card1")))

ok(_gpk("无书名号测试稿 11.02.docx", "card1") == R.script_stem("无书名号测试稿 11.02.docx"),
   "TC-GATE200-07 无书名号退回 script_stem 不变")

_today_str = datetime.now().strftime("%Y-%m-%d")
_old_data_2 = {"projects": {
    "【海外一卡】《酒吧女郎》王桂英": [
        {"line": "国外", "gate": "card1", "day": _today_str, "ts": f"{_today_str} 09:00:00",
         "score": 78, "void": False, "verdict": "recheck"},
        {"line": "国外", "gate": "card1", "day": _today_str, "ts": f"{_today_str} 10:00:00",
         "score": 84, "void": False, "verdict": "recheck"},
    ],
}}
_r_old_2 = R.gate_block_reason("card1", "【重传】《酒吧女郎》+12.04终版", True, data=_old_data_2)
ok(bool(_r_old_2) and "已用完" in _r_old_2,
   "TC-GATE200-08 老八关审满2次后改前缀/日期仍被拦住（每关严格2次）", _r_old_2)

_s200_unslotted = {"projects": {
    "【海外200集】一卡《顶不住！黑化大佬他又疯又撩人》吴子臣20261204": [
        {"line": "海外200集", "gate": "s200_card1", "day": _today_str, "ts": f"{_today_str} 10:00:00",
         "score": 82, "void": False, "verdict": "recheck"},
        {"line": "海外200集", "gate": "s200_card1", "day": _today_str, "ts": f"{_today_str} 11:00:00",
         "score": 88, "void": False, "verdict": "recheck"},
    ],
}}
_r_s200_u = R.gate_block_reason(
    "s200_card1", "【海外200集一卡审核】《顶不住！黑化大佬他又疯又撩人》吴子臣1204", True, data=_s200_unslotted)
ok(bool(_r_s200_u) and "已用完" in _r_s200_u,
   "TC-GATE200-09 s200_card1 无编号稿件换前缀/短日期仍同桶累计并拦在第3次", _r_s200_u)

_s200_slot01_pass = {"projects": {
    "《顶不住！黑化大佬他又疯又撩人》01": [
        {"line": "海外200集", "gate": "s200_card1", "day": _today_str, "ts": f"{_today_str} 16:53:00",
         "score": 98, "void": False, "verdict": "pass"},
    ],
}}
_r_01_again = R.gate_block_reason(
    "s200_card1", "【海外200集】《顶不住！黑化大佬他又疯又撩人》吴子臣 一卡 01", False, data=_s200_slot01_pass)
_r_02_ok = R.gate_block_reason(
    "s200_card1", "【海外200集】《顶不住！黑化大佬他又疯又撩人》吴子臣 一卡 02", False, data=_s200_slot01_pass)
ok(bool(_r_01_again) and "该关卡已通过" in _r_01_again,
   "TC-GATE200-10 s200_card1 一卡01通过后换前缀重送01被通过即止拦住", _r_01_again)
ok(_r_02_ok is None,
   "TC-GATE200-11 s200_card1 一卡01通过后，同剧一卡02正常放行不锁死", _r_02_ok)

_apply_fail = {"projects": {
    "【海外200集】申报表《针锋相对》王桂英": [
        {"line": "海外200集", "gate": "s200_apply", "day": _today_str, "ts": f"{_today_str} 09:00:00",
         "score": 60, "void": False, "verdict": "recheck"},
    ],
}}
_apply_pass = {"projects": {
    "【海外200集】申报表《针锋相对》王桂英": [
        {"line": "海外200集", "gate": "s200_apply", "day": _today_str, "ts": f"{_today_str} 09:30:00",
         "score": 92, "void": False, "verdict": "pass"},
    ],
}}
_r_prev_fail = R.gate_block_reason(
    "s200_card1", "【海外200集】《针锋相对》王桂英 一卡 01", False, data=_apply_fail)
_r_prev_pass = R.gate_block_reason(
    "s200_card1", "【海外200集】《针锋相对》王桂英 一卡 01", False, data=_apply_pass)
ok(bool(_r_prev_fail) and "前置关卡未通过" in _r_prev_fail and _r_prev_pass is None,
   "TC-GATE200-12 第一关申报表改名前置联动正确拦/放 s200_card1 一卡01", (_r_prev_fail, _r_prev_pass))

_card1_pass_30 = {"projects": {
    "《针锋相对》#01": [
        {"line": "海外200集", "gate": "s200_card1", "day": _today_str, "ts": f"{_today_str} 10:00:00",
         "score": 95, "void": False, "verdict": "pass"},
    ],
}}
_card1_fail_30 = {"projects": {
    "《针锋相对》#01": [
        {"line": "海外200集", "gate": "s200_card1", "day": _today_str, "ts": f"{_today_str} 10:00:00",
         "score": 70, "void": False, "verdict": "recheck"},
    ],
}}
_r_30_pass = R.gate_block_reason("s200_30", "【海外200集】《针锋相对》11-30集", False, data=_card1_pass_30)
_r_30_fail = R.gate_block_reason("s200_30", "【海外200集】《针锋相对》11-30集", False, data=_card1_fail_30)
ok(_r_30_pass is None and bool(_r_30_fail) and "前置关卡未通过" in _r_30_fail,
   "TC-GATE200-13 后续11-30集正确聚合全部一卡槽位判前置通断", (_r_30_pass, _r_30_fail))

_cross_line = {"projects": {
    "《顶不住》": [
        {"line": "国外", "gate": "card1", "day": _today_str, "ts": f"{_today_str} 09:00:00",
         "score": 60, "void": False, "verdict": "recheck"},
    ],
}}
ok(R.gate_block_reason("s200_card1", "《顶不住》01", False, data=_cross_line) is None
   and R.script_stem("【海外200集】一卡《顶不住》吴子臣20261204") == "【海外200集】一卡《顶不住》吴子臣20261204",
   "TC-GATE200-14 老国外线与海外200集线同名剧不互染且 script_stem 原行为不变")

print("\n== 13. 问题汇总 P0–P1 修复回归（TC-ISS）==")
import http.client  # noqa: E402
import threading    # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

# P0-1: gate_remote_rows / gate_remote_append 读写 verdict / allow_blocked
_orig_sqa = R.space_query_all
_orig_sc = R.space_call
_orig_gldb = R._GATE_DB
_orig_grows = R._GATE_ROWS
try:
    R._GATE_DB = "db_mock"
    R._GATE_ROWS = None
    R.space_query_all = lambda cfg, db, keep_last=None, timeout=30: [
        {"剧本标识": "【国内三卡】《替嫁渔村》", "线路": "国内", "关卡": "full",
         "日期": _today_str, "时间": f"{_today_str} 10:20:12", "得分": 96,
         "复查": "否", "作废": "否", "结论": "recheck", "放行阻断": "否"},
        {"剧本标识": "《测试B》", "线路": "国外", "关卡": "card1",
         "日期": _today_str, "时间": f"{_today_str} 11:00:00", "得分": 95,
         "复查": "否", "作废": "否", "结论": "pass", "放行阻断": "是"},
    ]
    _rrows = R.gate_remote_rows({"space": {}})
    ok(len(_rrows) == 2
       and _rrows[0].get("verdict") == "recheck" and _rrows[0].get("allow_blocked") is False
       and R._entry_passed(_rrows[0]) is False,
       "TC-ISS-01 gate_remote_rows 读出 96分+recheck，_entry_passed 判不通过", _rrows[:1])
    ok(_rrows[1].get("allow_blocked") is True and R._entry_passed(_rrows[1]) is False,
       "TC-ISS-02 gate_remote_rows 读出 放行阻断=是，_entry_passed 判不通过", _rrows[1:])

    _sent_payloads = []

    def _fake_sc_add(api, body, timeout=30, cfg=None):
        if api == "space.database.batch-add-records":
            _sent_payloads.append(body)
            rec = (body.get("records") or [{}])[0]
            if len(_sent_payloads) == 1 and "结论" in rec:
                raise R.SpaceError("api_error", "invalid fields: [结论]")
            return {"results": [{"success": True}]}
        return {}

    _orig_who = R.whoami
    R.whoami = lambda cfg=None: {"uid": "u1", "name": "tester"}
    R.space_call = _fake_sc_add
    _ok_app = R.gate_remote_append(
        "【海外200集】《针锋相对》一卡 01",
        {"line": "海外200集", "gate": "s200_card1", "day": _today_str,
         "ts": f"{_today_str} 12:00:00", "score": 96, "recheck": False,
         "void": False, "report": "r.md", "file": "orig.docx",
         "verdict": "recheck", "allow_blocked": False},
        cfg={"space": {}, "_workspace": Path(tempfile.mkdtemp(prefix="sr-iss-"))},
    )
    R.whoami = _orig_who
    _first_rec = (_sent_payloads[0].get("records") or [{}])[0] if _sent_payloads else {}
    ok(_ok_app is True and len(_sent_payloads) == 2
       and _first_rec.get("结论", {}).get("text") == "recheck"
       and _first_rec.get("放行阻断", {}).get("text") == "否"
       and _first_rec.get("剧本标识", {}).get("text") == "《针锋相对》#01",
       "TC-ISS-03 gate_remote_append 写入 结论/放行阻断 与规范标识且缺列自动回退重试",
       (_ok_app, len(_sent_payloads), _first_rec))
finally:
    R.space_query_all = _orig_sqa
    R.space_call = _orig_sc
    R._GATE_DB = _orig_gldb
    R._GATE_ROWS = _orig_grows

# P0-2: _SseInterruptedError 可重试
_sse_err_cls = getattr(R, "_SseInterruptedError", None)
ok(_sse_err_cls is not None and issubclass(_sse_err_cls, RuntimeError),
   "TC-ISS-04 _SseInterruptedError 存在且为 RuntimeError 子类")

_sse_hits = {"n": 0}


class _SseStub(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def do_GET(self):
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.end_headers()
        self.wfile.write(json.dumps({"caps": ["sse"]}).encode())

    def do_POST(self):
        _ = self.rfile.read(int(self.headers.get("Content-Length") or 0))
        _sse_hits["n"] += 1
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        if _sse_hits["n"] == 1:
            self.wfile.write(b': {"elapsed": 0.1}\n\ndata: [DONE]\n\n')
        else:
            self.wfile.write(
                (': {"elapsed": 0.2}\n\ndata: '
                 + json.dumps({"text": "重试拿回的报告", "usage": {"total_tokens": 5}}, ensure_ascii=False)
                 + '\n\ndata: [DONE]\n\n').encode("utf-8")
            )


_srv = ThreadingHTTPServer(("127.0.0.1", 0), _SseStub)
_th = threading.Thread(target=_srv.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)
_th.start()
_orig_sleep = R.time.sleep
R.time.sleep = lambda *a, **k: None
try:
    _gw_url = f"http://127.0.0.1:{_srv.server_address[1]}"
    _res_retry = R.call_gateway({"gateway": {"url": _gw_url, "retries": 2}}, {"mode": "prompt", "flow": "card1"})
    ok(False, "TC-ISS-05 SSE 提前结束不能自动重发", _sse_hits)
except R._SseInterruptedError:
    ok(_sse_hits["n"] == 1, "TC-ISS-05 结果未知时只提交一次", _sse_hits)
except Exception as _e:
    ok(False, "TC-ISS-05 SSE 提前结束时 retries=2 自动重试拿回报告", repr(_e))
finally:
    R.time.sleep = _orig_sleep
    _srv.shutdown()
    _srv.server_close()

ok("except _SseInterruptedError" in _rev_src,
   "TC-ISS-06 cmd_audit 捕获 _SseInterruptedError 友好退出不裸抛 Traceback")

# P1-1: per_page=15 & IncompleteRead retry
ok("releases?per_page=50" not in _rev_src and "releases?per_page=15" in _rev_src,
   "TC-ISS-07 release 接口改用 per_page=15 避免大包中途断流")

_gh_fetch = getattr(R, "_gh_fetch_json", None)
ok(callable(_gh_fetch), "TC-ISS-08a 已实现 _gh_fetch_json 重试封装")
if callable(_gh_fetch):
    _gh_calls = {"n": 0}
    _orig_open_u = R.netutil.open_url
    _orig_sleep2 = R.time.sleep

    class _FakeGhResp:
        def __init__(self, body):
            self._b = body

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return self._b

    def _fake_gh_open(*a, **k):
        _gh_calls["n"] += 1
        if _gh_calls["n"] == 1:
            raise http.client.IncompleteRead(b"{partial")
        return _FakeGhResp(b'[{"tag_name":"v2.4.19"}]')

    R.netutil.open_url = _fake_gh_open
    R.time.sleep = lambda *a, **k: None
    try:
        _gh_out = _gh_fetch("https://api.github.com/x", {}, None, timeout=5, tries=3)
        ok(isinstance(_gh_out, list) and _gh_out[0]["tag_name"] == "v2.4.19" and _gh_calls["n"] == 2,
           "TC-ISS-08b _gh_fetch_json 遇 IncompleteRead 自动重试成功", (_gh_calls, _gh_out))
    finally:
        R.netutil.open_url = _orig_open_u
        R.time.sleep = _orig_sleep2
else:
    ok(False, "TC-ISS-08b _gh_fetch_json 遇 IncompleteRead 自动重试成功")

# P1-2: count_prev_issues 跳过已修复条目的历史「上次定性为【必须修改】」
_PREV_RECHECK_8FIXED_1NEW = (
    "# 国内三卡复查报告\n## 复查对照\n"
    + "".join(
        f"复查{R._CN_NUM[i]}\n【上次问题】上次定性为【必须修改】；已闭环。\n【本次结论】已修复。\n"
        for i in range(8)
    )
    + "\n## 本次新发现\n1. 第53集【必须修改】：补充衔接。\n"
)
_PREV_RECHECK_ALLFIXED = (
    "# 国内三卡复查报告\n## 复查对照\n"
    + "".join(
        f"复查{R._CN_NUM[i]}\n【上次问题】上次定性为【必须修改】；已闭环。\n【本次结论】已修复。\n"
        for i in range(9)
    )
    + "\n## 本次新发现\n无。\n"
)
ok(R.count_prev_issues(_PREV_RECHECK_8FIXED_1NEW) == 1,
   "TC-ISS-09 二次复查基线 8条已修复 + 1条新增必须修改 → 计 1 处（不计历史9条）",
   R.count_prev_issues(_PREV_RECHECK_8FIXED_1NEW))
ok(R.count_prev_issues(_PREV_RECHECK_ALLFIXED) == 0,
   "TC-ISS-10 二次复查基线全部已修复且无新增 → 计 0 处",
   R.count_prev_issues(_PREV_RECHECK_ALLFIXED))

# P1-3: 满次拦截文案区分 ≥90 与 <90
_cap_98_data = {"projects": {
    "《伪造的遗产》": [
        {"line": "国外", "gate": "card1", "day": _today_str, "ts": f"{_today_str} 10:00:00",
         "score": 88, "void": False, "verdict": "recheck"},
        {"line": "国外", "gate": "card1", "day": _today_str, "ts": f"{_today_str} 11:00:00",
         "score": 98, "void": False, "verdict": "recheck"},
    ],
}}
_cap_72_data = {"projects": {
    "《测试低分》": [
        {"line": "国外", "gate": "card1", "day": _today_str, "ts": f"{_today_str} 10:00:00",
         "score": 72, "void": False, "verdict": "recheck"},
        {"line": "国外", "gate": "card1", "day": _today_str, "ts": f"{_today_str} 11:00:00",
         "score": 84, "void": False, "verdict": "recheck"},
    ],
}}
_msg_98 = R.gate_block_reason("card1", "【国外一卡】《伪造的遗产》", True, data=_cap_98_data)
_msg_72 = R.gate_block_reason("card1", "《测试低分》", True, data=_cap_72_data)
ok(bool(_msg_98) and "98" in _msg_98 and "已达 90" in _msg_98 and "当前得分未达到 90 分" not in _msg_98,
   "TC-ISS-11 98分修改后复审满次拦截不再错报「未达到90分」", _msg_98)
ok(bool(_msg_72) and "当前得分未达到 90 分" in _msg_72,
   "TC-ISS-12 低分满次拦截仍写「未达到90分」", _msg_72)

# P1-4: cmd_audit 额度检查在打印 [关卡] 之前
_i_gate_blk = _rev_src.find("gate_reason = gate_block_reason(")
_i_quota = _rev_src.find("check_quota(cfg, stem=quota_key(script_path.name))")
_i_say_gate = _rev_src.find("say(f\"[关卡] {gate_project}")
ok(0 < _i_gate_blk < _i_quota < _i_say_gate,
   "TC-ISS-13 cmd_audit 先判 gate_block_reason 再判 check_quota，通过后再打印 [关卡]",
   (_i_gate_blk, _i_quota, _i_say_gate))
ok('match_all_slots=(_pg == "s200_card1" and gate_name != "s200_card1")' in _rev_src,
   "TC-ISS-14 _prev_gate 状态描述同步聚合 s200_card1 全槽位")

print()
print(f"结果：PASS={PASS} FAIL={FAIL}")
sys.exit(1 if FAIL else 0)
