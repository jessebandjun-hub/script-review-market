# AGENT.md — `script-review` 通用开发与交接指南

> 适用范围：核心模块一（`script-review` / `script-review-expert`）。请勿触碰同工作区其它独立项目（如 `juben-dev/`）。

---

## 开发任务入口

- 先明确交付目标。紧急切换供应商先定位配置、网关和协议测试，优先验证可用性。故障先复现再修复，新功能先确认受影响的模块。巡检直接使用下方运维入口。
- 开始时记录目标和文件基线，恢复时先查看检查点。按函数名定位，只重读变动部分。把已验证的结论、阻塞原因和下一步写入检查点，避免重复翻阅会话。
- 变更稳定后按需打包审核词、签名，再跑关联测试。失败先核对业务规则和断言。准备分发时执行完整回归与解包校验。发布、安装和供应商切换沿用下文独立命令。

在开发源根目录运行以下命令。每个工作目录保存一个当前任务，已有任务用 `status` 恢复，切换新任务时用 `start --new`。

```powershell
python build/task_flow.py start "修复网关断流"
python build/task_flow.py note "已定位 gateway/server.py，下一步补断流用例"
python build/task_flow.py status
python build/task_flow.py check
python build/task_flow.py prepare
```

`status` 预览自任务开始以来的变动和关联测试。`check` 自动准备签名并选测，未知模块回退全量。`prepare` 直接跑完整源码回归、打包和解包回归，可在准备分发时直接使用。检查点存放在工具目录下的 `.sr-task/`，备注避免写入密钥或剧本正文。

## 1. 仓库与权威源码边界

| 路径 | 角色 | 规则 |
|---|---|---|
| `dev-skill-20261031/` 顶层（`scripts/`、`gateway/`、`rubrics/`、`rules/`、`policy/policy.yaml`、`SKILL.md`、`AGENT.md`） | **唯一权威源码** | 所有业务逻辑与文档改动只在顶层完成；顶层 `scripts/policy_guard.py` 必须保持 `DISTRIBUTION_MODE = False`。 |
| `dev-skill-20261031/build/`（`policy_tool.py`、`publish.py`、`release_pipeline.py`、`ops_archive.py`、`ops_patrol.py`、`tests/`） | **签名、打包、发布、运维与测试权威目录** | 新增或修改测试只动 `build/tests/`；`ops_archive.py`（归档）与 `ops_patrol.py`（`巡检任务执行` 总入口）仅发布方单机运行；`AGENT.md`、`build/`、`qa/`、`CHANGELOG.md` 均**不会**打进用户分发包。 |
| `dev-skill-20261031/plugins/script-review-expert/` | **插件镜像与专家定义** | `skills/script-review/` 与 `qa/tests/` 为镜像副本，**禁止直接手改**，统一用 `release_pipeline.py sync` 同步；专家人设 `agents/script-review-expert.md` 可在此编辑后随 `sync --market` 同步。 |
| `~/WorkBuddy/script-review-market/` | **私有市场 Git 仓库** | 分发仓（Remote: `jessebandjun-hub/script-review-market`），通过 `sync --dist-mode --market` 对齐，通过 `build/publish.py` 发布。 |
| 本机 3 处安装位 | **运行态插件/技能目录** | `~/.workbuddy/skills/script-review`、`~/.workbuddy/plugins/marketplaces/my-experts/plugins/script-review-expert/skills/script-review`、`~/.workbuddy/plugins/cache/my-experts/script-review-expert/<ver>/skills/script-review`。用 `install-local` 覆盖，**严禁手改 `installed_plugins.json`**。 |
| `build/dist/` | **临时发版产物** | 仅存 `.zip` 分发包，验证一律使用系统临时目录，禁止在 `build/dist/` 保留长期解压目录。 |

---

## 2. 六条开发红线

1. **16 个受签文件改动必重签**：`scripts/{review,sr_updater,sr_gateway,sr_tasks,sr_space,sr_gate,sr_report,ed25519,policy_guard,envutil,yamlmini,flows,netutil}.py`、`gateway/{server.py,gateway.yaml}`、`SKILL.md` 任一改动后，必须执行 `python build/policy_tool.py sign`（改 `rubrics/*.md` 须先 `policy_tool.py rubrics pack`）。
2. **换行符严格保真**：`SKILL.md`、`scripts/review.py`、`scripts/flows.py`、`plugin.json`、`marketplace.json` 必须保持 **CRLF**；`policy/policy.yaml`、`gateway/*`、`build/tests/*` 为 LF。同步/复制统一走二进制字节流。
3. **`DISTRIBUTION_MODE` 边界**：dev 顶层保持 `False`；分发 zip 与同步给市场/专家副本须为 `True`（由 `policy_tool.py pack` 和 `release_pipeline.py sync --dist-mode` 自动切换并各自重签），**绝不把分发包内的 `policy.bundle` / `policy.sig` 反向拷回 dev 顶层**。
4. **核心业务口径不可擅改**：不动 `rubrics/*.md`（当前 `2026-11-12.9`，18 份）、全流程统一 **90 分** 通过线、每关每日 **2 次**、未出分（`score is None`）不占次数、通过即止，以及老海外/国内 8 流程的既有行为。
5. **纯离线回归与测试清理**：所有回归测试一律桩掉外网、资料库、企微与真实模型；跑完回归若产生 `gateway/gateway-audit.jsonl`（dev 源或安装位）须清理，避免污染仓库与发布包。
6. **只维护 `main` 与发版通道**：忽略 `deepseek` / 2.5.0 格点分支；同版本号绝不重发；远端 `script-review-market` 推送与发版统一走 `build/publish.py`（GitHub Data API，绕过本地 OpenSSL/SSH 22 问题）。

