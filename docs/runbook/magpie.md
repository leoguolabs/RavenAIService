# Magpie 与 Agent 执行器

管理员在「模型设置 → Agent 执行与模型路由」选择默认执行器、默认模型和六类 Agent 的覆盖配置。支持 `claude_sdk`、`antigravity_cli` 与 `openai_agents`（OpenAI 官方 Agents SDK）；普通用户仍使用原来的聊天、日志分析和任务入口。自动选择执行器不在本阶段范围。

## 启动

在 RavenAI 父仓库初始化 `Magpie` 子模块（`git@github.com:leoguolabs/magpie.git`）。服务目录的 `docker-compose.magpie.yml` 使用 `../Magpie` 构建网关，`magpie_data` 保存账户、OAuth 状态及路由配置。后台镜像安装 SHA-512 校验的 Antigravity CLI 1.5.2，支持 Linux ARM64/AMD64；不读取或修改桌面的 CLI 登录状态。

Claude Agent SDK 在 `requirements.txt` 固定为 `0.2.180`，包含其配套 Claude Code CLI。Magpie 基于上游 `v0.1.3734`，保留 RavenAI 客户端名称和图标适配；构建时使用父仓库记录的子模块提交。更新源码和依赖声明不会更新运行中的容器，部署需另行重建相应镜像。

在 RavenAIService 目录生成一次 Web 管理密钥。父目录仅当前用户可访问；文件需要允许容器内 Magpie 用户读取。不要覆盖已有密钥，不要提交文件。

```sh
python - <<'PY'
from pathlib import Path
import secrets
directory = Path('data/magpie-private')
directory.mkdir(mode=0o700, parents=True, exist_ok=True)
directory.chmod(0o700)
with (directory / 'web-key').open('x') as out:
    out.write(secrets.token_urlsafe(48))
(directory / 'web-key').chmod(0o644)
PY
docker compose -f docker-compose.yml -f docker-compose.magpie.yml up -d --build
docker compose -f docker-compose.yml -f docker-compose.magpie.yml exec backend python scripts/bootstrap-magpie.py --enable
```

Bootstrap 从现有主模型、备用模型和 BugFix 模型配置读取端点及密钥池，新增 `raven-<provider>`，创建 Raven 专用 caller key，并缓存模型能力。重复执行保留已有 Magpie provider、caller key 和管理员选择，不覆盖手工调整。旧模型配置保留用于回滚；以后新增账户、配额、路由组、故障切换均在 Magpie 中维护。已有同名 provider 的密钥池变更需要在 Magpie 管理页显式更新。

默认管理页只绑定宿主 `127.0.0.1:3430`（可用 `MAGPIE_ADMIN_PORT` 更改）；网关 `3425` 仅在 Compose 网络开放。后台仅持有 caller key，子进程只拿到本次运行的 loopback token。远程主机通过 SSH 转发访问管理页。OAuth 账户需要在 Magpie 中按对应提供商完成登录；使用现有 API Key 不需要 Antigravity Google 登录。

「模型设置 → Agent 执行与模型路由 → 打开 Magpie 后台」会在新标签页打开管理页。Compose 默认使用 `http://127.0.0.1:<MAGPIE_ADMIN_PORT>/`。通过 SSH 转发时，将本机转发端口设为该地址的端口。如果已经有浏览器可访问的管理地址，可在 RavenAIService 的 `.env` 中设置 `MAGPIE_ADMIN_URL`，填写不含凭据、查询参数或片段的 HTTP(S) URL。首次打开时在 Magpie 页面输入 Web 管理密钥。

Admin API 为 `GET/PUT /admin/agent-runtime` 和 `GET /admin/agent-runtime/models`，需要管理员认证。密钥只写不回显，空密钥保留原值。更改只影响新任务。模型目录中的完整 ID（如 `raven-yinhe/yinhe-thinking`）或 Magpie 路由组 ID 均可填写；单个 Agent 留空即继承默认配置。

执行器和模型分别继承。例如项目专家仅设置 `executor=antigravity_cli`、`model=null`，仍使用全局默认模型；选择 Antigravity 不需要 OpenAI 供应商。测试某个模型后应恢复测试前的配置，交付时不要残留验收专用的模型覆盖。

## OpenAI Agents SDK

