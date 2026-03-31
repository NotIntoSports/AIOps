# AI-Ops Pro

> Java control plane · Python desktop execution · Upstream AI API keys stay on the server only

**Gitee repository**: https://gitee.com/lixia741wtc/aiops

## Background

This repo implements an **AI-assisted ops** split architecture: **admin_server** (Java / Spring Boot) handles licensing, token accounting, multi-provider LLM relay, and artifact distribution; **client_exe** (Python / Tkinter) performs screenshots, chat, and tool calls (SSH, local runtime bundles) over HTTPS.**The desktop client never embeds upstream AI API keys**, limiting secret sprawl.

## Highlights

| Area | Description |
|------|-------------|
| **Intranet penetration** | The client talks to the control plane over HTTPS; cluster SSH and Playwright checks run **inside the customer network**. The ops console triggers the same tools on the EXE through a **WebSocket relay** (no passwords stored in the cloud DB). |
| **Dual-control mode** | After signing in to `/manage`, open **`/ops/console/{licenseUuid}`** (**Ops console** only enabled when the device is **online** in the heartbeat window). The page shows client presence and relays **exec_ssh_batch** / **web_verify** to the logged-in EXE. |
| **E2E validation** | **`web_verify`** uses **Playwright (Chromium)** on the client to open a URL and return a **PNG (base64)** as visual proof; **`exec_ssh_batch`** runs a command on every **enabled + online** host in the cluster list (checkbox + green status). |
| **Volatile credentials** | SSH passwords can be stored **only locally** under `.aiops/` with **Fernet + machine-derived key** (`local_vault.py`). Heartbeats **touch** the ciphertext mtime; on exit a **`cleaner.py`** helper deletes stale files. The server DB remains an **asset / license index only**. |
| **Live SSH / screenshots** | Left pane uses a **tabbed notebook**: **Live SSH** (dark terminal-style view with **streaming** PTY output for `ssh_execute` / `exec_ssh_batch` during chat; **keystrokes in that pane are sent to the remote session** when streaming, e.g. `sudo` passwords; read-only when idle) and **Screenshot** (Pillow + ImageGrab, clipboard, vision). **Send file (SFTP)** uploads to a cluster host. New captures switch to the screenshot tab. |
| **Base64 auth pack** | `Base64(controlPlaneBaseUrl \| licenseUuid)`; decodes to API base + `licenseId`. |
| **Device binding** | First login binds MAC; later mismatch is rejected. |
| **Chat & tools** | `/v1/chat` with **`ssh_execute`**, **`exec_ssh_batch`**, **`web_verify`**, **`runtime_exec`**, and **`client_install_deps`** (auto install/upgrade client dependencies, optional Playwright Chromium). Each request prepends **system** messages: **cluster SSH summary** and **ops discipline** (verify exit codes, diagnose root cause, and self-optimize when execution is slow/stalled; align with local **`ops_log.md`**). **Enter** sends chat; **attach images** or (Windows) **drag-and-drop** onto the attachment/log areas; **Interrupt** cancels the current chat round. Full tool output is also appended under **`.aiops/ops_log.md`**. |
| **Payload size & slow rounds** | Before each `POST /v1/chat`, the client builds a **copy** of `messages` and estimates **`licenseId` + `mac` + `messages` JSON** size (~**5.2MB** budget vs typical **~6MB** upstream limits). It may **strip image base64 from older user turns**, **truncate older tool output**, and **drop older turns** while keeping the in-memory `chat_messages` intact for the UI. If a single `/v1/chat` round-trip takes **≥ ~30s**, the client logs an orange **stall** hint and **injects a follow-up user message** (`chat.stall.user_followup`) so the model can judge slowness vs stuck behavior and **continue with tools**; max tool rounds **12**. |
| **Ops log colors** | The right-hand **ops log** uses **Tk text tags**: user lines **blue**, assistant **green**, tool/runtime **purple**, info **gray**, errors **red**, stall/size hints **orange**. |
| **Server assets (DB)** | Table **`server_assets`** is bound to **`AuthCode`**. REST **`/api/assets`** ( **`licenseId` + MAC** ). Stores **alias, IP, port, username** only — **SSH passwords never go to the server** (Fernet vault under **`.aiops`** on the client). After login the client **pulls and merges** assets; add/remove cluster rows **create/delete** rows in the control plane. |
| **FastMCP / SSE** | GUI starts **SSE** on **`AIOPS_MCP_BIND`** (default **`0.0.0.0`**) + **`AIOPS_MCP_PORT`** (default **8765**). The URL shown in the UI is **`http://<LAN IP>:port/sse`** (not 127.0.0.1) so other machines on the LAN can connect. Disable with **`AIOPS_MCP_SSE=0`**. Optional **`windnd`** on Windows for drag-and-drop images. **`AIOPS_MCP_STDIO=1`** runs **OpsPro-Agent** over stdio. |
| **Activity log & admin AI** | **`/manage/logs`**: filterable **INFO / WARN / ERROR** audit for relay success and failure. **Left sidebar** nav on `/manage/*`. Optional **AI log analysis** (`POST /manage/logs/analyze`) uses **`chat/completions` without tools**; token usage is recorded **only** against **`ADMIN_LOG_ANALYSIS_LICENSE`** / **`aiops.manage.log-analysis-license-id`** (a dedicated auth-code UUID), separate from end-user licenses. |

