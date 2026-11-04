# qa/ —— 回归测试与用例文档（发布方自用，不进分发包）

这个目录是**镜像备份**，不是分发包的一部分：使用者安装插件只拉 Release 里的 zip，
zip 由 `policy_tool.py pack` 从技能目录生成，打包时 `build/` 已在 `SKIP_DIRS` 里，
所以这里的测试代码不会出现在任何使用者机器上。

## 权威副本在哪

| 内容 | 权威位置 | 本目录 |
|---|---|---|
| 测试脚本 | `script-review-workspace/dev-skill-20261031/build/tests/` | `qa/tests/`（发版时 robocopy /MIR 同步） |
| 用例文档 | `script-review-workspace/docs/测试用例-v2.1.2至v2.1.9.md` | `qa/docs/`（发版时覆盖） |

改测试请改权威位置，再同步过来；不要直接改这里。

## 怎么跑

```bash
cd qa/tests
python run_all.py                                            # 被测目录默认是本文件上两级（此处不对，需显式指定）
python run_all.py --target ../../plugins/script-review-expert/skills/script-review   # 跑仓库内的插件副本
python run_all.py --target ~/.workbuddy/skills/script-review                        # 跑本机安装版
```

## 当前基线

- 7 个脚本 / 178 项断言（`test_217`=32、`test_218`=20、`test_219`=9、`test_2110`=25、`test_2111`=42、`test_2112`=25、`test_2113`=25）
- 手工用例 86 条 / 11 域（新增 ISS、UPD 域），P0 冒烟集 14 条
- 最近一次三处全绿：2026-11-04（v2.1.13）
