# AI-Ops Pro

> Java 后端控权 · Python 桌面端执行 · 大模型 API Key 仅保存在服务端

**英文说明见 [README_EN.md](README_EN.md)。**

**代码仓库（Gitee）**：https://gitee.com/lixia741wtc/aiops

## 项目背景

本仓库实现一套 **AI 自动化运维** 双端架构：**admin_server**（Java / Spring Boot）负责授权、Token 审计、多厂商大模型中继与运维资源下发；**client_exe**（Python / Tkinter）负责截图与视觉分析、对话与工具调用（SSH、本地 runtime 包执行），经 HTTPS 与控端交互。**客户端不包含任何上游 AI API Key**，避免密钥扩散。

**核心卖点**：**内网穿透式执行**（穿透的是控制信令与 AI 流量，集群 SSH / 浏览器验收仍在客户内网落地）、**双控模式**（管理端 `/ops/console/{licenseUuid}` WebSocket 中继远程驱动 EXE 上的 `exec_ssh_batch` / `web_verify`）、**全链路自动验证**（Playwright 截图回传作为部署验收证据）。

## 功能清单

| 领域 | 说明 |
|------|------|
| **双控中控台** | 管理端登录后，授权码列表 **「中控台」** 进入 **`/ops/console/{License UUID}`**；左侧客户端在线状态、中间指令、右侧 SSH 日志与浏览器截图卡片。Web 与 EXE 通过 **`/ops/ws/web` / `/ops/ws/client`** 中继 JSON（管理端 Session 鉴权 + 客户端 MAC 与 `requireUsable` 一致）。 |
| **截图分析 / 左栏布局** | 左栏为 **Notebook**：**「SSH 实时」**（深色终端区，流式 SSH 输出）与 **「截图」**（`Pillow` + `ImageGrab` 截图、剪贴板粘贴、视觉分析）。截图成功后会自动切到截图页。 |
| **SSH 指令执行** | `paramiko` 远程执行；返回 **stdout、stderr、exit_code**。**对话工具链**（`ssh_execute` / `exec_ssh_batch`）在客户端以 **PTY 流式读取**，左侧 **「SSH 实时」** 页签可**实时**看到回显，并在流式会话期间**将本框键盘输入发往远端**（如 `sudo` 密码）；无会话时该区域视为只读日志。支持 **传送文件（SFTP）** 到集群主机。完整输出写入右侧运维日志与 **本地 `ops_log.md`** 供追溯。 |
| **Base64 授权码** | 授权码为 `Base64(控端BaseURL \| LicenseUUID)`；解码后自动得到 API 基准地址与 `licenseId`，无需手填服务器。**未设置 `AIOPS_PUBLIC_BASE_URL` 时**，嵌入地址为 **本机局域网 IPv4 + 监听端口**（非浏览器来源 IP）；生产或域名请设置环境变量或 `aiops.public-base-url`。 |
| **设备绑定** | 登录携带 MAC（`uuid.getnode()`）与机器名（`platform.node()`）；服务端首次绑定，后续 MAC 不一致则拒绝。 |
| **对话与工具** | `/v1/chat` 代理 OpenAI 兼容接口；支持 **`ssh_execute`**、**`exec_ssh_batch`**、**`web_verify`**、**`runtime_exec`**（`.runtime` 目录下执行）与 **`client_install_deps`**（客户端自动安装/升级依赖与可选 Playwright Chromium）。发往控端前会在 `messages` 前注入 **本机集群 SSH 摘要**与 **运维约定**（要求模型按 exit_code 校验步骤、失败时给出修复思路，并在慢/卡顿时主动优化执行策略；输出摘要与 **`ops_log.md`** 对齐）。**回车发送**对话；可 **附加图片** 或（Windows）**拖拽文件**到附图区/日志区。对话进行中可 **中断** 本轮请求。 |
| **请求体体积与慢响应** | 客户端在 POST 前对 **`messages` 副本**做 **JSON 体积估算**（目标约 **5.2MB** 以下，避免上游常见 **~6MB** 限制）；必要时 **去掉历史消息中的附图 base64**、**截断较早 tool 输出**、**丢弃最早对话轮次**（不破坏本地 `chat_messages` 完整记忆，仅压缩当次请求）。若单次 **`/v1/chat` 等待超过约 30 秒**，在日志中用 **橙色**提示，并 **自动追加一条 user 提示**（`chat.stall.user_followup`），要求模型判断慢/卡死并 **直接调工具优化**，工具链多轮上限 **12**。 |
| **运维日志分色** | 客户端右侧 **运维日志**（`ScrolledText`）按语义着色：**用户发送** 蓝、**模型回复 / Vision** 绿、**工具与 runtime 输出** 紫、**一般信息** 灰、**错误** 红、**慢响应与体积提示** 橙。 |
| **服务器资产（数据库）** | 控端 **`server_assets`** 表与 **`AuthCode`** 多对一绑定；REST **`/api/assets`**（`licenseId` + **MAC** 鉴权）。字段含 **别名、IP、端口、用户名**；**不在云端存 SSH 密码**（密码仍仅存客户端 **`.aiops` 本地加密**）。客户端登录成功后 **拉取合并** 清单；添加/删除集群行时 **创建/删除** 对应资产记录。 |
| **心跳与配额** | 约每 30s `/heartbeat`；`revoked` / `quota_exhausted` 时客户端退出；Token 在服务端累加审计。客户端登录后在顶部连接栏展示 **累计消耗**、**消耗/额度** 与 **授权剩余到期时间**（随心跳刷新）。**额度用尽**时服务端将授权码状态置为 **`QUOTA_EXHAUSTED`**，自动拒绝 `/auth`、对话与视觉（与作废一致地「停服」）。 |
| **授权码期限** | 自**生成时刻**起按所选时长失效：管理端默认 **6 小时**。新增“**设为默认时间**”按钮；**小时单位仅 1～24**，超过 24 必须改用“天”；默认值上限 **7 天（168h）**。配置：`aiops.auth-code.default-validity-hours`（**`AIOPS_AUTH_DEFAULT_HOURS`**）、`aiops.auth-code.max-validity-hours`（**`AIOPS_AUTH_MAX_HOURS`**，默认 168）。 |
| **管理端实时刷新** | 授权码列表页每 **5 秒**自动拉取最新设备状态（在线/离线、机器名、IP、MAC、心跳、额度、**累计消耗**、**创建时间**），默认无需手动刷新页面。支持状态筛选（**全部 / 仅启用中 / 仅作废**）与 **UUID 关键字搜索**，并在刷新后保持筛选。**「中控台」** 仅当设备 **在线**（心跳窗口内）可点；离线置灰。详情弹窗展示累计消耗、创建时间、UUID。新增**模型消耗统计**卡片：仅显示已使用模型，按 tokens 降序分页（默认前 4 条），并展示当前总消耗 tokens。管理端核心交互已切到 **Vue3 数据驱动**（`/manage` 的生成授权码、用量分页、实时状态、详情弹窗，以及 `/manage/providers` 的厂商列表/端点联动）。**「重置消耗」** 只清零周期内已用量，**不重置累计消耗**（`lifetime_used_tokens`）。 |
| **运行日志与 AI 分析** | **`/manage/logs`**：按授权码维度查询 **INFO / WARN / ERROR**（含 `/v1/chat`、`/v1/vision` 中继**成功与失败**），非「仅错误」。管理端 **`/manage/*`** 采用 **左侧边栏**导航（授权码 / AI 厂商 / 运行日志）。**日志 AI 分析**：将**当前筛选与分页**下的日志摘要提交模型归纳（`chat/completions` **无 tools**，降低请求体体积）；调用所产生的 TOKEN **单独计入**配置 **`aiops.manage.log-analysis-license-id`**（环境变量 **`ADMIN_LOG_ANALYSIS_LICENSE`**）对应的授权码 **UUID**（须先在后台生成一条**专用、高额度**码并写入配置）。未配置该 UUID 时仍可浏览日志，分析按钮不可用。 |
| **界面语言** | **管理端** Thymeleaf + `messages*.properties`（默认/简中/英），`MessageSource` 使用 **`ReloadableResourceBundleMessageSource`** + **`classpath:messages`**、UTF-8；页眉切换 **中文 / English**（`?lang=zh_CN` \| `en`，写入 Session）。**客户端** 顶栏语言下拉，偏好写入 **`.aiops/ui-locale.txt`**（`ui_i18n.py`）。 |
| **厂商线路** | 新增 AI 线路时 **Base URL** 提供**主流云 / API 机构**下拉（OpenAI、DeepSeek、通义、混元、Groq、OpenRouter 等），选定后自动填入文本框；**自定义**用于 Azure 资源域名、自建网关等。 |
| **环境预检与下发** | 登录前预检（系统 DLL、网络、`/api/sys/manifest`）；缺失组件可流式下载至 `.runtime/`；支持按需热加载。 |
| **MCP 与 UI 自动化验收** | 原生 **Browser-use 级**能力：`FastMCP("OpsPro-Agent")` 提供 **`web_verify`**、**`exec_ssh_batch`** / **`cluster-exec`**、**`list-servers`** / **`list_servers`**、**`test-servers`**、**`probe-server`**、**`execute-command`** 等；GUI 默认启动 **SSE**，监听 **`AIOPS_MCP_BIND`**（默认 **`0.0.0.0`**）+ **`AIOPS_MCP_PORT`**（默认 **8765**），界面展示的地址为 **`http://<本机局域网IP>:端口/sse`**（便于局域网其他机器连接，而非仅 127.0.0.1）。可用 **`AIOPS_MCP_SSE=0`** 关闭。所有工具先校验 **`auth_code`**（`/heartbeat`）。stdio：**`AIOPS_MCP_STDIO=1`**。本机需 `pip install playwright` 且执行 **`playwright install chromium`**；可选 **`windnd`**（Windows）支持拖拽图片到附图区。 |
| **管理端** | Thymeleaf：授权码、AI 厂商、**运行日志**（含 AI 分析）、**中英双语**、Failover；**`/manage/login`、`/manage`、`/manage/providers`、`/manage/logs`** 采用暗色玻璃风界面与**左侧边栏**（渐变与霓虹主按钮，参考 Kling 产品系视觉）。支持作废码一键启用、延长有效期（小时/天）与追加额度（小时/天输入允许 `0`，避免“仅加天数”被前端拦截）、模型消耗分页统计；SQLite 持久化。 |

