# AI-Ops Pro — 开发技术档案（供 AI / 维护者阅读）

本文档记录**当前仓库已实现行为**与设计意图，便于后续迭代对齐上下文。**非用户手册**；与代码冲突时以代码为准。

---

## 技术栈声明

| 端 | 技术栈 |
|----|--------|
| **client_exe** | **Python**：`tkinter` UI，`requests`（网络请求在独立线程），`Pillow` 图像，`paramiko` SSH，可选 `fastmcp`；**`runtime_env`**：DLL/网络预检、`.runtime` 流式下载与 MD5、`runtime_exec` 本地执行。 |
| **admin_server** | **Java**：Spring Boot **3.5.6**（`spring-boot-starter-web`、`spring-boot-starter-webflux`），**Spring Data JPA**，**SQLite**（`hibernate-community-dialects`），**Thymeleaf** 管理台；构建目标 **JDK 25**（`pom.xml` `java.version=25`）。**Lombok 1.18.38** 经 **`maven-compiler-plugin`** 的 **`annotationProcessorPaths`** 参与编译（JDK 25 下避免未生成 getter/builder）。 |

---

## 已实现逻辑：client_exe

### 登录与授权码校验

- **解码**：`decode_auth_pack()` — `Base64` → UTF-8 字符串 → 按 `|` 拆分为 `(base_url, license_id)`；所有请求前缀为 `base_url`。
- **顺序**：「登录并自检」→ 主线程解码成功 → 打开预检窗口 → 工作线程 **`runtime_env.run_preflight`**（DLL / 网络 / manifest 中 `required` 组件）→ 通过后同线程 **`POST /auth`**，体为 `licenseId`、`mac`、`computerName`、`localIp`、`clientVersion`。
- **结果**：成功经队列投递 **`auth_ok`**，写入 `_session_base`、`_session_license_id`、`_runtime_manifest`（若预检返回），再 **`_start_heartbeat`**。

### 心跳机制

- 循环：约 **30s** 间隔（`threading.Event.wait(30)`），请求 **`POST /heartbeat`**。
- **进程退出**：仅当 **HTTP 403** 且 JSON 含 **`revoked: true` 或 `quotaExhausted: true`** 时 **`sys.exit(1)`**（见 `_heartbeat_must_die`）。
- **版本**：`versionMismatch` 时走 **锁定 UI**（`lock` 队列），不以此条件 exit。

### 对话与工具

- **`/v1/chat`**：`messages` 为 OpenAI 格式 JSON（含 `tool_calls` / `tool` 轮询）。
- **请求体体积（防 6MB 级 400）**：`_compact_messages_for_upstream` 对 **`system×2 + chat_messages`** 做深拷贝后压缩，目标约 **`_CHAT_BODY_BUDGET_BYTES`（5_200_000）**；与 `licenseId`+`mac` 同结构 **`json.dumps` 字节数**估算。顺序：**去掉历史 user 多模态中的图片**（仅保留最近一条 user 多模态中的图）、**截断较长 tool 文本**、**截断较早 user/assistant 纯文本**、**按轮从最早丢弃**（在两条 system 之后）、必要时硬截断 tool。本地 **`chat_messages`** 不删，仅影响当次 POST；首次压缩时 **`_uiq` 提示** `chat.context.trimmed`。
- **慢响应（约 30s）**：`POST` 前后计时 **`elapsed ≥ _STALL_SLOW_SECONDS`** 时橙色 **`chat.stall.wait_hint`**；若本轮有 **assistant 文本**且慢，或 **有 tool_calls 且慢**（工具跑完后），向 **`chat_messages` 追加** `chat.stall.user_followup`（user），再进入下一轮；**`max_rounds`** 提到 **12**；空文本回复不注入，避免死循环。
- **运维日志颜色**：`_append_log(text, kind)` / `_uiq.put(("log", …, kind))` — `user` / `assistant` / `tool` / `info` / `error` / `stall`；`ScrolledText.tag_configure` 对应前景色。
- **集群上下文**：客户端在每次 POST 前构造 **`_messages_for_chat_api()`**，在 `chat_messages` 前插入 **两条** **`role: system`**：① 集群 SSH 行摘要（别名、host:port、用户、enabled、online；**不含密码**），并提示模型对「测试连接」类请求直接调用 **`ssh_execute` / `exec_ssh_batch`**；② **`chat.context.verify`**（运维约定、退出码校验、**`ops_log.md`** 摘要）。
- **`ssh_execute` / `exec_ssh_batch`**：`paramiko`。**对话工具链**（`_run_chat_tool_loop`）传入 **`stream_cb`** 时：`exec_command(..., get_pty=True)`，循环 **`channel.recv()`** 边读边 **`uiq.put(("ssh_stream", chunk))`**；左栏 **`ScrolledText`**（Notebook「SSH 实时」页）主线程追加。无回调时仍 **`stdout.read()`/`stderr.read()`** 一次性返回（MCP 等路径）。**`run_ssh_batch_on_rows`** 在流式模式下按主机**串行**执行并带主机头；非流式仍 **ThreadPoolExecutor** 并行。
- **`ops_log.md`**：工具执行成功后 **`_append_ops_md`** 将工具名、参数 JSON、输出（截断）追加到 **`local_vault.aiops_dir() / "ops_log.md"`**（UTF-8）。
- **`runtime_exec`**：`runtime_env.runtime_exec_local`，按需 **`ensure_artifact_on_demand`**，在 `.runtime/{artifact_id}/` 下 **`cmd /c`**（Windows）执行。

