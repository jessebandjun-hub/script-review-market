# script-review 版本里程碑（CHANGELOG）

## v2.5.13（2026-12-28）

来源：2026-12-28 伍六七（b5171b）海外三卡连续 7 次复查分数不动（57→60→61→60→60→60→60→60），逐份比对报告后定位到机器校验两处漏检，以及报告引文沿用旧稿位置。

- 修复「上次点名必须修改」漏计：`count_prev_issues()` 原先只认字面 `【必须修改】`，基线写「上次定性：必须修改」时数出 0，`recheck_verify()` 里唯一的必须修改兜底 `if prev_n and cnt["m"] < prev_n` 被 0 短路，等于没跑。现新增 `_MUST_PLAIN_RE` 同时识别无方括号写法（含「重复铺垫为必须修改」这类复合定性），否定限定语（不列／不算／不属／不是／非／无需／不作为）仍正确排除。真实报告复验：必须修改数 0 → 9。
- 新增 `vague_delta_items()` 并接入复查校验：部分修复／未修改条目写了「扣分变化」却给不出「上次扣X分→本次扣Y分」时点名，要求按残留折算。配对器要求有序（上次→本次，支持 →/->/⇒/至/到），顺序颠倒或只有单侧数字仍点名；两侧明确为 0 分视为有效。只告警、不判 hard。
- 新增 `verify_recheck_evidence()`：复查报告「本次证据」里的引文与本轮正文分集比对，四类结论——声明集内命中（matched）、声明集未命中但别集命中（疑似集数错位 misplaced）、全篇未命中（疑似沿用旧稿引文 stale）、过短或缺集号（无法自动确认 uncertain）。归一化后少于 4 字的引文不自动判断。真实稿件复验：60 集全部识别，stale 1 / misplaced 1 / uncertain 1 / matched 1，零误伤。
- 证据核验结果只进 `warnings` 与机器块独立小节，**不进 `problems`、不进 `hard`、不改变分数、不影响放行**。`recheck_verify()` 签名保持 3 参数且不做证据核验（TC-MOD-05 签名基线、TC-252-01「历史报告 problems 必须为空」均未受影响）；带正文核验走新入口 `recheck_verify_with_body()`。
- 新增 `build/tests/test_2514.py`（39 条）与 `qa/tests/test_2514.py` 镜像，覆盖必须修改识别、扣分数字配对、证据定位四类结论与不越界保证。
- 审核词保持 2026-12-10.1，18 个文件哈希一字未改；评分规则不变。

## v2.5.12（2026-12-25）

- 按 2026-12-25 实际账单校准 gpt-6.1-terra 价目：原价 $1/$0.05/$5 × 1.66 倍率 = $1.66/$0.083/$8.30（每百万 token）。旧价目把预估费用记高约 20.5%。
- 新增 `build/tests/test_2512.py`：用当日 15 笔真实账单行与 33 笔汇总复算费用，逐笔精确到分一致；其他历史价目与 DeepSeek 峰谷规则未动，审核词与评分规则不变。

## v2.5.11（2026-12-23）

- Windows 网关停止后检查进程是否退出，命令受限时对已确认身份的网关使用系统进程终止接口。新网关启动后核验能力。
- 自动更新的资料库公告读取兼容新版文档接口。
- 增加已发布安装包的本地网关进程升级演练与停止失败用例。

## v2.5.10（2026-12-23）

- 本机审核排队、重复提交保护、任务进度查询。SQLite 保存请求状态，网关重启后仍可识别结果未知的请求。
- 根据近期响应调整首字等待。连续异常暂停新请求，优先复用有效历史报告。
- 审核进度、文稿复用引导、剧本名额和关卡机会继续展示。管理统计由发布方查询，日常审核和群消息精简显示。
- 升级时自动检测并重启旧版网关。审核词版本保持 2026-12-10.1。

## v2.5.9（2026-12-23）

- 长稿首字等待从 120 秒延长至 600 秒。超时、断流或服务端异常后不自动重复提交。
- 同一网关暂缓重新提交结果未知的同稿。审核仍使用原审核词及评分规则。
- 完整返回但校验失败时最多自动重生成一次。用量未知、已达输出上限、两轮预估累计超过默认 5 元时停止自动重生成。