## 架构

```mermaid
flowchart LR
  subgraph Client["Python 客户端"]
    UI[UI / 截图]
    RUN[SSH / runtime]
  end
  subgraph Server["Java admin_server"]
    API[REST]
    DB[(SQLite)]
    GW[多厂商网关]
  end
  subgraph AI["上游 AI"]
    LLM[OpenAI 兼容 API]
  end
  UI -->|HTTPS| API
  RUN -->|HTTPS| API
  API --> DB
  API --> GW
  GW -->|Bearer Key 仅服务端| LLM
```

### 逻辑分层（对外简述）

| 层次 | 职责 |
|------|------|
| **桌面客户端** | 驻留用户侧网络：图形界面、集群 SSH/SFTP、截图与视觉请求、Playwright 验收、本地 MCP（SSE/stdio）；仅通过 HTTPS 访问控端开放 API，**不持有上游大模型 Key**。 |
| **管理端服务（admin_server）** | 部署在可控环境：管理员会话（`/manage*`）、授权与配额、SQLite 业务库、多厂商 **OpenAI 兼容** `/chat/completions` 中继（Failover）、运行时清单与下载、资产元数据 API、**中控台** WebSocket 信令中继（与 EXE 协同）。 |
| **上游 AI** | 各云厂商或自建网关；**Bearer API Key 仅存服务端数据库**，由控端代发请求。 |

