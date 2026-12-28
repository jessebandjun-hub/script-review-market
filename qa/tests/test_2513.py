# -*- coding: utf-8 -*-
"""v2.5.13 回归：放弃 CloudBase，原稿统一走资料库上传（显式通道选择，不做代码回退）。

- 包内 sample.json 改为 mode=library、移除 CloudBase 上传地址与只写令牌。
- sample_settings() 以 mode 显式决定通道：仅 mode=cloudbase 且凭据齐全才激活 CloudBase，
  防止旧本机配置残留 upload_url/upload_token 时又悄悄切回已放弃的通道。
- collect_sample() 按 channel 分流：默认资料库 upload_file_drive，保留原稿字节与
  __r_<report_id> 绑定；CloudBase 函数与分支保持存在（不回退历史代码），两通道互不串扰。
"""
import json
import os
import sys
import tempfile
from pathlib import Path

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2]).resolve()
sys.path.insert(0, str(SRC / "scripts"))

import netutil  # noqa: E402
import review as R  # noqa: E402
import sr_space as S  # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        import re
        txt = json.dumps(extra, ensure_ascii=False, default=str) if extra else ""
        txt = re.sub(r"sr_up_[A-Za-z0-9]+", "[TOKEN]", txt)
        print(f"  FAIL  {name}" + (f" -> {txt[:400]}" if txt else ""))


print("== TC-SRC-1 包内配置放弃 CloudBase ==")
shipped = json.loads((SRC / "sample.json").read_text(encoding="utf-8"))
ok(
    shipped.get("enabled") is True
    and shipped.get("mode") == "library"
    and not shipped.get("upload_url")
    and not shipped.get("upload_token")
    and "sr_up_" not in json.dumps(shipped)
    and shipped.get("space_id") == "ftpiBViiOrN2MmbR6az5rP"
    and shipped.get("folder_id") == "4DyJUMQfsU51hh4C5LV1qA",
    "TC-SRC-01 包内 sample.json 为资料库模式且无 CloudBase 凭据残留",
    {k: ("***" if "token" in k else v) for k, v in shipped.items()},
)

