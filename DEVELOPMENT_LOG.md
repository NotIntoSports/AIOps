# AI-Ops — 开发技术档案（DEVELOPMENT_LOG）

> **非用户手册**。记录仓库**已实现行为**、**入口与模块边界**、**跨端约定**；与代码冲突时以代码为准。

---

## 0. 给 AI 助手与协作者（请先读这一段）

1. **何时必读本文档**  
   在本仓库进行**功能开发、重构、打包、排障、协议/安全相关修改**前，应**先通读本文档**，至少覆盖：  
   - **§1 仓库地图**（知道改哪里）  
   - **§2 客户端** 或 **§3 管理端** 中与你任务相关的子节  
   - **§4 API 与安全边界**（若动到鉴权、授权包、对外 URL）

2. **更细的专项说明**  
   - Web 桌面壳（PyWebView）：`client_exe/WEB_SHELL_README.md`  
   - 用户安装与部署：根目录 `README.md` / `README_EN.md`

3. **改完代码后的文档义务**  
   若变更涉及：**新入口、新依赖、打包方式、鉴权/协议、客户端与管理端交互**，请**同步更新本文档对应章节**，并在 **§6 变更记录** 增加一条**日期 + 一句话摘要**（不必重复贴大段代码）。

4. **不要假设「只有 Tk 客户端」**  
   当前客户端存在 **两条入口**：旧版 **Tk**（`AI_Ops_Client_v1.0.py`）与新版 **PyWebView + webui**（`AI_Ops_Web_Client.py`）。共享业务逻辑多在 `runtime_env`、`local_vault`、`server_assets_api` 及 legacy 模块内的函数。

---

## 1. 仓库地图

| 路径 | 说明 |
|------|------|
| `client_exe/` | Python 客户端：Tk 主程序、Web 壳、本地 vault、预检、资产 API 封装、PyInstaller spec |
| `client_exe/AI_Ops_Client_v1.0.py` | **旧版主界面（tkinter）**，含对话、SSH 流式、MCP、集群等完整逻辑 |
| `client_exe/AI_Ops_Web_Client.py` | **新版桌面壳（PyWebView）**，通过 JS API 调后端能力；依赖同目录 legacy 模块 |
| `client_exe/webui/` | Web 壳静态页（`index.html` / `style.css` / `app.js` / `logo.png`） |
| `client_exe/assets/` | `logo.png`、`app.ico`（窗口/任务栏/EXE 图标） |
| `client_exe/WEB_SHELL_README.md` | Web 客户端运行、打包、换 Logo 说明 |
| `admin_server/` | Spring Boot 管理端 + 公开 API（`/auth`、`/heartbeat`、`/v1/*`、`/api/*`） |
| `README.md` / `README_EN.md` | 对外说明与部署 |

---

## 2. 客户端（client_exe）

### 2.1 技术栈（摘要）

| 组件 | 说明 |
|------|------|
| **网络** | `requests`；长耗时在后台线程，UI 经队列回主线程（Tk）或日志轮询（Web） |
| **SSH** | `paramiko`；支持流式 PTY、批量执行、MCP 工具链 |
| **预检与组件** | `runtime_env`：DLL/网络、manifest、`/api/sys` 下载与校验、本地 `.runtime` |
| **密钥与状态** | `local_vault`：Fernet + SQLite（`.aiops/`），集群密码不落云端 |
| **资产同步** | `server_assets_api` ↔ 管理端 `ServerAsset` API（`licenseId` + MAC） |
| **可选** | `fastmcp`（MCP SSE/stdio）、`playwright`、`pywebview`（仅 Web 壳） |

### 2.2 授权包与登录顺序（两入口共性）

- **解码**：`decode_auth_pack()`（在 `AI_Ops_Client_v1.0.py`）— Base64 → `base_url|license_id`。  
- **顺序**：预检 `runtime_env.run_preflight` → `POST /auth`（`licenseId`、`mac`、`computerName`、`localIp`、`clientVersion`）→ 心跳循环 `POST /heartbeat`。  
- **心跳退出**：403 且 `revoked` / `quotaExhausted` 等策略见 legacy 代码（Tk 与 Web 实现细节可能略有差异，以各自入口为准）。

### 2.3 对话、体积与工具（主要在 legacy Tk 实现）

- **请求体**：客户端向控端 `POST /v1/chat` 使用 OpenAI 式 `messages`（`licenseId`、`mac`）；服务端注入 tools。  
- **响应体（控端中继封装，非上游原始 `choices`）**：JSON 含 **`ok`**、**`content`**（文本）、可选 **`toolCalls`**、可选 **`tokenBalance`**。Tk 与 Web 客户端均应按此解析；**不要**仅依赖 `choices[0].message.content`。  
- **Tk 侧**：体积压缩、慢响应 stall 提示、上下文窗口上传等（详见 `AI_Ops_Client_v1.0.py` 内注释与常量）。  
- **集群上下文（Tk）**：POST 前注入 system 摘要（无密码）；运维约定、`ops_log.md` 等。  
- **MCP**：`FastMCP`，GUI 实例供 `list-servers` / `test-servers` / `exec_ssh_batch` 等读取集群状态；环境变量 `AIOPS_MCP_*`、`AIOPS_MCP_STDIO=1`。