### 服务器资产同步（控端数据库）

- **实体**：`ServerAsset`（`server_assets` 表）多对一关联 **`AuthCode`**；字段 **alias / ip / port / username**；**不存密码**（实体注释与安全红线）。
- **REST**：`ServerAssetApiController` — **`POST /api/assets/list`**、`POST /api/assets`、`PUT /api/assets/{id}`、`DELETE /api/assets/{id}`；请求体含 **`licenseId` + `mac`**，经 **`AuthCodeService.requireUsable`** 鉴权。
- **客户端**：**`server_assets_api.py`** 封装 list/create/delete；**登录成功**后后台线程 **拉取** 清单，经队列 **`merge_assets`** 合并到 **集群 UI**（按 host+port+user 去重并写入 **`_server_asset_id`**）；用户 **添加** 集群行后 **`create_asset`**；**删除** 行且存在 **`_server_asset_id`** 时 **`delete_asset`**。SSH 密码仍只写入 **`local_vault`**。

### MCP（FastMCP）

- **`FastMCP("OpsPro-Agent")`**：工具含 **`exec_ssh_batch`**、**`cluster-exec`**、**`list-servers`**、**`test-servers`**、**`probe-server`**、**`ssh_execute`**、**`web_verify`** 等；均先 **`_validate_mcp_auth_code`**（`/heartbeat`）。
- **传输**：GUI 启动时 **`mcp.run(transport="sse", host=AIOPS_MCP_BIND, port=…)`**，默认 **`AIOPS_MCP_BIND=0.0.0.0`**（全网卡监听），**`AIOPS_MCP_PORT`** 默认 **8765**；界面展示的 MCP URL 为 **`http://{get_local_ip()}:{port}/sse`**（非 127.0.0.1）。环境变量 **`AIOPS_MCP_SSE`**；**`AIOPS_MCP_STDIO=1`** 时仅 stdio 模式运行 MCP（无 GUI 主循环）。

### UI 线程模型

- 网络、预检下载、对话循环均在 **后台线程**；经 **`queue.Queue`** 更新主线程日志、进度条、Token 标签，避免 Tk 卡死。

### 界面语言（客户端）

- **`ui_i18n`**：语言偏好 **`load_ui_locale` / `save_ui_locale`**；**`AiOpsClientApp._apply_i18n`** 同步 **Label / Button / LabelFrame / 窗口标题**；**`decode_auth_pack(..., locale)`** 错误文案随当前语言。

---

## 已实现逻辑：admin_server

### 多厂商 Key 路由（Failover）

- **类**：`MultiProviderRelayService`。
- **数据源**：`AiProviderRepository.findByActiveTrueOrderBySortOrderAscIdAsc()`。
- **行为**：对 **`/v1/chat`**、**`/v1/vision`** 依次用每条 **active** 线路构造 **`WebClient`** 调用上游 **`/chat/completions`**；当前线路失败（异常或错误 JSON）则 **log 并尝试下一条**，全部失败则返回网关错误。
- **模型**：请求体若带 **`model`** 则优先，否则用线路默认 **`model`**。
- **工具注入**：服务端拼装 **system 提示词** 与 **tools**（`ssh_execute`、`runtime_exec`），客户端无法篡改。

### Token 审计

