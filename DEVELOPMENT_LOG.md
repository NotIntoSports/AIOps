# AI-Ops Pro — 开发技术档案（供 AI / 维护者阅读）

本文档记录**当前仓库已实现行为**与设计意图，便于后续迭代对齐上下文。**非用户手册**；与代码冲突时以代码为准。

---

## 技术栈声明

| 端 | 技术栈 |
|----|--------|
| **client_exe** | **Python**：`tkinter` UI，`requests`（网络请求在独立线程），`Pillow` 图像，`paramiko` SSH，可选 `fastmcp`；**`runtime_env`**：DLL/网络预检、`.runtime` 流式下载与 MD5、`runtime_exec` 本地执行。 |
| **admin_server** | **Java**：Spring Boot 3.x（`spring-boot-starter-web`、`spring-boot-starter-webflux`），**Spring Data JPA**，**SQLite**（`hibernate-community-dialects`），**Thymeleaf** 管理台。 |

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
- **`ssh_execute`**：`paramiko`，stderr 与 stdout 一并拼入返回文本。
- **`runtime_exec`**：`runtime_env.runtime_exec_local`，按需 **`ensure_artifact_on_demand`**，在 `.runtime/{artifact_id}/` 下 **`cmd /c`**（Windows）执行。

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

- 解析响应 **`usage`**，将 **`total_tokens`**（及兜底逻辑）累加到 **`AuthCode.usedTokens`**；剩余额度参与 **`/auth`/心跳/对话** 返回值。
- **额度用尽**：**`recordUsage`** 在 **`usedTokens` 达到 `totalQuota`** 时将状态置为 **`QUOTA_EXHAUSTED`**（未人工作废时），**`heartbeat`** 在已用尽时也会同步该状态；**`/auth`** 对 **`QUOTA_EXHAUSTED`** 与 **`isQuotaExhausted`** 返回 **`quota_exhausted`**，**`requireUsable`** 拒绝对话/视觉。
- **授权码期限**：**`generateEncodedAuthPack(totalQuota, validityHours)`** 将 **`expiryDate`** 设为 **`Instant.now().plusHours(h)`**（**1～max**，默认 **6h**，**max** 默认 **24h**，提交时由 `ManageConsoleController` 与 **`AuthCodeService`** 两侧钳制）。

### 国际化（管理端）

- **资源**：`messages.properties`（与简中同文案，作默认回退）、`messages_zh_CN.properties`、`messages_en.properties`；Maven **`maven-resources-plugin`** 使用 **UTF-8**。
- **`MessageSourceConfig`**：显式 Bean **`messageSource`**，**`ReloadableResourceBundleMessageSource`**，`basename` **`classpath:messages`**，**UTF-8**，`cacheSeconds=0`（开发期便于热读）；避免仅用 JDK `ResourceBundle` 时在部分环境下出现 **`??key??`** 未解析。
- **`LocaleConfig`**：**`SessionLocaleResolver`**（默认 **`Locale.SIMPLIFIED_CHINESE`**）、**`LocaleChangeInterceptor`**（参数 **`lang=zh_CN`** \| **`en`**）。
- **模板**：**`login.html` / `index.html` / `providers.html`** 使用 **`#{...}`**；页眉语言链接。
- **HTTP**：**`server.servlet.encoding`**、**`spring.thymeleaf.encoding`** 为 UTF-8（见 **`application.properties`**）。

### 嵌入基址（授权码中的 Base URL）

- **配置**：**`aiops.public-base-url`**，环境变量 **`AIOPS_PUBLIC_BASE_URL`**（未设置则为空字符串绑定）。
- **`PublicBaseUrlService.effectiveBaseUrl()`**：若配置**非空**，去掉尾部 `/` 后原样使用；若**为空**，则 **`http://<本机局域网 IPv4>:<当前嵌入式 Web 端口>`**。
- **`LocalIpv4Address.primaryLanOrNull()`**：枚举网卡，取非回环、非链路本地的 **IPv4**，优先 **RFC1918 私网**（10/8、172.16–31、192.168/16）；与管理员浏览器 **RemoteAddr** 无关。无可用地址时回退 **`127.0.0.1`**。
- **端口**：**`ServletWebServerApplicationContext.getWebServer().getPort()`**。
- **调用处**：管理页展示（**`ManageConsoleController`**）、生成授权码（**`AuthCodeService.generateEncodedAuthPack`**）。

### 管理台 UI（授权码 / 厂商）

- **授权码页**：**Token 总额度** + **有效时长（小时）**；说明文案随语言切换。
- **厂商页**：**Base URL** 下拉 + 可编辑文本框；文案中英切换。

### 国际化（客户端）

- **`ui_i18n.py`**：`STRINGS` 表 **`zh` / `en`**；**`.aiops/ui-locale.txt`** 持久化；顶栏 **简体中文 / English** 下拉触发 **`_apply_i18n()`** 刷新标签与 `messagebox` 所用字符串（异步日志中固定字符串通过 **`uil.t(loc, key)`** 按切换前 locale 生成，可接受）。

### 安全与路由

- **`ManageAuthFilter`**：仅 **`/manage/**`** 需 **`ADMIN_USER` + `ADMIN_PASS`**（或 `aiops.manage.username` / `aiops.manage.password`）；浏览器 Session；或 **`Authorization: Basic`** / **`X-Admin-User` + `X-Admin-Password`**。
- **公开 API**：**`/auth`**、**`/heartbeat`**、**`/v1/*`**、**`/api/sys/*`**（manifest / 流式下载）不走管理台登录。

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
- 当前：SQLite **`AuthCode` / `AiProvider`**、Base64 授权包、多厂商 Failover、Thymeleaf、`/api/sys` 流式下发、**`runtime_env`** 预检。
- 管理端 i18n：显式 **`ReloadableResourceBundleMessageSource`** + **`messages.properties`** 回退，UTF-8 全链路。
- 嵌入基址：未配置 **`AIOPS_PUBLIC_BASE_URL`** 时按 **本机局域网 IPv4 + 端口** 自动生成（**`PublicBaseUrlService`** / **`LocalIpv4Address`**）。

---

*修改架构或协议时请同步更新本文件。*