## v2.5.8（2026-12-23）

- 各安装按自己的运行版本比较远端版本。更新后再次核对目标版本，防止旧版继续正式审核。
- 市场查询失败时核验资料库签名公告。确认有新版但安装失败时暂停审核。无法确认且没有已知新版时允许继续审核并提示异常。
- 按配置、授权、网络及安装故障分类上报更新异常。审核词和评分标准保持不变。

## v2.5.7（2026-12-22）

- 新增文稿复用引导。查阅上次报告不重审，只改局部时另存副本，提交完整新版时以新版为准。
- 审核后在报告之外提示下一步。海外 200 集核对套号和集段，避免跨套或跨关使用旧稿。
- 审核词、评分规则和正式报告格式保持不变。

## v2.5.6（2026-12-22）

- 统一正式计分、复查校验和上轮基线的总分读取，避免误取历史分数。明确校正的评分块须维度与满分对应、加总一致。
- 拦截单项超过满分、总分冲突和不完整的校正，手工指定的复查基线也执行分数校验。
- 自动重生成前将失败报告原文和原因单独存入本机工作目录的 `failed/audit-retries/`。其中可能包含剧本片段，请按审核资料保管。已有成绩不回写，审核词和评分标准保持不变。

## v2.5.5（2026-12-21）

- 国内一卡至三卡、国外二卡和三卡只提供正文总字数、识别集数、单集最少和最多字数及均值。分集不可靠时只报总量和识别状态。保留本地数字校对，篇幅标准沿用审核词。
- 首审与复查共享固定前缀和网关缓存路由，各轮报告仍独立。首审也携带仅在复查生效的附录，输入会增加。实际节省取决于改稿位置和上游缓存命中情况。
- 网关按上游错误信息移除不支持的缓存参数，记录审核轮次和请求实际携带的缓存选项。

> 仅记录已实现并上线的功能与口径变更（不进分发包）；最新发版说明见 `policy/policy.yaml`。

## v2.5.4（待发布 → 2026-12-21 发布）
- **DeepSeek 官方接口接入与一键切换（中转站不可用替代）**：`scripts/flows.py` `SUPPLIER_DEFAULT` 新增 `deepseek -> deepseek-v4-pro`（16 流程统一）；`scripts/review.py` `PROVIDER_DEFAULTS` 新增 `deepseek`（`https://api.deepseek.com/v1` / `DEEPSEEK_API_KEY` / 直连）；新增 `python3 review.py provider --use deepseek`（等价 `--switch`）写 `~/.script-review/.env` 的 `SR_PROVIDER=deepseek` 并自动重启网关；不自动 fallback，只按用户命令切换。
- **网关 DeepSeek 协议适配**：`gateway/server.py` 识别 `delta.reasoning_content` 作为首字活跃信号（刷新超时、不拼入报告正文）；请求体带 `stream_options.include_usage`；统一解析 `prompt_cache_hit_tokens` / `cached_tokens` 与 `reasoning_tokens`；DeepSeek 输出上限 64000（`deepseek_max_output_tokens`）防止思考链吃光正文额度；DeepSeek Key 与 `OPENAI_API_KEY` 隔离；`/healthz` caps 增加 `provider_switch`，老网关自动重启加载新代码。
- **峰谷计费与成本元数据**：`PRICES` / `DEEPSEEK_PRICES` 补 `deepseek-v4-pro`（$1.32/$0.044/$3.96）与 `deepseek-flash`（$0.30/$0.006/$1.20），按北京时间工作日 09:00–12:00、14:00–18:00 高峰原价、其余五折自动算人民币；`verify_record_row` 允许 `deepseek-v4-pro`；审核记录、`_sample_meta` 与 CloudBase 上传载荷携带 `provider/model/cost_cny/tokens/prompt_tokens/cached_tokens/completion_tokens/reasoning_tokens/elapsed`。