选择「OpenAI Agents SDK」后，由官方 Python `openai-agents==0.24.0` 的 `Agent` / `Runner.run_streamed` 执行工具循环，经当前 Magpie 的 `/v1/responses` 请求所选模型或路由组。这个选择与 OpenAI 供应商独立：仍可选择银河、DeepSeek 等 Magpie 模型。必须启用 Magpie 并安装依赖；只更新前端不会安装 SDK。

全局默认与单 Agent 覆盖均支持 `openai_agents`，保留各自的模型继承。保存影响下一次 invocation，正在运行的任务保留原执行器与模型。使用后台列表可以切回 Claude Agent SDK 或 Antigravity CLI。

执行器使用独立客户端及本次 loopback token，关闭 SDK 云端 tracing 和 HTTP 自动重试。Raven 的 MCP handler、权限 broker、PreToolUse/PostToolUse/Stop hook、工作区 Skill 和多模态图片输入继续生效。原生工具提供 Read、Glob、Grep、Bash、Write、Edit、Skill，以 Agent 已配置且未禁用的工具为准；原生文件操作限定在工作区及 add_dirs，启动前物化的 Skill 符号链接目标额外获得只读访问，运行中新增链接不能扩大访问范围。Bash 仍需已有 Agent 的授权。未实现的 CLI 专用工具不会被宣称可用。工具回传保留 call ID、MCP 图片和附加上下文，达到轮次上限返回失败；取消会结束 SDK 任务、MCP 会话和本次 shell 进程。

运行轨迹 `executor=openai_agents`、`engine=openai-agents-sdk`，前端显示 **OpenAI Agents SDK**；实际 provider/model 仍只取自 Magpie 响应头。工具、流式文本、usage 和最终结果沿用原协议。模型在 Magpie 中列出不保证其上游健康或具备工具/图片能力；使用下面的实际调用矩阵验证具体部署。

## 运行与验收

三种执行器共享工作区、项目提示词、materialized Skills 和 Raven MCP handler。Antigravity 使用独立临时 HOME、结构化 stdin/stdout、PreInvocation/PreToolUse/Stop hook；工具权限及澄清仍由 Raven 管理。未知原生工具默认拒绝，避免 CLI 升级绕过现有权限规则。第三方 stdio/HTTP MCP 配置暂不直接透传，只桥接 Raven 拥有的 SDK MCP server。模型能力来自 Magpie 模型目录；改变模型能力后刷新目录。

Bug 修复 Agent 创建的 Git 提交以当前模型名同时记录作者和提交者，邮箱为 `bot@ravenai.local`。Magpie 返回实际推理模型后，后续提交使用该模型名。只有路由组名可用时，提交显示 `RavenAI Bug Fix Agent`。

Antigravity 的首次调用注入已注册 MCP 工具的名称及参数 schema，使设备 Agent 无需先通过 Read/Bash 查找 CLI 内部工具说明。真正的 MCP 调用、原生文件读写和 shell 权限仍经过原有 Raven 审批；这不会把任意文件或命令自动放行。

设备结果校验兼容 Claude SDK 的 content 列表与 Antigravity 的完整 MCP 结果对象。Claude 的 `allowed_tools` 仅自动批准已判定为 read 的设备工具；write/destructive/未知工具必须进入 Raven broker，回传决策会转成 SDK 所需的类型。`--deny` / `--approve-write` 可用本地设备桩交叉检查拒绝后零执行、批准后仅执行一次。

至少验收：三种执行器分别使用银河、DeepSeek、OpenAI；读取含随机证据编号的日志、激活同一个 Skill、调用 MCP；浏览器检查工具卡片、实际执行器与模型，刷新后回放；取消一个会话并确认另一个并发会话正常完成；制造不可用主端点并确认实际备用模型出现在回答及 trace 中。只收到模型文本或容器 healthy 不算完整验收。

模型切换由 Magpie 按单次请求处理。Raven 不会在工具已执行后重跑整个 Agent。实际模型取自 `X-Magpie-Provider` / `X-Magpie-Model`，请求的路由组保存在 `requested_model`；两者可能不同。取消会关闭本次代理与 CLI 进程组，历史 trace 和取消终态继续保留。BugFix 完成后的详情也使用同一 trace 组件。

### 供应商停用与错误排查

