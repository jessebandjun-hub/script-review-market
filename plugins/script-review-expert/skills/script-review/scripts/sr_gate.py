# -*- coding: utf-8 -*-
"""配额、加额码、关卡状态机与云端关卡账本（由 review.py 门面协调）。"""

import base64
import hashlib
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import ed25519  # noqa: E402
import flows as flows_mod  # noqa: E402
import policy_guard  # noqa: E402
from yamlmini import load_yaml_file  # noqa: E402

QUOTA_FILE = "quota.yaml"

DEFAULT_QUOTA = """# 审核配额与授权
# 修改本文件请走命令：python3 review.py quota set --total N --admin-token 你的口令
# 直接手改文件会绕过口令校验，但改动仍会记进 logs/quota-audit.log 之外的差异无法追溯

limits:
  # 每人总共能审几个（0 表示不限）。用完需管理员发加额码。
  total: 3
  # 计次口径：
  #   script = 按剧本算，同一个剧本审选题/一卡/二卡/全本只扣 1 次（推荐）
  #   run    = 每点一次审核扣 1 次
  count_mode: script
  # 每天/每月最多审核多少个剧本；0 表示不限（成本护栏，一般不用动）
  daily: 0
  monthly: 0

# hard = 超限直接拒绝；soft = 只告警仍放行
enforcement: hard

admin:
  # 下面两项由 quota passwd 自动维护，不要手改
  salt: ""
  token_hash: ""
"""

# ---------------------------------------------------------------- 追加额度（加额码）
# 三类追加各算各的，互不影响：
#   total —— 总额度（老语义，永久有效，同时写 entitlement 表兼容旧账本）
#   daily —— 每天能送几个「新」剧本，生效到 exp
#   gate  —— 每关每天几次机会，生效到 exp
#
# 刻意不把 daily/gate 累加成一个数字存在 user 上，而是存一张「追加条目」清单、
# 用的时候按当天日期过滤。这样授权自己会到期：收回一张授权只要让 exp 过期，
# 不用挨个去改别人的机器；发行机也只管发码，不需要维护远端状态。
GRANT_KINDS = ("total", "daily", "gate")
GRANT_NAMES = {"total": "总额度", "daily": "每日剧本", "gate": "关卡机会"}


def grants_raw():
    return list(mirror_raw().get("grants") or [])


def _exp_num(v):
    """把各种写法的日期压成 YYYYMMDD 数字串，空串表示不过期。"""
    return re.sub(r"\D", "", str(v or ""))[:8]


def active_grant(user, kind, day=None):
    """某人某类追加额度里，今天仍然有效的合计。"""
    day = _exp_num(day or datetime.now().strftime("%Y-%m-%d"))
    total = 0
    for g in grants_raw():
        if str(g.get("user") or "") != str(user or ""):
            continue
        if str(g.get("kind") or "total") != kind:
            continue
        exp = _exp_num(g.get("exp"))
        if exp and exp < day:
            continue
        total += int(g.get("add") or 0)
    return total


def grant_push(user, kind, add, exp, serial="", note=""):
    """追加一条授权。同时把 serial 记进已兑清单——同一个码第二次来会被拦下。"""
    data = mirror_raw()
    data.setdefault("grants", []).append({
        "user": user, "kind": kind, "add": int(add), "exp": _exp_num(exp),
        "serial": serial, "note": note,
        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
    })
    if serial:
        data.setdefault("redeemed", []).append(serial)
    mirror_save(data)


def grant_used(user, kind):
    """某类追加里已经作废（exp 改到过去）的合计，用于展示和撤销核对。"""
    day = _exp_num(datetime.now().strftime("%Y-%m-%d"))
    return sum(int(g.get("add") or 0) for g in grants_raw()
               if str(g.get("user") or "") == str(user or "")
               and str(g.get("kind") or "total") == kind
               and _exp_num(g.get("exp")) and _exp_num(g.get("exp")) < day)