## v2.5.3（已正式发布）
- **修复复查「## 复查对照」污染评分区间导致 96 分连卡 5 次算术误报**：`scripts/sr_report.py` `_score_section()` 新增在无编号 `## 复查对照` / `【复查对照】` / `复查清单` / `逐条清单` / `仍未解决` / `本次新发现` / `一致性声明` 标题处截断；`_META_DIM_STRICT` 同步过滤 `上次扣分` / `本次扣分` / `扣分变化` / `上次定性` / `必须修改` / `优化建议`，防止复查条目中的「上次定性：必须修改；上次扣分：10分」被 `_DIM_RE_LOOSE` 误抽为维度分（`TC-253-01..03`）。

## v2.5.2（已正式发布）
- **修复 200 集复查 100 分误判「材料待补／修改后复审」**：`scripts/sr_report.py` `_VERDICT_LABEL_RE` 与 `extract_verdict()` 补齐 Markdown 管道表 `| 最终审核结论 | 直接通过 |` 与加粗字段匹配（同时清除 `**：` 脏前缀），单格取值不跨行；`_s200_active_block_hit()` 剥离引号引用及「上一轮／上次报告曾出现…」回顾语境，避免复查说明上轮残留文字误触发 `_S200_BLOCK_RE`。
- **巡检问题汇总 5 项代码修复**：① `extract_score()` / `check_report_math()` 兼容 `本次得分：x/100` 与四列 Markdown 管道评分表（满分加总=100）；② `_load_prev()` 兼容 GB18030/UTF-16 编码 `--prev-report`；③ `recheck_verify()` 对仅剩 0 分可选优化项未改的全满分报告不再误报警告；④ `cmd_audit()` 拦截 `<1000` 字且无任何复查结论的骤停残稿，不写账本不锁关；⑤ `sr_gateway._consume_sse()` 将上游 `502/503/429` 纳入 `_SseInterruptedError` 自动重试并由 `cmd_audit()` 友好退出。

## v2.5.1（已正式发布）
- **取消完本审核词硬性字数上限**：更新 `rubrics/overseas-full.md` 与 `rubrics/domestic-full.md`（审核词版本 `2026-12-10.1`），将全本与单集字数区间改为仅作参考，不再作为硬性卡分或阻断放行依据。

## v2.5.0（已正式发布）
- **双源文件同步直传腾讯云 CloudBase**：`scripts/review.py` 在 `cmd_audit()` 产齐 `.md`/`.docx` 后通过 `cfg["_sample_meta"]` 携带 `report_content` / `report_file_name` / `report_docx_path` / `report_docx_name`；`scripts/sr_space.py` `upload_sample_cloudbase()` 同步附带非文本原件二进制（如 `.docx`/`.pdf`，`≤3.5MB`）与纯文本，一次性写入 CloudBase COS 专库（保持 `collect_sample` 4 参冻结签名与静默容错）。
- **超 70KB 自动分片直传（绕开网关 100KB 限制）**：`upload_sample_cloudbase()` 在 `gzip+base64` 载荷超过 `70KB` 时自动切片通过 `POST /upload/chunk` 上传并合并提交，大剧本/200 集全本+Word 报告均可稳定直传。
- **CloudBase COS 路径加固与双栏真源文件对照台**：`cloudbase-archive` 云函数收紧存储文件名过滤消除 `#`/`+` 签名报错，管理员看板彻底隐藏 WorkBuddy 外链，改为左栏原稿源文件（查词高亮 + 下载原件）与右栏审核报告源文件（Markdown 渲染/源码 + 下载 `.docx`/`.md`）双栏对照，配齐手机号白名单短信登录。
- **离线回归补充**：新增 `build/tests/test_250.py` 覆盖小包单次、纯文本去重、`>70KB` 自动分片、超限原件降级与 `cmd_audit` 端到端链路。