### 2.4 Web 客户端（`AI_Ops_Web_Client.py`）要点

- **定位**：替代旧 Tk 的推进方向；功能通过 `js_api` 暴露，页面在 `webui/`。  
- **legacy 加载**：`importlib` 加载 `AI_Ops_Client_v1.0.py` 以复用 `decode_auth_pack`、SSH、MCP、`image_to_jpeg_base64`、`rough_token_estimate_from_messages` 等。  
- **`_MCP_APP_INSTANCE`**：设为 `WebShellApi` 实例，使 `mcp_exec_cluster_batch` / `mcp_cluster_test_servers_json` 能读到集群行。  
- **对话解析**：与 §2.3 一致，读 **`ok` / `content` / `tokenBalance` / `toolCalls`**；含 **`ssh_execute`** 时的本地执行与二次 POST（与 Tk 工具链对齐的简化版）。  
- **上下文**：接近 token 预算时自动调用控端做**摘要**，旧轮次压缩为一条 system 摘要 + 保留最近若干条消息；失败则截断回退。  
- **多会话**：侧边栏「会话列表」；每会话独立 **`messages`、`summary_prefix`、`logs`**；登录/集群仍为全局；切换会话时前端清空并仅轮询当前会话日志。  
- **布局**：主区 `min-height: 0` + 日志区 `overflow-y: auto`，避免长日志把输入框挤出视口。  
- **隐私**：面向 UI 的 **`status.base`、登录成功日志、预检/请求异常文案** 中对 **控端 `base_url` 做脱敏**（仅展示如 `https://***`）；**SSH 集群主机 IP** 仍为运维所需，默认仍显示。  
- **窗口**：Windows 下 WinForms 补丁加载 `assets/app.ico`；`frameless` + 自定义标题栏；详见 `WEB_SHELL_README.md`。  
- **打包**：在 `client_exe` 下执行 `pyinstaller AI_Ops_Web_v2.2.spec --noconfirm` → **`client_exe/dist/AI_Ops_Web_v2.2.exe`**（单文件，`icon='assets/app.ico'`，`console=False`）。

### 2.5 国际化（客户端）

- **`ui_i18n.py`**：`STRINGS` zh/en；`.aiops/ui-locale.txt`。  
- **Tk**：`_apply_i18n` 刷新控件文案。  
- **Web**：当前界面文案以中文静态 HTML 为主；错误信息部分来自服务端或通用中文提示。

### 2.6 界面语言与线程（Tk）

- 后台线程 + `queue.Queue` 更新 UI，避免阻塞主线程。

---

## 3. 管理端（admin_server）

### 3.1 技术栈（摘要）

- **Java**：Spring Boot **3.5.6**，构建 **`java.version=25`**（`pom.xml`）。  
- **数据**：JPA + **SQLite**；实体含 `AuthCode`、`AiProvider`、`ServerAsset` 等。  
- **UI**：Thymeleaf + 部分 **Vue3**（授权码页、厂商页等）。  
- **Lombok**：经 `maven-compiler-plugin` 的 `annotationProcessorPaths` 配置（JDK 25 下需规范生成 getter/builder）。

### 3.2 多厂商中继（Failover）

- **`MultiProviderRelayService`**：`/v1/chat`、`/v1/vision` 按 active 线路依次 `WebClient` 调用上游；失败切换下一条。  
- **工具注入**：服务端拼装 system 与 tools（如 `ssh_execute`、`runtime_exec`），客户端不可篡改声明。

### 3.3 Token 与授权码

- 消耗计入 `AuthCode.usedTokens`、`lifetimeUsedTokens`；额度用尽、`QUOTA_EXHAUSTED`、`/auth` / `/heartbeat` 行为见服务实现。  
- 授权包生成、期限、`max-validity-hours` 等见 `AuthCodeService` 与配置项说明。

### 3.4 管理台与国际化

- **资源**：`messages.properties`、`messages_zh_CN.properties`、`messages_en.properties`；**`MessageSourceConfig`**（UTF-8、`ReloadableResourceBundleMessageSource`）。  
- **`LocaleConfig`**：`SessionLocaleResolver`、`lang=zh_CN|en`。  
- **安全**：**`ManageAuthFilter`** 保护 `/manage/**`；公开 API 由 `licenseId` + MAC 等校验（见各 Controller）。

### 3.5 嵌入基址与授权码内 URL

- **`aiops.public-base-url` / `AIOPS_PUBLIC_BASE_URL`**；未配置时 **`PublicBaseUrlService`** 可用本机局域网 IPv4 + 端口生成（**`LocalIpv4Address`**）。

### 3.6 运行时下发

- **`GET /api/sys/manifest`**、**`GET /api/sys/download/{artifactId}`**：`runtime-repo` 与 `RuntimeBundleService`（防路径穿越）。

### 3.7 其他已实现能力（索引级）