若 Magpie 中关闭了 OpenAI，但某个 Agent 的模型覆盖仍为 `raven-openai/gpt-6.1-terra`，请求会被 Magpie 拒绝（HTTP 404，`provider switched off`）。显式模型 ID 不表示自动选其他供应商。清除该 Agent 的模型覆盖即可继承默认模型；需要自动切换时，在 Magpie 创建含多个模型的路由组，并在 Raven 选择 `group/<id>`。仅停用供应商不会自动修改 Raven 已保存的模型覆盖。

三种执行器均应报告 HTTP 状态、执行器、请求模型及可识别的停用原因。桥接层仅输出自有的双语诊断，不持久化原始上游错误正文或 CLI stderr；结构化 CLI 错误终态也不会被后续的 exit code 覆盖。成功重试会清除之前的网关失败，避免把后续工具错误误归因于旧请求。

### 银河优先、固定备用与慢速保护

`python scripts/configure-magpie-task-routing.py` 预览配置，追加 `--apply` 才保存。它将四个 `raven-task-*` 组改为固定顺序，并显式清空 classifier 和 rules，不再按任务复杂度、意图或图片规则分类。保存前在 `data/magpie-routing-backups/` 创建权限 0600 的私有回滚副本，其中含网关密钥，禁止提交或输出内容。供应商凭据、OpenAI 余额保护及各 Agent 执行器保持原配置。

默认入口改为 `group/raven-task-yinhe`，只含银河 `yinhe-thinking`；Raven 的 `entry_group` 与 `local_group` 同为此组。默认新任务直接尝试银河，不产生分类模型调用。银河慢速或不可用时请求 `backup_model`（脚本默认 OpenAI）。Magpie 停用供应商时会在供应商 fallback 之前拒绝直连。若备用模型或任务已固定的云端模型返回明确的停用错误（404 且包含 `switched off`），Raven 通过 `degraded_group` 重试当前推理一次，成功后固定实际模型。普通 404 和备用组错误直接返回。长期停用 OpenAI 时，可将 `backup_model` 设为 Magpie 目录中启用的 DeepSeek 完整模型 ID，避免每次切换先遇到 404。`raven-task-cloud` 按 OpenAI、DeepSeek 顺序兜底。旧 `raven-task-local`、`raven-task-intent` ID 保留为银河、OpenAI、DeepSeek 顺序兼容入口，均不再分类。

`agent_runtime.task_routing` 仅在选择其 `entry_group` 时启用。每次执行器 invocation 固定实际返回模型，工具后续请求沿用同一个实际模型；显式模型覆盖仍可退出该策略。切到备用后，即使银河恢复、冷却结束，该 invocation 也不再回到银河。并发推理在任务内串行，不同任务互不占用此锁。

- 银河首 token：从发出模型请求起 **0.5 秒**，包括等待 HTTP 响应头及首个文本、推理或工具参数输出；提前返回响应头、心跳不重置期限。Magpie 原生参数只支持整数秒，专属组保留 1 秒上限，Raven 桥接层执行更严格的 0.5 秒限制。此期限不含备用模型自身耗时。
- 生成速度：首个有效输出后观察 **0.5 秒**；短且已完成的响应立即交付，快速大块输出可提前交付。按有效内容 UTF-8 字节数 / 4 估算 token，低于 **20 token/s** 或生成空闲达到 **2 秒**视为慢速。这不是供应商 tokenizer 的精确速度。
- 输出前变慢：取消未交付推理，仅重试当前请求到备用，保留完整工具上下文，后续固定实际备用模型。非流式本地响应也必须在同一初始期限内完成，不能用提前响应头绕过保护。
- 输出后变慢：保留当前流，后续请求固定备用；不拼接答案、不重放已执行工具。当前流仍受原有传输超时约束。用户取消任务不会启动备用请求。
- 慢速或本地不可用会触发 **120 秒**共享冷却；其间新任务直接使用云端顺序组，避免每个任务重复等待银河。Redis 不可用时退化为进程内冷却。冷却结束后仅新任务恢复尝试银河。

