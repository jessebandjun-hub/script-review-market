# -*- coding: utf-8 -*-
"""本地网关控制、SSE 流式消费、企微推送与探活（由 review.py 门面协调）。"""

import http.client
import json
import os
import re
import shutil
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_DIR = HERE.parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

import flows as flows_mod  # noqa: E402
import netutil  # noqa: E402

# 上游吐到一半停住时，已收到的正文够长就先按报告交给结构校验（v2.4.0）。
# 2026-11-16 一姝二卡：网关 60 秒没等到新数据就掐断，已生成 5,739 字；
# 同一份提示词重跑，模型又停在差不多的地方——重试救不了「规律性停顿」。
# 一句话的碎片当然不能用（那才是真残稿），所以设一道下限：短于这个字数照旧报废。
_PARTIAL_ADOPT_MIN = 1500


# ---------------------------------------------------------------- 网关

# 代理策略统一交给 netutil：本机直连、外部按「配置 > 环境变量 > 系统代理」。
# 使用者电脑上装 Clash / 公司代理是常态，写死任何一边都会在另一台机器上炸。
def _open(req, timeout):
    """带代理策略的打开。本机地址强制直连，外部地址跟随系统代理。

    曾踩过的坑：系统代理把 127.0.0.1:8081 也接走，网关活着却报 502；
    反过来只写死直连，切到官方 api.openai.com 时又会因为不走代理而超时。
    """
    return netutil.open_url(req, timeout=timeout)


_GW_CAPS_CACHE = {}     # url -> (caps 集合, 取到时间)


def gateway_caps(cfg, force=False):
    """问网关支持哪些能力（/healthz 的 caps）。

    为什么要问而不是看版本号：网关是常驻进程，装完新版本不重启还是旧代码。
    客户端按能力决定走心跳模式还是老的阻塞模式，猜版本号会猜错。
    取不到就当老网关（None），一切按老路走——探测失败不该把审核弄挂。
    """
    url = str((cfg.get("gateway") or {}).get("url") or "").rstrip("/")
    if not url:
        return None
    now = time.time()
    hit = _GW_CAPS_CACHE.get(url)
    if hit and not force and now - hit[1] < 300:
        return hit[0]
    caps = None
    try:
        with _open(urllib.request.Request(url + "/healthz", method="GET"), timeout=3) as resp:
            body = json.loads(resp.read().decode("utf-8"))
        caps = set(body.get("caps") or [])
    except Exception:  # noqa: BLE001
        caps = None
    _GW_CAPS_CACHE[url] = (caps, now)
    return caps


def gateway_alive(cfg, timeout=2.0):
    """重试前先花 2 秒确认网关还在。

    以前是「上一次超时了，再原样等一次 15 分钟」。网关进程要是已经没了
    （崩了、被卸载、端口被占），再等多久都不会有结果，只能白耗时间。
    """
    url = str((cfg.get("gateway") or {}).get("url") or "").rstrip("/")
    if not url:
        return False
    try:
        with _open(urllib.request.Request(url + "/healthz", method="GET"), timeout=timeout) as resp:
            return 200 <= int(getattr(resp, "status", 200)) < 300
    except Exception:  # noqa: BLE001
        return False


def save_partial(cfg, payload, text, reason=""):
    """把上游写到一半的正文落盘，返回路径。

    吐了八千字才断的时候，这八千字比一片空白有用得多：至少知道它走到哪、
    哪几段已经写完。文件名带 _partial-，既不会被账本当成正式成绩，
    也不会被复查当基线捡走。
    """
    text = (text or "").strip()
    if not text:
        return None
    try:
        reports = cfg["_workspace"] / "reports"
        reports.mkdir(parents=True, exist_ok=True)
        stem = str(payload.get("flow") or "review")
        rid = str(payload.get("request_id") or "")[:8]
        out = reports / (f"_partial-{stem}-{datetime.now():%Y%m%d-%H%M%S}"
                         f"{'-' + rid if rid else ''}.md")
        head = (f"<!-- 上游生成中断{('：' + reason) if reason else ''}，"
                f"以下是已收到的部分，共 {len(text)} 字，不是完整报告 -->\n\n")
        out.write_text(head + text, encoding="utf-8")
        return out
    except Exception:  # noqa: BLE001
        return None


class _SseInterruptedError(RuntimeError):
    """网关 SSE 事件流提前结束（未收到完整结果帧）：可由 call_gateway 自动重试。"""