## v2.4.28（已正式发布）
- **剧本名称与《剧名》一致性审前硬拦截**：`scripts/review.py` `flow_material_guard()` 在调模型与扣额度之前拦截 3 类改名事故：① `--script` 丢书名号而 `--base` 含 `《剧名》`；② 无书名号的 `合并送审` / `合并稿` / `合并版` 临时文件；③ `--script` 与 `--base` 书名号截断或不一致（归一化空白与全半角标点后比对，保留 `--force` 显式放行）。
- **专家人设命名红线锁定**：`plugins/script-review-expert/agents/script-review-expert.md` 明确规定海外 200 集一卡必须走 `--script 原文件 --append 第11集`，严禁去书名号、截断副标题或另起临时文件名。

## v2.4.27（已正式发布）
- **`audit --append` 原生正文拼接**：`scripts/review.py` `cmd_audit()` 新增 `--append`（可重复），支持在保留 `--script` 原始文件名（含《剧名》与一卡编号）的前提下将第 11 集（共用）等附带文件拼入送审正文与原稿归档，`flow_material_guard()` 与 `SKILL.md` 同步引导优先使用 `--append` 或原样保留完整《剧名》。
- **200 集 `quota_key()` 无书名号兜底**：新增 `_QUOTA_S200_TAIL` 剥离 `-海外200集一卡02` / `-第1至11集` / `-合并送审` 等尾缀，防止无书名号合并临时文件将同一部剧拆成多个每日新剧本名额。
- **2026-12-08 误拆额度代码层恢复**：`scripts/sr_gate.py` 新增 `_QUOTA_KEY_REMAP` 与 `_quota_day_key()`，在 `remote_day_scripts()`、`quota_state()` 与 `check_quota()` 中仅对 `2026-12-08` 将无书名号「天黑以后」误拆记录精确归并回《天黑以后，别请我进门》，自动恢复当事账号当日剩余名额且跨日自动失效。

## v2.4.26（已正式发布）
- **原稿直传腾讯云 CloudBase，告别中转与本机搬运**：`scripts/sr_space.py` 新增 `upload_sample_cloudbase()`，`sample.json` 默认指向腾讯云 CloudBase 环境 `zhenlaihepai-d0gi2w1r022167bf2` 只写 `/upload` 接口（`gzip+base64` 压缩 + `X-Upload-Token`，零 WorkBuddy 中转写操作），`collect_sample()` 保持 4 参签名与静默容错。
- **原稿与报告 1:1 实时对齐**：`scripts/review.py` 在 `push_pending()` 拿到 `report_url` 后通过 `cfg["_sample_meta"]` 传入送审时间/使用者/流程/得分/结论/`report_url`；CloudBase 按 `scripts/YYYY-MM-DD/` 存原稿并在管理员白名单短信验证看板（`/script-archive-admin/`）中实现 1:1 对照查看。
- **运维巡检简化**：`build/ops_archive.py` 默认仅搬运源空间超 7 天过期日期夹至旧备份空间 `过期报告合集/`，不再依赖本机搬运原稿。

## v2.4.25（已正式发布）
- **原稿与报告 1:1 精确绑定**：`scripts/review.py` `cmd_audit()` 改为在 `push_pending()` 拿到云端 `report_url` 后并发调用 `collect_sample()`，样本文件名自动携带 `__r_<report_id>`；审核记录主表与报告正文不写入原稿链接，新旧客户端完全兼容。
- **可选审后归档门铃（Hook）**：`scripts/sr_space.py` 新增 `trigger_sample_hook()`（支持无密钥 `hook_url` POST 门铃与本机 `hook_cmd` 分离进程），`sample_settings()` 透传 `hook_url` / `hook_token` / `hook_cmd`，默认不开启且异常静默容错。
- **管理员端 A1 双对照归档与钩子接收端**：`build/ops_archive.py` 升级为直入专用新空间 `YYYY-MM-DD/`、维护根目录《原稿与报告对照台账》与每日《原稿与报告对照清单-YYYY-MM-DD》Doc，并新增 `--serve-hook`（`HookTriggerCoalescer` 单飞合并）与 `--watch`。