- 解析响应 **`usage`**，将 **`total_tokens`**（及兜底逻辑）累加到 **`AuthCode.usedTokens`**，并同步累加 **`AuthCode.lifetimeUsedTokens`**（**「重置消耗」** 只将 **`usedTokens`** 置 0，**不**清零 **`lifetimeUsedTokens`**）；剩余额度参与 **`/auth`/心跳/对话** 返回值。
- **管理端「运行日志 AI 分析」**：`ManageLogAnalysisService` 在 **`POST /manage/logs/analyze`** 成功解析上游 **`usage`** 后，对 **`aiops.manage.log-analysis-license-id`**（**`ADMIN_LOG_ANALYSIS_LICENSE`**）配置的 **UUID** 调用 **`AuthCodeService.recordUsage`**（与客户端中继同一聚合逻辑：**`ModelUsageStat`** 同步增加）。该 UUID 须在库中存在且非吊销、未过期、额度未用尽；**不校验 MAC**（仅服务端扣费）。未配置该属性时接口返回错误码，前端仅展示配置提示。
- **额度用尽**：**`recordUsage`** 在 **`usedTokens` 达到 `totalQuota`** 时将状态置为 **`QUOTA_EXHAUSTED`**（未人工作废时），**`heartbeat`** 在已用尽时也会同步该状态；**`/auth`** 对 **`QUOTA_EXHAUSTED`** 与 **`isQuotaExhausted`** 返回 **`quota_exhausted`**，**`requireUsable`** 拒绝对话/视觉。
- **授权码期限**：**`generateEncodedAuthPack(totalQuota, validityHours)`** 将 **`expiryDate`** 设为 **`Instant.now().plus(h, ChronoUnit.HOURS)`**；有效时长钳制在 **1～maxValidityHours**（配置 **`aiops.auth-code.max-validity-hours`** / **`AIOPS_AUTH_MAX_HOURS`**，默认 **168**）；未传或非法时使用 **`defaultValidityHours`**（默认 **6**）。表单提交由 `ManageConsoleController` 与前端共同校验（小时 1–24、超 24 用天等）。

### 国际化（管理端）

- **资源**：`messages.properties`（与简中同文案，作默认回退）、`messages_zh_CN.properties`、`messages_en.properties`；Maven **`maven-resources-plugin`** 使用 **UTF-8**。
- **`MessageSourceConfig`**：显式 Bean **`messageSource`**，**`ReloadableResourceBundleMessageSource`**，`basename` **`classpath:messages`**，**UTF-8**，`cacheSeconds=0`（开发期便于热读）；避免仅用 JDK `ResourceBundle` 时在部分环境下出现 **`??key??`** 未解析。
- **`LocaleConfig`**：**`SessionLocaleResolver`**（默认 **`Locale.SIMPLIFIED_CHINESE`**）、**`LocaleChangeInterceptor`**（参数 **`lang=zh_CN`** \| **`en`**）。
- **模板**：**`login.html` / `index.html` / `providers.html` / `logs.html`** 等使用 **`#{...}`**；侧栏或页内语言链接。
- **HTTP**：**`server.servlet.encoding`**、**`spring.thymeleaf.encoding`** 为 UTF-8（见 **`application.properties`**）。

### 嵌入基址（授权码中的 Base URL）

- **配置**：**`aiops.public-base-url`**，环境变量 **`AIOPS_PUBLIC_BASE_URL`**（未设置则为空字符串绑定）。
- **`PublicBaseUrlService.effectiveBaseUrl()`**：若配置**非空**，去掉尾部 `/` 后原样使用；若**为空**，则 **`http://<本机局域网 IPv4>:<当前嵌入式 Web 端口>`**。
- **`LocalIpv4Address.primaryLanOrNull()`**：枚举网卡，取非回环、非链路本地的 **IPv4**，优先 **RFC1918 私网**（10/8、172.16–31、192.168/16）；与管理员浏览器 **RemoteAddr** 无关。无可用地址时回退 **`127.0.0.1`**。
- **端口**：**`ServletWebServerApplicationContext.getWebServer().getPort()`**。
- **调用处**：管理页展示（**`ManageConsoleController`**）、生成授权码（**`AuthCodeService.generateEncodedAuthPack`**）。

### 管理台 UI（授权码 / 厂商 / 运行日志）