---

## 3. 已实现核心架构与功能速查

- **16 流程三线隔离（`scripts/flows.py`）**：
  - 海外老 4 关：`topic` / `card1` / `card2` / `full`
  - 国内老 4 关：`topic_cn` / `card1_cn` / `card2_cn` / `full_cn`
  - 海外 200 集 8 关专线：`s200_apply`（申报表）→ `s200_card1`（单套一卡，声明 `bases=[申报表]` 自动匹配同目录/inbox 基稿）→ `s200_30` → `s200_60` → `s200_90` → `s200_120` → `s200_160` → `s200_200`（`--base-digest` 可选确定性摘要）。全 16 流程统一默认型号 `gpt-6.1-terra`、`pass_score=90`、均支持 `--recheck`。
- **Ed25519 签名体系（`scripts/ed25519.py`, `policy_guard.py`, `build/policy_tool.py`）**：RFC 8032 §5.1.4 扩展扭曲爱德华射影坐标 + 预计算倍点表（~1–3ms 验签/签名）；代码策略包与 `rubrics/manifest.json` 独立验签。
- **本地网关与缓存（`gateway/server.py`, `gateway.yaml`）**：SSE 流式消费 + 四层超时（连接 20s / 首字 120s / 无数据 150s / 总长 1800s，客户端 `stall_timeout=180s`），半截断流（≥1500 字）回收至 `_partial-*.md`；本地 SQLite `cache` 表支持 7 天 TTL（`cache_ttl_days` 可配）及 `ver` / `rubric_ver` 版本隔离，不改动 `[model, system, user]` 原始 `cache_key`；客户端传递静态前缀路由 `cache_prefix_key`。
- **报告判读、200 集重组与三件套落盘（`scripts/review.py`, `md2docx.py`）**：
  - 支持老格式（`【XX总分】` / `【最终审核结论】`）与 200 集新格式（`评分汇总…总分XX/100` / `报告结论` / `待核`，识别不到结论强制 `allow_blocked=True`）；
  - `reconcile_review_time()` 归一 `s200_*` 模型头时间与标题日期；`reformat_s200_report()` 增强版 C 在不改审核词前提下将 200 集评分汇总重排至固定「一、审核范围」「二、整体结论（评分汇总）」并保留原始表；
  - `check_report_math()`、`recheck_verify()`（跳过已修复项、`已修复` 不重复统计、拍摄执行「无法核实」不卡 100 分放行）、`normalize_report_length()`；
  - 每次 `audit` 自动同步生成 `.md` / `.html` / `.docx` 三件套（直写防丢字 + ≥95% 字数校验）。
- **关卡状态机与云端同步（`scripts/review.py`）**：
  - `script_stem()` 幂等去扩展名；`gate_project_key()` 按《剧名》收敛账本（`s200_card1` 按 `《剧名》#01..#10` 独立分桶，后续关聚合一卡全部槽位）；`audit --append` 原生拼接第 11 集（共用）正文并保留 `--script` 原文件名；`quota_key()` 剥离无书名号 200 集/合并后缀；`flow_material_guard()` 审前硬拦 `--script` 丢《剧名》/临时合并名/与 `--base` 剧名截断不一致；
  - 云端固定主表写录 + 每日清单 + 积压自动补推（`push_backlog`）+ 关卡账本读写 `结论` / `放行阻断`（带旧表回退兼容）+ 根因折叠问题上报 + 样本归档 + 企微推送与 `resend`。

---

## 4. `scripts/review.py` + 5 个核心子模块职责索引

> 批次 3 已将原 12,450 行单文件拆为 5 个无环依赖子模块 + `review.py` 门面（`_ReviewFacade` 自动 re-export 并同步 monkeypatch）。