- 授权码列表实时刷新、中控台在线校验、运行日志与 AI 分析（`log-analysis-license-id`）、模型用量统计、Docker 多阶段构建等 — **细节以代码与历史变更记录为准**，避免本文无限膨胀。

---

## 4. API 与安全边界（摘要）

| 类型 | 路径示例 | 说明 |
|------|-----------|------|
| 客户端登录/心跳 | `/auth`、`/heartbeat` | `licenseId` + MAC 等 |
| 对话/视觉 | `/v1/chat`、`/v1/vision` | 经中继与额度校验 |
| 运维组件 | `/api/sys/*` | manifest / 下载 |
| 资产 | `/api/assets/**` | 与授权绑定，**不存 SSH 密码** |
| 管理台 | `/manage/**` | Session / Basic 等 |

---

## 5. 待办与规划（方向性）

| 方向 | 说明 |
|------|------|
| 环境自愈（DLL） | 预检现状以检测为主；自动补全需策略与签名 |
| 动态工具/运行时 | manifest 增强、管理台上传与版本管理 |
| Web 壳功能对齐 | SFTP、MCP 面板 URL、附图拖放等与 Tk 对齐（按需排期） |

---

## 6. 变更记录（倒序，只保留摘要）

| 日期 | 摘要 |
|------|------|
| **2026-04-27** | 第一阶段优化包：客户端拆分 `auth_pack_utils.py` / `chat_payload_utils.py` 并补充 `client_exe/tests` 最小单测；管理端新增登录失败限流与短时锁定（IP 维度）、头部口令鉴权开关（默认开启），默认密码策略保持不变。 |
| **2026-04-03** | **Web 客户端**：`/v1/chat` 按控端 **`ok`/`content`/`toolCalls`** 解析（修复误用 `choices`）；**多会话**（每会话独立日志与对话）；**上下文自动摘要**；主区布局防日志挤掉输入框；**PyInstaller** 产出 `client_exe/dist/AI_Ops_Web_v2.2.exe`。 |
| **2026-04** | 新增 **PyWebView Web 客户端**（`AI_Ops_Web_Client.py`、`webui/`、`AI_Ops_Web_v2.2.spec`）；自定义图标与无边框标题栏；**控端 URL 在 Web UI 脱敏**；文档 `WEB_SHELL_README.md`。 |
| **2026-03-31** | 客户端：上下文环、自动裁剪、`client_file_log`、403 不强制退出、集群别名递增等（Tk）。管理端：默认密码与 `application.properties`、对话上传窗口降 token。 |
| **2026-03-31** | 管理台暗色 shell、运行日志与日志 AI 分析、Vue3 迁移、JDK 25 + Spring Boot 3.5.6、Lombok 处理器路径等。 |
| **2026-03-30** | 中控台、WebSocket 中继、WAN 能力、`lifetime_used_tokens`、资产同步 DTO、客户端 SSH PTY 输入/SFTP/连接栏不展示控端 URL 等（详见附录或 git 历史）。 |

更早的逐文件清单若需审计，请使用 **`git log` / `git show`**；以下附录为历史归档快照，**新变更勿在附录内追加**。

---

## 附录 A：2026-03-30 变更归档（按文件，历史快照）

> 提交人 wcy；以下为当时按文件的说明留存，可能与当前树略有差异，**以 git 为准**。

### 总览

- **管理端**：双控中控台 `GET /ops/console/{licenseUuid}`、WebSocket 中继（`ops/*`）、WAN 能力（`wan/*`）、`lifetime_used_tokens` 与回填、授权码实时刷新与详情等。  
- **客户端**：SSH PTY 键盘输入队列、SFTP、中断对话、连接栏不展示控端 IP、`server_assets_api`、`AI_Ops_Pro_v2.2.spec` 等。  
- **仓库**：`.gitignore` 排除 `admin_server/*.log`、`client_exe/.aiops/`。

### 按文件说明（节选）

| 文件 | 更新内容 |
|------|----------|
| `README.md` / `README_EN.md` | 与功能对齐的说明与部署 |
| `DEVELOPMENT_LOG.md` | 技术档案 |
| `.gitignore` | 日志与客户端本地目录 |
| `admin_server/pom.xml` | Maven / Spring Boot / JDK 版本 |
| `AuthCodeService.java` / `AuthCode.java` | 授权码与额度、编码包 |
| `MultiProviderRelayService.java` | 中继与工具注入 |
| `ServerAssetApiController.java` | `/api/assets` |
| `ManageConsoleController.java` | 管理页与 live 接口 |
| `OpsConsoleController.java`、`ops/*` | 中控台与 WebSocket |
| `wan/*` | WAN 侧 API 与服务 |
| `client_exe/AI_Ops_Client_v1.0.py` | 主程序大量能力 |
| `client_exe/server_assets_api.py` | 资产 HTTP 封装 |
| `client_exe/AI_Ops_Pro_v2.2.spec` | PyInstaller |

（完整长表已压缩；历史全貌请查 git。）

---

*最后更新：2026-04-03 — Web 客户端对话协议、多会话与打包路径写入 §2.3/§2.4 与变更记录；细节以源码为准。*