- **布局**：**`static/css/manage-shell.css`** + **`templates/manage/fragments.html`** 片段 **`sidebar(activeNav)`** — 业务页 **`/manage`、`/manage/providers`、`/manage/logs`、`/manage/login`** 等使用 **左侧边栏**（授权码、AI 厂商、运行日志、语言、账号），主区 **`manage-main`**。
- **视觉**：与 shell 组合的 **`templates/manage/login.html`、`index.html`、`providers.html`、`logs.html`** 等采用暗色玻璃风（渐变背景、半透明卡片、霓虹主色按钮），与 **Kling（kling.ai/app）** 类产品系观感接近；与 Thymeleaf + Vue3 并存。
- **授权码页**：**Token 总额度** + **有效时长（小时）**；说明文案随语言切换。
- **授权码一键复制**：两处复制入口
  - 「新生成的授权码」卡片：直接复制 `generatedPack` 文本框内容。
  - 列表行按钮：复制 `Base64(baseUrl|licenseUuid)`（由后端 `AuthCodeService.encodeAuthPack` 生成，不在 Thymeleaf 中直接调用 `java.util.Base64`）。
- **实时状态刷新**（无需手动 F5）：
  - 新增接口 **`GET /manage/auth-codes/live`**（`ManageConsoleController.liveAuthCodes`），返回 `rows[]`（含 **`lifetimeUsedTokens`**、**`createdAtText`** 等；在线判定与 `OpsConsoleController` 一致）。
  - `index.html` 端每 **5 秒** `fetch('/manage/auth-codes/live')`，仅重绘 `tbody#codesTableBody`，不整页重载，减少对表单输入影响。
  - 轮询保护：`refreshInFlight` 防并发请求，`document.visibilityState !== 'visible'` 时跳过刷新，页面显示“自动刷新状态”文案（更新中/已更新/失败重试）。
  - 行内「作废 / 重置消耗」确认逻辑改为事件委托，确保动态重绘后仍生效。
  - **中控台**链接仅 **`online=true`**（心跳 **90s** 内）可点；离线为灰色 **`span`**；`GET /ops/console/{code}` 服务端同样校验在线，防直连 URL。
  - **详情**弹窗：**累计消耗**（`lifetime_used_tokens`，**重置消耗**不清零）、**创建时间**；**`AuthCodeLifetimeBackfill`** 启动时若旧库 `lifetime_used_tokens` 为 0 且 `used_tokens>0` 则对齐一次。
  - **SQLite 升级**：若 Hibernate `add column not null` 失败（旧版 SQLite），需手工执行  
    `ALTER TABLE auth_codes ADD COLUMN lifetime_used_tokens INTEGER NOT NULL DEFAULT 0;`
- **厂商页**：**Base URL** 下拉 + 可编辑文本框；文案中英切换。
- **运行日志**：**`GET /manage/logs`**（`ManageConsoleController.logsPage`）、**`GET /manage/logs/api`** 分页 JSON；表 **`admin_error_logs`** 实体 **`AdminErrorLog`**（级别 **INFO / WARN / ERROR**）。**`AdminErrorLogService`**：`recordInfo` / `recordWarn` / `recordError`；**`ClientApiController`** 在中继成功时 **`recordInfo`**（如 **`RELAY_CHAT` / `RELAY_VISION`**），失败时 **`recordError`**。
- **日志 AI 分析**：**`POST /manage/logs/analyze`**，请求体 **`AnalyzeLogsRequest`**（`ids` 或 `page+size+license+level` + 可选 `question`）。**`MultiProviderRelayService.chatCompletionsPlain`**：上游 **`/chat/completions`** **不携带 tools**（与客户端中继的 **`chatOnce`** 区分，避免巨大 schema）。业务 **`ManageLogAnalysisService`** 组 Prompt、Failover、成功后 **`recordUsage`** 至 **`log-analysis-license-id`**。

### 国际化（客户端）

- **`ui_i18n.py`**：`STRINGS` 表 **`zh` / `en`**；**`.aiops/ui-locale.txt`** 持久化；顶栏 **简体中文 / English** 下拉触发 **`_apply_i18n()`** 刷新标签与 `messagebox` 所用字符串（异步日志中固定字符串通过 **`uil.t(loc, key)`** 按切换前 locale 生成，可接受）。

### 安全与路由

- **`ManageAuthFilter`**：仅 **`/manage/**`** 需 **`ADMIN_USER` + `ADMIN_PASS`**（或 `aiops.manage.username` / `aiops.manage.password`）；浏览器 Session；或 **`Authorization: Basic`** / **`X-Admin-User` + `X-Admin-Password`**。
- **公开 API**：**`/auth`**、**`/heartbeat`**、**`/v1/*`**、**`/api/sys/*`**（manifest / 流式下载）、**`/api/assets/**`** 不走管理台登录（由 **`licenseId` + MAC** 与授权状态校验）。