## Architecture

```mermaid
flowchart LR
  subgraph Client["Python client"]
    UI[UI / screenshots]
    RUN[SSH / Playwright]
  end
  subgraph Server["Java admin_server"]
    API[REST + WS relay]
    DB[(SQLite)]
    GW[Multi-provider gateway]
  end
  subgraph AI["Upstream AI"]
    LLM[OpenAI-compatible API]
  end
  UI -->|HTTPS| API
  RUN -->|HTTPS| API
  API --> DB
  API --> GW
  GW -->|Bearer key server-side only| LLM
```

### Logical layers (elevator pitch)

| Layer | Role |
|------|------|
| **Desktop client** | Runs near user workloads: GUI, cluster SSH/SFTP, screenshots & vision calls, Playwright checks, local MCP (SSE/stdio). Talks to the control plane over HTTPS only and **never stores upstream LLM API keys**. |
| **Admin server (`admin_server`)** | Runs in your trust boundary: operator UI (`/manage*`), licensing & quotas, SQLite app DB, multi-provider **OpenAI-compatible** relay with failover, runtime manifest & downloads, asset metadata API, **ops console** WebSocket relay (co-driving the EXE). |
| **Upstream AI** | Cloud or self-hosted gateways; **Bearer keys live only in the server DB**, requests are proxied by the control plane. |

### Technology stack & versions (for slide decks / RFPs)

Versions reflect **`admin_server/pom.xml`** and **`client_exe/requirements.txt`**. Transitive library versions are governed by the **Spring Boot BOM** or `pip` resolution unless pinned elsewhere.

#### Admin backend (Java · `admin_server`)

| Area | Technology | Version / notes |
|------|------------|-----------------|
| Language | Java | **25** |
| Framework | Spring Boot | **3.5.6** |
| Web | Spring MVC (`spring-boot-starter-web`), embedded **Tomcat** (from Boot; **Jakarta EE 10 / Servlet 6** stack) | — |
| HTTP client | Spring WebFlux **`WebClient`** (`spring-boot-starter-webflux`) | Upstream LLM compatible endpoints |
| Validation | `spring-boot-starter-validation` (Jakarta Validation) | — |
| Persistence | Spring Data JPA, **Hibernate ORM 6.x** (from Boot) | — |
| Database | **SQLite**; `sqlite-jdbc` **3.45.3.0**; `hibernate-community-dialects` | Default file `aiops.db` |
| Templating | **Thymeleaf** | `/manage/*`, `/ops/*`, etc. |
| i18n | `ReloadableResourceBundleMessageSource`, `messages*.properties`, UTF-8 | — |
| Realtime | **Spring WebSocket** | Dual-control ops relay |
| Boilerplate | **Lombok** **1.18.38** (compiler annotation processor) | JDK 25 friendly |
| Optional JVM features | **sshj** **0.37.0**; **Playwright Java** **1.49.0** | WAN/server-side automation where enabled |
| Build | **Maven**; `maven-compiler-plugin` **3.14.0**; `spring-boot-maven-plugin` | `release=25` |
| Container (optional) | Multi-stage **Dockerfile**: `maven:3.9-eclipse-temurin-25` build; **eclipse-temurin:25-jre-noble** runtime + **tini** | Root `docker-compose.yml` |