阈值越紧，正常但稍慢的银河响应也越容易被跳过，云端调用可能增加；这些参数不是任务完成时间或质量承诺。设置变更只适用于新 invocation，已运行的任务使用原策略快照。实际模型仍取自 `X-Magpie-*`；计划切换不等同于备用已经服务。部署须让 backend、worker、worker-bugfix 使用一致的桥接实现。直接绕过 Raven 调用 Magpie 时，仅有 Magpie 自身的路由与整数秒限制。

银河真实调用还可能把 Antigravity 的 MCP `Arguments` 编码为 JSON 字符串。控制桥接层只将合法 JSON 对象解析后交给原有权限检查；畸形 JSON、数组或空值返回工具错误，不触发工具执行，拒绝权限和调用 ID 的关联保持不变。

### 会话标题独立路由

启用 Magpie 时，即时标题和回答后的会话标题都通过非流式补全生成。先请求仅含 `raven-yinhe/yinhe-thinking` 的 `group/raven-title-yinhe`。银河未能在 2 秒内返回完整标题、请求失败或没有返回文本时，改用仅含 `raven-deepseek/deepseek-flash` 的 `group/raven-title-deepseek`。两个组均无分类器和规则，并关闭组级自动重试。Magpie 不展开组成员自身的备用链。标题不会申请 OpenAI 准入，也不读写正文的银河冷却。两个模型都无法提供标题时，沿用即时摘要截取用户输入、会话标题保留原值的行为。

升级现有部署时，先用新版代码在现有 Compose 网络执行 `python scripts/configure-magpie-task-routing.py --titles-only` 检查计划，追加 `--apply` 仅保存这两个组，再切换后端。脚本会保留旧标题组的私有备份。已有组按备份恢复，新建组可在旧后端恢复后删除。使用默认银河和 DeepSeek 模型执行完整配置时也会创建标题组。

### OpenAI 真实余额门槛

可选层 `docker-compose.magpie-balance.yml` 在 Magpie 与 OpenAI 之间运行内部 `openai-balance-guard`，不发布宿主端口。设置 `OPENAI_BALANCE_TASK_CALLER_SHA256` 启用任务模式。可能使用该 OpenAI 供应商的 Agent 在启动执行器前核验准入。门禁从 Magpie 账本读取该 OpenAI 供应商的已计价花费，从上次实查余额扣减此后的用量。第一次任务和上次实查满 **12 小时**后的首个任务会查询 OpenAI，单次预算为 **2 秒**。空闲时没有定时请求。

估算降到 **20 USD** 时提前实查。在缓冲区内实查确认余额后，每再消耗 **1 USD** 或触及 **15 USD** 时再次复核，以先到者为准。账本缺失、回退或出现新增未计价用量也需要复核。连续账本异常或实查失败时，异常查询至少间隔 **15 分钟**，并遵守上游 429 的 `Retry-After`。复核必需但无法完成时拒绝 OpenAI。任务内的模型请求、工具续接、执行器重试和模型切换复用本次决定。

核验低于 **15 USD** 时门禁返回 402，恰好 15 USD 允许请求；无有效准入决定时返回 503。Magpie 使用既有 DeepSeek fallback，Raven 固定实际备用模型并继续执行。只有本次任务的有效决定可以放行。未配置任务模式的部署继续采用逐请求校验。

余额来源是登录后账单页实际使用的 `https://api.openai.com/v1/dashboard/billing/credit_grants` 的 `total_available`，已与页面余额核对。`wallet.balance` 不含所有赠送额度，不能代替它；公开 Costs API 给的是消费金额，也不是余额。这个 dashboard 接口不是稳定的公开 API，登录凭据失效或接口变化时会暂停 OpenAI，直到重新接入有效来源。这是严格模式的预期行为。

私有 JSON 文件含 `authorization`（账单来源的 Bearer 凭据）、`organization`（匹配 API key 的组织）和 `api_key_sha256`（该推理 key 的完整 SHA-256 摘要）。文件权限 0600，父目录 0700，放在仓库之外；不要输出、提交或粘贴到聊天。账单凭据只发送到固定账单端点，推理 key 只发送到固定 OpenAI API 源站，二者都不跟随重定向。新增或轮换推理 key 时必须同步指纹及组织校验，不能只更改 Magpie key。