### 运行时下发

- **`GET /api/sys/manifest`**：`aiops.runtime-repo-dir` 下 **`manifest.json`**。
- **`GET /api/sys/download/{artifactId}`**：按 manifest 映射 **`fileName`**，**`StreamingResponseBody`** 大块流式写出，防路径穿越（`RuntimeBundleService`）。

---

## 待办事项（Next Steps）

| 方向 | 说明 |
|------|------|
| **环境自愈（DLL 自动补全）** | 现状：预检仅 **检测** Windows 常见 DLL。规划：缺失/版本不符时从 **受信源** 拉取或引导修复（需签名、策略与风险提示）。 |
| **动态工具下发（增强）** | 现状：manifest + **`required`** 预拉 + **`runtime_exec`** 按需下载。规划：管理台 **上传 zip**、**版本/diff**、**灰度**；与 AI 工具声明更细粒度绑定（按任务类型声明依赖）。 |

---

## 变更轨迹（简要）

- 早期：内存授权 + 单 Key 中继（已移除）。
- 当前：SQLite **`AuthCode` / `AiProvider` / `ServerAsset`**、Base64 授权包、多厂商 Failover、Thymeleaf、`/api/sys` 流式下发、**`runtime_env`** 预检。
- 客户端：**`/api/assets`** 与授权码绑定同步集群元数据；**`/v1/chat`** 注入集群 system 摘要；**MCP SSE** 与本机工具链；管理端 **`JAVA_HOME` / `mvn` 须 JDK 25** 以匹配 `admin_server` 的 `--release 25`（Spring Boot 已升至 **3.5.6** 以兼容 JDK 25）。
- 管理端体验：授权码列表新增**一键复制授权码**与**5 秒自动刷新设备状态**（接口：`/manage/auth-codes/live`）；**控制台仅在线可进**、**详情/累计消耗**、**`lifetime_used_tokens`** 与 SQLite 迁移注意。
- 管理端体验（补充）：服务端端口默认改为 **3002**；授权码列表新增状态筛选（全部/仅启用中/仅作废）且自动刷新后保持筛选；详情弹窗新增 UUID + 授权码文本与复制按钮；`REVOKED` 行动作改为 **启用**；新增延长有效期（小时或天，单次最多 30 天）与追加 Token 额度入口（`/manage/auth-codes/extend`）。
- 管理端用量统计：新增 **`model_usage_stats`** 聚合表（按 provider+model 统计 `totalTokens/requestCount/lastUsedAt`），`AuthCodeService.recordUsage(...)` 在记录授权码消耗时同步聚合；新增接口 **`GET /manage/usage-models?page&size`**（仅 `totalTokens>0`，按 tokens 降序）；管理页新增“模型消耗统计”卡片，默认每页 4 条并显示总 tokens。
- 管理端筛选与默认值：授权码列表新增 **UUID 关键字搜索**（与状态筛选叠加）；`/manage/auth-codes/generate` 将本次 `validityHours` 回写为新的默认时长，后续生成沿用（无需每次重填）。
- 客户端授权体验：连接栏新增当前授权 UUID 展示与一键复制，新增“更换授权”按钮；客户端本地持久化最近成功授权码与会话改为 **加密 SQLite**（`.aiops/state.db`，Fernet 密文），重启后自动带入并自动登录，仅在手动“更换授权”时清除；旧版明文文件启动后一次性迁移并删除。
- 客户端连接栏增强：授权信息条上移到主区域上方；新增展示 **累计消耗**、**消耗/额度**、**剩余到期时间**。后端在 `/auth` 与 `/heartbeat` 响应中补充 `usedTokens/totalQuota/lifetimeUsedTokens/expiryAt` 字段，客户端按心跳实时刷新。
- 管理端延长表单修正：`addHours` 最小值改为 `0`（并去除 hours/days/tokens 的 required），支持“仅填天数（如 +1 天）”通过前端校验。
- 客户端自愈能力：新增对话工具 **`client_install_deps`**，可在客户端本机自动执行 `pip install -U` 并可选 `playwright install chromium`；服务端 `MultiProviderRelayService` 同步注入该工具定义与提示词策略，遇到缺库/缺插件时优先自动补齐后重试任务。
- 管理端前端（持续迁移）：`manage/index.html` 核心交互切换为 **Vue3** 数据驱动（生成授权码区、用量分页、实时状态表、详情弹窗）；新增“设为默认时间”接口 `POST /manage/auth-codes/default-validity`，并落实时长策略：小时仅 1–24、超过 24 需按天、默认值上限 7 天（`max-validity-hours` 默认 168）。
 - 管理端前端（继续迁移）：`manage/providers.html` 同步接入 **Vue3**（厂商列表渲染、启用/停用/删除动作、Base URL 厂商下拉与自定义输入联动）；`ManageConsoleController.providers` 新增 `providersRows` 视图数据，避免模板直接依赖实体渲染细节。