#### Admin frontend (browser · `/manage/*`)

| Area | Technology | Notes |
|------|------------|------|
| Shell & copy | **Thymeleaf** | Login, codes, providers, **activity log** (with optional AI analysis), etc. |
| Interactivity | **Vue 3** (`vue.global.prod` from **unpkg**) | Live tables, modals, polling |
| Styling | Custom **dark glassmorphism CSS** (**`manage-shell.css`**, sidebar) | No React / no heavyweight UI kit |

**Ops console** pages (e.g. `/ops/console/*`) use Thymeleaf plus inline scripts and `fetch` against admin APIs.

#### Desktop client (Python · `client_exe`)

| Area | Technology | Version / notes |
|------|------------|-----------------|
| Runtime | Python | **3.10+** recommended |
| GUI | **tkinter** (stdlib) | — |
| HTTP | **requests** | `>=2.31.0` |
| SSH / SFTP | **paramiko** | `>=3.4.0` |
| Imaging | **Pillow** | `>=10.0.0` |
| Browser automation | **playwright** | `>=1.40.0` + Chromium install |
| MCP | **fastmcp** | `>=2.0.0` (SSE / stdio) |
| Crypto / local vault | **cryptography** | `>=42.0.0` |
| WebSocket client | **websocket-client** | `>=1.7.0` |
| Windows drag-and-drop (optional) | **windnd** | `>=1.0.7` |
| Packaging | **PyInstaller** | See banner comment in **`AI_Ops_Client_v1.0.py`** |

## Quick start

### Requirements

- **Backend**: **JDK 25** (`<java.version>25</java.version>` in `admin_server/pom.xml`), Maven 3.8+
- **Client**: Python 3.10+ (Windows recommended for the GUI)

### 1. Run the Java server

```bash
cd admin_server
export ADMIN_USER=admin
export ADMIN_PASS=your-console-password
# Optional: export AIOPS_PUBLIC_BASE_URL=https://api.example.com
# Optional: export ADMIN_LOG_ANALYSIS_LICENSE=<uuid> for manage log AI analysis billing
mvn spring-boot:run
```

Open **http://localhost:3002**; SQLite file **`aiops.db`** is created in the process working directory.

If Maven fails with **release version 25** / **unsupported class file version**, your **`JAVA_HOME`** is not **JDK 25**. Install JDK 25 and re-run Maven (`admin_server/pom.xml` targets Java 25 with **Spring Boot 3.5.x**).

If **`mvn compile`** on **JDK 25** fails with missing **Lombok** getters/builders, ensure **`maven-compiler-plugin`** declares **`annotationProcessorPaths`** for **lombok 1.18.38** in `admin_server/pom.xml`, and Maven uses that JDK.

#### Docker (optional)

From the **repo root** (next to `docker-compose.yml`), with Docker Engine + Compose installed:

```bash
cp .env.example .env
# Default ADMIN_PASS=admin123 (recommended to change after first start)
```

```bash
export ADMIN_PASS=your-console-password
# Optional: public control-plane base URL for auth packs / clients (no trailing slash)
# export AIOPS_PUBLIC_BASE_URL=https://api.example.com
docker compose up -d --build
```

Open **http://localhost:3002** (or set **`ADMIN_PORT`** to remap the host port). **`ADMIN_USER`**, **`AIOPS_PUBLIC_BASE_URL`**, **`JAVA_OPTS`**, optional **`ADMIN_LOG_ANALYSIS_LICENSE`** (dedicated UUID for `/manage/logs` AI analysis token accounting), etc. can be passed via env vars (see `docker-compose.yml`).

The **`aiops.db`** SQLite file and **`runtime-repo`** files live under **`/app/data`** in the container, backed by the **`aiops_admin_data`** named volume.

> Deployment check: `docker compose` now includes a healthcheck (`/manage/login`). If `docker compose ps` shows `unhealthy`, inspect `docker compose logs admin` first.

Build image only: `docker build -t aiops-admin -f admin_server/Dockerfile admin_server`

> Server-side **Playwright (WAN screenshot)** may need extra OS/browser dependencies on top of this JRE image; extend the image if you rely on that path.

### 2. Configure AI providers (keys stay in the DB)