def grant_revoke(user, serial=None, kind=None):
    """作废一张授权：把 exp 改成昨天，立即失效。不删条目，留着可查。"""
    data = mirror_raw()
    yesterday = (datetime.now() - timedelta(days=1)).strftime("%Y%m%d")
    hit = 0
    for g in data.get("grants") or []:
        if user and str(g.get("user") or "") != str(user):
            continue
        if serial and str(g.get("serial") or "") != str(serial):
            continue
        if kind and str(g.get("kind") or "total") != kind:
            continue
        exp = _exp_num(g.get("exp"))
        # 空 exp = 不过期，要作废；已经过期的跳过，别把历史条目越改越乱
        if exp and exp < _exp_num(yesterday):
            continue
        g["exp"] = yesterday
        g["revoked_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        hit += 1
    if hit:
        mirror_save(data)
    return hit


def quota_identity(cfg):
    """额度绑在「人」上：首次运行锁定，之后改配置里的名字不会重新给额度。

    这一条是整套限制的地基。名字能从 config.yaml 随手改，不锁住的话
    改个名就又是 3 次，前面做的全白费。
    """
    name = tester_name(cfg)
    data = mirror_raw()
    ident = data.get("identity") or {}
    bound = str(ident.get("name") or "").strip()
    if not bound:
        data["identity"] = {"name": name, "osuser": current_user(),
                            "bound_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        mirror_save(data)
        return name
    if bound == name:
        return name
    if policy_guard._is_developer_machine():
        say(f"[身份] 开发机切换身份：{bound} → {name}（额度按新人重新开始）")
        data["identity"]["name"] = name
        mirror_save(data)
        return name
    die(f"身份已绑定为「{bound}」，与当前配置的「{name}」不一致。\n"
        f"  额度按人计算，改名字不会重置。\n"
        f"  如果确实换了人用这台电脑，请联系管理员重新绑定。")



# ---------------------------------------------------------------- 跨机额度对账
# 「今天能审几个新剧本」以前只看本机 usage 表。换台电脑就是一张白纸——每天 2 个的
# 名额跟着变成 4 个、6 个。现在问一次资料库当天那张记录表：这个账号今天在别的机器上
# 审过哪些剧本，一并算进当天名额。认账号不认名字，名字能改、uid 改不了。
# 查不到（没网、没权限、客户端模式、老记录没写 uid）就只算本地，绝不拦人。
_DAY_SCRIPTS_MEM = {}

# v2.4.27 历史误拆额度归并修复表：{(YYYY-MM-DD, quota_key): 真实剧名主键}
# 仅对 2026-12-08 当天「天黑以后-海外200集一卡02/03-第1至11集-合并送审」误拆为多个新剧本生效，
# 自动归并回《天黑以后，别请我进门》，使本机与云端对账均收敛为 1/2，跨日自动失效。
_QUOTA_KEY_REMAP = {
    ("2026-12-08", "天黑以后"): "《天黑以后，别请我进门》",
}


def _quota_day_key(raw_name, day):
    v = str(raw_name or "").strip()
    if not v:
        return ""
    k = quota_key(v) or v
    return _QUOTA_KEY_REMAP.get((str(day or "")[:10], k), k)


def remote_day_scripts(cfg=None, uid=None, day=None):
    """远端：这个账号今天审过的剧本标识集合。

    查不到返回 None，与「查到了，0 个」区分开——前者不能拿来覆盖本地判断。
    """
    cfg = cfg or _CFG_REF
    if not cfg:
        return None
    tag = str(uid if uid is not None else (whoami(cfg).get("uid") or "")).strip()
    if not tag:
        return None
    day = day or datetime.now().strftime("%Y-%m-%d")
    ck = (tag, day)
    if ck in _DAY_SCRIPTS_MEM:
        return _DAY_SCRIPTS_MEM[ck]
    st = record_settings(cfg)
    sid = str(st.get("space_id") or "").strip()
    if not sid or not space_preflight(cfg)[0]:
        return None
    out = set()
    try:
        db, is_master = _record_db_for_day(cfg, sid, day)
        if db:
            for r in _day_rows(cfg, db, day, is_master):
                # 老记录没有这一列，一律跳过：宁可少算，也不把别人的额度算到头上
                if str(r.get("账号UID") or "").strip() != tag:
                    continue
                name = str(r.get("剧本文件") or "").strip()
                key = _quota_day_key(name, day) or str(r.get("文件指纹") or "").strip()
                if key:
                    out.add(key)
    except SpaceError as e:
        account_log(f"当日额度对账失败：{e}")
        return None
    _DAY_SCRIPTS_MEM[ck] = out
    return out


def quota_state(cfg, user=None):
    """某人现在的额度状况。已用次数取「库」与「影子副本」的较大值。"""
    user = user or quota_identity(cfg)
    q = load_quota(cfg)
    lim = q.get("limits") or {}
    base = int(lim.get("total") or 0)
    ds = int(lim.get("daily_scripts") or 0)
    mode = str(lim.get("count_mode") or "script").strip().lower()
    today = datetime.now().strftime("%Y-%m-%d")
    with db_conn(cfg) as conn:
        row = conn.execute("SELECT granted FROM entitlement WHERE user=?", (user,)).fetchone()
        granted = int(row[0]) if row else 0
        # 只有 status='done' 的那次审核才算占用名额：没出分（模型拒答/断流）、
        # 结构不合格的失败记录照样留在库里供核对 token，但不能替使用者吃掉
        # 一个当天剧本名额（HUAWEI 那本从头到尾没产出过一份有效报告，
        # 却实打实占掉了一个）。老库没有 status 列的行按 done 处理。
        # 读出来的标识统一过一遍 quota_key：2.0.2 时代写的是原始文件名，
        # 不归一会和后来的记录对不上，同一剧本复查被判成新剧本又多扣一个。
        # v2.1.6 起归到「剧名」这一层：同一部剧改一版重送（文件名多出
        # 「+（作者+11.2终版）」）不该再吃一个新剧本名额，见 quota_key 的注释。
        def _norm_key(v):
            v = str(v or "").strip()
            return (quota_key(v) or v) if v else ""

        keys = conn.execute(
            "SELECT DISTINCT COALESCE(NULLIF(stem,''), file) FROM usage"
            " WHERE user=? AND COALESCE(NULLIF(status,''),'done')='done'",
            (user,)).fetchall()
        if mode == "run":
            used = conn.execute(
                "SELECT COUNT(*) FROM usage WHERE user=?"
                " AND COALESCE(NULLIF(status,''),'done')='done'",
                (user,)).fetchone()[0]
        else:
            used = len({_norm_key(r[0]) for r in keys if _norm_key(r[0])})
        today_keys = conn.execute(
            "SELECT DISTINCT COALESCE(NULLIF(stem,''), file) FROM usage"
            " WHERE user=? AND day=? AND COALESCE(NULLIF(status,''),'done')='done'",
            (user, today)).fetchall()
        scripts_today = sorted({_quota_day_key(r[0], today) for r in today_keys if _quota_day_key(r[0], today)})
    # 跨机对账：同一账号在别的电脑上今天已经审过的剧本，也要占今天的名额。
    # 这一句就是「换台电脑还有额度」的补丁：本地没有、远端有，合起来才完整。
    remote_today = remote_day_scripts(cfg)
    if remote_today:
        scripts_today = sorted(set(scripts_today) | set(remote_today))
    mirror = read_mirror(user)
    used = max(int(used or 0), int(mirror.get("used") or 0))
    # 总额度追加有三条来源：老 entitlement 表、影子副本、grants 清单里的 total 类。
    # 取最大值而不是相加，因为同一个数在三处各留了一份，相加会翻倍。
    granted = max(granted, int(mirror.get("granted") or 0),
                  active_grant(user, "total"))
    grant_daily = active_grant(user, "daily")
    grant_gate = active_grant(user, "gate")
    limit = (base + granted) if base else 0
    return {
        "user": user, "base": base, "granted": granted, "limit": limit,
        "used": used, "left": (limit - used) if base else 0,
        "mode": mode, "unlimited": not base,
        "daily_scripts": ds, "scripts_today": scripts_today,
        # 日名额追加只在「有基础日额」时才起作用：基础是 0 表示不限，追加就没意义
        "grant_daily": grant_daily, "grant_gate": grant_gate,
        "daily_scripts_eff": (ds + grant_daily) if ds else 0,
        "remote_today": sorted(remote_today or []),
    }


# ---------------------------------------------------------------- 加额码

CODE_PREFIX = "SR2"
LEGACY_PREFIX = "SR1"


def _b32e(raw):
    return base64.b32encode(raw).decode("ascii").rstrip("=").lower()


def _b32d(text):
    s = str(text).strip().upper()
    return base64.b32decode(s + "=" * ((-len(s)) % 8))


def name_tag(name):
    """名字压成 8 位标识：码里不出现真名，转发到群里也认不出是谁。"""
    return hashlib.sha256(str(name).strip().encode("utf-8")).hexdigest()[:8]


def signing_seed():
    p = Path.home() / ".script-review" / "signing.key"
    if not p.is_file():
        die(f"没有签名私钥：{p}（只有发行机能签发加额码）")
    try:
        seed = bytes.fromhex(p.read_text(encoding="utf-8").strip())
    except ValueError:
        die("签名私钥格式不对（应为 64 位 hex）")
    if len(seed) != 32:
        die("签名私钥长度不对")
    return seed


def quota_code_make(name, add, days=365, kind="total"):
    """签发加额码。用私钥签，只有发行机能做——使用者改代码也造不出码。

    码体（SR2）：tag|kind|add|exp|serial
      kind   total 总额度 / daily 每日新剧本名额 / gate 每关每天机会
      exp    兑换与生效截止日；对 daily/gate 来说就是「发到哪天为止」
      serial 8 位随机序号，兑换后记进本机已兑清单，同一个码兑不了第二次
    """
    add = int(add)
    if add <= 0:
        die("加的次数要大于 0：--add 3")
    kind = str(kind or "total").strip().lower()
    if kind not in GRANT_KINDS:
        die(f"未知额度类型 {kind}，只能选 {'/'.join(GRANT_KINDS)}")
    exp = (datetime.now() + timedelta(days=int(days))).strftime("%Y%m%d")
    serial = os.urandom(4).hex()
    body = f"{name_tag(name)}|{kind}|{add}|{exp}|{serial}"
    sig = ed25519.sign(signing_seed(), body.encode("utf-8"))
    return body, f"{CODE_PREFIX}.{_b32e(body.encode())}.{_b32e(sig)}", serial


def quota_code_read(code, user):
    """验签 + 核对是不是发给当前这个人 + 看有没有过期 + 看有没有兑过。

    返回 {add, exp, kind, serial}。老的 SR1 码（tag|add|exp）仍然认，
    一律按 total 处理，已经发出去的码不作废。
    """
    parts = str(code).strip().replace("\n", "").replace(" ", "").split(".")
    if len(parts) != 3 or parts[0].upper() not in (CODE_PREFIX, LEGACY_PREFIX):
        die("加额码格式不对，应形如 SR2.xxxx.yyyy，请整条复制，别漏掉点号后的部分")
    try:
        body = _b32d(parts[1]).decode("utf-8")
        sig = _b32d(parts[2])
    except Exception:  # noqa: BLE001
        die("加额码内容损坏，请让管理员重新发一个")
    pk = bytes.fromhex(policy_guard.PUBKEY_HEX)
    if pk == b"\x00" * 32 or not ed25519.verify(pk, body.encode("utf-8"), sig):
        die("加额码签名无效：不是本工具官方签发，请核对来源后再用")
    f = body.split("|")
    try:
        if len(f) == 3:            # SR1 老码
            tag, add, exp = f
            kind, serial = "total", ""
        elif len(f) == 5:          # SR2
            tag, kind, add, exp, serial = f
        else:
            raise ValueError
        add = int(add)
    except ValueError:
        die("加额码内容损坏，请让管理员重新发一个")
    if kind not in GRANT_KINDS:
        die("加额码类型未知，请让管理员用新版工具重新签发")
    if tag != name_tag(user):
        die(f"这个码不是发给「{user}」的，请向管理员索取你本人的那一个")
    if exp < datetime.now().strftime("%Y%m%d"):
        die(f"加额码已过期（{exp[:4]}-{exp[4:6]}-{exp[6:]}），请让管理员重新签发")
    if serial and serial in (mirror_raw().get("redeemed") or []):
        die("这个码已经兑换过了，不能重复使用。请让管理员查台账后再发一张。")
    return {"add": add, "exp": exp, "kind": kind, "serial": serial}


def grant_add(cfg, user, add, note="", kind="total", exp="", serial=""):
    """把追加记进 grants 清单（total 类额外写 entitlement 表，兼容旧账本）。

    返回这类追加现在的生效合计。
    """
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    grant_push(user, kind, add, exp, serial=serial, note=note)
    if kind == "total":
        with db_conn(cfg) as conn:
            conn.execute(
                "INSERT INTO entitlement(user, granted, note, updated) VALUES(?,?,?,?)"
                " ON CONFLICT(user) DO UPDATE SET granted=granted+?,"
                " note=?, updated=?",
                (user, int(add), note, now, int(add), note, now))
    # 影子副本里的 granted 是「总额度」的口径，只让 total 类去动它
    st = quota_state(cfg, user)
    if kind == "total":
        write_mirror(user, st["used"], st["granted"])
    else:
        write_mirror(user, st["used"], int(read_mirror(user).get("granted") or 0))
    return (active_grant(user, kind) if kind != "total" else st["granted"])


DEFAULT_GUARD = {
    "max_chunks_per_review": 60,
    "daily_tokens": 10000000,
    "monthly_tokens": 100000000,
}

def guard_limits():
    """成本护栏来自签名策略包，使用者改不了。开发模式下用默认值。"""
    g = dict(DEFAULT_GUARD)
    bundle = POLICY.get("bundle")
    if bundle:
        g.update((bundle.get("policy") or {}).get("guard") or {})
    return g


def check_quota(cfg, quiet=False, user=None, stem=None):
    """返回 (ok, 提示语)。soft 模式下永远 ok，只告警。"""
    q = load_quota(cfg)
    lim = q.get("limits") or {}
    daily = int(lim.get("daily") or 0)
    monthly = int(lim.get("monthly") or 0)
    ds = int(lim.get("daily_scripts") or 0)
    mode = str(q.get("enforcement") or "hard")
    c = usage_counts(cfg)
    st = quota_state(cfg, user)
    g = guard_limits()
    day_tok_cap = int(g.get("daily_tokens") or 0)
    mon_tok_cap = int(g.get("monthly_tokens") or 0)
    unit = "个剧本" if st["mode"] == "script" else "次"

    hit = []
    if not st["unlimited"] and st["used"] >= st["limit"]:
        hit.append(f"{st['user']} 的额度已用完（{st['used']}/{st['limit']} {unit}）")
    # 每日剧本额度：今天已审过的剧本继续走流程不受限，新剧本要占名额。
    # 有效名额 = 策略包下发的 daily_scripts + 管理员发给本人的追加（有期限）。
    ds_eff = st["daily_scripts_eff"] or ds
    extra = f"（含追加 {ds_eff - ds}）" if ds_eff > ds else ""
    if ds_eff and stem and st["mode"] == "script":
        _today_str = datetime.now().strftime("%Y-%m-%d")
        _stem_eff = _quota_day_key(stem, _today_str)
        today_stems = set(st["scripts_today"])
        if _stem_eff not in today_stems and len(today_stems) >= ds_eff:
            hit.append(f"今日剧本额度已用完（每天最多 {ds_eff} 个新剧本{extra}，"
                       f"今日已审 {len(today_stems)} 个：{'、'.join(sorted(today_stems))}）。"
                       "明天名额重新计算；当天已审过的剧本可继续走后续关卡")
    if daily and c["day"] >= daily:
        hit.append(f"今日已审 {c['day']}/{daily}")
    if monthly and c["month"] >= monthly:
        hit.append(f"本月已审 {c['month']}/{monthly}")
    if day_tok_cap and c["day_tokens"] >= day_tok_cap:
        hit.append(f"今日 token {c['day_tokens']:,}/{day_tok_cap:,}")
    if mon_tok_cap and c["month_tokens"] >= mon_tok_cap:
        hit.append(f"本月 token {c['month_tokens']:,}/{mon_tok_cap:,}")

    if not hit:
        # 对外只展示每日剧本额度；月度/动作次数/token 属于内部闸，不逐条播报
        if ds_eff and st["mode"] == "script":
            return True, (f"今日剧本额度 剩 {max(0, ds_eff - len(set(st['scripts_today'])))}"
                          f"/{ds_eff} 个新剧本{extra}")
        left = []
        if not st["unlimited"]:
            left.append(f"剩 {st['left']}/{st['limit']} {unit}")
        if daily:
            left.append(f"今日剩 {daily - c['day']} 次")
        if monthly:
            left.append(f"本月剩 {monthly - c['month']} 次")
        return True, " · ".join(left) if left else "未设限额"

    if not is_publisher():
        visible = [item for item in hit if not item.startswith(("今日 token ", "本月 token "))]
        if not visible:
            return mode == "soft", ("" if mode == "soft" else _PAUSED)
        hit = visible
    msg = "；".join(hit)
    if mode == "soft":
        return True, f"{msg}（soft 模式放行）"
    return False, (f"额度不足：{msg}\n"
                   f"  申请加额请联系管理员，索取加额码后在终端执行：\n"
                   f"    python3 review.py quota redeem 加额码\n"
                   f"  拿到码后额度立即生效，不用重装。")



def record_usage(cfg, file_name, rulepack, model, tokens=0, status="done", user=None):
    now = datetime.now()
    user = user or tester_name(cfg)
    stem = script_stem(file_name)
    with db_conn(cfg) as conn:
        conn.execute(
            "INSERT INTO usage(ts,day,month,file,rulepack,model,tokens,status,user,stem)"
            " VALUES(?,?,?,?,?,?,?,?,?,?)",
            (now.strftime("%Y-%m-%d %H:%M:%S"), now.strftime("%Y-%m-%d"),
             now.strftime("%Y-%m"), file_name, rulepack, model, int(tokens or 0),
             status, user, stem))
    # 同步影子副本：只增不减，删库重装也回得来
    try:
        st = quota_state(cfg, user)
        write_mirror(user, st["used"], st["granted"])
    except Exception:  # noqa: BLE001  记账失败不能影响审核本身
        pass
    return stem



def cmd_quota(args):
    cfg = load_config(args.config, args.workspace)
    dev = policy_guard._is_developer_machine()
    q = load_quota(cfg)
    c = usage_counts(cfg)
    lim = q.get("limits") or {}
    daily = int(lim.get("daily") or 0)
    monthly = int(lim.get("monthly") or 0)
    mode = str(q.get("enforcement") or "hard")

    def fmt(used, cap):
        return f"{used}/{cap}" + ("（不限）" if not cap else "")

    if args.action == "show":
        user = quota_identity(cfg)
        st = quota_state(cfg, user)
        unit = "个剧本" if st["mode"] == "script" else "次"
        say(f"使用者：{user}")
        if st["unlimited"]:
            say(f"  总额度   不限（已用 {st['used']} {unit}）")
        else:
            extra = f"（含追加 {st['granted']}）" if st["granted"] else ""
            say(f"  总额度   {st['used']}/{st['limit']} {unit}　剩余 {st['left']} {unit}{extra}")
        say("  口径     " + ("按剧本算（同一剧本多个流程只扣 1 次）"
                             if st["mode"] == "script" else "每次审核都算一次"))
        # 真正管住使用者的是下面两行：日名额和关卡机会
        ds, dse = st["daily_scripts"], st["daily_scripts_eff"]
        if ds:
            _g = f"（含追加 {dse - ds}）" if dse > ds else ""
            say(f"  每日剧本 {dse} 个新剧本/天{_g}　今日已用 {len(set(st['scripts_today']))}")
        else:
            say("  每日剧本 不限（不按天限制新剧本）")
        _cap = gate_cap()
        _g = f"（含追加 {_cap - GATE_TRIES}）" if _cap > GATE_TRIES else ""
        say(f"  关卡机会 每关每天 {_cap} 次{_g}")
        if daily or monthly:
            say(f"  今日     {fmt(c['day'], daily)}" + (f"    token {c['day_tokens']:,}" if is_publisher() else ""))
            say(f"  本月     {fmt(c['month'], monthly)}" + (f"    token {c['month_tokens']:,}" if is_publisher() else ""))
        # 追加明细：过期的不显示，但要让人知道自己拿到过什么
        today = datetime.now().strftime("%Y%m%d")
        live = [g for g in grants_raw()
                if str(g.get("user") or "") == user
                and (not _exp_num(g.get("exp")) or _exp_num(g.get("exp")) >= today)]
        if live:
            say("  追加明细：")
            for g in live:
                k = str(g.get("kind") or "total")
                e = _exp_num(g.get("exp"))
                when = f"{e[:4]}-{e[4:6]}-{e[6:]}" if e else "长期"
                say(f"    {GRANT_NAMES.get(k, k)} +{int(g.get('add') or 0)}"
                    f"　至 {when}"
                    + (f"　#{g.get('serial')}" if g.get("serial") else ""))
        say(f"  配置     {quota_path(cfg)}")
        say(f"  超限策略 {mode}")
        adm = (q.get("admin") or {})
        say(f"  管理口令 {'已设置' if adm.get('token_hash') else '未设置（本机可改配额）'}")
        return 0

    if args.action == "issue":
        if not dev:
            die("只有发行机能签发加额码（本机没有签名私钥）")
        if not args.name or not args.add:
            die("签发需要指定：--name 张三 --add 2 [--kind daily|gate|total] [--days 30]")
        kind = str(args.kind or "daily").strip().lower()
        days = args.days if args.days is not None else (365 if kind == "total" else 30)
        body, code, serial = quota_code_make(args.name, args.add, days, kind)
        exp = body.split("|")[3]
        exp_h = f"{exp[:4]}-{exp[4:6]}-{exp[6:]}"
        say(f"加额码：{args.name} · {GRANT_NAMES[kind]} +{args.add} · 有效至 {exp_h}")
        if kind == "daily":
            say("  对方从今天起每天能多送这么多个新剧本，到期自动失效。")
        elif kind == "gate":
            say("  对方每个关卡每天能多审这么多次（通过线仍是 90 分，不会放宽）。")
        else:
            say("  给的是总额度（历史口径）。注意：策略包把 total 设为 0 时总额度不限，"
                "这张码不会带来额外限制或放宽，日常请用 --kind daily。")
        say("")
        say(code)
        say("")
        say("把上面这一整行发给对方，他在终端执行：")
        say(f"  python3 review.py quota redeem {code}")
        if args.out:
            out = Path(args.out).expanduser()
            out.write_text(code + "\n", encoding="utf-8")
            say(f"  已另存为文件：{out}（不方便粘贴长文本时，让对方用 --file 读取）")
        ledger = issued_log(args.name, kind, args.add, exp, serial, code)
        say(f"  已记入签发台账：{ledger}（quota codes 可查）")
        audit_quota(cfg, "issue", f"{args.name} {kind}+{args.add} exp={exp} #{serial}")
        return 0

    if args.action == "codes":
        rows = issued_raw()
        if not rows:
            say(f"签发台账还是空的（{ISSUED_PATH}）。只有发行机签发过码才会有记录。")
            return 0
        say(f"签发台账 · {len(rows)} 张 · {ISSUED_PATH}")
        for r in rows:
            e = _exp_num(r.get("exp"))
            when = f"{e[:4]}-{e[4:6]}-{e[6:]}" if e else "-"
            say(f"  {r.get('at','')}  {r.get('name','')}  {GRANT_NAMES.get(r.get('kind'), r.get('kind'))}"
                f" +{r.get('add')}  至 {when}  #{r.get('serial')}"
                + ("  [已作废]" if r.get("revoked") else ""))
        return 0

    if args.action == "redeem":
        code = args.code or getattr(args, "code_opt", None)
        if args.file:
            f = Path(args.file).expanduser()
            if not f.is_file():
                die(f"加额码文件不存在：{f}")
            code = f.read_text(encoding="utf-8").strip()
        if not code:
            die("把管理员发给你的加额码整条贴进来：\n"
                "  python3 review.py quota redeem SR2.xxxx.yyyy")
        user = quota_identity(cfg)
        info = quota_code_read(code, user)
        kind, add, exp, serial = info["kind"], info["add"], info["exp"], info["serial"]
        grant_add(cfg, user, add, note=f"code-{serial or 'legacy'}",
                  kind=kind, exp=exp, serial=serial)
        audit_quota(cfg, "redeem", f"{user} {kind}+{add} exp={exp} #{serial or '-'}")
        st = quota_state(cfg, user)
        say(f"已为 {user} 增加：{GRANT_NAMES.get(kind, kind)} +{add}"
            f"（有效至 {exp[:4]}-{exp[4:6]}-{exp[6:]}）")
        if kind == "daily":
            say(f"  现在每天可送 {st['daily_scripts_eff']} 个新剧本"
                f"（基础 {st['daily_scripts']} + 追加 {st['grant_daily']}）")
        elif kind == "gate":
            say(f"  现在每关每天 {gate_cap()} 次机会"
                f"（基础 {GATE_TRIES} + 追加 {st['grant_gate']}），通过线仍是 {GATE_PASS} 分")
        else:
            say(f"  现在 {st['used']}/{st['limit'] or '不限'}，还剩 {st['left'] or '不限'} 个")
        return 0

    if args.action == "rebind":
        if not dev:
            die("只有发行机能重新绑定身份")
        if not args.name:
            die("需要指定新人名：--name 李四")
        data = mirror_raw()
        old = (data.get("identity") or {}).get("name") or "(未绑定)"
        data["identity"] = {"name": args.name, "osuser": current_user(),
                            "bound_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        mirror_save(data)
        audit_quota(cfg, "rebind", f"{old} → {args.name}")
        say(f"身份已重新绑定：{old} → {args.name}（额度按新手重新计算）")
        say("  只在这台电脑确实换了人时用；换人后旧人的额度记录仍在库里，可查。")
        return 0

    ok, why = is_admin(cfg, args.admin_token)
    if not ok:
        die(why)

    if args.action == "revoke":
        # 撤销在「用的人这台机器」上做：授权清单本来就在他机器里，改 exp 立刻生效。
        # 发行机不需要联网去改别人的机器，也不会因为对方离线就撤不掉。
        if not args.serial and not args.kind:
            die("要撤哪一条：--serial 序号（quota show 里的 #xxxx），"
                "或 --kind daily|gate|total 把这一类全部作废")
        if args.kind and args.kind not in GRANT_KINDS:
            die(f"未知额度类型 {args.kind}，只能选 {'/'.join(GRANT_KINDS)}")
        user = quota_identity(cfg)
        n = grant_revoke(user, serial=args.serial, kind=args.kind)
        if not n:
            say("没有匹配的、仍在生效的授权，什么也没改。")
            return 1
        # 顺带把发行台账里对应的条目标成已作废（只有发行机有这份台账）
        if args.serial:
            rows = issued_raw()
            for r in rows:
                if str(r.get("serial") or "") == str(args.serial):
                    r["revoked"] = True
            if rows:
                ISSUED_PATH.write_text(json.dumps(rows, ensure_ascii=False, indent=1),
                                       encoding="utf-8")
        audit_quota(cfg, "revoke", f"{user} serial={args.serial or '-'} kind={args.kind or '-'}")
        say(f"已作废 {n} 条追加授权，立即失效（条目保留，账可查）。")
        st = quota_state(cfg, user)
        say(f"  现在每日剧本 {st['daily_scripts_eff']} 个 · 每关每天 {gate_cap()} 次机会")
        return 0

    if args.action == "set":
        if POLICY.get("bundle") and not dev:
            die("当前为受控分发模式：额度配置由管理员统一管理，本地无法修改。\n"
                "  需要加额度请向管理员索取加额码后执行：\n"
                "    python3 review.py quota redeem 加额码")
        if args.total is not None:
            lim["total"] = max(0, args.total)
        if args.count_mode:
            lim["count_mode"] = args.count_mode
        if args.daily is not None:
            lim["daily"] = max(0, args.daily)
        if args.monthly is not None:
            lim["monthly"] = max(0, args.monthly)
        q["limits"] = lim
        if args.enforcement:
            q["enforcement"] = args.enforcement
        save_quota(cfg, q)
        audit_quota(cfg, "set",
                    f"total={lim.get('total')} mode={lim.get('count_mode')} "
                    f"daily={lim.get('daily')} monthly={lim.get('monthly')}")
        say(f"已更新：每人 {lim.get('total') or '不限'} 个剧本额度 · "
            f"口径 {lim.get('count_mode')} · {q.get('enforcement')}")
        return 0

    if args.action == "passwd":
        if args.new_token is None or len(args.new_token) < 6:
            die("新口令至少 6 位：--new-token 你的新口令")
        salt = os.urandom(8).hex()
        q["admin"] = {"salt": salt, "token_hash": token_digest(args.new_token, salt)}
        save_quota(cfg, q)
        audit_quota(cfg, "passwd", "口令已更新")
        say("管理口令已设置。以后改配额必须带上 --admin-token。")
        say("  注意：口令只校验、不存储明文，忘了只能删掉 quota.yaml 里的 token_hash 重置。")
        return 0

    if args.action == "reset":
        target = args.period or "all"
        user = quota_identity(cfg)
        with db_conn(cfg) as conn:
            if target == "day":
                conn.execute("DELETE FROM usage WHERE day=? AND user=?", (c["today"], user))
            elif target == "month":
                conn.execute("DELETE FROM usage WHERE month=? AND user=?", (c["month_key"], user))
            else:
                conn.execute("DELETE FROM usage WHERE user=?", (user,))
        if target == "all":
            reset_mirror(user)
        audit_quota(cfg, "reset", f"user={user} period={target}")
        st = quota_state(cfg, user)
        say(f"已重置 {user} 的{'' if target == 'all' else ('今日' if target == 'day' else '本月')}用量")
        say(f"  现在 {st['used']}/{st['limit']}，还剩 {st['left']} 个")
        return 0
    return 0



def cmd_gate(args):
    """关卡账本：看今天用了多少机会 / 把一次操作失误作废掉。"""
    action = getattr(args, "action", None) or "status"
    if action == "void":
        return _gate_void_cmd(args)
    if action == "reopen":
        return _gate_reopen_cmd(args)
    return _gate_status(args)


def _gate_status(args):
    data = ledger_load()
    today = datetime.now().strftime("%Y-%m-%d")
    projects = data.get("projects") or {}
    if not projects:
        say("关卡账本为空：还没跑过带关卡流程的审核。")
        return 0
    want = script_stem(args.script) if getattr(args, "script", None) else None
    # 按归一标识分组：同一部剧的「XX」和「XX 二卡」在账本里是两个键，
    # 但额度是按归一标识合计算的，展示也必须合起来，否则会误读成两次机会。
    groups = {}
    for name in projects:
        key = script_stem(name) or name
        groups.setdefault(key, []).append(name)
    shown = 0
    cap = gate_cap()
    extra = f"（含追加 {cap - GATE_TRIES} 次）" if cap > GATE_TRIES else ""
    say(f"关卡账本 · 今天 {today} · 每关每天 {cap} 次{extra} · 通过线 {GATE_PASS} 分")
    for key in sorted(groups):
        if want and key != want:
            continue
        pairs = []
        for name in groups[key]:
            for e in projects[name] or []:
                k = (_norm_line(e.get("line")), e.get("gate"))
                if e.get("gate") in gate_order(k[0]) and k not in pairs:
                    pairs.append(k)
        if not pairs:
            continue
        shown += 1
        say(f"  {key}")
        for line, gate in sorted(pairs, key=lambda k: gate_order(k[0]).index(k[1])):
            st = gate_state(data, key, line, gate, today)
            state = "已通过" if st["passed"] else f"今日 {st['attempts']}/{cap}"
            tail = f" · 今日作废 {st['voids']} 次" if st["voids"] else ""
            say(f"    {line}线 · {gate_name_of(line, gate):<8} {state}{tail}")
    if not shown:
        say("  没有匹配的项目（--script 只按归一后的剧本标识匹配）。")
    return 0


def _gate_void_cmd(args):
    if not getattr(args, "flow", None) or not getattr(args, "script", None):
        die("gate void 要同时给 --flow 和 --script：作废哪部剧、哪一关的那一次。")
    key, flow = flows_mod.resolve(args.flow)
    if not key:
        die(f"未知流程：{args.flow}")
    line, gate = gate_of(key)
    if gate not in gate_order(line):
        die(f"{flow['name']} 不是关卡流程，没有次数可作废。")
    project = Path(args.script).stem
    ok, msg = gate_void(project, line, gate, reason=getattr(args, "reason", "") or "")
    say(("[作废] " if ok else "[未作废] ") + msg)
    if ok:
        st = gate_state(ledger_load(), project, line, gate,
                        datetime.now().strftime("%Y-%m-%d"))
        cap = gate_cap()
        left = max(0, cap - st["attempts"])
        say(f"[关卡] {gate_name_of(line, gate)} 今日已用 {st['attempts']}/{cap}，剩余 {left} 次"
            + ("（第 2 次必须是复查：加 --recheck）" if st["attempts"] == 1 else ""))
    return 0 if ok else 1


def _gate_reopen_cmd(args):
    """发布方纠错通道：把「分数够但结论不放行」的已通过记录改判为不作数。"""
    cfg = _CFG_REF
    adm, why = is_admin(cfg, getattr(args, "admin_token", None))
    if not adm:
        die("gate reopen 是发布方通道，" + why)
    reason = (getattr(args, "reason", "") or "").strip()
    if not reason:
        die("gate reopen 必须写 --reason：改判别人的成绩，理由要留痕。\n"
            "  例：--reason v2.1.13 把 ≥90 分当通过，报告实际写「修改后复审」")
    line = gate = None
    project = None
    flow_name = ""
    if getattr(args, "flow", None):
        key, flow = flows_mod.resolve(args.flow)
        if not key:
            die(f"未知流程：{args.flow}")
        line, gate = gate_of(key)
        if gate not in gate_order(line):
            die(f"{flow['name']} 不是关卡流程，没有通过记录可改判。")
        flow_name = flow["name"]
    if getattr(args, "script", None):
        project = Path(args.script).stem
    if not project and not gate and not getattr(args, "all", False):
        die("要么用 --flow + --script 指定一关，要么加 --all 全量扫描所有项目。\n"
            "  全量扫描会逐条打开报告重读结论，慢但一次纠完。")
    if getattr(args, "all", False):
        line = gate = None      # 全量：不限关卡
    ok, msg = gate_reopen(project, line, gate, day=getattr(args, "day", None),
                          reason=reason, apply=not getattr(args, "dry_run", False),
                          force=getattr(args, "force", False), cfg=cfg)
    say(("[改判] " if ok else "[未改判] ") + msg)
    if ok and not getattr(args, "dry_run", False):
        say("[提示] 改判后重跑 gate status 核对；使用者下次审核会按新的未通过状态算机会。")
    return 0 if ok else 1


# ── 关卡状态机（v1.3.17｜审核次数与顺序控制统一审核词）────────────────────
# 四道关卡 选题→一卡→二卡→三卡 严格串行；每关 90 分放行（唯一正式通过线）；
# 每关每天最多两次机会（第 1 次正式审核 + 第 2 次复查），第 2 次结束当天锁定，
# 次日机会重新计算（2026-11-01 口径确认）。国内/海外两条线独立走关。
# 账本放 ~/.script-review/projects.json，与用量镜像同一目录：使用者不常碰、
# 删了也能从审核记录看出来，改动一律追加、从不回写历史条目。

GATE_ORDER = ("topic", "card1", "card2", "full")
GATE_NAMES = {"topic": "选题", "card1": "一卡", "card2": "二卡", "full": "三卡"}
# 海外200集八关（2026-12-04）：独立一条线，与老四关完全隔离。
# 关卡 key 直接用流程 key，线名固定「海外200集」，账本按 line 分线互不干扰。
GATE_ORDER_S200 = ("s200_apply", "s200_card1", "s200_30", "s200_60",
                   "s200_90", "s200_120", "s200_160", "s200_200")
GATE_NAMES_S200 = {
    "s200_apply": "申报表", "s200_card1": "一卡",
    "s200_30": "11-30集", "s200_60": "31-60集", "s200_90": "61-90集",
    "s200_120": "91-120集", "s200_160": "121-160集", "s200_200": "161-200集",
}
S200_LINE = "海外200集"
GATE_PASS = 90
GATE_TRIES = 2      # 每关每天的基础机会：第 1 次正式审核 + 第 2 次复查


def gate_order(line):
    """按线取关卡顺序：海外200集线走八关，其余（国内/国外老线）走老四关。"""
    return GATE_ORDER_S200 if str(line) == S200_LINE else GATE_ORDER


def gate_name_of(line, gate):
    """按线取关卡显示名。老四关的名字表一个字不动。"""
    return (GATE_NAMES_S200 if str(line) == S200_LINE else GATE_NAMES).get(gate, gate)


def gate_cap():
    """每关每天实际能用几次 = 基础 2 次 + 管理员给本人追加的 gate 额度。

    一台机器只绑一个人（quota_identity 首次运行就锁定），所以「本人」直接取
    影子副本里记的身份名，不必每条账目带 user——老账本本来也没有这一列。
    """
    cap = GATE_TRIES
    try:
        who = str((mirror_raw().get("identity") or {}).get("name") or "")
        if who:
            cap += active_grant(who, "gate")
    except Exception:  # noqa: BLE001  额度算不出来也不能把审核卡死
        pass
    return cap


def gate_of(key):
    """flow key → (线, 关卡)。

    国内线 = key 以 _cn 结尾；海外200集 = key 以 s200_ 开头，独立第三线；
    其余走国外老线。三线账本按 line 分区，互不影响。
    """
    k = str(key or "")
    if k.startswith("s200_"):
        return S200_LINE, k
    if k.endswith("_cn"):
        return "国内", k[:-3]
    return "国外", k


def _norm_line(v):
    """线名统一：老账本里写「海外」，现在统一叫「国外」；海外200集独立第三线。"""
    s = str(v or "").strip()
    if s == S200_LINE or "200集" in s:
        return S200_LINE
    return "国内" if s.startswith("国内") else "国外"


def ledger_path():
    return Path.home() / ".script-review" / "projects.json"


def _ledger_local():
    """本地账本原文。**所有写操作只碰这一份**，远端行绝不写回本地文件。"""
    try:
        return json.loads(ledger_path().read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {"projects": {}}


def _gate_key(e):
    """一条账本记录的去重键。本地和远端各存一份，靠它认成同一条。"""
    sc = e.get("score")
    return (str(e.get("line") or ""), str(e.get("gate") or ""),
            str(e.get("day") or ""), str(e.get("ts") or ""),
            "" if sc is None else f"{float(sc):g}")


def _ledger_merge(base, rows):
    """本地账本 + 远端账本，并成一份可查的视图。

    远端作废是「追加一条 作废=是 的行」，不是原地改，所以这里要先把作废标记
    回填到对应的那条记录上，行为才和本地一致。
    """
    out = json.loads(json.dumps(base or {}))
    projs = out.setdefault("projects", {})
    have = set()
    for rs in projs.values():
        for e in rs or []:
            have.add(_gate_key(e))
    dead = {_gate_key(r) for r in rows if r.get("void")}
    if dead:
        for rs in projs.values():
            for e in rs or []:
                if not e.get("void") and _gate_key(e) in dead:
                    e["void"] = True
    for r in rows:
        # 作废行本身不是一次审核，它只是「把某一条划掉」的标记。
        # 当成独立记录加进来会让那一天既算一次、又被作废，两边都不对。
        if r.get("void"):
            continue
        k = _gate_key(r)
        if k in have:
            continue
        key = str(r.get("_proj") or "").strip()
        if not key:
            continue
        have.add(k)
        row = {kk: v for kk, v in r.items() if not kk.startswith("_")}
        if k in dead:
            row["void"] = True
        projs.setdefault(key, []).append(row)
    return out


def ledger_load(cfg=None):
    """读账本：本地 + 远端合并后的视图。

    以前只有本地 projects.json 这一份，换台电脑（或者删掉它）就等于把
    「一卡过了没有、今天还剩几次、能不能跳到二卡」全部清零——实测有人靠换机
    把同一关卡到 4 次，也有人在一台机器上一卡没过、另一台直接测二卡。
    现在真正的账本在资料库那张「关卡账本」表上：任何机器出分都往上追加一行，
    读的时候并起来。查不到远端（没网、没权限、客户端模式）就用本地，不拦人。
    """
    base = _ledger_local()
    if cfg is None:
        cfg = _CFG_REF
    if not cfg or _switch_on(os.environ.get("SR_NO_LEDGER_SYNC")):
        return base
    rows = gate_remote_rows(cfg)
    if not rows:
        return base
    return _ledger_merge(base, rows)


def ledger_save(data):
    p = ledger_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding="utf-8")
    try:
        os.chmod(p, 0o600)
    except OSError:
        pass


# ---------------------------------------------------------------- 远端关卡账本
# 一张表，一行一条「某剧本某关某天出分」。只追加、不修改，天然支持多机同时写，
# 也不会出现两台机器互相覆盖的情况。
GATE_LEDGER_TITLE = "关卡账本"
GATE_LEDGER_CACHE = Path.home() / ".script-review" / "gate-ledger.json"
_GATE_ROWS = None       # 进程内缓存：远端账本行
_GATE_DB = ""           # 进程内缓存：账本表 id


def _gate_db_remember(db_id):
    global _GATE_DB
    _GATE_DB = str(db_id or "").strip()
    if not _GATE_DB:
        return
    try:
        GATE_LEDGER_CACHE.parent.mkdir(parents=True, exist_ok=True)
        GATE_LEDGER_CACHE.write_text(
            json.dumps({"id": _GATE_DB,
                        "at": datetime.now().strftime("%Y-%m-%d %H:%M:%S")},
                       ensure_ascii=False), encoding="utf-8")
    except OSError:
        pass


def _gate_db_create(cfg, space_id):
    """在空间根目录建「关卡账本」。字段类型必须显式给 config，否则会被降级成 text。"""
    def text(n):
        return {"name": n, "config": {"text": {}}}

    props = [text("剧本标识"), text("线路"), text("关卡"), text("日期"),
             {"name": "得分",
              "config": {"number": {"decimalPlaces": 0, "useSeparate": False}}},
             text("复查"), text("作废"), text("账号UID"), text("账号名"),
             text("时间"), text("报告名"), text("原始文件"),
             text("结论"), text("放行阻断")]
    d = space_call("space.database.create-database",
                   {"spaceId": space_id, "parentId": space_id,
                    "title": GATE_LEDGER_TITLE, "properties": props}, cfg=cfg)
    db = str(d.get("id") or d.get("nodeBlockId") or "").strip()
    if db:
        _gate_db_remember(db)
        account_log(f"已创建关卡账本表 {db}")
    return db


def gate_ledger_db(cfg=None):
    """关卡账本表 id：先看缓存，再看空间里有没有，都没有才建。

    表 id 一旦生成就不会变，缓存命中时零网络开销——这一步在每次审核里都会走到。
    """
    global _GATE_DB
    if _GATE_DB:
        return _GATE_DB
    cfg = cfg or _CFG_REF
    if not cfg:
        return ""
    st = record_settings(cfg)
    pre = str(st.get("gate_ledger_id") or "").strip()
    if pre:
        _gate_db_remember(pre)
        return pre
    try:
        d = json.loads(GATE_LEDGER_CACHE.read_text(encoding="utf-8"))
        if str(d.get("id") or "").strip():
            _GATE_DB = str(d["id"]).strip()
            return _GATE_DB
    except (OSError, json.JSONDecodeError):
        pass
    sid = str(st.get("space_id") or "").strip()
    if not sid or not space_preflight(cfg)[0]:
        return ""
    try:
        nodes = space_call("space.workspace.list-nodes",
                           {"spaceId": sid, "limit": 200}, timeout=30,
                           cfg=cfg).get("nodes") or []
        hit = next((n for n in nodes
                    if str(n.get("title") or "").strip() == GATE_LEDGER_TITLE
                    and str(n.get("kind") or "") == "database"), None)
        if hit and str(hit.get("id") or "").strip():
            _gate_db_remember(hit["id"])
            return _GATE_DB
        return _gate_db_create(cfg, sid)
    except SpaceError as e:
        account_log(f"关卡账本表定位失败：{e}")
        return ""


def gate_remote_rows(cfg=None):
    """远端账本全部行，转成与本地 entries 同构的结构。失败返回空列表。

    只留最近 500 条（约一个月）：一个剧本从选题走到三卡最多几天，
    再老的记录对「今天还剩几次」「这一关过没过」没有影响。
    要「最近」就得先翻页读全再截尾——只读首页拿到的是最早 200 条，
    今天的记录全在后面（v2.3.1 修）。
    """
    global _GATE_ROWS, _GATE_DB
    if _GATE_ROWS is not None:
        return _GATE_ROWS
    cfg = cfg or _CFG_REF
    raw = []
    db = gate_ledger_db(cfg) if cfg else ""
    if db:
        try:
            raw = space_query_all(cfg, db, keep_last=500, timeout=30)
        except SpaceError as e:
            _em = str(e).lower()
            if "11510" in _em or "not found" in _em:
                # 缓存指向已删除旧表：清掉过期缓存重定位一次，避免每次启动撞 11510
                _GATE_DB = ""
                try:
                    GATE_LEDGER_CACHE.unlink(missing_ok=True)
                except OSError:
                    pass
                db2 = gate_ledger_db(cfg)
                if db2 and db2 != db:
                    try:
                        raw = space_query_all(cfg, db2, keep_last=500, timeout=30)
                    except SpaceError as e2:
                        account_log(f"关卡账本读取失败：{e2}")
                        raw = []
                else:
                    account_log(f"关卡账本读取失败：{e}")
            else:
                account_log(f"关卡账本读取失败：{e}")
                raw = []
    out = []
    for r in raw:
        proj = str(r.get("剧本标识") or "").strip()
        if not proj:
            continue
        sc = r.get("得分")
        out.append({
            "_proj": proj,
            "line": str(r.get("线路") or ""),
            "gate": str(r.get("关卡") or ""),
            "day": str(r.get("日期") or ""),
            "ts": str(r.get("时间") or ""),
            "score": (float(sc) if isinstance(sc, (int, float)) else None),
            "recheck": str(r.get("复查") or "").strip() == "是",
            "void": str(r.get("作废") or "").strip() == "是",
            "report": str(r.get("报告名") or ""),
            "file": str(r.get("原始文件") or ""),
            "verdict": str(r.get("结论") or "").strip(),
            "allow_blocked": str(r.get("放行阻断") or "").strip() == "是",
            "attempt": 0,
        })
    _GATE_ROWS = out
    return out


def gate_remote_append(project, entry, cfg=None):
    """往远端账本追加一行。失败只记日志 —— 本机账本已经写了，不能因为网络挂掉审核。"""
    global _GATE_ROWS
    cfg = cfg or _CFG_REF
    if not cfg:
        return False
    db = gate_ledger_db(cfg)
    if not db:
        return False
    who = whoami(cfg)
    def text(v):
        return {"text": str(v or "")}
    _gproj = gate_project_key(project, entry.get("gate")) or script_stem(project) or project
    row = {
        "剧本标识": text(_gproj),
        "线路": text(entry.get("line")),
        "关卡": text(entry.get("gate")),
        "日期": text(entry.get("day")),
        "复查": text("是" if entry.get("recheck") else "否"),
        "作废": text("是" if entry.get("void") else "否"),
        "账号UID": text(who.get("uid")),
        "账号名": text(who.get("name") or tester_name(cfg)),
        "时间": text(entry.get("ts")),
        "报告名": text(entry.get("report")),
        "原始文件": text(entry.get("file")),
        "结论": text(entry.get("verdict") or ""),
        "放行阻断": text("是" if entry.get("allow_blocked") else "否"),
    }
    if entry.get("score") is not None:
        row["得分"] = {"number": float(entry["score"])}
    def _send(r):
        out = space_call("space.database.batch-add-records",
                         {"databaseId": db, "records": [r]}, timeout=30, cfg=cfg)
        for item in out.get("results") or []:
            if not item.get("success"):
                raise SpaceError("rejected", str(item.get("error") or "写入被拒"))
    try:
        try:
            _send(row)
        except SpaceError as e:
            if "invalid fields" in str(e).lower() and ("结论" in str(e) or "放行阻断" in str(e)):
                fallback = {k: v for k, v in row.items() if k not in ("结论", "放行阻断")}
                _send(fallback)
            else:
                raise
    except SpaceError as e:
        account_log(f"关卡账本写入失败（{project} · {entry.get('gate')}）：{e}")
        return False
    if _GATE_ROWS is not None:
        _sc_val = entry.get("score")
        _GATE_ROWS.append({
            "_proj": _gproj,
            "line": str(entry.get("line") or ""),
            "gate": str(entry.get("gate") or ""),
            "day": str(entry.get("day") or ""),
            "ts": str(entry.get("ts") or ""),
            "score": (float(_sc_val) if isinstance(_sc_val, (int, float)) else None),
            "recheck": bool(entry.get("recheck")),
            "void": bool(entry.get("void")),
            "report": str(entry.get("report") or ""),
            "file": str(entry.get("file") or ""),
            "verdict": str(entry.get("verdict") or ""),
            "allow_blocked": bool(entry.get("allow_blocked")),
            "attempt": 0,
        })
    return True


_S200_SLOT_PATS = (
    re.compile(r"#(0?[1-9]|10)(?!\d)"),
    re.compile(r"(?:一卡|套|入口)[\s\-_]*?(0?[1-9]|10)(?![0-9集话月日.])"),
    re.compile(r"第[\s\-_]*(0?[1-9]|10)[\s\-_]*(?:套|个一卡|一卡|入口)"),
    re.compile(r"(?<![\d.])(0?[1-9]|10)(?![0-9集话月日.])[\s\-_]*(?:一卡|套|入口)"),
    re.compile(r"》[\s\-_+]*?(0?[1-9]|10)(?=$|[\s_+（(【\[修改终定重传vV]|-(?!\d+\s*[集话]))"),
    re.compile(r"[\s\-_+](0[1-9]|10)(?=$|[\s\-_+（(【\[修改终定重传vV])"),
)
_SLOT_TAIL_RE = re.compile(r"#(?:0?[1-9]|10)$")


def _s200_card1_slot(name):
    """从 200 集第二关文件名里提一卡编号（01–10）；提不到返回空串。"""
    raw = _FILE_SUFFIX.sub("", str(name or "").strip()).strip()
    if not raw:
        return ""
    # 剥掉书名号内部文字（保留右书名号作边界），避免剧名自带数字干扰
    outside = _BOOK_TITLE.sub("》", raw)
    outside = re.sub(r"200\s*集", " ", outside)
    outside = re.sub(r"(?:20)?\d{2}[.\-_]\d{1,2}(?:[.\-_]\d{1,2})?", " ", outside)
    outside = re.sub(r"第?\d{1,3}\s*[-—–~～至到]\s*\d{1,3}\s*[集话]", " ", outside)
    outside = re.sub(r"(?<!\d)20\d{6}(?!\d)", " ", outside)
    for pat in _S200_SLOT_PATS:
        m = pat.search(outside)
        if m:
            return f"{int(m.group(1)):02d}"
    return ""


def gate_project_key(name, gate=""):
    """关卡账本归并主键：按《剧名》收敛，防改前缀/作者/日期重开额度。

    200 集第二关（s200_card1）同剧有 10 套独立一卡，按「《剧名》#01..#10」分桶，
    防止 01 通过后把 02–10 一起锁死；无编号与其余 15 个流程一律按《剧名》收敛。
    """
    raw = _FILE_SUFFIX.sub("", str(name or "").strip()).strip()
    if not raw:
        return ""
    m = _BOOK_TITLE.search(raw)
    if m:
        base = f"《{m.group(1).strip()}》"
    else:
        raw_no_slot = _SLOT_TAIL_RE.sub("", raw).strip()
        base = script_stem(raw_no_slot) or raw_no_slot
    if str(gate or "") == "s200_card1":
        slot = _s200_card1_slot(raw)
        if slot:
            return f"{base}#{slot}"
    return base


def _gate_project_match(k, project, gate="", match_all_slots=False):
    if k == project:
        return True
    g_use = "" if match_all_slots else gate
    if gate_project_key(k, g_use) == gate_project_key(project, g_use):
        return True
    if not _BOOK_TITLE.search(str(k or "")) and not _BOOK_TITLE.search(str(project or "")):
        return script_stem(k) == script_stem(project)
    return False


def _proj_entries(data, project, gate="", match_all_slots=False):
    """按归一化标识收集账本条目。

    v2.0.3 及以前按原始文件名分桶，改日期/后缀会被算成新项目；
    v2.4.19 改按 gate_project_key（《剧名》，s200_card1 带一卡编号）统一归并，
    彻底堵住改前缀/作者/短日期刷次数，同时保持 200 集一卡 01–10 互不锁死。
    """
    out = []
    for k, rows in (data.get("projects") or {}).items():
        if _gate_project_match(k, project, gate=gate, match_all_slots=match_all_slots):
            out.extend(rows or [])
    return out


def _entry_passed(e):
    """一条账本记录算不算「这一关过了」。

    分数达标只是必要条件：审核词要求「达到 90 分仍须满足全部硬性过稿条件，
    才能直接通过」，模型按审核词在正文写「修改后复审」，脚本却按分数记通过，
    两套口径打架，实测 4 个项目被误锁（91/94/95/98 分全都不该放行）。
    v2.1.14 起以账本里的 verdict 为准；老记录没有这个字段，仍按分数判，
    不追溯改判——历史结论该不该翻，交给人用 gate reopen 决定。
    """
    try:
        sc = float(e.get("score") if e.get("score") is not None else 0)
    except (TypeError, ValueError):
        return False
    if sc < GATE_PASS:
        return False
    v = e.get("verdict")
    if v in (None, "", "unknown"):
        return not e.get("allow_blocked")
    return v == "pass" and not e.get("allow_blocked")


def gate_state(data, project, line, gate, day, match_all_slots=False):
    ents = [e for e in _proj_entries(data, project, gate=gate,
                                     match_all_slots=match_all_slots)
            if _norm_line(e.get("line")) == _norm_line(line) and e.get("gate") == gate]
    # 只把「出了分」的记录算作一次正式机会。未出分（模型中止、格式崩、网关断）
    # 属于系统侧失败，不该让使用者拿当天机会买单——实测一天两次就这样被吃光了。
    #
    # v2.0.5 再排一类：void（已作废）的记录。送错流程、附件选错、材料贴了半截，
    # 这类是操作失误而不是稿子本身没过，按规则不该记在稿子头上。作废只打标记、
    # 不删记录（滥用可查），并且每关每天最多作废一次（见 gate_void）。
    scored = [e for e in ents
              if e.get("score") is not None and not e.get("void")]
    today = [e for e in scored if e.get("day") == day]
    passed = any(_entry_passed(e) for e in scored)
    voids = [e for e in ents if e.get("void") and e.get("day") == day]
    return {"attempts": len(today), "passed": passed, "voids": len(voids),
            "entries": ents, "scored": scored, "today": today}


def gate_status_line(project, line, gate, attempt_no, score, cap, attempts_after,
                     blocked=False, verdict=None):
    """报告头那一行「关卡状态」。脚本生成，模型不许改动或省略。

    分档必须按「分数 + 报告结论」一起判，不能只看分数：「分数够、结论不放行」
    是真实存在且最容易被写错的一档（硬性过稿条件未达标 / 还有必须修改项）。

    v2.4.2 修两处（2026-11-17 实测截图）：
    1. 「未出分」以前被塞进「未达 90 → 不放行」的同一句里，把系统侧没拿到分
       说成稿子被打了低分。现在单独一档：不计成绩、不占今日机会、还剩几次写清楚。
    2. 「今日机会已用完」以前拿 `gate_attempt_no`（= 已出分次数 + 1，审核**前**算
       的送审序号）比上限。而账本 `gate_state()` 只把出了分的算机会，于是本次
       未出分时 `attempts` 仍是 1、今日还剩 1 次，报告头却印「2 次已用完、今日
       不得再次审核」——同一轮终端印的是「今日剩余 1 次」，两套口径，作者被劝退。
       现在只看 `attempts_after`（本次跑完之后的有效出分次数）：
       未出分、结构不合格这些「这次不算成绩」的情形由调用方不 +1。
    「第 N 次机会复查」也不再写死第 2 次——追加额度下会被算成第三次、第四次。
    """
    mine = f"项目 {project} · {line}线 · {gate_name_of(line, gate)} · 第 {attempt_no} 次"
    left = max(cap - attempts_after, 0)
    if score is not None and score >= GATE_PASS and not blocked:
        return (f"- 关卡状态：{mine} · 本次 {score:g} 分 ≥ {GATE_PASS}（唯一通过线），"
                f"报告结论为「{_VERDICT_NAMES.get((verdict or {}).get('verdict'), '直接通过')}」→ "
                f"本关通过，允许进入下一关")
    if score is not None and score >= GATE_PASS:
        v = verdict or {}
        why = verdict_why(v)
        tail = ("；本关今日机会已用完，明天重新计算" if left == 0
                else f"；按报告修改后用第 {attempt_no + 1} 次机会复查")
        return (f"- 关卡状态：{mine} · 本次 {score:g} 分已达 {GATE_PASS}（唯一通过线），"
                f"但报告结论为「{why}」（硬性过稿条件／必须修改项未全部达标）→ "
                f"**不放行**，本关不记通过{tail}")
    if score is None:
        # 没拿到分 = 系统侧失败（模型中止 / 断流 / 总分标注不合规），不是稿子被判不合格。
        tail = (f"；本关卡今日 {cap} 次机会已用完，明天的机会重新计算" if left == 0
                else f"；今日还剩 {left} 次，把材料改一处再送即可"
                     "（内容与上次逐字相同会命中缓存，不会重新审核）")
        return (f"- 关卡状态：{mine} · 本次未出分（报告里没有脚本认得的本次总分标注）"
                f"→ 本次不计成绩、不占今日机会；本关未通过，不得进入下一关{tail}")
    extra = (f"；本关卡今日 {cap} 次机会已用完，今日不得再次审核（次日机会重新计算）"
             if left == 0 else "")
    return (f"- 关卡状态：{mine} · 本次 {score:g} 分，"
            f"未达 {GATE_PASS}（唯一通过线）→ 不放行，不得进入下一关{extra}")


def gate_block_reason(key, project, recheck, data=None):
    """审核前的强制检查（统一审核词第七节的检查顺序）。返回阻断原因，None = 放行。

    顺序规则（v1.3.21）：默认按 选题→一卡→二卡→三卡 串行；但前置关卡**从未测过**
    时允许直接测后面的关（直测入口）；前置关卡**测过而未达 90 分**则后面全部拦截。
    账本（projects.json）就是「有没有从一卡测上来」的上下文。

    v2.4.17：海外200集八关按 GATE_ORDER_S200 走独立顺序，老四关逻辑不变。
    data 参数仅供离线测试注入账本视图；正常调用留空走 ledger_load()。
    """
    line, gate = gate_of(key)
    order = gate_order(line)
    if gate not in order:
        return None
    gname = gate_name_of(line, gate)
    day = datetime.now().strftime("%Y-%m-%d")
    if data is None:
        data = ledger_load()
    # 1) 顺序：前置关卡测过且没过 → 拦；从未测过 → 允许直测本关（跳过入口）
    for prev_gate in order[:order.index(gate)]:
        st = gate_state(data, project, line, prev_gate, day,
                        match_all_slots=(prev_gate == "s200_card1" and gate != "s200_card1"))
        if st["passed"]:
            continue
        if st["scored"]:
            pn = gate_name_of(line, prev_gate)
            return (f"前置关卡未通过：本项目（{line}线）的{pn}已测过 "
                    f"{len(st['scored'])} 次但未达到 {GATE_PASS} 分，"
                    f"不能审核{gname}。先把{pn}改到 "
                    f"{GATE_PASS} 分，才能进入{gname}。")
        # 从未测过（或只跑过没出分的失败）→ 放行，继续看更前面的前置关
    # 2) 当前关卡：通过即止
    st = gate_state(data, project, line, gate, day)
    if st["passed"]:
        return (f"该关卡已通过：本项目（{line}线）的{gname}此前已达到 "
                f"{GATE_PASS} 分，按规则通过即止，不再重复审核，也不为刷分重跑。")
    # 3) 当天锁定：今天的机会用完了（基础 2 次 + 管理员追加）
    cap = gate_cap()
    if st["attempts"] >= cap:
        bonus = f"（含管理员追加 {cap - GATE_TRIES} 次）" if cap > GATE_TRIES else ""
        pool = st["today"] or st["scored"]
        best = max(pool, key=lambda e: float(e.get("score") or 0), default=None) if pool else None
        try:
            best_sc = float(best.get("score")) if best and best.get("score") is not None else None
        except (TypeError, ValueError):
            best_sc = None
        if best_sc is not None and best_sc >= GATE_PASS:
            status_desc = (f"当前最高 {best_sc:g} 分已达 {GATE_PASS} 分线，但报告结论为"
                           f"「{verdict_why(best)}」（硬性条件／必须修改项未闭环），未记通过")
        else:
            status_desc = "当前得分未达到 90 分"
        return (f"本关卡今日 {cap} 次机会已用完{bonus}，今日不得再次审核；{status_desc}，"
                "不得进入下一关。明天机会重新计算（第 1 次正式审核 + 第 2 次复查，"
                "需要再加机会请找发布方要加额码）。")
    # 4) 第 2 次机会必须是复查：换会话、换文件名、拆分文本都不产生新的正式机会
    if st["attempts"] >= 1 and not recheck:
        return ("本项目该关卡今天已审过 1 次未过。第 2 次机会必须按复查规则跑："
                "在上次报告基础上逐条核对修改（--recheck；报告在别的对话就用 --prev-report 指定）。"
                "不带复查的重复提交不算第 2 次机会，也不会出有效评分。")
    return None


def gate_record(key, project, score, recheck, attempt_no, report_name,
                verdict=None, allow_blocked=False):
    """审核出分后追加一条账本记录（只增不改）。

    键用归一后的剧本标识，原始文件名单独存 file 字段供溯源——否则改个版本号
    就换了一个项目，当天次数被重置。

    本地和远端各写一份：本地供离线时用，远端供换机器时用。
    """
    line, gate = gate_of(key)
    if gate not in gate_order(line):
        return
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    entry = {
        "line": line, "gate": gate,
        "day": ts[:10], "ts": ts,
        "attempt": attempt_no, "score": score, "recheck": bool(recheck),
        "report": report_name, "file": project, "void": False,
        # 报告自己给的结论：分数够但结论不是「直接通过」时，这一关不算过。
        "verdict": verdict or "", "allow_blocked": bool(allow_blocked),
    }
    # 本地：读原文、写原文。ledger_load() 是合并视图，写回去会把远端行腌进本地文件
    data = _ledger_local()
    _gkey = gate_project_key(project, gate) or script_stem(project) or project
    data.setdefault("projects", {}).setdefault(_gkey, []).append(dict(entry))
    ledger_save(data)
    gate_remote_append(project, entry)


# 一天能作废几次：只给操作失误留一次兜底，多了就变成刷次数的后门。
VOID_PER_DAY = 1


def gate_audit_log(cfg, action, detail):
    """改判留痕：谁、什么时候、改了哪条、为什么。发布方专用通道，必须事后可追。"""
    log = cfg["_workspace"] / "logs" / "gate-audit.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    with open(log, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S}\t{current_user() or 'unknown'}"
                f"\t{action}\t{detail}\n")


def _report_file(cfg, e):
    """账本记录对应的本机报告文件。报告被删、或在别的电脑上审的，返回 None。"""
    name = str(e.get("report") or "").strip()
    if not name:
        return None
    p = cfg["_workspace"] / "reports" / name
    return p if p.is_file() else None


def gate_reopen(project=None, line=None, gate=None, day=None, reason="",
                apply=True, force=False, cfg=None, limit=300):
    """把「分数够、但报告结论不放行」的历史记录改判为不作数（口径纠错）。

    与 gate_void 的分工：
      · void   = 使用者操作失误的兜底；只作用于当天最近一条，每关每天 1 次。
      · reopen = 判定规则本身出错的补救；可跨天、可批量，理由必填，只走管理口令。

    为什么必须有这个口子（v2.1.14）：v2.1.13 及以前把「≥90 分」直接当成通过，
    而报告正文按审核词写的是「修改后复审」。一旦落进账本，audit 立刻被「通过即止」
    硬拦、gate void 又拒绝作废已通过关卡，使用者既重审不了也说不清哪里错，一个
    项目当天就废了。改判只打 void 标记、不删记录，可查可追溯。

    默认不是「按分数盲翻」：逐条打开本机报告重新读【最终审核结论】，报告确实写
    「直接通过」的不动。报告不在本机时失败关闭（跳过），要按分数硬改得加 --force。
    """
    cfg = cfg or _CFG_REF
    if not cfg:
        return False, "没有配置，读不到账本。"
    data = ledger_load(cfg)
    cands, skipped, nofile = [], [], 0
    capped = False
    for name, rows in (data.get("projects") or {}).items():
        if project and not _gate_project_match(name, project, gate=gate or "",
                                               match_all_slots=not gate):
            continue
        for e in rows or []:
            if e.get("void") or e.get("score") is None:
                continue
            if gate and e.get("gate") != gate:
                continue
            if line and _norm_line(e.get("line")) != _norm_line(line):
                continue
            if day and str(e.get("day")) != day:
                continue
            if not _entry_passed(e):
                continue          # 本来就没判通过，不用改
            try:
                sc = float(e.get("score"))
            except (TypeError, ValueError):
                continue
            p = _report_file(cfg, e)
            if p is None:
                nofile += 1
                if not force:
                    continue      # 报告不在了又没 --force：不敢凭分数翻
                cands.append((name, e, "报告不在本机，按 --force 改判"))
            else:
                try:
                    v = report_verdict(p.read_text(encoding="utf-8"))
                except OSError:
                    nofile += 1
                    continue
                if verdict_passes(v):
                    skipped.append(f"{e.get('ts')} {sc:g} 分 · 报告确实写「直接通过」，不改")
                    continue
                why = _VERDICT_NAMES.get(v.get("verdict"), "未写明最终结论")
                if v.get("allow_blocked"):
                    why += "／写「不允许进入下一关」"
                cands.append((name, e, f"报告结论「{why}」"))
            if len(cands) >= limit:
                capped = True
                break
        if capped:
            break

    if not cands:
        msg = "没有需要改判的记录。"
        if skipped:
            msg += "\n  报告结论确为「直接通过」的（不改）：\n    " + "\n    ".join(skipped[:8])
        if nofile:
            msg += (f"\n  另有 {nofile} 条报告不在本机（可能在别的电脑上），没法核对结论，"
                    "已跳过；确认要按分数改判请加 --force。")
        return False, msg

    rows_txt = [f"  · {e.get('day')} {e.get('line')}·"
                f"{gate_name_of(e.get('line'), e.get('gate'))} "
                f"{float(e.get('score')):g} 分 · {e.get('report')} · {why}"
                for _, e, why in cands]
    if not apply:
        tail = f"\n【预演】以上 {len(cands)} 条会改判为不作数（只打 void 标记，记录不删）。去掉 --dry-run 执行。"
        if skipped:
            tail += f"\n  另有 {len(skipped)} 条报告确实写「直接通过」，不动。"
        if nofile:
            tail += f"\n  {nofile} 条报告不在本机，已跳过。"
        return True, f"待改判 {len(cands)} 条：\n" + "\n".join(rows_txt) + tail

    local = _ledger_local()
    local_rows = {}
    for rows in (local.get("projects") or {}).values():
        for le in rows or []:
            local_rows.setdefault(_gate_key(le), []).append(le)
    note = "口径纠正：" + (reason or "评分达标但报告结论不放行")
    stamp = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    n_local = n_remote = 0
    for name, e, why in cands:
        hits = [le for le in local_rows.get(_gate_key(e), []) if not le.get("void")]
        if hits:
            for le in hits:
                le["void"] = True
                le["void_reason"] = note
                le["void_at"] = stamp
            n_local += 1
            continue
        # 本机没有这条（别的电脑审的）：远端追加一条作废行，合并时把原行划掉
        if gate_remote_append(name, {
            "line": e.get("line"), "gate": e.get("gate"), "day": e.get("day"),
            "ts": e.get("ts"), "score": e.get("score"), "recheck": e.get("recheck"),
            "report": e.get("report"), "file": e.get("file"), "void": True,
        }, cfg=cfg):
            n_remote += 1
    if n_local:
        ledger_save(local)
    gate_audit_log(cfg, "reopen",
                   f"{len(cands)} 条（本机 {n_local} / 远端 {n_remote}）· {reason} · "
                   + "；".join(f"{e.get('day')}/{e.get('gate')}/{e.get('score')}" for _, e, _ in cands[:20]))
    tail = f"\n  记录保留在账本里（void 标记 + 理由 + 时间），可查可追溯；审计写 logs/gate-audit.log。"
    if skipped:
        tail += f"\n  另有 {len(skipped)} 条报告确实写「直接通过」，未动。"
    if nofile:
        tail += f"\n  {nofile} 条报告不在本机，已跳过。"
    if capped:
        tail += f"\n  已到单次上限 {limit} 条，请再跑一次处理剩余。"
    return True, (f"已改判 {len(cands)} 条（本机 {n_local} / 远端 {n_remote}）：\n"
                  + "\n".join(rows_txt) + tail)


def gate_void(project, line, gate, day=None, reason=""):
    """把当天最近一次已出分的记录作废（不删，打 void 标记）。

    只作用于「今天最近一条」：误操作总是刚发生的，作废历史记录等于改成绩。
    每关每天最多一次，超出直接拒绝——这是额度规则，不是善意建议。
    """
    day = day or datetime.now().strftime("%Y-%m-%d")
    # 判断用合并视图（别的机器昨天作废过，这里也要算进去），写入只碰本地原文
    data = ledger_load()
    st = gate_state(data, project, line, gate, day)
    if st["passed"]:
        return False, (f"该关卡今天已经通过（{GATE_PASS} 分以上），作废没有意义，"
                       "也不会把已通过的关卡退回未通过。")
    # 先看作废额度再找记录：否则第二次会错报成「今天没有可作废的记录」，
    # 让人以为作废没生效、反复重试。
    if st["voids"] >= VOID_PER_DAY:
        return False, (f"今天已经作废过 {st['voids']} 次，本关每天只能作废 {VOID_PER_DAY} 次。\n"
                       "  再误操作请把情况说明发给发布方，由人工核对账本处理；"
                       "不要靠改文件名重来——那是绕过规则，账本会记下来。")
    if not st["today"]:
        return False, f"今天没有可作废的记录（{gate_name_of(line, gate)} · {day}）。"

    # 找当天最近一条未作废的已出分记录
    local = _ledger_local()
    target = None
    for k, rows in (local.get("projects") or {}).items():
        if not _gate_project_match(k, project, gate=gate):
            continue
        for e in rows or []:
            if (e.get("day") == day and e.get("gate") == gate
                    and _norm_line(e.get("line")) == _norm_line(line)
                    and e.get("score") is not None and not e.get("void")):
                if target is None or str(e.get("ts")) >= str(target.get("ts")):
                    target = e
    if target is not None:
        # 本机有这份记录：本地就地打标
        target["void"] = True
        target["void_reason"] = reason or "操作失误"
        target["void_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
        ledger_save(local)
    else:
        # 本机账本里没有：这份是别的电脑审的。远端追加一条作废行即可，
        # 合并时会把它对应的那次剔掉，不需要改原来那条。
        cands = [e for e in st["today"]
                 if e.get("gate") == gate
                 and _norm_line(e.get("line")) == _norm_line(line)]
        if not cands:
            return False, ("没找到可作废的记录，账本可能已被其他进程改动，"
                           "请重跑 gate status 核对。")
        cands.sort(key=lambda e: str(e.get("ts") or ""))
        target = dict(cands[-1])
    gate_remote_append(project, {
        "line": target.get("line"), "gate": target.get("gate"),
        "day": target.get("day"), "ts": target.get("ts"),
        "score": target.get("score"), "recheck": target.get("recheck"),
        "report": target.get("report"), "file": target.get("file"),
        "void": True,
    })
    return True, (f"已作废 {target.get('ts')} 那次（{target.get('score') if target.get('score') is not None else '未出分'} 分"
                  f" · 报告 {target.get('report')}）。\n"
                  f"  本次不计入当天机会，机会已还给使用者；记录保留在账本里可查。")


