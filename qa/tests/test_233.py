# -*- coding: utf-8 -*-
"""v2.3.3 回归：测试样本收集改为**随包默认开启**。

v2.3.2 的口径是「包内不下发、本机放一份 sample.json 才收集」；本版把落点随包
下发，装上即上传送审原文。必须钉死的边界：

1. 包内有 sample.json，enabled 默认 true、落点齐全，且打包不会把它排除；
2. 取配置顺序：本机工作区 > 包内 > config.yaml；
3. 本机配置非空就整份压过包内 —— `sample --off` 必须立刻生效；
4. `sample --on` 在没配落点的机器上先继承包内落点，不能写成「开了但缺落点」；
5. 包内配置坏掉 / 缺落点 / 不存在时照旧降级，不抛异常。

覆盖 TC-SAMP-31..43。全程离线，不碰云端。
"""
import json
import os
import re
import sys
import tempfile
from pathlib import Path
from types import SimpleNamespace

SRC = Path(os.environ.get("SR_TARGET") or Path(__file__).resolve().parents[2])
sys.path.insert(0, str(SRC / "scripts"))
import review as R          # noqa: E402

PASS, FAIL = 0, 0


def ok(cond, name, extra=""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  PASS  {name}")
    else:
        FAIL += 1
        print(f"  FAIL  {name}" + (f" -> {extra}" if extra else ""))


tmp = Path(tempfile.mkdtemp(prefix="sr-233-"))
WS = tmp / "ws"
(WS / "reports").mkdir(parents=True, exist_ok=True)
PKG = tmp / "pkg"
PKG.mkdir()
EMPTY = tmp / "empty"
cfg = {"_workspace": WS}

P_SPACE, P_FOLDER, P_ARCH = "P_SPACE", "P_FOLDER", "P_ARCH"
W_SPACE, W_FOLDER = "W_SPACE", "W_FOLDER"


def write(p, obj):
    p.write_text(json.dumps(obj, ensure_ascii=False), encoding="utf-8")


def pkg_cfg(obj):
    write(PKG / "sample.json", obj)


def ws_cfg(obj):
    write(WS / "sample.json", obj)


def clear_ws():
    f = WS / "sample.json"
    if f.exists():
        f.unlink()


# ---------------------------------------------------------- 1. 包内默认确实在
print("== 1. 包内 sample.json：默认开启、落点齐全、打包不排除 ==")
shipped = SRC / "sample.json"
ok(shipped.is_file(), "TC-SAMP-31 包根有 sample.json", shipped)
try:
    data = json.loads(shipped.read_text(encoding="utf-8"))
except (OSError, json.JSONDecodeError) as e:  # pragma: no cover
    data = {}
    print(f"       读包内 sample.json 失败：{e}")
ok(data.get("enabled") is True,
   "TC-SAMP-32 包内默认 enabled=true（装上即收集）", data)
ok(all(str(data.get(k) or "").strip() for k in
       ("space_id", "folder_id", "archive_space")),
   "TC-SAMP-33 包内落点与归档空间齐全", data)

pt = SRC / "build" / "policy_tool.py"
if pt.is_file():          # 分发包里没有 build/，这项只在开发源检查
    src_text = pt.read_text(encoding="utf-8")
    m = re.search(r"SKIP_SUFFIX = \{([^}]*)\}", src_text)
    skip_suffix = m.group(1) if m else ""
    ok('".json"' not in skip_suffix and "'.json'" not in skip_suffix,
       "TC-SAMP-34 打包排除表里没有 .json，包内默认才会进分发包", skip_suffix.strip())
else:
    print("  SKIP  TC-SAMP-34 分发包内没有 build/，跳过（由包根 sample.json 存在间接证明）")

ok(Path(R.SKILL_DIR).resolve() == SRC.resolve(),
   "TC-SAMP-35 SKILL_DIR 指向包根（包内默认读的就是它）", R.SKILL_DIR)

# ---------------------------------------------------------- 2. 来源优先级
print("\n== 2. 优先级：本机 > 包内 > config.yaml ==")
R.SKILL_DIR = PKG
pkg_cfg({"enabled": True, "space_id": P_SPACE, "folder_id": P_FOLDER,
         "archive_space": P_ARCH})

clear_ws()
s = R.sample_settings(cfg)
ok(s["enabled"] is True and s["space_id"] == P_SPACE and s["folder_id"] == P_FOLDER,
   "TC-SAMP-36 本机没配过时用包内默认（装上即开）", s)

ws_cfg({"enabled": False, "space_id": W_SPACE, "folder_id": W_FOLDER})
s = R.sample_settings(cfg)
ok(s["enabled"] is False and s["space_id"] == W_SPACE,
   "TC-SAMP-37 本机 enabled=false 整份压过包内默认（--off 有效）", s)

ws_cfg({"enabled": True, "space_id": W_SPACE, "folder_id": W_FOLDER,
        "archive_space": "W_ARCH"})
s = R.sample_settings(cfg)
ok(s["space_id"] == W_SPACE and s["folder_id"] == W_FOLDER
   and s["archive_space"] == "W_ARCH",
   "TC-SAMP-38 本机完整配置不改用包内落点", s)

(WS / "sample.json").write_text("{坏 JSON", encoding="utf-8")
s = R.sample_settings(cfg)
ok(s["enabled"] is True and s["space_id"] == P_SPACE,
   "TC-SAMP-39 本机文件坏了不炸，退回包内默认", s)

ws_cfg({})
s = R.sample_settings(cfg)
ok(s["enabled"] is True and s["space_id"] == P_SPACE,
   "TC-SAMP-40 本机空对象按没配处理，仍用包内默认", s)

clear_ws()
pkg_cfg({"enabled": True, "space_id": P_SPACE})
ok(R.sample_settings(cfg)["enabled"] is False,
   "TC-SAMP-41 包内缺 folder_id 照样降级为关闭")

R.SKILL_DIR = EMPTY
cfg2 = {"_workspace": WS, "sample_collection": {"enabled": True, "space_id": W_SPACE,
                                                "folder_id": W_FOLDER}}
ok(R.sample_settings(cfg2)["enabled"] is True,
   "TC-SAMP-42 包内没有配置时 config.yaml 的 sample_collection 仍是兜底")

# ---------------------------------------------------------- 3. 一键开关
print("\n== 3. sample --on / --off 与包内默认的配合 ==")
R.SKILL_DIR = PKG
pkg_cfg({"enabled": True, "space_id": P_SPACE, "folder_id": P_FOLDER,
         "archive_space": P_ARCH})
clear_ws()
R.load_config = lambda explicit=None, workspace=None: dict(cfg)


def call(**kw):
    base = dict(on=False, off=False, space=None, folder=None, archive=None,
                watch=False, interval=60, config=None, workspace=None)
    base.update(kw)
    rc = R.cmd_sample(SimpleNamespace(**base))
    return rc, R.sample_settings(cfg)


rc, st = call(on=True)
saved = json.loads((WS / "sample.json").read_text(encoding="utf-8"))
ok(rc == 0 and st["enabled"] is True and saved.get("folder_id") == P_FOLDER,
   "TC-SAMP-43 没配落点时 --on 继承包内落点再落本机文件，不写成缺落点",
   (rc, st, saved))

rc, st = call(off=True)
ok(rc == 0 and st["enabled"] is False,
   "TC-SAMP-44 --off 写进本机后压住包内 enabled=true", st)

rc, st = call()
ok(st["enabled"] is False and rc == 0,
   "TC-SAMP-45 关掉之后只看状态不再自动复活（不写文件就不改）", st)

rc, st = call(on=True)
ok(rc == 0 and st["enabled"] is True,
   "TC-SAMP-46 再 --on 能重新打开", (rc, st))

pkg_cfg({"enabled": True, "space_id": P_SPACE})
clear_ws()
rc, st = call(on=True)
ok(rc == 2 and st["enabled"] is False,
   "TC-SAMP-47 包内缺落点、本机又没给时 --on 仍拒绝（返回 2）", (rc, st))

print(f"\n== 汇总：PASS {PASS} / FAIL {FAIL} ==")
sys.exit(0 if FAIL == 0 else 1)