设置 `RAVEN_BALANCE_GUARD_IMAGE` 为包含 `app/services/openai_balance_guard.py` 的后端镜像，`OPENAI_BALANCE_SOURCE_FILE` 为私有 JSON 的绝对路径。在**现有部署的完整 Compose 参数后**追加本层，只启动 `openai-balance-guard`；保留已有部署的镜像及覆盖层。服务使用移除全部 capabilities、只读文件系统的 root 身份读取 0600 secret。`/health` 只表示进程健康，并给出最后余额检查时间与决策；它不表示余额仍可用。

启用任务模式时，将 `OPENAI_BALANCE_TASK_CALLER_SHA256` 设为 Raven 在 Magpie 中使用的 caller key 的完整 SHA-256 摘要。部署包含任务准入的 guard、backend、worker、worker-bugfix 镜像，并在 **Raven · OpenAI 官方** 供应商的请求头透传列表加入 `X-Raven-OpenAI-Admission-Token`。只给该内部转发供应商添加此请求头。变更 caller key 时同步更新摘要。上线后用 `/health` 的 `balance_lookups` 和 `forwarded` 验证多轮任务只增加一次账单请求。

确认服务健康后，先在 Magpie 自己的私有数据卷备份 `providers.json`，再执行：

```sh
magpie provider fallback raven-openai raven-deepseek/deepseek-flash
magpie provider set raven-openai \
  responses=http://openai-balance-guard:8099/v1 \
  balance=http://openai-balance-guard:8099/balance \
  'balance.path=$balance' additional-tools=on
```

这里保留原有模型、key、压缩策略及其他供应商设置。`additional-tools=on` 显式保留 OpenAI 原域名下默认支持的动态工具。确认该供应商没有仍直连 OpenAI 的其他协议入口。使用推理 key 请求 `/balance` 可读取最近一次成功核验的真实金额和时间。任务模式下，将 Magpie 的 OpenAI 供应商的私有 Balance Token 设为与门禁匹配的 Magpie caller key，并将 Balance field 设为 `Estimated balance: estimated_balance; Last verified: $balance; Verified at: checked_at_display`，即可显示按最新账本估算的余额、OpenAI 实查余额和核验时间。面板刷新只读取 Magpie 账本，实查超过 12 小时或账本无法核对时显示「—」。真实余额和对应的账本基线保存在 `openai_balance_state` 卷中，重启可复用。门禁的 `/health` 区分实查和任务准入估算额，并分别统计查询次数。

银河内部模型不限量时，设置 `magpie provider set raven-yinhe balance=off`，关闭 OneAPI 余额探测及余额卡片。模型、key 和网关用量统计继续使用原配置。

刷新凭据后，原地写入文件会在下次请求生效；如果用原子替换更新文件，需要仅重建此服务，使 Compose secret 的文件挂载指向新文件。Magpie 的配额休息可能延迟恢复；已经转到备用模型的任务保持原选择。回滚需恢复私有备份中的供应商入口及 fallback；这样也会撤销余额保护，不能以恢复调用为由自动绕过门槛。

准入使用任务开始时的估算或实查结果。估算只计入当前 Magpie 账本中的花费，其他客户端消费、未结算用量和账单延迟由下一次实查校正。

### 六类 Agent 交叉用例

`scripts/verify-agent-model-matrix.py` 是显式运行的真实调用用例。每个单元使用独立进程/容器及私有运行配置副本，不保存管理员配置。覆盖真实 Agent 类入口、模型选择、真实 CLI 与网关、工具执行、结果解析和 trace；采用短合成提示词及本地只读设备/项目目录桩，因此不代表完整日志分析、真实设备操作或修复质量验收。

| 维度 | 用例与断言 |
| --- | --- |
| Agent | 通用、日志分析、设备、项目专家、配置管理员、BugFix 六种实际入口 |
| 执行器 | `claude_sdk`、`antigravity_cli`、`openai_agents` |
| 启用模型 | 遍历 `/v1/models` 的全部目标模型；必须有实际路由、真实工具步骤及随机证据回读，结构化 Agent 还必须解析成功 |
| 已停用模型 | 加 `--disabled`；必须指出供应商停用，没有实际路由，也不执行模型驱动的工具 |
| 路由组 | 已停用 OpenAI 放首位、启用模型放后位；`--actual-model` 指定备用模型，断言 requested 与 actual 分别正确 |
| 继承 | 单独覆盖执行器后修改默认模型，Agent 必须继承新模型；配置保存及启动用例另有单元回归 |