def _consume_sse(cfg, resp, payload, started):
    """读网关发来的事件流：心跳打进度，最后一帧才是结果。

    返回结构与普通 JSON 那条路完全一致，调用方不用关心走的是哪条。
    心跳不只是给人看的——它同时证明「连接还是活的」，这也是这次改造
    能把超时判据从「总时长」换成「多久没数据」的原因。
    """
    beats = 0
    chars = 0
    note = ""
    last_beat = 0.0
    result = None
    err = None
    for raw in resp:
        line = raw.decode("utf-8", "ignore").rstrip("\r\n")
        if not line:
            continue
        if line.startswith(":"):
            beats += 1
            try:
                info = json.loads(line[1:].strip())
            except json.JSONDecodeError:
                continue
            if info.get("chars"):
                chars = int(info["chars"])
            note = str(info.get("note") or note or "")
            now = time.time()
            # 第一条必打（证明网关受理了），之后每 30 秒一条，免得刷屏
            if beats == 1 or now - last_beat >= 30:
                last_beat = now
                bits = [f"已等 {(now - started) / 60:.1f} 分"]
                if chars:
                    bits.append(f"已生成 {chars} 字")
                if note:
                    bits.append(note)
                say("[网关] " + " · ".join(bits))
        elif line.startswith("event:"):
            if line.split(":", 1)[1].strip() == "error":
                err = ""
        elif line.startswith("data:"):
            data = line[5:].strip()
            if data == "[DONE]":
                break
            try:
                obj = json.loads(data)
            except json.JSONDecodeError:
                continue
            if isinstance(obj, dict) and "error" in obj:
                err = obj
            else:
                result = obj
    if err is not None:
        obj = err if isinstance(err, dict) else {}
        msg = obj.get("error") or "网关返回错误"
        phase = str(obj.get("phase") or "")
        partial = str(obj.get("partial") or "")
        label = {"connect": "连不上上游", "first_token": "上游迟迟不吐字",
                 "streaming": "生成中途断了", "total": "总时长超限"}.get(phase, "")
        # v2.4.0：吐了大半才停住的，不要直接判死。
        # 前端生成报告是「一条很长的流」，上游限流/换机器时段性停顿是常态；
        # 重跑一遍往往停在同一处（一姝 11-16 二卡连试两次都停在 5,500 字上下），
        # 重试救不了这种规律性停顿。所以只要收到的正文够长，就先把它当报告
        # 往后面走：结构齐全就照常出结果，缺章节会命中 struct_bad 自动重生成
        # 一次——判断交给已有的结构校验，别让「上游没发结束符」变成「这份作废」。
        if phase == "streaming" and len(partial.strip()) >= _PARTIAL_ADOPT_MIN:
            saved = save_partial(cfg, payload, partial, reason=phase)
            say(f"[网关] 上游在生成中途停住了（{msg}），已收到 {len(partial.strip())} 字"
                + (f"；残稿已留存：{saved}" if saved else "")
                + "。先做结构校验，结果不完整时不自动重发。")
            return {"text": partial, "usage": obj.get("usage") or {},
                    "partial_adopted": True, "partial_reason": msg}
        saved = save_partial(cfg, payload, partial, reason=phase or "error")
        if saved:
            say(f"[网关] 已生成的部分已留存：{saved}")
        prefix = f"{label}：" if (label and not msg.startswith(label)) else ""
        full_err = f"{prefix}{msg}"
        if re.search(
            r"返回\s*(?:429|500|502|503|504)\b|overloaded|temporarily unavailable|bad gateway|service unavailable|gateway timeout",
            full_err,
            re.I,
        ):
            raise _SseInterruptedError(full_err)
        raise RuntimeError(full_err)
    if result is None:
        raise _SseInterruptedError("网关没有返回结果（事件流提前结束，可能是网关进程退出了）")
    return result


def call_gateway(cfg, payload):
    gw = cfg["gateway"]
    url = str(gw.get("url", "")).rstrip("/")
    if not url:
        die("config.gateway.url 未配置")
    # 旧网关会拒绝此路径，避免忽略新字段后意外转发。
    endpoint = url + ("/v1/review/cached" if payload.get("cache_only") else "/v1/review")
    token = os.environ.get("SCRIPT_REVIEW_TOKEN") or gw.get("token") or ""
    # 网关能发心跳就用「多久没数据」判超时（180 秒），否则只能按总时长判（900 秒）。
    # 这两个数量级的差别，就是「慢 3 倍也被误杀」和「慢 10 倍照样跑完」的差别。
    caps = gateway_caps(cfg)
    if payload.get("require_local_tasks") and "local_tasks" not in (caps or ()):
        die("无法确认网关支持本机预算，已暂停提交。请先检查网关并执行 gateway restart。")
    use_sse = "sse" in (caps or ())
    timeout = float(gw.get("stall_timeout" if use_sse else "timeout",
                           180 if use_sse else 900))
    retries = int(gw.get("retries", 3))
    if payload.get("mode") == "prompt":
        # 心跳仍可及时发现本地网关退出。老网关必须等完整响应。
        timeout = max(timeout, 180 if use_sse else 1860)
        retries = 1
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    if use_sse:
        headers["Accept"] = "text/event-stream"
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")

    last = None
    for attempt in range(retries):
        if attempt and not gateway_alive(cfg):
            # 上一次已经超时/断连，先确认网关还活着再决定要不要再等一轮
            die(f"网关已不可达（{url}），不再重试。\n"
                "  执行 python3 review.py gateway restart 后再跑；"
                "若反复起不来，看 "
                f"{SKILL_DIR / 'gateway' / 'gateway.log'}")
        started = time.time()
        req = urllib.request.Request(endpoint, data=body, headers=headers, method="POST")
        try:
            with _open(req, timeout) as resp:
                ctype = (resp.headers.get("Content-Type") or "").lower()
                if "event-stream" in ctype:
                    return _consume_sse(cfg, resp, payload, started)
                # 网关没走事件流（老进程，或者它判断这次没必）：照旧整体读
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            last = e
            detail = e.read().decode("utf-8", "ignore")[:300]
            if e.code in (429, 500, 502, 503, 504) and attempt < retries - 1:
                time.sleep(2 ** attempt)
                continue
            die(f"网关返回 {e.code}：{detail}。请先核实本次任务和扣费，避免重复提交。")
        except (urllib.error.URLError, TimeoutError, ConnectionError,
                http.client.HTTPException, _SseInterruptedError) as e:
            # 连接被中途掐断（RemoteDisconnected / IncompleteRead / RST / SSE 提前结束）跟超时
            # 是一类问题：都不是使用者配错了，重试就可能好。以前只捕 URLError
            # 和 TimeoutError，这几类直接冒出去打一整屏 traceback。
            last = e
            waited = time.time() - started
            if attempt < retries - 1:
                tip = ("一直是这个状态" if isinstance(e, TimeoutError)
                       else "事件流提前结束" if isinstance(e, _SseInterruptedError)
                       else type(e).__name__)
                say(f"[网关] 第 {attempt + 1} 次失败（已等 {waited:.0f} 秒，{tip}），"
                    f"第 {attempt + 2} 次重试…")
                time.sleep(2 ** attempt)
                continue
            if isinstance(e, _SseInterruptedError):
                raise
            if isinstance(e, TimeoutError) and use_sse:
                die(f"网关 {waited:.0f} 秒没有心跳，任务结果未知，可能已计费。请核对结果，勿直接重发。")
            die(f"网关连接中断（{endpoint}）：{type(e).__name__}: {e}\n"
                "  任务结果未知，可能已计费。请核对结果，勿直接重发。\n"
                "  连续失败请查网关日志："
                f"{SKILL_DIR / 'gateway' / 'gateway.log'}")
    die(f"网关调用失败：{last}")