### 技术栈与版本（便于对外材料引用）

以下版本以仓库当前 **`admin_server/pom.xml`**、**`client_exe/requirements.txt`** 为准；子依赖版本由 **Spring Boot BOM** 或 `pip` 解析，未逐项锁定。

#### 管理端后端（Java · `admin_server`）

| 类别 | 技术 | 版本 / 说明 |
|------|------|----------------|
| 语言 / 字节码 | Java | **25**（`java.version`） |
| 应用框架 | Spring Boot | **3.5.6** |
| Web | Spring MVC（`spring-boot-starter-web`）、嵌入式 **Tomcat**（随 Boot，**Servlet 6 / Jakarta EE 10** 生态） | — |
| 响应式 HTTP 客户端 | Spring WebFlux（`WebClient`，`spring-boot-starter-webflux`） | 调用上游大模型兼容接口 |
| 校验 | `spring-boot-starter-validation`（Jakarta Validation） | — |
| 数据访问 | Spring Data JPA；**Hibernate ORM 6.x**（随 Boot） | — |
| 数据库 | **SQLite**；`sqlite-jdbc` **3.45.3.0**；`hibernate-community-dialects`（SQLite 方言） | 默认库文件 `aiops.db` |
| 服务端页面 | **Thymeleaf**（`spring-boot-starter-thymeleaf`） | `/manage/*`、`/ops/*` 等 |
| 国际化 | `ReloadableResourceBundleMessageSource`，`messages*.properties`，UTF-8 | — |
| 实时 | **Spring WebSocket**（`spring-boot-starter-websocket`） | 双控中控台信令 |
| 可读性 / 生成代码 | **Lombok** **1.18.38**（`maven-compiler-plugin` + `annotationProcessorPaths`） | 与 JDK 25 配套 |
| 可选能力 | **sshj** **0.37.0**；**Playwright Java** **1.49.0** | 管理端 JVM 内 SSH/WAN 等（按需启用） |
| 构建 | **Maven**；`maven-compiler-plugin` **3.14.0**；`spring-boot-maven-plugin` | `release=25` |
| 容器（可选） | 多阶段 **Dockerfile**：构建 `maven:3.9-eclipse-temurin-25`；运行 **eclipse-temurin:25-jre-noble** + **tini** | 见仓库根 `docker-compose.yml` |

