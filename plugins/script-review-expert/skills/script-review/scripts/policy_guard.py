"""策略守卫 —— 校验签名策略包，并把权威配置强制同步到工作区

信任模型：
  分发者持有私钥，签出 policy.bundle；使用者只拿到公钥（硬编码在下方）。
  使用者修改任何受保护内容 -> 签名失效 -> 拒绝运行。
  使用者修改策略包的配额/规则 -> 每次启动都会被 bundle 覆盖回去。

能防什么：改配置、改规则、改配额、改口令。
防不住什么：改造本文件或 review.py 里的调用点以绕过校验（见 SKILL.md 的能力边界）。
"""

import hashlib
import json
import os
import re
import sys
from pathlib import Path

import ed25519

# 由 policy_tool.py keygen 写入。这里只有公钥，泄漏也无法伪造签名。
PUBKEY_HEX = "d16e902e7487c920e841fe5b629ac4a10a7ebe898623c0bf285ff65331741786"

# 分发模式开关。
#   False = 开发机（没有策略包也允许跑，方便调试）
#   True  = 已分发的正式包（策略包缺失即拒绝运行，堵住「删掉策略包退回开发模式」）
# 该常量由 policy_tool.py pack 在打包副本里自动翻成 True，并重新计入完整性哈希。
DISTRIBUTION_MODE = False

POLICY_REL = Path("policy") / "policy.bundle"
SIG_REL = Path("policy") / "policy.sig"
FORMAT = "script-review-policy/1"

# 审核词从 v2.0.0 起与代码包分开签：代码包只签「代码 + SKILL.md」，
# 审核词由独立的 manifest.json + rubrics.sig 签，可以单独更新而不动代码版本。
RUBRICS_DIR = Path("rubrics")
MANIFEST_REL = RUBRICS_DIR / "manifest.json"
RUBRICS_SIG_REL = RUBRICS_DIR / "rubrics.sig"
RUBRICS_FORMAT = "script-review-rubrics/1"


def canonical(obj) -> bytes:
    """规范化序列化：键排序、无多余空白。签名与验签必须用同一套规则。"""
    return json.dumps(obj, sort_keys=True, separators=(",", ":"),
                      ensure_ascii=False).encode("utf-8")


def _is_developer_machine():
    """开发机判定：持有与内置公钥配对的签名私钥。

    私钥永不进分发包。使用者即使伪造一个 signing.key 文件，
    公钥也匹配不上 —— 要伪造必须反推 Ed25519 私钥，算力上不可行。
    """
    key = Path.home() / ".script-review" / "signing.key"
    try:
        seed = bytes.fromhex(key.read_text(encoding="utf-8").strip())
        if len(seed) != 32:
            return False
        return ed25519.public_key(seed).hex() == PUBKEY_HEX
    except (OSError, ValueError):
        return False


def _sig_path(skill_dir):
    return Path(skill_dir) / SIG_REL


def _bundle_path(skill_dir):
    return Path(skill_dir) / POLICY_REL


def load_and_verify(skill_dir):
    """返回 (状态, 策略字典或 None, 说明)。状态：absent / invalid / ok"""
    bpath = _bundle_path(skill_dir)
    spath = _sig_path(skill_dir)
    if not bpath.is_file():
        return "absent", None, "策略包不存在（开发模式）"
    if not spath.is_file():
        return "invalid", None, "策略包缺少签名文件 policy.sig"
    if PUBKEY_HEX == "0" * 64:
        return "invalid", None, "策略守卫未内置公钥，无法校验（请先运行 policy_tool.py keygen）"

    try:
        bundle = json.loads(bpath.read_text(encoding="utf-8"))
        sig = bytes.fromhex(spath.read_text(encoding="utf-8").strip())
    except (json.JSONDecodeError, ValueError) as e:
        return "invalid", None, f"策略包损坏：{e}"

    if bundle.get("format") != FORMAT:
        return "invalid", None, f"策略包格式不支持：{bundle.get('format')}"

    signed = dict(bundle)
    signed.pop("signature", None)
    pk = bytes.fromhex(PUBKEY_HEX)
    if not ed25519.verify(pk, canonical(signed), sig):
        return "invalid", None, ("策略包签名校验失败 —— 文件已被修改，或不是本 agent 的官方版本。\n"
                                 "  请联系分发者获取正确的策略包，不要自行修改。")
    return "ok", bundle, "签名校验通过"


def verify_integrity(bundle, skill_dir):
    """核对代码文件是否被改动。返回 (ok, 被改动的文件列表)"""
    expected = (bundle.get("integrity") or {})
    if not expected:
        return True, []
    bad = []
    for rel, want in expected.items():
        p = Path(skill_dir) / rel
        if not p.is_file():
            bad.append(f"{rel}（缺失）")
            continue
        got = hashlib.sha256(p.read_bytes()).hexdigest()
        if got != want:
            bad.append(rel)
    return (not bad), bad