- 管理端 **运行日志**：INFO 级别入库、**`/manage/logs`** 侧栏布局、**`POST /manage/logs/analyze`** + **`ManageLogAnalysisService`** + **`chatCompletionsPlain`**；**`AiOpsProperties.manage.logAnalysisLicenseId`** / **`ADMIN_LOG_ANALYSIS_LICENSE`**；`docker-compose.yml` 注入可选环境变量。
- 客户端 **对话**：JSON 体积压缩（防 ~6MB）、运维日志分色、**≥30s** 慢响应自动 user 追问与 **`ui_i18n`** 文案 `chat.context.trimmed` / `chat.stall.*`。
 - 管理端构建：`admin_server` 升级 **Spring Boot 3.5.6**，`<java.version>` 提升至 **25**（Maven 编译/运行需本机 **JDK 25** 与 `JAVA_HOME` 一致）。
- 客户端：左栏 **SSH 实时 / 截图** Notebook；**SSH 流式**；**`ops_log.md`**；**登录后隐藏授权行**、**连接信息条**（本机 IP + 集群摘要，**不展示控端 URL**）、**对话中断/回车发送/附图拖拽与选择**、**PTY 键盘输入回传**、**SFTP 传送文件**；MCP **绑定 0.0.0.0**、展示 **本机局域网 IP**。
- 管理端 i18n：显式 **`ReloadableResourceBundleMessageSource`** + **`messages.properties`** 回退，UTF-8 全链路。
- 嵌入基址：未配置 **`AIOPS_PUBLIC_BASE_URL`** 时按 **本机局域网 IPv4 + 端口** 自动生成（**`PublicBaseUrlService`** / **`LocalIpv4Address`**）。
- **2026-03-30（wcy）**：完整按文件说明见下方 **「2026-03-30 变更归档」**；**.gitignore** 排除管理端 `*.log` 与 **`client_exe/.aiops/`**。
- **2026-03-31**：管理台 **`login` / `index` / `providers` / `logs`** 与 **`manage-shell`** 侧栏组合、暗色玻璃风视觉；**`/manage/logs`** 运行日志（INFO/WARN/ERROR）与可选 **AI 分析**（**`log-analysis-license-id`** / **`ADMIN_LOG_ANALYSIS_LICENSE`**）；**`admin_server/pom.xml`** 固定 **Spring Boot 3.5.6**、**JDK 25**、**Lombok 注解处理器路径**；**`ManageConsoleController.providers`** 单次查库 **`providersRows`** 供 Vue 渲染；**README / README_EN / 本文档** 补充 Gitee 地址、JDK25+Lombok 编译提示、**`max-validity-hours`** 文档与 UI 说明。
- **管理端 Docker**：根目录 **`docker-compose.yml`** 编排 **`admin_server/Dockerfile`**（多阶段 **Maven + JDK25** 构建，**eclipse-temurin:25-jre-noble** 运行；**tini** 作 PID1）；数据卷挂载 **`/app/data`**（SQLite + `runtime-repo`）；环境变量与 **`README`** 快速开始中的 Docker 小节一致。
- **对外文档**：**`README.md` / `README_EN.md`** 在架构图后增加 **逻辑分层说明** 与 **技术栈·版本表**（Java/Spring Boot/SQLite/Thymeleaf/Vue3/MCP/Python 依赖及 Docker 基镜像），便于对外介绍与投标材料引用。

---

## 2026-03-30 变更归档（提交人：wcy）

### 总览