#### 管理端前端（浏览器 · `/manage/*`）

| 类别 | 技术 | 说明 |
|------|------|------|
| 页面载体 | **Thymeleaf** 渲染 HTML Shell、文案占位 | 登录、授权码、AI 厂商、**运行日志**（含 AI 分析）等 |
| 交互框架 | **Vue 3**（`vue.global.prod.js`，**unpkg CDN**） | 与 Thymeleaf 并存：列表轮询、弹窗、表单联动 |
| 样式 | 自研 **CSS**（`manage-shell.css` 侧边栏布局 + 页内暗色玻璃风） | 无 React / 无重型组件库依赖 |

> **中控台页面**（如 `/ops/console/*`）以 Thymeleaf + 页内脚本为主，按需 `fetch` 管理端 API。

#### 桌面客户端（Python · `client_exe`）

| 类别 | 技术 | 版本 / 说明 |
|------|------|----------------|
| 语言 | Python | 建议 **3.10+**（Windows 桌面场景常用） |
| GUI | **tkinter**（标准库） | 窗口与控件 |
| HTTP | **requests** | `>=2.31.0` |
| SSH / SFTP | **paramiko** | `>=3.4.0` |
| 图像 | **Pillow** | `>=10.0.0` |
| 浏览器自动化 | **playwright**（Python） | `>=1.40.0`，需 `playwright install chromium` |
| MCP | **fastmcp** | `>=2.0.0`（工具协议；SSE / stdio） |
| 加密与本地保管 | **cryptography** | `>=42.0.0`（含 `.aiops` 本地加密存储等） |
| WebSocket 客户端 | **websocket-client** | `>=1.7.0` |
| Windows 拖拽（可选） | **windnd** | `>=1.0.7` |
| 打包 | **PyInstaller** | 命令见 **`AI_Ops_Client_v1.0.py` 顶部注释**（onefile 等） |