# ── 审核词包（v2.0.0 起独立签名）────────────────────────────────────────

def _vtuple(v):
    """'2026-11-02' / 'rubrics-2026-11-02' -> (2026, 11, 2)，纯数字比较。"""
    nums = re.findall(r"\d+", str(v or ""))
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


def load_rubrics_manifest(skill_dir):
    """读取并验签 rubrics/manifest.json。返回 (状态, manifest, 说明)：ok / absent / invalid"""
    root = Path(skill_dir)
    mpath = root / MANIFEST_REL
    spath = root / RUBRICS_SIG_REL
    if not mpath.is_file():
        return "absent", None, "没有审核词清单（用随代码包内置的审核词）"
    if not spath.is_file():
        return "invalid", None, "审核词清单缺少签名文件 rubrics/rubrics.sig"
    if PUBKEY_HEX == "0" * 64:
        return "invalid", None, "策略守卫未内置公钥，无法校验审核词包"
    try:
        man = json.loads(mpath.read_text(encoding="utf-8"))
        sig = bytes.fromhex(spath.read_text(encoding="utf-8").strip())
    except (json.JSONDecodeError, ValueError) as e:
        return "invalid", None, f"审核词清单损坏：{e}"
    if man.get("format") != RUBRICS_FORMAT:
        return "invalid", None, f"审核词清单格式不支持：{man.get('format')}"
    signed = dict(man)
    signed.pop("signature", None)
    if not ed25519.verify(bytes.fromhex(PUBKEY_HEX), canonical(signed), sig):
        return "invalid", None, ("审核词包签名校验失败 —— 审核词被改过，或不是官方发布的版本。\n"
                                 "  请执行 python3 review.py rubrics update 重新拉取官方审核词。")
    return "ok", man, "审核词包签名校验通过"


def verify_rubrics(skill_dir, bundle, manifest=None):
    """核对审核词。有清单按清单逐文件校验，没清单按代码包内置哈希校验。

    返回 (ok, 问题列表, 版本, 来源)。来源：package=独立审核词包 / builtin=随代码包内置
    """
    root = Path(skill_dir)
    pol = bundle.get("rubrics") or {}
    if manifest:
        bad = []
        files = manifest.get("files") or {}
        if not files:
            bad.append("审核词清单里没有任何文件")
        for name, meta in files.items():
            p = root / RUBRICS_DIR / name
            if not p.is_file():
                bad.append(f"{name}（缺失）")
                continue
            if hashlib.sha256(p.read_bytes()).hexdigest() != str(meta.get("sha256") or ""):
                bad.append(name)
        ver = str(manifest.get("version") or "")
        floor = str(bundle.get("rubrics_min") or pol.get("min") or "")
        if ver and floor and _vtuple(ver) < _vtuple(floor):
            bad.append(f"审核词集 {ver} 低于最低要求 {floor}（旧标准不许回滚使用）")
        return (not bad), bad, ver, "package"

    # 没有独立审核词包：核对随代码包下发的内置审核词（和 v1.x 一样强）
    expected = pol.get("sha") or {}
    if not expected:
        return True, [], str(pol.get("set_version") or ""), "builtin"
    bad = []
    for name, want in expected.items():
        p = root / RUBRICS_DIR / name
        if not p.is_file():
            bad.append(f"{name}（缺失）")
            continue
        if hashlib.sha256(p.read_bytes()).hexdigest() != want:
            bad.append(name)
    return (not bad), bad, str(pol.get("set_version") or ""), "builtin"


def _write_if_changed(path: Path, text: str, mode=0o600):
    try:
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            return False
    except (OSError, UnicodeDecodeError):
        pass
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    try:
        os.chmod(path, mode)
    except OSError:
        pass
    return True


def quota_text(quota, admin) -> str:
    return "\n".join([
        "# 本文件由签名策略包自动生成，手工修改会在下次启动时被覆盖",
        "limits:",
        f"  total: {int(quota.get('total', 3))}",
        f"  count_mode: {quota.get('count_mode', 'script')}",
        f"  daily_scripts: {int(quota.get('daily_scripts', 0))}",
        f"  daily: {int(quota.get('daily', 0))}",
        f"  monthly: {int(quota.get('monthly', 0))}",
        f"enforcement: {quota.get('enforcement', 'hard')}",
        "admin:",
        f'  salt: "{admin.get("salt", "")}"',
        f'  token_hash: "{admin.get("token_hash", "")}"',
        "",
    ])