- **管理端（admin_server）**：双控 **中控台** `GET /ops/console/{licenseUuid}`（`OpsConsoleController` + `templates/ops/console.html`）、**WebSocket 中继**（`ops/*` 与浏览器/客户端会话）；**公网/WAN 能力**（`wan/*`：`WanOpsService`、`WanSshService`、`WanPlaywrightService` 及 REST：`WanMcpController`、`WanOpsApiController`）；授权码 **累计消耗** `lifetime_used_tokens`、启动回填 **`AuthCodeLifetimeBackfill`**；管理页 **实时刷新**、**详情弹窗**、**ManagePrincipalVerifier** 等会话校验增强；**资产同步 DTO** `AssetSyncItem`；**`MultiProviderRelayService`** 等与对话/视觉中继相关调整。
- **客户端（client_exe）**：SSH 流式 **PTY 下支持键盘输入**（`_ACTIVE_SSH_STDIN_QUEUE` + `_drain_ssh_stdin_to_channel`，左侧「SSH 实时」可交互 sudo 密码等）；**SFTP 上传**（`_sftp_put_impl`、传送文件按钮）；**中断对话** 关闭 `_ACTIVE_SSH_CLIENT`；**连接栏不展示控端 IP**；**`server_assets_api.py`** 与 **`local_vault`** 集群密码/资产协同；**`ui_i18n`** 增补 SFTP/中断等文案；**`AI_Ops_Pro_v2.2.spec`**、**`install_playwright_env.ps1` / `.sh`** 脚本；移除旧 **`dist/AI_Ops_Pro_v2.1.exe`** 二进制（改用新 spec 重打）。
- **仓库**：**`.gitignore`** 忽略 `admin_server/*.log` 与 **`client_exe/.aiops/`**（本地盐与 `ops_log.md` 等）。

### 按文件说明