## 快速开始

### 环境要求

- **后端**：**JDK 25**（`admin_server/pom.xml` 中 `<java.version>25</java.version>`）、Maven 3.8+
- **客户端**：Python 3.10+（Windows 推荐）

### 1. 运行 Java 后端

在 `admin_server` 目录：

**Windows (cmd)**

```bat
cd admin_server
set ADMIN_USER=admin
set ADMIN_PASS=your-console-password
rem 可选：不写则授权码嵌入「本机局域网 IPv4:端口」；生产/域名请设置，例如 set AIOPS_PUBLIC_BASE_URL=https://api.example.com
rem 可选：运行日志 AI 分析单独计费用授权码 UUID：set ADMIN_LOG_ANALYSIS_LICENSE=xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx
mvn spring-boot:run
```

**Linux / macOS**

```bash
cd admin_server
export ADMIN_USER=admin
export ADMIN_PASS=your-console-password
# 可选：不写则嵌入本机局域网 IP；生产可 export AIOPS_PUBLIC_BASE_URL=https://api.example.com
# 可选：运行日志 AI 分析单独计量 export ADMIN_LOG_ANALYSIS_LICENSE=<授权码UUID>
mvn spring-boot:run
```

浏览器访问默认 **http://localhost:3002**；SQLite 文件 **`aiops.db`** 位于进程当前工作目录（见 `application.properties`）。

若 **`mvn spring-boot:run`** 报 **找不到主类**，请先执行 **`mvn compile`**（或 **`mvn package`**）再运行，确保 `target/classes` 已生成。

若编译报错提示 **不支持发行版本 25** / **release version 25**，说明当前 **`JAVA_HOME` 不是 JDK 25**，请安装 JDK 25 后再执行 Maven（与 `admin_server/pom.xml` 中 **Spring Boot 3.5.x**、`<java.version>25</java.version>` 对齐）。

若在 **JDK 25** 下 **`mvn compile`** 出现大量 **找不到 getXxx / builder** 等 **Lombok** 生成代码错误，请确认 `admin_server/pom.xml` 中已配置 **`maven-compiler-plugin`** 与 **`annotationProcessorPaths`**（**lombok 1.18.38**），且本机 Maven 使用该 JDK。

#### Docker 运行管理端（可选）

在**仓库根目录**（与 `docker-compose.yml` 同级）执行，需本机已安装 **Docker** 与 **Docker Compose**：

```bash
cp .env.example .env
# 默认 ADMIN_PASS=admin123（建议首启后立即修改）
```

```bash
export ADMIN_PASS=your-console-password
# 可选：对外的控端 HTTPS 基址（无尾斜杠），供授权码与客户端访问
# export AIOPS_PUBLIC_BASE_URL=https://api.example.com
docker compose up -d --build
```

浏览器访问 **http://localhost:3002**（或改映射：`ADMIN_PORT=8080 docker compose up -d`）。**`ADMIN_USER`**、**`AIOPS_PUBLIC_BASE_URL`**、**`JAVA_OPTS`** 等可通过环境变量传入（见 `docker-compose.yml`）。可选 **`ADMIN_LOG_ANALYSIS_LICENSE`**：填入**管理端日志 AI 分析**专用授权码的 **UUID**，与终端用户额度分开计量。

数据：**`aiops.db`** 与 **`runtime-repo`** 在容器内目录 **`/app/data`**，由命名卷 **`aiops_admin_data`** 持久化，删除容器通常不丢库。

> 部署检查：`docker compose` 现已包含健康检查（`/manage/login`）；若 `docker compose ps` 显示 `unhealthy`，优先查看 `docker compose logs admin`。

仅构建镜像：`docker build -t aiops-admin -f admin_server/Dockerfile admin_server`

