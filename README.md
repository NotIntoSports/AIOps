# AI-Ops Pro

> Java 后端控权 · Python 桌面端执行 · 大模型 API Key 仅保存在服务端

## 项目背景

本仓库实现一套 **AI 自动化运维** 双端架构：**admin_server**（Java / Spring Boot）负责授权、Token 审计、多厂商大模型中继与运维资源下发；**client_exe**（Python / Tkinter）负责截图与视觉分析、对话与工具调用（SSH、本地 runtime 包执行），经 HTTPS 与控端交互。**客户端不包含任何上游 AI API Key**，避免密钥扩散。

## 功能清单

| 领域 | 说明 |
|------|------|
| **截图分析** | `Pillow` + `ImageGrab` 后台截图、支持剪贴板粘贴；按 1080p 画幅压缩、JPEG 质量 85 后 Base64 调用 `/v1/vision`。 |
| **SSH 指令执行** | `paramiko` 远程执行；返回 **stdout、stderr、exit_code**，便于模型结合 **stderr** 给出修复建议。 |
| **Base64 授权码** | 授权码为 `Base64(控端BaseURL \| LicenseUUID)`；解码后自动得到 API 基准地址与 `licenseId`，无需手填服务器。**未设置 `AIOPS_PUBLIC_BASE_URL` 时**，嵌入地址为 **本机局域网 IPv4 + 监听端口**（非浏览器来源 IP）；生产或域名请设置环境变量或 `aiops.public-base-url`。 |
| **设备绑定** | 登录携带 MAC（`uuid.getnode()`）与机器名（`platform.node()`）；服务端首次绑定，后续 MAC 不一致则拒绝。 |
| **对话与工具** | `/v1/chat` 代理 OpenAI 兼容接口；支持 **`ssh_execute`**、**`runtime_exec`**（`.runtime` 目录下执行）。 |
| **心跳与配额** | 约每 30s `/heartbeat`；`revoked` / `quota_exhausted` 时客户端退出；Token 在服务端累加审计。**额度用尽**时服务端将授权码状态置为 **`QUOTA_EXHAUSTED`**，自动拒绝 `/auth`、对话与视觉（与作废一致地「停服」）。 |
| **授权码期限** | 自**生成时刻**起按 **小时** 失效：管理端默认 **6 小时**，表单可选手动 **1～24 小时**（最长一天）。配置：`aiops.auth-code.default-validity-hours`（**`AIOPS_AUTH_DEFAULT_HOURS`**）、`aiops.auth-code.max-validity-hours`（**`AIOPS_AUTH_MAX_HOURS`**，默认 24）。 |
| **界面语言** | **管理端** Thymeleaf + `messages*.properties`（默认/简中/英），`MessageSource` 使用 **`ReloadableResourceBundleMessageSource`** + **`classpath:messages`**、UTF-8；页眉切换 **中文 / English**（`?lang=zh_CN` \| `en`，写入 Session）。**客户端** 顶栏语言下拉，偏好写入 **`.aiops/ui-locale.txt`**（`ui_i18n.py`）。 |
| **厂商线路** | 新增 AI 线路时 **Base URL** 提供**主流云 / API 机构**下拉（OpenAI、DeepSeek、通义、混元、Groq、OpenRouter 等），选定后自动填入文本框；**自定义**用于 Azure 资源域名、自建网关等。 |
| **环境预检与下发** | 登录前预检（系统 DLL、网络、`/api/sys/manifest`）；缺失组件可流式下载至 `.runtime/`；支持按需热加载。 |
| **MCP 与 UI 自动化验收** | 原生 **Browser-use 级**能力：`FastMCP("OpsPro-Agent")` 提供 **`web_verify`**（Playwright 打开页面、截图 PNG → Base64 供模型分析）、**`exec_ssh_batch`**（主界面「集群 SSH」多选主机 + `ThreadPoolExecutor` 并发 SSH）；**`ssh_execute`** 同步带授权校验。所有工具先校验 **`auth_code`**（`/heartbeat`）。本机需 `pip install playwright` 且执行 **`playwright install chromium`**。stdio 模式：环境变量 **`AIOPS_MCP_STDIO=1`**。 |
| **管理端** | Thymeleaf：授权码、AI 厂商、**中英双语**、Failover；SQLite 持久化。 |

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

## 快速开始

### 环境要求

- **后端**：JDK 17+、Maven 3.8+
- **客户端**：Python 3.10+（Windows 推荐）

### 1. 运行 Java 后端

在 `admin_server` 目录：

**Windows (cmd)**

```bat
cd admin_server
set ADMIN_USER=admin
set ADMIN_PASS=your-console-password
rem 可选：不写则授权码嵌入「本机局域网 IPv4:端口」；生产/域名请设置，例如 set AIOPS_PUBLIC_BASE_URL=https://api.example.com
mvn spring-boot:run
```

**Linux / macOS**

```bash
cd admin_server
export ADMIN_USER=admin
export ADMIN_PASS=your-console-password
# 可选：不写则嵌入本机局域网 IP；生产可 export AIOPS_PUBLIC_BASE_URL=https://api.example.com
mvn spring-boot:run
```

浏览器访问默认 **http://localhost:8080**；SQLite 文件 **`aiops.db`** 位于进程当前工作目录（见 `application.properties`）。

若 **`mvn spring-boot:run`** 报 **找不到主类**，请先执行 **`mvn compile`**（或 **`mvn package`**）再运行，确保 `target/classes` 已生成。

### 2. 配置 AI 厂商 API Key（仅服务端）

1. 浏览器打开 **`http://localhost:8080/manage/login`**（可带 **`?lang=en`** 或 **`?lang=zh_CN`** 选语言）
2. 使用 **`ADMIN_USER`**（默认 `admin`）与 **`ADMIN_PASS`** 登录；脚本可带 **`Authorization: Basic`** 或 **`X-Admin-User`** + **`X-Admin-Password`**
3. 进入 **AI 厂商配置**，新增线路并填写：
   - **Base URL**（无尾斜杠，例如 `https://api.openai.com/v1`）
   - **API Key**（**仅存数据库**，勿写入客户端或仓库）
   - **默认模型 ID**（如 `gpt-4o-mini`）
   - **排序 / 启用**：多线路按顺序 Failover

### 3. 客户端使用

1. 在管理页 **生成授权码**（未设置环境变量时嵌入本机局域网地址；设置 `AIOPS_PUBLIC_BASE_URL` 则用该基址）
2. 运行 Python 客户端，粘贴整段 Base64，点击 **「登录并自检」**

### 4. 打包 Python EXE（Windows）

```bash
cd client_exe
pip install -r requirements.txt
pyinstaller --onefile --noconsole --name "AI_Ops_Pro_v2.0" --collect-all fastmcp --hidden-import runtime_env AI_Ops_Client_v1.0.py
```

单文件打包时资源路径需兼容 **`sys._MEIPASS`**（代码中已处理）。

## 仓库结构

```
AIOps/
├── admin_server/       # Spring Boot 控端、JPA、SQLite、Thymeleaf、/api/sys 运行时下发
├── client_exe/         # Tkinter 客户端、runtime_env 预检与下载
├── README.md
└── DEVELOPMENT_LOG.md  # 技术档案（供开发与 AI 维护）
```

## 许可证与免责

示例代码仅供学习与研究；生产环境请自行完成安全、合规与审计。