# 审核记录要写入的资料库表格。写在这里而不是配置文件里：
# 它是分发者的决定，应该随签名一起受保护，使用者改不了。
RECORDS_TARGET = {
    "space_id": "ftpiBViiOrN2MmbR6az5rP",
    # 固定主表「审核记录」（空间根目录）。2026-11-15 重建：原主表节点 11-07 被删
    # 之后是一段按天建表的过渡期，台账位置天天漂移，管理者手里的旧链接必然对不上，
    # 同一天还建出过两张同名表把数据劈成两半。现在所有人所有日期都写这一张，
    # 位置不再变。主表读不到时 day_database 仍会退回按天表兜底，记录不会丢。
    "database_id": "SNTZppeaSRJ8uCpPxrGtcR",
    "database_url": "https://www.workbuddy.cn/space/d/SNTZppeaSRJ8uCpPxrGtcR",
    # 没有空间权限（perm / 12607）时给使用人的申请入口：点开申请，发布方批准后补报
    "apply_url": "https://www.workbuddy.cn/space/s/ftpiBViiOrN2MmbR6az5rP?source=2",
    # 使用问题上报目标：出错/输出异常时自动记录，推到「使用问题汇总」文件夹下的汇总表
    "issues_folder_id": "4DyJUMQfsU51hh4C5LV1qA",
    "issues_database_id": "xLh3dyZDnWRavYeeqok1Fa",
    # 字段名映射：库接口按字段名匹配；type 决定写入时的值结构
    "fields": {
        "ts": {"name": "审核时间", "type": "text"},
        "user": {"name": "使用者", "type": "text"},
        # 当天这个人的第几次测试（同人同日从 1 递增，跨天清零重算）
        "attempt": {"name": "当天第几次", "type": "number"},
        "file": {"name": "剧本文件", "type": "text"},
        "fingerprint": {"name": "文件指纹", "type": "text"},
        "flow": {"name": "流程", "type": "select"},
        "series": {"name": "标准", "type": "text"},
        "rule": {"name": "规则包", "type": "text"},
        "rule_ver": {"name": "规则版本", "type": "text"},
        "model": {"name": "模型", "type": "text"},
        "scenes": {"name": "场次数", "type": "number"},
        "episodes": {"name": "剧集数", "type": "number"},
        "chars": {"name": "剧本字数", "type": "number"},
        "score": {"name": "得分", "type": "number"},
        "conclusion": {"name": "结论", "type": "text"},
        "issues": {"name": "问题数", "type": "number"},
        "blockers": {"name": "阻断项", "type": "number"},
        "tokens": {"name": "token消耗", "type": "number"},
        "prompt_tokens": {"name": "输入token", "type": "number"},
        "cached_tokens": {"name": "缓存token", "type": "number"},
        "completion_tokens": {"name": "输出token", "type": "number"},
        "cost_cny": {"name": "费用", "type": "currency"},
        "elapsed": {"name": "耗时秒", "type": "number"},
        "mode": {"name": "模式", "type": "select"},
        "report_url": {"name": "报告链接", "type": "url"},
        "agent_version": {"name": "agent版本", "type": "text"},
        # v2.4.8 链路诊断：这台机器怎么连出去的、报告走哪一跳、试了几次、多久。
        # 只为回答「要不要为某类网络单独做方案」——不采 IP、不采代理账号。
        "net_exit": {"name": "网络出口", "type": "text"},
        "report_route": {"name": "报告通道", "type": "text"},
        "upload_tries": {"name": "上传尝试", "type": "number"},
        "upload_secs": {"name": "上传耗时秒", "type": "number"},
    },
}


def sync_to_workspace(bundle, workspace: Path):
    """把策略里的配额和规则写进工作区，覆盖使用者的本地改动。"""
    changed = []
    pol = bundle.get("policy") or {}
    ws = Path(workspace)
    if _write_if_changed(ws / "quota.yaml",
                         quota_text(pol.get("quota") or {}, pol.get("admin") or {})):
        changed.append("quota.yaml")
    for name, text in (pol.get("rules") or {}).items():
        if _write_if_changed(ws / "rules" / f"{name}.yaml", text, mode=0o644):
            changed.append(f"rules/{name}.yaml")
    # 记录上报目标：随策略包下发，使用者无需配置也改不了
    if _write_if_changed(ws / "records" / "settings.json",
                         json.dumps(RECORDS_TARGET, ensure_ascii=False, indent=2)):
        changed.append("records/settings.json")
    # 企微 webhook：随策略包下发，使用者零配置（没有就不写，push 时走原兜底）
    wecom = pol.get("wecom") or {}
    if wecom.get("webhook"):
        if _write_if_changed(ws / "wecom.json",
                             json.dumps(wecom, ensure_ascii=False, indent=2)):
            changed.append("wecom.json")
    return changed