> 若启用 **管理端 JVM 内 Playwright（WAN 截图等）**，Debian/Ubuntu 系镜像可能需额外安装 Chromium 系统依赖；当前镜像以满足常规 REST/聊天/中继为主，WAN 浏览器能力请按报错自行 `apt` 或定制镜像层。

### 2. 配置 AI 厂商 API Key（仅服务端）

1. 浏览器打开 **`http://localhost:3002/manage/login`**（可带 **`?lang=en`** 或 **`?lang=zh_CN`** 选语言）
2. 使用 **`ADMIN_USER`**（默认 `admin`）与 **`ADMIN_PASS`** 登录；脚本可带 **`Authorization: Basic`** 或 **`X-Admin-User`** + **`X-Admin-Password`**
3. 进入 **AI 厂商配置**，新增线路并填写：
   - **Base URL**（无尾斜杠，例如 `https://api.openai.com/v1`）
   - **API Key**（**仅存数据库**，勿写入客户端或仓库）
   - **默认模型 ID**（如 `gpt-4o-mini`）
   - **排序 / 启用**：多线路按顺序 Failover
4. 登录后在 **授权码列表** 可直接复制整段授权码；设备状态默认按 **5 秒**自动刷新（首次升级前端后若浏览器缓存旧脚本，按一次 `Ctrl+F5`）。若需使用 **运行日志 · AI 分析**：在配置中设置 **`aiops.manage.log-analysis-license-id`**（或环境变量 **`ADMIN_LOG_ANALYSIS_LICENSE`**）为某条授权码的 **UUID**（建议专用高额度码），重启后生效。

### 3. 客户端使用

1. 在管理页 **生成授权码**（未设置环境变量时嵌入本机局域网地址；设置 `AIOPS_PUBLIC_BASE_URL` 则用该基址）
2. 运行 Python 客户端，粘贴整段 Base64，点击 **「登录并自检」**
3. 登录成功后客户端会从控端 **同步该授权码下的服务器资产**（若有）到「集群」列表；在界面新增/删除主机也会 **写回控端数据库**（仅元数据，密码不落库）。登录成功后 **授权码输入行会隐藏**；底部展示 **本机 IP**、**当前授权 UUID（可一键复制）** 与 **SSH 集群摘要**（不展示控端 URL，避免暴露管理端地址）。
4. 客户端会本地记住最近一次成功授权码并在重启后自动登录；点击“**更换授权**”后会清除记忆并要求手动输入新授权码（按授权码隔离会话数据）。授权包与会话状态存入本地 **加密 SQLite（`.aiops/state.db`）**，启动时会自动迁移并删除旧版明文文件。

### 4. Playwright 浏览器环境（web_verify）

在 `client_exe` 目录执行依赖安装后，任选其一：

- **Windows**：`powershell -ExecutionPolicy Bypass -File install_playwright_env.ps1`
- **Linux / macOS**：`bash install_playwright_env.sh`

### 5. 打包 Python EXE（Windows）

以源码 **`AI_Ops_Client_v1.0.py` 文件顶部注释** 中的 **PyInstaller** 命令为准（包含 `fastmcp`、`playwright`、`cryptography`、`websocket-client`、`cleaner.py` 等）。

单文件打包时资源路径需兼容 **`sys._MEIPASS`**（代码中已处理）。

## 仓库结构

```
AIOps/
├── admin_server/       # Spring Boot 控端、JPA、SQLite、Thymeleaf、WebSocket 双控中继、/api/sys 运行时下发（含 Dockerfile）
├── client_exe/         # Tkinter 客户端、runtime_env、local_vault、server_assets_api（资产同步）、cleaner
├── docker-compose.yml  # 管理端容器编排（构建 admin_server）
├── README.md
├── README_EN.md        # 英文说明
└── DEVELOPMENT_LOG.md  # 技术档案（供开发与 AI 维护）
```

## 许可证与免责

示例代码仅供学习与研究；生产环境请自行完成安全、合规与审计。