## v2.4.24（已正式发布）
- **P0 进程内资料库快通道**：`scripts/sr_space.py` 在 `legacy` 模式下进程内加载 `space_api.py`（保留 `api_dir` 尾路径预加载 `workbuddy_ipc`，并按真实路径隔离多目录 `_common.py`）；`token` 模式与 `SR_SPACE_SUBPROC=1` 维持安全子进程边界。
- **P0 关卡账本自愈与 O(1) 增量更新**：`scripts/sr_gate.py` `gate_remote_rows()` 遇到 `11510`/`not found` 自动清除失效 `gate-ledger.json` 并重探；`gate_remote_append()` 写入成功后直接在内存 `_GATE_ROWS` 增量追加，免除审后 O(N) 全表翻页。
- **P0 前缀缓存重排与前后置并发 I/O**：`scripts/review.py` `cmd_audit()` 将动态 `【送审信息】` 移至末尾，使三卡与复查长前缀重合率达 `81.7%–91.5%`；审前并行预热 `ledger_load`/`whoami`，审后并行生成 `.html`/`.docx` 与样本采集。
- **P1 懒加载与压测回归**：`scripts/ed25519.py` 基点表与 `scripts/netutil.py` 重量级依赖改为懒加载；并行化 `build/tests/test_2420.py`，新增 `build/tests/test_2424.py`（含真实复审闭环、海外 200 集槽位复查、缺基稿容错与多目录隔离）及 `build/bench_perf.py`。

## v2.4.23（已正式发布）
- **200 集一卡账本幂等与槽位增强**：`scripts/sr_gate.py` `gate_project_key()` 在无书名号键上先剥除尾部 `#01..#10` 确保严格幂等（修复通过后仍判未过关与通过即止失效）；`_S200_SLOT_PATS` 新增「数字紧跟一卡/套/入口」正则（支持 `03一卡`、`02套`）。
- **审前组合防呆与网络友好退出**：`scripts/review.py` 新增 `flow_material_guard()`，审前拦截「200 集材料误走老流程」与「`s200_card1` 把第 11 集（共用）当 `--base` 传入」；`cmd_audit` 对上游瞬态断流/DNS 失败改走友好 `die()` 退出。

## v2.4.22（已正式发布）
- **报告上传兼容 `drive` 双模式**：`scripts/sr_space.py` `upload_report()` 同时支持老 `cosKey` 与新 `uploadType=drive`（`confirmKey + headers + taskId`），且 `_drive_put()` 同样支持直连失败自动回退系统代理，防止资料库凭证接口切流后报告上传失效。
- **云端容器组件探测与指引**：`_known_space_api_paths()` / `_deep_find_space_api()` 补充 `~/.codebuddy/plugins`、`~/.codebuddy/local_plugins`、`~/.codebuddy/skills` 等路径；`space_preflight()` 与 `records where` 识别云端 Linux 容器并给出明确补救提示；`release_pipeline.py install-local` 同步更新 `script-review-expert.md`。

## v2.4.21（已正式发布）
- **全面取消卡流程字数限制与防改写**：取消送审正文 `1,500` 字最低硬拦（仅拦截 0 字空文件）；取消对话报告 `8,000` 字截断并明确优先于宿主 50–70 行长度限制（严禁压缩/改写）；取消网关 `600,000`/`20,000` 字符 HTTP 400 硬拒收与 `--user-prompt` `800` 字截断。
- **巡检稳定性修复**：`gateway/server.py` `_fetch_completion` 放行 `HTTPError`、`401/403` 立即报清晰鉴权提示并由 `cmd_audit` 友好退出；`sr_gateway._consume_sse` 消除重复错误前缀；`cmd_doctor` 对已下线旧域名 `heliumlabz.com` 给出精准清理指引。

## v2.4.20（批次 3｜已正式发布）
- **模块化重构（纯结构拆分，业务逻辑一字未改）**：将原 `scripts/review.py`（12,450 行）拆分为 5 个职责清晰且零循环依赖的受签子模块——`sr_updater.py`、`sr_gateway.py`、`sr_space.py`、`sr_gate.py`、`sr_report.py`，`review.py` 收敛为 2,982 行门面与主编排入口（`_ReviewFacade` 完整 re-export 并双向同步 monkeypatch）；受签清单从 10 个扩展至 15 个文件。