在具有同版本 CLI、网关网络访问及隔离数据目录的验收容器中运行单元，例如：

```sh
PYTHONPATH=/app RUNTIME_SETTINGS_PATH=/run/runtime.private.json \
  python scripts/verify-agent-model-matrix.py \
  --agent device_agent --executor antigravity_cli \
  --model raven-yinhe/yinhe-thinking --output /evidence/device-yinhe.json
```

运行配置副本包含 caller key，应只读挂载、限制文件权限，不提交。矩阵运行时保持已停用供应商关闭，不能把预期失败列计作模型成功调用。新增供应商/模型后扩展目标列表重跑，不能用三家现有模型的结果推定所有未来模型都支持工具或图片输入。

### OpenAI Agents SDK 本地验收（2026-11-09）

在 ARM64 本地 `raven-magpie-local` 栈完成以下验证，未部署生产：

- 六类 Agent × 银河、DeepSeek、OpenAI 三个模型入口，18 项均取得工具执行和随机证据结果。15 项全程使用指定模型；OpenAI 入口的项目专家、配置管理员和 BugFix 三项因现有余额来源查询不可用，经既有 Magpie 策略转到 DeepSeek。原始严格模型断言保留为失败，另行核对实际备用路由及结果，不将它们计作 GPT 全程成功。
- 设备权限拒绝时零执行，批准后执行一次；使用本地设备桩，没有向真实设备下发命令。
- Ego Lite 验证全局及单 Agent 执行器保存、刷新、真实调用、历史回放和三个执行器的切换。OpenAI 项目专家通过 Skill → Read → MCP 取得正确日志证据；一个会话取消时另一个 Claude 会话正常完成，取消后可继续追问，再切回 Antigravity 成功。验收后恢复原有全部执行器/模型选择。
- 后端针对执行器、桥接、路由和运行配置的 208 项回归通过；前端运行归属 2 项测试、类型检查和生产构建通过。Skill 链接回归覆盖只读加载、拒绝共享包写入和拒绝新增越界链接；取消回归还覆盖 shell 已退出但子进程仍持有输出管道的清理。

这些结果验证当前 Magpie 部署的接入与生命周期，不等同于所有上游模型能力、完整业务质量或 AMD64 执行验收。

## 回滚与边界

先把默认执行器改为 Claude SDK，并清除 Antigravity / OpenAI Agents SDK 覆盖，再关闭「通过 Magpie 路由模型」；可以同一次保存。新任务恢复原有端点配置，正在运行的任务保持原选择。不要删除 `magpie_data`，否则 OAuth 与路由状态会丢失。

独立部署用不同 Compose project、端口、数据卷和管理员配置；不要复用运行中的实验卷。此功能不修改默认关闭的 Claude SDK 性能实验开关，不构成该性能实验的验收。生产升级需要另行部署授权。

本轮本地镜像和完整 E2E 在 ARM64 上验收。AMD64 下载包的 SHA-512 校验通过，但本机跨架构执行未通过，因此不将其记为 AMD64 运行验收；部署 AMD64 主机时需执行镜像构建中的版本检查及上述 E2E。


## 图片输入

启用 Magpie 后，Raven 保存并传递原图，跳过 Raven 的独立 OCR 预处理。此行为由网关开关决定，旧主供应商为银河时也生效。OpenAI Agents SDK 和 Claude SDK 将图片块放入请求；Antigravity 的 Gemini 请求由本次运行的桥接层补入经过后端校验的图片。

Sol 与官方 `raven-deepseek/deepseek-flash` 直接接收图片。银河等纯文本模型由 Magpie「Settings → Models → Image recognition」指定的视觉模型生成描述，自动模式使用可用视觉模型。需要继续使用 Qwen 时，在 Magpie 添加对应视觉端点并选择它。该设置关闭且候选均为纯文本时，图片请求会明确失败。

已有部署需把 DeepSeek provider 的模型列表、路由组和 fallback 中的旧 Flash ID 更新为 `deepseek-flash`，刷新 Raven 模型目录，并核对图片输入能力。自定义代理仍应按实际端点能力设置。已有会话的原图按授权历史元数据恢复，当前图片优先，总数受现有图片数量限制约束。