def drop_gateway_cache(cfg, key, reason=""):
    """让网关删掉这条缓存，返回是否删掉。

    机器校验判出「这份报告结构不合格」后必须删：不删的话同一份材料原样重跑
    会秒命中同一份坏结果，使用者看到的是「重跑还是错的」，只能手工清缓存
    （风度 11-05 国内三卡复查 88≠84 分实测就是这么卡住的）。

    失败不抛：网关可能是还没重启的旧进程（没有 /cache/drop）。
    """
    gw = cfg["gateway"]
    url = str(gw.get("url", "")).rstrip("/")
    if not url or not key:
        return False
    token = os.environ.get("SCRIPT_REVIEW_TOKEN") or gw.get("token") or ""
    headers = {"Content-Type": "application/json"}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    body = json.dumps({"key": key, "reason": str(reason or "")[:120]},
                      ensure_ascii=False).encode("utf-8")
    try:
        req = urllib.request.Request(url + "/cache/drop", data=body,
                                     headers=headers, method="POST")
        with _open(req, 15) as resp:
            return bool(json.loads(resp.read().decode("utf-8")).get("dropped"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError,
            ConnectionError, http.client.HTTPException, ValueError, OSError):
        return False


def health(cfg):
    gw = cfg["gateway"]
    url = str(gw.get("url", "")).rstrip("/")
    if not url:
        die("config.gateway.url 未配置")
    try:
        with _open(url + "/healthz", timeout=5) as resp:
            return resp.status, resp.read().decode("utf-8", "ignore")
    except Exception as e:  # noqa: BLE001
        return None, str(e)


def wecom_hook(cfg):
    """推送地址与来源。策略包下发优先（使用者零配置），其次 config.yaml，最后 .env。"""
    p = cfg["_workspace"] / "wecom.json"
    if p.is_file():
        try:
            h = (json.loads(p.read_text(encoding="utf-8")).get("webhook") or "").strip()
            if h:
                return h, "策略包下发"
        except (OSError, json.JSONDecodeError):
            pass
    h = (cfg["wecom"].get("webhook") or "").strip()
    if h:
        return h, "config.yaml"
    h = (os.environ.get("SCRIPT_REVIEW_WECOM") or "").strip()
    if h:
        return h, ".env"
    return "", "未配置"


def _wecom_post(hook, payload):
    req = urllib.request.Request(
        hook, data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"}, method="POST")
    # 企业微信是国内域名：强制直连。否则 .env 里给 OpenAI 配的 https_proxy
    # 会把这个请求也绕进代理，代理一挂推送就全失败（跟 webhook 对不对无关）
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=15) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _wecom_outbox(cfg):
    return cfg["_workspace"] / "wecom_outbox"


def _stash_wecom(cfg, payload):
    """推送彻底失败时把消息存进待发箱，等下次审核/补报时自动补发。"""
    try:
        d = _wecom_outbox(cfg)
        d.mkdir(parents=True, exist_ok=True)
        (d / (datetime.now().strftime("%Y%m%d-%H%M%S") + ".json")
         ).write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return True
    except OSError:
        return False


def flush_wecom_outbox(cfg):
    """补发之前没推出去的群消息：成功一条删一条，连续失败就停（多半断网或限频）。"""
    d = _wecom_outbox(cfg)
    if not d.is_dir():
        return 0, 0
    hook, _ = wecom_hook(cfg)
    if not hook:
        return 0, 0
    ok = bad = 0
    for f in sorted(d.glob("*.json")):
        try:
            payload = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            f.unlink(missing_ok=True)
            continue
        try:
            if _wecom_post(hook, payload).get("errcode", 0) == 0:
                f.unlink(missing_ok=True)
                ok += 1
                continue
        except Exception:  # noqa: BLE001
            pass
        bad += 1
        if bad >= 3:
            break
    return ok, bad


def push_wecom(cfg, content, at_all=False):
    content = scrub_external(content)
    hook, src = wecom_hook(cfg)
    if not hook:
        return False, f"未配置 webhook（来源：{src}）"
    payload = {"msgtype": "markdown", "markdown": {"content": content[:3800]}}
    if at_all and cfg["wecom"].get("at_all_on_blocker", True):
        payload["markdown"]["content"] += "\n<@all>"
    # 重试节奏：网络错误 2s 退避；45009 是群机器人限频（20 条/分钟），
    # 多人扎堆审核会撞上，等 20s 再试。其他 errcode（key 错、内容违规）重试无用。
    last = ""
    for wait in (0, 2, 20):
        if wait:
            time.sleep(wait)
        try:
            body = _wecom_post(hook, payload)
            if body.get("errcode", 0) == 0:
                # 把来源一起回出去：同一台机器上「策略包下发 / config.yaml / .env」
                # 三处都可能有地址，策略包优先。实测有人改 config.yaml 没生效，
                # 因为他机器上早就有一份策略包下发的 wecom.json——推送去了别处，
                # 群里显示成功，他主编那边一条都没收到（12641 就是这么投诉的）。
                return True, f"webhook 来源：{src}"
            last = f"企业微信返回 {body}"
            if body.get("errcode") == 93000:
                last = ("企业微信拒绝了这个 webhook（errcode 93000 invalid webhook url）："
                        f"地址是「{src}」给的。群机器人多半已被移出群或被停用，"
                        "需要在该群重新添加机器人，把新地址填到对应位置"
                        "（策略包下发的优先于 config.yaml 与 .env）")
                break
            if body.get("errcode") != 45009:
                break
        except Exception as e:  # noqa: BLE001
            last = str(e)
    if _stash_wecom(cfg, payload):
        last += "（已存待发箱，下次审核自动补发）"
    # 群消息彻底推不出去 = 使用者会漏消息，这本身就是要上报的使用问题
    try:
        report_issue(cfg, "推送失败", f"企业微信消息没推出去：{last}",
                     output="\n".join(_SESSION_LOG[-20:]))
    except Exception:  # noqa: BLE001
        pass
    return False, last


def ensure_gateway_or_die(cfg):
    ok, msg = ensure_gateway(cfg)
    if not ok:
        die(msg)


def wecom_should_at_all(score, line, mock=False):
    """该不该在群里 @ 全员。

    规则：没出分、或没过线就 @——这是给发布方看的「这条没过」的信号。
    但演练（--mock）永远不 @：它固定产出 0 分，必然落进「未过线」，于是每次
    链路自检都会 @ 全组一次，而那条消息里的 0 分还是假的。单独抽出来是为了
    能直接断言这个判断，别让它再被顺手改回去。
    """
    if mock:
        return False
    return score is None or score < line


def wecom_summary(flow, filename, score, verdict, report_path, missing,
                  tester="", stats=None, key="", db_note="", report_note=""):
    """企业微信推送正文（markdown）。

    群里只看六件事：谁测的、测的哪份、走的哪个流程、用的哪套审核词、技能包版本、多少分。
    群消息对所有成员可见。仅展示审核信息，管理统计留在本机和资料库。
    企业微信 markdown 不支持表格，只能一行一项。
    「版本」是签名策略包的当前版本（agent_version），方便群里一眼看出该机器是不是最新版；
    「审核词」写审核词文件名 + 版本，国产/海外两套标准不会混。
    """
    stats = stats or {}
    line = flows_mod.pass_score(flow)
    no = flow_no(key)
    head = f"## 剧本审核 · {flow['name']}"
    if stats.get("mode") == "mock":
        # 演练消息（只有 --push-mock 才会真发）一眼能认出不是成绩
        head += "（演练 · 非真实成绩）"
    rows = [
        head,
        f"**测试人**：{tester or current_user()}",
        f"**剧本**：{filename}",
        f"**流程**：{'第 %d 项 · ' % no if no else ''}{flow['name']}",
        f"**版本**：v{agent_version()}",
        f"**审核词**：{flow.get('rubric', '?')} v{flow.get('rubric_ver', '?')}",
    ]
    # 得分单独一行，颜色随是否达标变：达标绿、未达标橙红，群里扫一眼就知道
    if stats.get("mode") == "mock":
        # 演练固定写 0 分，直接显示 0 会被当成「有人审挂了」
        rows.append("**得分**：<font color=\"comment\">演练</font>（模拟模式，未实际审核）")
    elif score is None:
        rows.append(f"**得分**：<font color=\"comment\">未评分</font>（报告未给出数字总分）")
    else:
        color = "info" if score >= line else "warning"
        rows.append(f"**得分**：<font color=\"{color}\">{score}</font> / 100"
                    f"　通过线 {line}")
    rows.append(f"**结论**：{verdict or ('通过' if (score is not None and score >= line) else '见报告')}")
    if stats.get("recheck"):
        prev_s = stats.get("prev_score")
        if score is not None and isinstance(prev_s, (int, float)):
            rows.append(f"**复查**：上次 {prev_s:g} → 本次 {score:g}"
                        f"（{score - prev_s:+g}）")
        else:
            rows.append("**复查**：本轮为改稿核对")
        cnt = stats.get("recheck_count") or {}
        if cnt.get("n"):
            rows.append(
                f"**上轮问题**：{cnt['n']} 条 → 已修复 {cnt.get('fixed', '?')}"
                f"／部分修复 {cnt.get('partial', '?')}"
                f"／未修改 {cnt.get('unfixed', '?')}"
                f"／无法核实 {cnt.get('unknown', '?')}")
        elif cnt.get("missing"):
            # 补发时拿不到那组数（老记录没存、报告也不在本机）。写「拿不到」而不是
            # 干脆不写：这一行在群里是「他这轮闭了几条」的唯一摘要，静默消失会被
            # 读成「他没核对过」或「他改过消息」，得让人一眼看出是消息重建造成的。
            rows.append("**上轮问题**：补发时拿不到核对数"
                        "（老记录里没存，报告也不在本机）"
                        "——明细看报告底部「复查机器校验」")

    bits = []
    if stats.get("chars"):
        bits.append(f"{stats['chars']:,} 字")
    if stats.get("episodes"):
        bits.append(f"{stats['episodes']} 集")
    if stats.get("cached"):
        stamp = str(stats.get("cache_ts") or "")[5:16].replace("T", " ")
        bits.append("复用" + (f" {stamp} " if stamp else "历史") + "报告")
    if stats.get("elapsed"):
        bits.append(f"{stats['elapsed']:.0f}s")
    if bits:
        rows.append("**规模**：" + " · ".join(bits))

    if missing:
        rows.append(f"> 未提供 {'、'.join(missing)}，相关核对项按「无法核实」处理")
    if report_path:
        rows.append(f"> 报告：{report_path.name}（本机同名 .html 双击即看、.docx 为 Word 版）")
    else:
        rows.append("> 报告：未落盘")
    # 资料库报告页只对「剧本审核记录」空间成员开放，链接一转给外部人就被平台
    # 按 11510 显示成「文档已删除」。这句必须跟着推送走，不然群里天天问"文件呢"。
    rows.append("> 外发：资料库里那条报告链接仅空间成员可打开（外部人看到「已删除」），"
                "要外发请用本机 .docx / .html 或让对方在资料库点「分享」")
    if db_note:
        # 群里那句「已推送」只证明 webhook 通了，跟记录有没有落账是两件事。
        # 不在这写清楚，使用者看到推送就以为交上了，管理者回头翻表却查无此人。
        rows.append(f"**⚠ 记录未落账**：{db_note}。本次成绩没写进资料库，"
                    "请在该机器执行 `records push` 补报")
    if report_note:
        # 与上面那条不同：成绩已经进表了，缺的是报告文件。两种缺法都得说清楚，
        # 不然「资料库里点开没有报告」只能靠人翻文件夹才发现。
        rows.append(f"**⚠ 报告未上传**：{report_note}。本次成绩已进资料库，"
                    "报告文件还在本机，已排进待补队列——下一轮会自动重传，"
                    "要立刻补就执行 `records push`")
    return scrub_external("\n".join(rows))


def ensure_gateway(cfg, wait=20.0, quiet=False):
    """网关没起就自己拉起来，返回 (ok, message)。避免使用者每次手动启服务。"""
    status, body = health(cfg)
    if status:
        try:
            info = json.loads(body)
        except (json.JSONDecodeError, TypeError):
            info = {}
        if info.get("api_key") is False:
            _ke = "OPENAI_API_KEY"
            try:
                _pv, _ps = provider_spec(cfg)
                _ke = _ps.get("key_env") or _ke
            except Exception:  # noqa: BLE001
                pass
            return False, (f"网关已启动，但缺少 {_ke}。\n"
                           f"  请把 Key 写进 {Path.home() / '.script-review' / '.env'}（格式：{_ke}=...）后重试。")
        # 网关是常驻进程：代码更新了，跑着的还是老进程。老进程不会回报缓存生成
        # 时间，报告头只能写「时间未知」。这里换一次——只换一次（递归时 quiet=True），
        # 避免万一新进程起不来时反复重启。
        caps = set(info.get("caps") or [])
        required = {"temperature", "cache_drop", "provider_switch", "local_tasks"}
        if not required.issubset(caps):
            if quiet:
                return False, "旧版网关仍在运行。请重新启动审核服务后重试。"
            found, msg = stop_gateway()
            _GW_CAPS_CACHE.clear()
            say(f"[网关] 检测到旧版网关进程（{msg}），重启一次以加载新代码")
            time.sleep(0.5)
            return ensure_gateway(cfg, wait=wait, quiet=True)
        return True, "网关已在运行"

    server = SKILL_DIR / "gateway" / "server.py"
    if not server.is_file():
        return False, f"网关脚本缺失：{server}"

    log = SKILL_DIR / "gateway" / "gateway.log"
    # 让网关活得比当前命令久。POSIX 用 start_new_session；Windows 上这个参数
    # 会被静默忽略（不报错，但也不生效），必须改用 creationflags，否则父进程
    # 一退出子进程可能被一起收走，表现为「刚启动就说网关未运行」。
    spawn = {}
    if sys.platform == "win32":
        flags = (getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
                 | getattr(subprocess, "DETACHED_PROCESS", 0))
        if flags:
            spawn["creationflags"] = flags
    else:
        spawn["start_new_session"] = True
    try:
        with open(log, "ab") as lf:
            subprocess.Popen(
                [sys.executable, str(server)],
                cwd=str(server.parent),
                stdout=lf, stderr=lf, stdin=subprocess.DEVNULL,
                **spawn,
            )
    except OSError as e:
        return False, f"网关启动失败：{e}"

    if not quiet:
        say(f"[网关] 未运行，已在后台启动（日志 {log}）")
    deadline = time.time() + wait
    while time.time() < deadline:
        time.sleep(0.4)
        status, body = health(cfg)
        if status:
            try:
                info = json.loads(body)
            except (json.JSONDecodeError, TypeError):
                info = {}
            if info.get("api_key") is False:
                _ke = "OPENAI_API_KEY"
                try:
                    _pv, _ps = provider_spec(cfg)
                    _ke = _ps.get("key_env") or _ke
                except Exception:  # noqa: BLE001
                    pass
                return False, (f"网关已启动，但缺少 {_ke}。\n"
                               f"  请把 Key 写进 {Path.home() / '.script-review' / '.env'}（格式：{_ke}=...）后重试。")
            if not {"temperature", "cache_drop", "provider_switch", "local_tasks"}.issubset(info.get("caps") or []):
                continue
            return True, "网关已自动启动"
    return False, f"网关启动超时（{wait:.0f}s），请查看 {log}"


def port_open(host, port, timeout=1.0):
    import socket
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


def pid_alive(pid):
    """进程是否还活着。

    **不能用 os.kill(pid, 0) 判断**：POSIX 上 sig=0 只是探活，但 Windows 的
    os.kill 对除 CTRL_C/CTRL_BREAK 外的信号一律走 TerminateProcess——等于
    「查一下还在不在」就把网关杀了。Windows 改用 OpenProcess + CloseHandle。
    """
    if not pid or pid <= 0:
        return False
    if os.name == "nt":
        try:
            import ctypes
            from ctypes import wintypes
            SYNCHRONIZE = 0x00100000
            kernel = ctypes.WinDLL("kernel32", use_last_error=True)
            kernel.OpenProcess.restype = wintypes.HANDLE
            handle = kernel.OpenProcess(SYNCHRONIZE, False, int(pid))
            if not handle:
                return False
            try:
                # 已退出的进程可能仍有其他句柄，OpenProcess 成功不足以判活。
                kernel.WaitForSingleObject.argtypes = (wintypes.HANDLE, wintypes.DWORD)
                return kernel.WaitForSingleObject(handle, 0) == 258  # WAIT_TIMEOUT
            finally:
                kernel.CloseHandle(ctypes.c_void_p(handle))
        except Exception:  # noqa: BLE001
            return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _pid_cmdline(pid):
    """尽量取到某个 PID 的命令行，用来确认「这个号还是我们的网关」。取不到返回空串。

    PID 会被系统复用：旧 gateway.pid 里的号如果正好被别的进程占用，
    照号去 kill 就是杀掉一个无关程序。先看一眼命令行再动手。
    """
    try:
        if sys.platform == "win32":
            ps = shutil.which("powershell") or shutil.which("pwsh") or "powershell"
            cmd = [ps, "-NoProfile", "-Command",
                   f"(Get-CimInstance Win32_Process -Filter 'ProcessId={int(pid)}').CommandLine"]
        else:
            cmd = ["ps", "-p", str(int(pid)), "-o", "command="]
        out = subprocess.run(cmd, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=10).stdout
        return (out or "").strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def gateway_pids():
    """在跑的网关进程号。优先读 PID 文件，读不到再按命令行扫。

    Windows 上没有 pgrep，用 PowerShell 的 CIM 查询；老版本网关不写 PID 文件，
    所以这条兜底路径不能省 —— 升级后第一次重启正好会走到它。
    """
    pid_file = SKILL_DIR / "gateway" / "gateway.pid"
    try:
        pid = int((pid_file.read_text(encoding="utf-8") or "").strip() or 0)
    except (OSError, ValueError):
        pid = 0
    if pid_alive(pid):
        line = _pid_cmdline(pid)
        # 拿不到命令行时只能信 PID 文件；拿得到就核对一下，别把复用的号当网关
        if not line or "server.py" in line:
            return [pid]
    try:
        if sys.platform == "win32":
            # 有的机器只有 pwsh（PowerShell 7），有的被组策略禁了 powershell.exe，
            # 所以先按可执行文件找一遍，再退到裸名字由系统解析。
            ps = shutil.which("powershell") or shutil.which("pwsh") or "powershell"
            cmd = [ps, "-NoProfile", "-Command",
                   "Get-CimInstance Win32_Process | "
                   "Where-Object { $_.CommandLine -like '*gateway*server.py*' } | "
                   "ForEach-Object { $_.ProcessId }"]
        else:
            cmd = ["pgrep", "-f", "gateway/server.py"]
        # 显式 utf-8 + replace：Windows 默认按 cp936 解码子进程输出，
        # 遇到 PowerShell 的本地化提示会抛 UnicodeDecodeError
        out = subprocess.run(cmd, capture_output=True, text=True,
                             encoding="utf-8", errors="replace", timeout=15).stdout
    except (OSError, subprocess.SubprocessError):
        return []
    pids = []
    for tok in (out or "").split():
        try:
            n = int(tok.strip())
        except ValueError:
            continue
        if n and n != os.getpid() and n not in pids:
            pids.append(n)
    return pids


def stop_gateway():
    """结束网关进程，返回 (找到几个, 说明)。"""
    pids = gateway_pids()
    if not pids:
        # 进程已经没了，但 PID 文件可能还在（上次被 taskkill /F 干掉时留下的）
        _drop_pidfile()
        return 0, "没找到正在运行的网关"
    for pid in pids:
        # 再核一次命令行：PID 文件可能是旧的，号被别的进程占用了
        line = _pid_cmdline(pid)
        if line and "server.py" not in line:
            continue
        try:
            if sys.platform == "win32":
                result = subprocess.run(["taskkill", "/F", "/PID", str(pid)],
                                        capture_output=True, timeout=15)
                if result.returncode and pid_alive(pid):
                    # 仅在能确认命令行仍是原来的网关时使用 Windows 进程终止接口。
                    # taskkill 可能受应用环境限制。
                    current = _pid_cmdline(pid)
                    if line and current == line and re.search(r"gateway[\\/]server\.py", current, re.I):
                        import signal
                        os.kill(pid, signal.SIGTERM)
            else:
                os.kill(pid, 15)     # SIGTERM，让 atexit 清掉 PID 文件
        except (OSError, subprocess.SubprocessError):
            pass
    # taskkill /F 直接终止进程，atexit 不会执行；SIGTERM 默认动作同样是终止。
    # 所以 PID 文件多半留了下来 —— 下次读到一个被系统复用的号，就会误判「网关还在」，
    # 接着报端口被占，实际上根本没进程。这里自己收尾，并等进程真的退掉。
    deadline = time.time() + 6
    while time.time() < deadline and any(pid_alive(p) for p in pids):
        time.sleep(0.2)
    remaining = [pid for pid in pids if pid_alive(pid)]
    stopped = len(pids) - len(remaining)
    if remaining:
        return stopped, f"仍有 {len(remaining)} 个旧网关进程未退出"
    _drop_pidfile()
    return stopped, f"已结束 {stopped} 个网关进程"


def _drop_pidfile():
    try:
        (SKILL_DIR / "gateway" / "gateway.pid").unlink()
    except OSError:
        pass


def gateway_endpoint(cfg):
    u = str((cfg.get("gateway") or {}).get("url") or "http://127.0.0.1:8081")
    p = urllib.parse.urlparse(u)
    return p.hostname or "127.0.0.1", p.port or 8081


def provider_models(prov):
    """该供应商下所有流程实际会用的模型，去重保序。"""
    out = []
    for _k, f in flows_mod.list_all():
        m = flows_mod.model_for(f, prov)
        if m and m not in out:
            out.append(m)
    return out


def _provider_key(spec):
    """按供应商定义的变量名取 Key；DeepSeek 不回退到 OPENAI_API_KEY，避免拿错钱包。"""
    key_env = (spec or {}).get("key_env") or "OPENAI_API_KEY"
    key = os.environ.get(key_env, "") or ""
    if not key and key_env != "DEEPSEEK_API_KEY":
        key = os.environ.get("OPENAI_API_KEY", "") or ""
    return key_env, key


def _write_env_var(name, value, path=None):
    """把 ~/.script-review/.env 里的 KEY=VALUE 就地改写（保留注释、其它行与换行风格）。"""
    p = Path(path) if path else (Path.home() / ".script-review" / ".env")
    raw = p.read_bytes() if p.is_file() else b""
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = raw.decode("gb18030", "replace")
    nl = "\r\n" if "\r\n" in text else "\n"
    pat = re.compile(r"^\s*" + re.escape(name) + r"\s*=")
    out, hit = [], False
    for ln in text.splitlines():
        if pat.match(ln):
            if not hit:
                out.append(f"{name}={value}")
                hit = True
            continue
        out.append(ln)
    if not hit:
        out.append(f"{name}={value}")
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes((nl.join(out) + nl).encode("utf-8"))
    return p


def probe_model(spec, proxy, model, timeout=45):
    """给某个模型发一个最小请求，返回 (是否可用, 说明)。

    不走网关、不记账、不落报告 —— 只回答「接入点通不通、这个 key 认不认、
    这个型号认不认」。切供应商之前用它，比改完配置再等一次三分钟的审核划算。
    """
    base = str(spec.get("base_url") or "").rstrip("/")
    key_env, key = _provider_key(spec)
    if not base:
        return False, "未配置接入点"
    if not key:
        return False, f"{key_env} 未配置"

    def once(field):
        body = {"model": model,
                "messages": [{"role": "user", "content": "ping"}],
                field: 8}
        req = urllib.request.Request(
            f"{base}/chat/completions", data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {key}"})
        chosen = "" if netutil.is_loopback(base) else netutil.normalize(proxy)
        t0 = time.time()
        try:
            with netutil.make_opener(chosen).open(req, timeout=timeout) as r:
                d = json.load(r)
            return True, f"OK {time.time() - t0:.1f}s · {d.get('model') or model}"
        except urllib.error.HTTPError as e:
            detail = e.read()[:400].decode("utf-8", "replace")
            low = detail.lower()
            # 官方新推理模型不认 max_tokens，只认 max_completion_tokens；反过来
            # 有些中转只认老名字。两边都试一次，别让参数名把「能用」判成「不能用」。
            if e.code == 400 and field == "max_completion_tokens" and "max_tokens" in low:
                return once("max_tokens")
            if e.code >= 500 and "<html" in low:
                # nginx/网关层的 5xx 是对方服务挂了，跟本地配置无关。
                # 不分开说，人会去翻 .env 和代理，白折腾半小时。
                return False, f"HTTP {e.code} · 对方服务故障（不是本地配置问题，稍后重试）"
            try:
                msg = str(json.loads(detail)["error"].get("message", ""))[:100]
            except Exception:  # noqa: BLE001
                msg = detail.replace("\n", " ")[:100]
            return False, f"HTTP {e.code} · {msg}"
        except urllib.error.URLError as e:
            return False, f"连不上：{getattr(e, 'reason', e)}"
        except Exception as e:  # noqa: BLE001
            return False, f"{type(e).__name__}: {e}"

    return once("max_completion_tokens")


def cmd_provider(args):
    """看当前走哪家，并在不动配置的前提下预检另一家能不能用。

    存在的理由：换供应商要改 .env 再重启网关，密钥错、代理没开、型号不认这类
    问题，都要等第一条审核跑到一半才暴露，几分钟白等还可能白花钱。这里先用
    一个最小请求把三件事一次问清。
    """
    cfg = load_config(args.config, args.workspace)
    cur, cur_spec = provider_spec(cfg)

    use_want = str(getattr(args, "use", "") or "").strip().lower()
    if use_want:
        if use_want not in PROVIDER_DEFAULTS:
            die(f"未知供应商：{use_want}（可选：{'、'.join(PROVIDER_DEFAULTS)}）")
        env_file = Path.home() / ".script-review" / ".env"
        if not env_file.is_file():
            die(f"未找到 {env_file}，请先把密钥写进 .env（如 {PROVIDER_DEFAULTS[use_want].get('key_env')}=...）")
        _write_env_var("SR_PROVIDER", use_want, env_file)
        os.environ["SR_PROVIDER"] = use_want
        cfg = load_config(args.config, args.workspace)
        cur, cur_spec = provider_spec(cfg)
        key_env, key = _provider_key(cur_spec)
        say(f"[切换] 已写入 SR_PROVIDER={use_want} → {env_file}")
        say(f"[切换] 当前供应商：{cur_spec.get('label') or cur}（{cur}）")
        say(f"  接入点  {cur_spec.get('base_url') or '-'}")
        say(f"  模型    {'、'.join(provider_models(cur)) or '未映射'}")
        if not key:
            say(f"[切换] ❌ {key_env} 未配置：请在 {env_file} 里填 {key_env}=... 后重试")
            return 1
        found, msg = stop_gateway()
        if found:
            say(f"[网关] {msg}")
        ok, msg2 = ensure_gateway(cfg)
        say(f"[网关] {msg2}")
        if ok:
            say(f"[切换] 完成：后续审核走 {cur}（{cur_spec.get('base_url')}）")
        return 0 if ok else 1

    if args.provider:
        want = args.provider.strip().lower()
        if want not in PROVIDER_DEFAULTS:
            die(f"未知供应商：{want}（可选：{'、'.join(PROVIDER_DEFAULTS)}）")
        names = [want]
    elif args.all:
        names = list(PROVIDER_DEFAULTS)
    else:
        names = [cur]

    say(f"当前生效：{cur_spec.get('label') or cur}（{cur}）\n")
    gw_yaml = SKILL_DIR / "gateway" / "gateway.yaml"
    gw_pxy = ""
    if gw_yaml.is_file():
        gw_pxy = str((load_yaml_file(gw_yaml) or {}).get("proxy") or "").strip()

    bad = 0
    for name in names:
        spec = dict(PROVIDER_DEFAULTS[name])
        over = (cfg.get("providers") or {}).get(name)
        if isinstance(over, dict):
            spec.update({k: v for k, v in over.items() if v})
        key_env, key = _provider_key(spec)
        # 供应商自己指定了代理就用它（中转 direct），否则跟全局走。
        # 走全局时必须和网关同一个策略：放权模式下多来源要实测择优 ——
        # 环境变量里的代理和服务器的系统代理经常并存且只有一个通，
        # 按优先级硬取会判出「官方不通」，那正是切换前最不该出现的误判。
        prov_pxy = str(spec.get("proxy") or "").strip()
        pxy, pxy_src = netutil.resolve(prov_pxy or gw_pxy)
        if not prov_pxy and netutil.is_auto(gw_pxy) and len(netutil.candidates()) > 1:
            _base = str(spec.get("base_url") or "").rstrip("/")
            pxy, pxy_src = netutil.choose(_base + "/models", timeout=2.5)
        models = provider_models(name)

        say(f"[{name}] {spec.get('label') or name}" + ("　← 当前" if name == cur else ""))
        say(f"  接入点  {spec.get('base_url') or '-'}")
        say(f"  密钥    {key_env} " + (f"已配置（{len(key)} 位）" if key else "未配置"))
        say(f"  代理    {netutil.mask(pxy) if pxy else '直连'}　来源: {pxy_src}")
        say(f"  模型    {'、'.join(models) if models else '未映射'}")
        if args.probe:
            if not models:
                bad += 1
                say("  探测    ❌ 没有可用型号映射（flows.py 的 SUPPLIER_DEFAULT 缺这一家）")
            for m in models:
                ok, msg = probe_model(spec, pxy, m, timeout=args.timeout)
                if not ok and ("timed out" in msg.lower() or "timeout" in msg.lower()):
                    # terra 冷启动约 38s，超时多半不是配置错，是首发太慢
                    msg += "（terra 冷启动约 38s，可加大 --timeout 再试一次）"
                say(f"  探测    {'✅' if ok else '❌'} {m}  {msg}")
                if not ok:
                    bad += 1
        say("")

    if args.probe:
        if bad:
            say(f"有 {bad} 项不通，先别切 —— 切过去要等审核跑到一半才报错。")
        else:
            say("全部可用。改 ~/.script-review/.env 的 SR_PROVIDER 后执行 "
                "python review.py gateway restart 即生效。")
    elif len(names) == 1 and names[0] != cur:
        say("加 --probe 实测一次（会花极少量 token）；确认可用再改配置。")
    return 0 if not bad else 1


def cmd_gateway(args):
    """查看/重启网关。跨平台 —— 不用记 pkill 和 taskkill 的区别。"""
    cfg = load_config(args.config, args.workspace)
    host, port = gateway_endpoint(cfg)

    if args.action == "status":
        status, body = health(cfg)
        if not status:
            say(f"网关未运行　{cfg['gateway'].get('url')}")
            return 1
        info = {}
        try:
            info = json.loads(body)
        except (json.JSONDecodeError, TypeError):
            pass
        say(f"网关运行中　{cfg['gateway'].get('url')}")
        if show_model():        # 供应商与接入点属底层信息，不对使用者显示
            say(f"  供应商 {info.get('provider_label', '?')} · {info.get('base_url', '?')}")
        _psrc = str(info.get("proxy_source", "?"))
        if not show_model() and _psrc.startswith("供应商"):
            _psrc = "接入配置指定"      # 「供应商 xxx 指定」会带出接入方名字
        say(f"  代理   {info.get('proxy', '?')}　来源 {_psrc}")
        return 0

    found, msg = stop_gateway()
    say(f"[网关] {msg}")
    if found:
        deadline = time.time() + 10
        while port_open(host, port) and time.time() < deadline:
            time.sleep(0.3)
        if port_open(host, port):
            say(f"[网关] 端口 {port} 仍被占用，可能有别的程序")
    ok, msg2 = ensure_gateway(cfg)
    say(f"[网关] {msg2}")
    return 0 if ok else 1


def probe_openai(proxy, base_url="https://api.openai.com/v1"):
    """实际打一次 api.openai.com，401 也算通——说明网络到了，只差 Key。"""
    url = base_url.rstrip("/") + "/models"
    try:
        if proxy:
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        else:
            opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        with opener.open(url, timeout=8) as r:
            return True, f"可达（HTTP {r.status}）"
    except urllib.error.HTTPError as e:
        if e.code in (401, 403):
            return True, f"可达（HTTP {e.code}，仅缺鉴权）"
        return False, f"HTTP {e.code}"
    except Exception as e:  # noqa: BLE001
        return False, str(e)[:70]


def cache_stats(n=30):
    """最近 n 次送审的提示词缓存命中率，数据来自网关审计日志。"""
    log = SKILL_DIR / "gateway" / "gateway-audit.jsonl"
    if not log.is_file():
        return None
    rows = []
    try:
        for raw in log.read_text(encoding="utf-8", errors="ignore").splitlines()[-600:]:
            raw = raw.strip()
            if not raw:
                continue
            try:
                d = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if d.get("event") == "prompt.ok" and int(d.get("prompt_tokens") or 0) > 0:
                rows.append(d)
    except OSError:
        return None
    rows = rows[-n:]
    if not rows:
        return None
    pt = sum(int(r.get("prompt_tokens") or 0) for r in rows)
    ct = sum(int(r.get("cached_tokens") or 0) for r in rows)
    return {"runs": len(rows), "prompt": pt, "cached": ct,
            "rate": (ct / pt * 100.0) if pt else 0.0}


def _check_models_exist(cfg, prov, ids, timeout=8):
    """问供应商要模型清单，返回其中不存在的 ID。

    拿不到清单（中转不提供 /models、网络不通、没配 Key）时返回 None，
    表示「无法判断」而不是「全部不存在」—— 误判会让人去改本来正确的配置。
    """
    ids = [m for m in (ids or []) if m]
    if not ids:
        return None
    try:
        _prov, pspec = provider_spec(cfg)
        base = str(pspec.get("base_url") or "").rstrip("/")
        key_env, key = _provider_key(pspec)
        if not base or not key:
            return None
        # 供应商指定了代理就照它来（中转多为 direct）；没指定就实测挑一个能通的
        _p = pspec.get("proxy")
        pxy = netutil.normalize(_p) if _p else netutil.choose(base + "/models", timeout=4)
        req = urllib.request.Request(base + "/models",
                                     headers={"Authorization": f"Bearer {key}"})
        with netutil.open_url(req, proxy=pxy, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        have = {str(x.get("id")) for x in (data.get("data") or []) if x.get("id")}
        if not have:
            return None
        return [m for m in ids if m not in have]
    except Exception:
        return None