| 模块文件 | 行数 | 职责领域 | 关键入口符号 |
|---|---|---|---|
| `scripts/review.py` | 2,982 行 | 门面与主编排、配置/策略加载、`script_stem`/`quota_key`、剧本解析/`base_digest`、CLI 路由 | `load_config`, `base_digest`, `material_sanity`, `cmd_audit`, `cmd_menu`, `cmd_doctor`, `main`, `_ReviewFacade` |
| `scripts/sr_updater.py` | 983 行 | 自更新、GitHub JSON/zip 断流重试、版本闸门、审核词独立更新、审核/更新锁 | `cmd_update`, `version_gate`, `check_latest_code`, `_gh_fetch_json`, `cmd_rubrics`, `cache_static_sig` |
| `scripts/sr_gateway.py` | 1,013 行 | 本地网关启停与探活、SSE 流式消费与重连、残稿回收、企微推送与补发、`provider`/`gateway` | `gateway_caps`, `ensure_gateway`, `stop_gateway`, `call_gateway`, `_consume_sse`, `push_wecom`, `wecom_summary`, `cmd_gateway` |
| `scripts/sr_space.py` | 3,350 行 | WorkBuddy 资料库同步、固定主表与当日清单、积压补推、报告上传、样本归档、`resend`/`records`/问题上报 | `space_call`, `upload_report`, `push_backlog`, `maybe_flush_backlog`, `day_brief_markdown`, `cmd_resend`, `cmd_records`, `flush_issues`, `cmd_issue` |
| `scripts/sr_gate.py` | 1,633 行 | 配额与加额码、跨机对账、关卡状态机、防改名分桶、云端关卡账本读写 | `load_quota`, `check_quota`, `cmd_quota`, `gate_project_key`, `gate_state`, `gate_block_reason`, `gate_record`, `gate_reopen`, `cmd_gate` |
| `scripts/sr_report.py` | 2,686 行 | 报告总分与结论判读、复查对账、算术/格式校验、200 集版式/时间归一、三件套落盘 | `extract_score`, `report_verdict`, `recheck_verify`, `check_report_math`, `reconcile_review_time`, `reformat_s200_report`, `write_report_html`, `write_report_docx` |

---

## 5. 高频命令与完整发版 SOP

> Windows PowerShell 提示：复杂多行 Python 校验请用单引号 here-string 管道（`@' ... '@ | python -`），避免双引号转义错误。

```powershell
# 1. 并发回归测试（当前 30 个核心脚本，默认 -j 8）
python build/tests/run_all.py
python build/tests/run_all.py --only 2419 2420

# 2. 修改受签文件或发布前全流水线检查（sync → sign+pack+双环境回归 → 可选安装/发布）
python build/release_pipeline.py sync --dist-mode --market
python build/release_pipeline.py pack

# 3. 远端发版（必须先 push 到 origin/main，再 release，最后 check）
python build/publish.py push -m "vX.Y.Z: 简述变更"
git -C ~/WorkBuddy/script-review-market reset --mixed HEAD
python build/publish.py release --tag vX.Y.Z
python build/publish.py check --tag vX.Y.Z

# 4. 更新本机 3 个安装位 + 自检 + 清理回归审计日志
python build/release_pipeline.py install-local
python ~/.workbuddy/skills/script-review/scripts/review.py doctor

# 5. 发布方单机运维归档与定时巡检（口令「巡检任务执行」）
python build/ops_patrol.py --daytime-only     # 定时任务口径（每日 11:00 / 18:00）
python build/ops_patrol.py                    # 随时手动「巡检任务执行」
python build/ops_archive.py --daytime-only --quiet-idle
```

*如需把 `dev-skill-20261031` 的 git 提交推至 GitHub（本地直连 22 端口不通时）：*
`git -c url.https://github.com/.insteadOf=git@github.com: pull --rebase origin main` 后 `push`。

---

## 6. 云端资料库关键 ID 与问题追踪入口

- **WorkBuddy 资料库空间**：
  - 审核记录主空间：`ftpiBViiOrN2MmbR6az5rP`（审核记录主表 `SNTZppeaSRJ8uCpPxrGtcR` 含 16 流程选项 `WVCjMK8u`；关卡账本 `LM18s2K7oCAFUZ8pGst8bn` 含 `结论` `Z6voNWr5`、`放行阻断` `KCIGAVNZ` —— **严禁在此空间暴露原稿链接**）
  - **原稿与报告对照专库（腾讯云 CloudBase 独立部署，`cloudbase-archive/`）**：环境 `zhenlaihepai-d0gi2w1r022167bf2`（`/script-archive/upload` + `/upload/chunk` 分片通道 + 管理员手机号白名单短信登录左右双栏真源文件对照看板 `/script-archive-admin/`，彻底隐藏 WorkBuddy 外链）；客户端自 `v2.4.26` 起直传原稿，自 `v2.5.0` 起双传原稿（原件+纯文本）与报告（`.md`+`.docx`）且超 70KB 自动分片
  - 历史备份空间（冻结，仅收超 7 天过期报告）：`XrQXL2GBmRrVFlWcVMS0wh`（`过期报告合集/`）
  - 问题汇总与遗留追踪文档：云端节点 `vI7yrSs2ZFPqNSd3frySMd` ／ 工作区本地 `C:\Users\zhaojunhai\WorkBuddy\2026-11-01-13-40-42\script-review-问题汇总与遗留追踪-2026-12-04.md`
- **接口细节备忘**：`space.database.query-database` 返回列表键为 `results`、分页游标为 `startCursor`、行 ID 为 `_id`；推荐优先复用 `review.space_query_all()`。