| 文件 | 更新内容 |
|------|----------|
| **README.md** | 与当前功能对齐的说明更新（含 SSH 交互、资产、中控台等表述）。 |
| **README_EN.md** | 英文版项目说明（与中文版并列）。 |
| **DEVELOPMENT_LOG.md** | 本技术档案及本变更归档。 |
| **.gitignore** | 忽略管理端 `*.log`、客户端 `client_exe/.aiops/`。 |
| **admin_server/pom.xml** | Maven 依赖/插件调整（与 Spring Boot 3、WebSocket、Playwright 等一致）。 |
| **AiOpsProperties.java** | 新增/扩展配置项（公网基址、运维/WAN、时限等绑定）。 |
| **AssetUpsertRequest.java** | 资产创建/更新请求体字段。 |
| **AssetSyncItem.java**（新） | 资产同步条目 DTO。 |
| **ServerAssetDto.java** | 资产 API 返回字段。 |
| **AuthCode.java** | 授权码实体（含 `lifetimeUsedTokens` 等）。 |
| **ServerAsset.java** | 服务器资产实体字段。 |
| **ServerAssetRepository.java** | 资产查询方法。 |
| **AuthCodeService.java** | 授权码生成、编码包、额度与期限、`lifetime` 相关逻辑。 |
| **AuthCodeLifetimeBackfill.java**（新） | 启动时旧库 `lifetime_used_tokens` 与 `used_tokens` 一次性对齐。 |
| **MultiProviderRelayService.java** | 多厂商 `/v1/chat`、vision Failover 与工具注入。 |
| **ServerAssetService.java** | 资产业务与同步。 |
| **ManageConsoleController.java** | 管理台页面、`/manage/auth-codes/live` 等接口。 |
| **ManagePrincipalVerifier.java**（新） | 管理端会话主体校验辅助。 |
| **ServerAssetApiController.java** | `/api/assets` REST。 |
| **OpsConsoleController.java**（新） | 中控台页面映射，在线校验后渲染 `ops/console`。 |
| **WanMcpController.java**（新） | WAN 侧 MCP 调用入口。 |
| **WanOpsApiController.java**（新） | WAN 侧 SSH/流水线/截图等 API。 |
| **ops/OpsWebSocketConfig.java**（新） | WebSocket 注册与 STOMP/原生 WS 配置。 |
| **ops/OpsWebSocketHandshakeInterceptor.java**（新） | 握手鉴权/属性注入。 |
| **ops/OpsRelayWebSocketHandler.java**（新） | 中继消息处理。 |
| **ops/OpsRelaySessionHub.java**（新） | 会话注册与广播/点对点。 |
| **wan/PublicInetAddresses.java**（新） | 公网地址相关工具。 |
| **wan/WanSecretUtil.java**（新） | 临时凭据处理（不落库）。 |
| **wan/WanSshResult.java**（新） | SSH 执行结果封装。 |
| **wan/WanSshService.java**（新） | 管理端 JVM 内 SSH 执行。 |
| **wan/WanPlaywrightService.java**（新） | 管理端侧 Playwright/截图（若启用）。 |
| **wan/WanOpsService.java**（新） | WAN 运维门面（SSH + 可选截图流水线）。 |
| **wan/dto/*.java**（新） | WAN API 请求体 DTO。 |
| **application.properties** | 端口、编码、业务开关与 `aiops.*` 配置。 |
| **messages.properties** / **messages_zh_CN.properties** / **messages_en.properties** | 管理端 i18n 文案。 |
| **templates/manage/index.html** | 授权码列表、自动刷新、中控台链接、详情弹窗等前端。 |
| **templates/ops/console.html**（新） | 中控台页面模板。 |
| **client_exe/AI_Ops_Client_v1.0.py** | 主程序：SSH 流式 PTY 输入队列、SFTP、中断、连接栏、对话工具链、MCP 等。 |
| **client_exe/ui_i18n.py** | 中英字符串表（含 SFTP、中断等）。 |
| **client_exe/local_vault.py** | 本地 vault 与集群密码读写。 |
| **client_exe/server_assets_api.py**（新） | 控端 `/api/assets` HTTP 封装。 |
| **client_exe/requirements.txt** | Python 依赖版本。 |
| **client_exe/AI_Ops_Pro_v2.2.spec**（新） | PyInstaller 2.2 打包规格。 |
| **client_exe/install_playwright_env.ps1** / **.sh**（新） | Playwright 环境安装脚本。 |
| **client_exe/dist/AI_Ops_Pro_v2.1.exe** | **删除**（旧版单文件产物，避免仓库内二进制过期；请用 v2.2 spec 本地重打）。 |

---

## 2026-03-31（客户端稳定性与可维护性增强）

### 本次目标
- 增强客户端在长对话/上游异常场景下的可用性，避免无响应与误退出。
- 完善排障可观测性（落盘日志），便于分发后远程定位问题。
- 优化集群配置交互体验（添加后清空、默认别名自动唯一）。

### 关键变更
1. **上下文占用可视化 + 自动裁剪**
   - 新增发送栏上下文用量环（粗算 token 百分比），悬停提示预算与阈值。
   - 当本地上下文超阈值时自动丢弃最早轮次，降低触发上游长度限制风险。
2. **UI 卡顿与线程安全修复**
   - `web_verify` 超大 base64 输出改为日志摘要显示，避免 `ScrolledText` 大文本卡死。
   - 非主线程持久化时改为投递 UI 队列，主线程执行 Tk 读写，规避跨线程死锁。
3. **客户端文件日志系统**
   - 新增 `client_exe/client_file_log.py`，按体积轮转写入 `.aiops/logs/client.log`。
   - 记录启动、登录、关键错误、主动退出原因及未捕获异常（主线程/线程）。
4. **退出策略调整**
   - “对话 403”不再强制退出客户端，改为界面报错并保持窗口可用。
5. **聊天附件区可见性修复**
   - 无附件时显示占位提示，避免预览区域高度塌陷造成“对话框消失”错觉。
6. **集群添加体验优化**
   - 添加成功后清空输入框（主机/端口/用户/密码恢复默认）。
   - 别名重复时自动数字递增（如 `node` -> `node2` -> `node3`），确保可区分。

### 涉及文件
- `client_exe/AI_Ops_Client_v1.0.py`
- `client_exe/ui_i18n.py`
- `client_exe/client_file_log.py`（新）

## 2026-03-31（部署默认值与对话上传成本优化）

### 关键变更
1. **部署初始密码统一**
   - `.env.example` 默认 `ADMIN_PASS` 调整为 `admin123`。
   - `application.properties` 中 `aiops.manage.password` 的环境变量回退值调整为 `admin123`，避免未注入环境变量时为空密码。
   - 中英文 README 的 Docker 初始步骤同步说明默认密码为 `admin123`（建议首启后改密）。
2. **客户端上传窗口优化（降 token）**
   - 对话请求改为“最近窗口 + 最少保留最近 N 条”上传策略，避免每轮几乎全量上下文上送导致 token 快速消耗。
   - 新增窗口化提示文案 `chat.context.windowed`（zh/en）。

### 涉及文件
- `.env.example`
- `admin_server/src/main/resources/application.properties`
- `README.md`
- `README_EN.md`
- `client_exe/AI_Ops_Client_v1.0.py`
- `client_exe/ui_i18n.py`

---

*修改架构或协议时请同步更新本文件。*