## v2.4.19（已正式发布）
- **性能与体积**：`scripts/ed25519.py` 改用 RFC 8032 §5.1.4 扩展扭曲爱德华射影坐标 + 预计算倍点表（sign/verify 提速 20–60×）；`policy.yaml` / `SKILL.md` / 测试集与文档全面瘦身；新增 `AGENT.md`、`build/release_pipeline.py`（支持并发 `-j 8` 与删除同步）。
- **200 集新线完善**：`s200_*` 注入审核日期并落盘前归一时间（`reconcile_review_time`）；补齐 16 流程文案、`gateway.yaml`、覆盖校验剥离、放行关键词与 `flows.series()`；增强版 C 版式重组（`reformat_s200_report`）统一评分汇总展示并保真原始表；账本按《剧名》与一卡 `#01..#10` 分桶防改名刷次数（`gate_project_key`）。
- **网关本地缓存升级**：`gateway/server.py` `cache` 表幂等迁出 `ver` / `rubric_ver` / `expires_at`（默认 7 天 TTL + 按版本隔离，不改变 `cache_key`）。
- **问题表 P0–P1 修复**：云端关卡账本补齐 `结论` / `放行阻断`；SSE 中途断流自动重试与友好收口；GitHub Release 列表缩小 `per_page=15` 并加断流重试；`count_prev_issues` 跳过复查已修复条目；满次拦截区分 ≥90 未放行 vs <90；先核每日新剧本额度再报 `[关卡]`。

## v2.4.18
- 修复海外 200 集新线总分识别（`评分汇总…；总分86/100`）、结论链路（`报告结论` + `待核` + 未知结论阻断）、加总校验适配、`s200_card1` 申报表基稿自动定位与主表 16 流程选项对齐；16 流程 `model` 字段统一为 `gpt-6.1-terra`。

## v2.4.16 – v2.4.17
- 接入海外 200 集 8 关独立审核线（`s200_apply` → `s200_card1` → `s200_30`..`s200_200`）与基稿确定性摘要 A+B。
- 上游提示词缓存 `cache_prefix_key` 静态化，路由按静态前缀 + 词集版本稳定收敛。

## v2.4.11 – v2.4.15
- `v2.4.15`：`script_stem` 白名单后缀 + 裸小数点尾巴幂等收敛，彻底修复日期命名导致关卡闸失效。
- `v2.4.14`：复查计数分段去重、逐条 `【本次结论】` 括号写法识别、报告落盘【篇幅】自动对齐脚本统计。
- `v2.4.12 – v2.4.13`：结论判读屏蔽通过即止「不再重复审阅」与否定前缀误命中重修，并截断在下一【字段】之前。
- `v2.4.11`：`audit` 落盘直出 `.md` / `.html` / `.docx` 三件套（`strip_md` 解码 HTML 实体）。

## v2.4.0 – v2.4.10
- 流式 SSE 四层超时与半截稿回收（≥1500 字落 `_partial-*.md`）、首审维度加总校验与机器校验/剧本问题分层（`v2.4.6`）、拍摄执行「无法核实」不卡放行（`v2.4.9`）、报告上传自愈与回读（`v2.4.7`）、网络出口遥测（`v2.4.8`）、当日清单（`v2.3.9`）、未出分不占机会（`v2.4.2`）。

## v2.2.0 – v2.3.9
- 开跑前版本自对齐（`v2.3.5`）、按报告日期归档（`v2.3.6`）、基稿撞正文拦截（`v2.3.7`）、开跑前补推积压（`v2.3.8`）、固定主表（`v2.3.0–v2.3.1`）、默认样本归档（`v2.3.3`）、三条底线（`v2.3.4`）、一次列全与篇幅事实注入（`v2.2.1–v2.2.6`）、SSE 流式网关（`v2.2.7`）。

## v2.0.0 – v2.1.x
- 审核词包独立 Ed25519 签名与热更新通道（`v2.0.0`）、账号级额度与关卡状态机、复查清单逐条对账、`resend` 补发、问题按根因折叠上报、`tuantuan-ai.app` 中转接入。