1. Open **`http://localhost:3002/manage/login`** (use **`?lang=en`** or **`?lang=zh_CN`**).
2. Sign in with **`ADMIN_USER`** / **`ADMIN_PASS`**.
3. Add at least one provider: **Base URL**, **API Key**, **model ID**, enable + sort order for failover.
4. (Optional) For **AI log analysis** on **`/manage/logs`**, set **`ADMIN_LOG_ANALYSIS_LICENSE`** (or **`aiops.manage.log-analysis-license-id`**) to a **dedicated** auth-code UUID generated on the same console, then restart.

### 3. Desktop client

1. Generate an auth code on the manage page and copy the Base64 pack.
2. Run the Python app, paste the pack, and complete preflight + login.
3. After login, **server assets** for that license are **fetched from the server** and merged into the cluster list; adding/removing rows **syncs metadata** to **`/api/assets`** (passwords stay local). The **auth pack row is hidden** after login; a top status bar shows this PC IP, current **License UUID** (one-click copy), **lifetime token usage**, **used/quota**, and **time remaining before expiry**.
4. The client now remembers the last successful auth pack locally and auto-signs in after restart; use **Switch auth** to clear it and manually enter a new one. Auth-pack/session persistence now uses local **encrypted SQLite (`.aiops/state.db`)** with one-time migration that removes legacy plaintext files.
5. Cluster rows: **checkbox**, **TCP/SSH probe**, **green/red** lamp; chat batch execution uses **enabled + online** hosts only.
6. **Manage console**: license list auto-refreshes with status filter (**All / Active only / Revoked only**) plus **UUID keyword search**, and preserves filters after refresh; **Details** shows **lifetime token consumption**, **created time**, **UUID**; **Model usage** shows only used models with token-desc pagination (default top 4) and total tokens. Core interactions are now **Vue3-driven** (`/manage` auth generation area, usage pagination, live rows, details modal, and `/manage/providers` provider list/vendor endpoint linkage). **`/manage/login`**, **`/manage`**, **`/manage/providers`**, and **`/manage/logs`** use a **dark glassmorphism** admin theme with a **left sidebar** (gradient backdrop, neon-accent primary actions; visually aligned with the Kling app family). Default validity supports a dedicated **Set as default** button with strict rules: hour unit only `1-24`, values over 24 must use day unit, and default validity is capped at **7 days (168h)**. **Ops console** requires **online** status.
7. **Activity log & AI analysis** — **`/manage/logs`**: per-license **INFO / WARN / ERROR** for both successful and failed `/v1/chat` and `/v1/vision` relays (not errors-only). **AI log analysis** sends the current filter+page to the model as a plain **`/chat/completions`** request **without tools** (smaller request bodies). Tokens are billed **only** to the UUID in **`aiops.manage.log-analysis-license-id`** (env **`ADMIN_LOG_ANALYSIS_LICENSE`**); create a dedicated high-quota auth code and paste its UUID. If unset, you can still browse logs but analysis stays disabled.

### 4. Dual-control console

1. Stay logged in to `/manage`.
2. Click **Ops console** on a license row (or go to **`/ops/console/{licenseUuid}`**).
3. With the EXE online, the relay connects; send **cluster SSH** or **browser verify** commands.

### 5. Browser automation (Playwright)

```bash
cd client_exe
pip install -r requirements.txt
# Windows PowerShell:
powershell -ExecutionPolicy Bypass -File install_playwright_env.ps1
# Linux / macOS:
bash install_playwright_env.sh
```

### 6. PyInstaller (Windows example)

See the **`pyinstaller`** comment at the top of **`AI_Ops_Client_v1.0.py`** for the current recommended flags (includes `fastmcp`, `playwright`, `cryptography`, `websocket`, `cleaner.py`, etc.).

## Repository layout

```
aiops/
├── admin_server/     # Spring Boot, JPA, SQLite, Thymeleaf, WebSocket ops relay (+ Dockerfile)
├── client_exe/       # Tkinter client, runtime_env, local_vault, server_assets_api, cleaner
├── docker-compose.yml
├── README.md         # Chinese
├── README_EN.md      # English
└── DEVELOPMENT_LOG.md
```

## License / disclaimer

Sample code is for learning and research; production use requires your own security, compliance, and auditing.
