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
| **Server assets (DB)** | Table **`server_assets`** is bound to **`AuthCode`**. REST **`/api/assets`** ( **`licenseId` + MAC** ). Stores **alias, IP, port, username** only — **SSH passwords never go to the server** (Fernet vault under **`.aiops`** on the client). After login the client **pulls and merges** assets; add/remove cluster rows **create/delete** rows in the control plane. |
| **FastMCP / SSE** | GUI starts **SSE** on **`AIOPS_MCP_BIND`** (default **`0.0.0.0`**) + **`AIOPS_MCP_PORT`** (default **8765**). The URL shown in the UI is **`http://<LAN IP>:port/sse`** (not 127.0.0.1) so other machines on the LAN can connect. Disable with **`AIOPS_MCP_SSE=0`**. Optional **`windnd`** on Windows for drag-and-drop images. **`AIOPS_MCP_STDIO=1`** runs **OpsPro-Agent** over stdio. |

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
mvn spring-boot:run
```

Open **http://localhost:3002**; SQLite file **`aiops.db`** is created in the process working directory.

If Maven fails with **release version 25** / **unsupported class file version**, your **`JAVA_HOME`** is not **JDK 25**. Install JDK 25 and re-run Maven (`admin_server/pom.xml` targets Java 25 with **Spring Boot 3.5.x**).

If **`mvn compile`** on **JDK 25** fails with missing **Lombok** getters/builders, ensure **`maven-compiler-plugin`** declares **`annotationProcessorPaths`** for **lombok 1.18.38** in `admin_server/pom.xml`, and Maven uses that JDK.

#### Docker (optional)

From the **repo root** (next to `docker-compose.yml`), with Docker Engine + Compose installed:

```bash
export ADMIN_PASS=your-console-password
# Optional: public control-plane base URL for auth packs / clients (no trailing slash)
# export AIOPS_PUBLIC_BASE_URL=https://api.example.com
docker compose up -d --build
```

Open **http://localhost:3002** (or set **`ADMIN_PORT`** to remap the host port). **`ADMIN_USER`**, **`AIOPS_PUBLIC_BASE_URL`**, **`JAVA_OPTS`**, etc. can be passed via env vars (see `docker-compose.yml`).

The **`aiops.db`** SQLite file and **`runtime-repo`** files live under **`/app/data`** in the container, backed by the **`aiops_admin_data`** named volume.

Build image only: `docker build -t aiops-admin -f admin_server/Dockerfile admin_server`

> Server-side **Playwright (WAN screenshot)** may need extra OS/browser dependencies on top of this JRE image; extend the image if you rely on that path.

### 2. Configure AI providers (keys stay in the DB)

1. Open **`http://localhost:3002/manage/login`** (use **`?lang=en`** or **`?lang=zh_CN`**).
2. Sign in with **`ADMIN_USER`** / **`ADMIN_PASS`**.
3. Add at least one provider: **Base URL**, **API Key**, **model ID**, enable + sort order for failover.

### 3. Desktop client

1. Generate an auth code on the manage page and copy the Base64 pack.
2. Run the Python app, paste the pack, and complete preflight + login.
3. After login, **server assets** for that license are **fetched from the server** and merged into the cluster list; adding/removing rows **syncs metadata** to **`/api/assets`** (passwords stay local). The **auth pack row is hidden** after login; a top status bar shows this PC IP, current **License UUID** (one-click copy), **lifetime token usage**, **used/quota**, and **time remaining before expiry**.
4. The client now remembers the last successful auth pack locally and auto-signs in after restart; use **Switch auth** to clear it and manually enter a new one. Auth-pack/session persistence now uses local **encrypted SQLite (`.aiops/state.db`)** with one-time migration that removes legacy plaintext files.
5. Cluster rows: **checkbox**, **TCP/SSH probe**, **green/red** lamp; chat batch execution uses **enabled + online** hosts only.
6. **Manage console**: license list auto-refreshes with status filter (**All / Active only / Revoked only**) plus **UUID keyword search**, and preserves filters after refresh; **Details** shows **lifetime token consumption**, **created time**, **UUID**; **Model usage** shows only used models with token-desc pagination (default top 4) and total tokens. Core interactions are now **Vue3-driven** (`/manage` auth generation area, usage pagination, live rows, details modal, and `/manage/providers` provider list/vendor endpoint linkage). **`/manage/login`**, **`/manage`**, and **`/manage/providers`** use a **dark glassmorphism** admin theme (gradient backdrop, neon-accent primary actions; visually aligned with the Kling app family). Default validity supports a dedicated **Set as default** button with strict rules: hour unit only `1-24`, values over 24 must use day unit, and default validity is capped at **7 days (168h)**. **Ops console** requires **online** status.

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