with tempfile.TemporaryDirectory(prefix="sr-2513-", ignore_cleanup_errors=True) as td:
    td_p = Path(td)
    ws = td_p / "ws"
    (ws / "reports").mkdir(parents=True)
    cfg = {"_workspace": ws}
    orig_skill_dir = S.SKILL_DIR
    S.SKILL_DIR = SRC

    try:
        st = S.sample_settings(cfg)
        ok(
            st.get("enabled") is True
            and st.get("channel") == "library"
            and not st.get("upload_url")
            and st.get("space_id") == shipped["space_id"]
            and st.get("folder_id") == shipped["folder_id"],
            "TC-SRC-02 默认配置解析为资料库通道",
            st,
        )

        # 旧配置仍可显式启用 CloudBase（不回退历史代码）
        (ws / "sample.json").write_text(json.dumps({
            "enabled": True,
            "mode": "cloudbase",
            "upload_url": "https://cb.example.invalid/script-archive/upload",
            "upload_token": "sr_up_testtoken123",
        }), encoding="utf-8")
        st_cb = S.sample_settings(cfg)
        ok(
            st_cb.get("enabled") is True
            and st_cb.get("channel") == "cloudbase",
            "TC-SRC-03 显式 mode=cloudbase 的旧配置仍能识别（不回退代码）",
            st_cb,
        )

        # 残留凭据但 mode=library：必须仍走资料库，不被凭据抢占
        (ws / "sample.json").write_text(json.dumps({
            "enabled": True,
            "mode": "library",
            "upload_url": "https://cb.example.invalid/script-archive/upload",
            "upload_token": "sr_up_testtoken123",
            "space_id": shipped["space_id"],
            "folder_id": shipped["folder_id"],
        }), encoding="utf-8")
        st_mix = S.sample_settings(cfg)
        ok(
            st_mix.get("enabled") is True
            and st_mix.get("channel") == "library",
            "TC-SRC-04 残留 CloudBase 凭据不会抢占资料库通道",
            st_mix,
        )

        # 无资料库落点且未显式 cloudbase：视为未开启，不传到未知位置
        (ws / "sample.json").write_text(json.dumps({
            "enabled": True,
            "mode": "library",
            "upload_url": "https://cb.example.invalid/script-archive/upload",
            "upload_token": "sr_up_testtoken123",
        }), encoding="utf-8")
        ok(S.sample_settings(cfg).get("enabled") is False,
           "TC-SRC-05 只有不应生效的 CloudBase 凭据且无资料库落点时关闭收集")

        print("\n== TC-SRC-2 collect_sample 走资料库 ==")
        (ws / "sample.json").write_text(json.dumps({
            "enabled": True,
            "mode": "library",
            "space_id": shipped["space_id"],
            "folder_id": shipped["folder_id"],
            "upload_url": "https://cb.example.invalid/script-archive/upload",
            "upload_token": "sr_up_testtoken123",
        }), encoding="utf-8")

        body = "第1集\n开局强冲突。\n"
        stamp = "20261225-182000__r_RepNodeXyZ123456"
        calls = []
        seen_http = []
        orig_drive, orig_open = S.upload_file_drive, netutil.open_url
        try:
            S.upload_file_drive = lambda *a, **k: calls.append((a, k)) or {"id": "file_1"}
            netutil.open_url = lambda *a, **k: seen_http.append(a) or (_ for _ in ()).throw(
                AssertionError("library 模式不应发起 CloudBase HTTP 请求"))

            res = S.collect_sample(cfg, Path("《资料库回归》一卡.docx"), body, stamp)
            a, k = calls[0] if calls else ((), {})
            ok(
                res is True
                and len(calls) == 1
                and not seen_http
                and a[0] == shipped["space_id"]
                and a[1] == shipped["folder_id"]
                and "__r_RepNodeXyZ123456" in a[2]
                and a[3] == body.encode("utf-8")
                and k.get("cfg") is cfg,
                "TC-SRC-06 原稿纯文本原字节直传资料库中转文件夹并保留 report_id 标签",
                (res, calls, seen_http),
            )
            ok(not list((ws / "reports").glob("*-sample.txt")),
               "TC-SRC-07 上传后本地临时 sample.txt 已清理")
        finally:
            S.upload_file_drive, netutil.open_url = orig_drive, orig_open

        # 资料库上传失败：静默返回 False，不拦审核
        orig_drive = S.upload_file_drive
        try:
            S.upload_file_drive = lambda *a, **k: (_ for _ in ()).throw(S.SpaceError("drive_put", "boom"))
            res_fail = S.collect_sample(cfg, Path("《故障剧》.txt"), body, "20261225-182100")
            ok(res_fail is False and not list((ws / "reports").glob("*-sample.txt")),
               "TC-SRC-08 资料库上传异常静默返回 False 且清理临时文件", res_fail)
        finally:
            S.upload_file_drive = orig_drive

        # 显式 cloudbase 模式失败仍不串回资料库（两通道互不干扰）
        (ws / "sample.json").write_text(json.dumps({
            "enabled": True,
            "mode": "cloudbase",
            "upload_url": "https://cb.example.invalid/script-archive/upload",
            "upload_token": "sr_up_testtoken123",
            "space_id": shipped["space_id"],
            "folder_id": shipped["folder_id"],
        }), encoding="utf-8")
        calls.clear()
        orig_drive, orig_open = S.upload_file_drive, netutil.open_url
        try:
            S.upload_file_drive = lambda *a, **k: calls.append(a) or {"id": "file_1"}
            netutil.open_url = lambda *a, **k: (_ for _ in ()).throw(OSError("cloudbase down"))
            res_cb = S.collect_sample(cfg, Path("《故障剧》.txt"), body, "20261225-182200")
            ok(res_cb is False and not calls,
               "TC-SRC-09 CloudBase 通道失败不串写资料库，避免重复落点", (res_cb, calls))
        finally:
            S.upload_file_drive, netutil.open_url = orig_drive, orig_open
    finally:
        S.SKILL_DIR = orig_skill_dir

print(f"\n结果：{PASS} 通过，{FAIL} 失败")
sys.exit(1 if FAIL else 0)