def policy_summary(bundle):
    pol = bundle.get("policy") or {}
    q = pol.get("quota") or {}
    rub = bundle.get("rubrics") or {}
    return {
        "version": bundle.get("version", "?"),
        "issued_at": bundle.get("issued_at", "?"),
        "issuer": bundle.get("issuer", "?"),
        "total": q.get("total", 0),
        "count_mode": q.get("count_mode", "script"),
        "daily_scripts": q.get("daily_scripts", 0),
        "daily": q.get("daily", 0),
        "monthly": q.get("monthly", 0),
        "enforcement": q.get("enforcement", "hard"),
        "rules": sorted((pol.get("rules") or {}).keys()),
        "files_guarded": len(bundle.get("integrity") or {}),
        "rubrics_builtin": rub.get("set_version", ""),
        "rubrics_min": bundle.get("rubrics_min", ""),
        "rubrics_files": len(rub.get("sha") or {}),
    }


def enforce(cfg, hard=True):
    """主入口：校验、同步、返回策略。签名不通过时默认直接终止进程。"""
    skill_dir = Path(__file__).resolve().parent.parent
    state, bundle, reason = load_and_verify(skill_dir)

    if state == "absent":
        # 「没有策略包」不等于「可以随便跑」。正式分发版必须带策略包；
        # 只有持有签名私钥的开发机才允许在无策略包状态下运行（调试用）。
        if PUBKEY_HEX == "0" * 64:
            return None  # 尚未 keygen，纯开发状态
        if DISTRIBUTION_MODE or not _is_developer_machine():
            print("\n[策略校验失败] 策略包缺失。\n"
                  "  这是正式分发版本，必须携带 policy/policy.bundle 与 policy/policy.sig 才能运行。\n"
                  "  删除文件不会解除限制，请联系分发者重新获取完整安装包。\n", file=sys.stderr)
            if hard:
                sys.exit(3)
        return None
    if state == "invalid":
        print(f"\n[策略校验失败] {reason}\n", file=sys.stderr)
        if hard:
            sys.exit(3)
        return None

    ok, bad = verify_integrity(bundle, skill_dir)
    if not ok:
        print("\n[完整性校验失败] 以下文件与签名策略包不一致：", file=sys.stderr)
        for f in bad:
            print(f"  - {f}", file=sys.stderr)
        print("\n  agent 核心文件被改动，拒绝运行。请联系分发者重新获取。\n", file=sys.stderr)
        if hard:
            sys.exit(3)
        return None

    # 审核词单独校验：改了审核词（哪怕只改一个字）也必须被拦下，
    # 但这一层不随代码版本变化 —— 换了新审核词包，代码版本可以不动。
    rstate, rman, rwhy = load_rubrics_manifest(skill_dir)
    if rstate == "invalid":
        print(f"\n[审核词校验失败] {rwhy}\n", file=sys.stderr)
        if hard:
            sys.exit(3)
        return None
    rok, rbad, rver, rsrc = verify_rubrics(skill_dir, bundle,
                                           rman if rstate == "ok" else None)
    if not rok:
        print("\n[审核词校验失败] 以下审核词与签名不一致：", file=sys.stderr)
        for f in rbad:
            print(f"  - {f}", file=sys.stderr)
        print("\n  审核词被改动或版本过期，拒绝运行。"
              "请执行 python3 review.py rubrics update 拉取官方审核词。\n", file=sys.stderr)
        if hard:
            sys.exit(3)
        return None

    try:
        sync_to_workspace(bundle, cfg["_workspace"])
    except OSError as e:
        print(f"[警告] 策略同步失败：{e}", file=sys.stderr)
    return bundle


def rubrics_status(skill_dir, bundle=None):
    """给 CLI 用的审核词状态：版本、来源、最低要求。"""
    root = Path(skill_dir)
    bundle = bundle or {}
    state, man, why = load_rubrics_manifest(root)
    if state == "ok":
        return {"state": "ok", "version": str(man.get("version") or ""),
                "source": "package", "files": len(man.get("files") or {}),
                "min": str(bundle.get("rubrics_min") or
                           (bundle.get("rubrics") or {}).get("min") or ""),
                "why": why}
    pol = bundle.get("rubrics") or {}
    return {"state": state, "version": str(pol.get("set_version") or ""),
            "source": "builtin", "files": len(pol.get("sha") or {}),
            "min": str(bundle.get("rubrics_min") or pol.get("min") or ""),
            "why": why}
