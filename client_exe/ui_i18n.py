"""UI strings for AI-Ops client (zh / en). Preference in .aiops/ui-locale.txt (zh or en)."""
from __future__ import annotations

from pathlib import Path

import local_vault as lv

LOCALE_FILE = "ui-locale.txt"

# Combobox labels (fixed so language switch can detect selection)
LANG_COMBO_ZH = "简体中文"
LANG_COMBO_EN = "English"


def locale_from_combo_label(label: str) -> str:
    return "en" if (label or "").strip() == LANG_COMBO_EN else "zh"


def combo_label_for_locale(loc: str) -> str:
    return LANG_COMBO_EN if (loc or "").lower().startswith("en") else LANG_COMBO_ZH


def locale_file_path() -> Path:
    return lv.aiops_dir() / LOCALE_FILE


def load_ui_locale() -> str:
    p = locale_file_path()
    try:
        s = p.read_text(encoding="utf-8").strip().lower()
        return "en" if s.startswith("en") else "zh"
    except OSError:
        return "zh"


def save_ui_locale(loc: str) -> None:
    loc_norm = "en" if (loc or "").lower().startswith("en") else "zh"
    p = locale_file_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(loc_norm + "\n", encoding="utf-8")


def t(locale: str, key: str, **kwargs: object) -> str:
    loc = "en" if (locale or "").lower().startswith("en") else "zh"
    bucket = STRINGS.get(loc, STRINGS["zh"])
    template = bucket.get(key, STRINGS["zh"].get(key, key))
    if kwargs:
        try:
            return template.format(**kwargs)
        except Exception:
            return template
    return template


STRINGS: dict[str, dict[str, str]] = {
    "zh": {
        "lang.label": "语言",
        "lang.zh": "简体中文",
        "lang.en": "English",
        "win.title": "AI-Ops Pro Phase 2",
        "auth.label": "授权码(Base64)",
        "auth.login": "登录并自检",
        "auth.hint": "服务器地址由授权码解析，无需手填",
        "preview.title": "SSH 实时 / 截图",
        "preview.tab.ssh": "SSH 实时",
        "preview.tab.img": "截图",
        "preview.empty": "(无图片)",
        "preview.capture": "隐藏截图",
        "preview.analyze": "分析图片",
        "log.title": "运维日志",
        "chat.send": "发送对话",
        "chat.attachments": "对话图片预览（气泡；Ctrl+V；发送后清空并回收内存）",
        "chat.attachments.hint_empty": "（暂无附图；点击下面输入框后 Ctrl+V 粘贴截图，或拖入图片到此区域）",
        "chat.log.images": " [附 {n} 张图]",
        "chat.context.cluster": (
            "【客户端已配置集群 SSH（本消息不含密码；密码保存在本机，调用 ssh_execute / exec_ssh_batch 时由客户端自动注入）】\n"
            "{rows}\n"
            "当用户要求「测试连接」「执行命令」时，请直接调用工具：单机用 ssh_execute，多机且已勾选+在线用 exec_ssh_batch；"
            "不要向用户索要 IP、用户名或密码。"
        ),
        "chat.context.cluster.empty": (
            "【当前客户端未添加任何集群 SSH 主机；若需远程执行，请先让用户在「集群」区域添加主机。】"
        ),
        "chat.context.verify": (
            "【运维约定】通过 SSH 执行安装/配置时：\n"
            "1) 先做只读探测，再执行变更：优先收集 OS/发行版、包管理器、网络连通、磁盘与权限信息。\n"
            "2) 每步结束后根据 exit_code 与输出判断成功与否；失败时先定位根因，再给出最小修复命令并重试。\n"
            "3) 发现慢/卡顿异常时要自优化：切换更快镜像源、加超时与重试参数、分步骤安装、避免重复下载。\n"
            "4) 涉及 apt/yum/dnf 安装时，优先使用非交互与稳健参数（如 apt 的 Dpkg::Use-Pty=0、合理超时/重试），并在关键节点输出进度。\n"
            "5) 遇到 sudo 口令等待、锁文件占用、repo 不可达、DNS 失败等情况，要主动检查并切换备选方案，不要长时间无输出。\n"
            "6) 避免使用会因“无匹配”返回非 0 的过滤命令导致误判（如 grep）；优先 `docker ... --format` + `rg`，或在仅做探测时追加 `|| true`。\n"
            "7) 任务阶段性完成后，在回复中说明已完成项、剩余风险与下一步；本客户端会把工具输出写入「用户目录/.aiops/ops_log.md」，结论需可读。\n"
        ),
        "chat.context.trimmed": (
            "【体积优化】发往服务器的对话 JSON 已超过安全阈值，已自动压缩：去掉历史消息中的附图、缩短较早的工具输出与长文本，必要时丢弃最早对话轮次，以降低触发上游「单请求约 6MB」限制的风险。"
        ),
        "chat.context.windowed": (
            "【上下文上传优化】为降低 token 消耗，本轮仅上传最近窗口（预算约 {budget:,} tokens），已省略较早消息 {dropped} 条。"
        ),
        "chat.context.auto_trimmed": (
            "【上下文】本地对话（含 system 前缀粗算）已超过阈值，已自动丢弃部分最早消息以接近目标占用；模型与上游仍有各自长度限制。"
        ),
        "chat.context.meter_tip": (
            "上下文用量约 {pct:.1f}%\n粗算 tokens：约 {rough:,} / {budget:,}（含集群与运维约定 system 前缀）\n"
            "超过约 86% 时会自动丢弃最早对话轮次至约 72%。"
        ),
        "chat.log.web_verify_omit": (
            "已截取页面 PNG（base64 约 {n} 字符），完整内容已记入对话；界面日志此处省略"
        ),
        "chat.log.tool_ui_omitted_chars": "…[界面日志省略 {omitted} 字符]…",
        "chat.stall.wait_hint": "【耗时提示】本轮等待模型约 {secs} 秒；若经常很慢可能是推理或网络原因，将向模型追加自检提示并再走一轮。",
        "chat.stall.user_followup": (
            "（客户端自动提示）上一轮模型或上游耗时超过 {secs} 秒。请你判断：① 仍属可接受的慢推理；② 可能卡死、命令不合适或应先优化策略（超时、分步、换镜像源等）。"
            "用一两句话给出结论；若需要优化，请直接调用最合适的工具继续执行，不要只描述不行动。"
        ),
        "cluster.title": "集群（MCP：list-servers / cluster-exec / test-servers 多机；绿灯=SSH 就绪）",
        "cluster.alias": "别名",
        "cluster.host": "主机",
        "cluster.port": "端口",
        "cluster.user": "用户",
        "cluster.password": "密码",
        "cluster.add": "添加",
        "cluster.remove": "删除所选",
        "cluster.warn.title": "集群",
        "cluster.warn.host": "请填写主机地址",
        "cluster.warn.port": "端口无效",
        "cluster.warn.alias_dup": "别名已存在，请使用唯一别名",
        "cluster.probe.tcp_fail": "无法连接 {host}:{port}（端口未开放、防火墙或路由不可达）",
        "cluster.probe.no_paramiko": "未安装 paramiko，无法进行 SSH 认证检测（pip install paramiko）",
        "cluster.probe.no_password_online": "端口已通，但未保存密码；仅检测 TCP，未验证 SSH 账户",
        "cluster.probe.online": "SSH 已连通",
        "cluster.probe.auth_bad": "账户或密码错误（SSH 认证失败）",
        "cluster.probe.ssh_err": "SSH 异常: {err}",
        "cluster.log.auth_bad": "集群「{alias}」{host}:{port} 用户 {user}：账户或密码错误",
        "cluster.log.probe_fail": "集群「{alias}」{host}:{port}：{detail}",
        "cluster.ssh.auth_bad": "账户或密码错误",
        "cluster.mcp.test_btn": "MCP测集群",
        "cluster.mcp.need_auth": "请先填写上方授权码（与 MCP 工具鉴权相同）",
        "cluster.mcp.batch_running": "正在执行 MCP test-servers（多机 hostname/uptime）…",
        "cluster.mcp.batch_title": "[MCP test-servers 结果]",
        "assets.sync.pulled": "已从控端同步 {n} 条服务器资产（与当前授权码绑定；密码仍仅存本机）。",
        "mcp.sse.started": "MCP (SSE) 已监听: {url}",
        "mcp.sse.hint": "多机集群请用 cluster-exec / test-servers / list-servers；与界面「MCP测集群」同逻辑；均需授权码 auth_code。",
        "mcp.panel.title": "本机 MCP 服务（SSE，内置）",
        "mcp.panel.url": "地址",
        "mcp.panel.copy": "复制",
        "mcp.panel.desc": "任意支持 MCP over HTTP 的客户端可连接；与「集群 SSH」并行：集群仍走本机 Paramiko，MCP 用于 AI 调工具。",
        "mcp.panel.off": "（未启用 SSE，可设 AIOPS_MCP_SSE=1）",
        "mcp.panel.no_fastmcp": "（未安装 fastmcp）",
        "mcp.panel.copied": "已复制 MCP 地址到剪贴板",
        "mcp.sse.fail": "MCP SSE 启动失败: {err}",
        "mcp.sse.fail_bind": "MCP SSE 无法绑定 {url} — {err}（可改 AIOPS_MCP_PORT 或关闭占用端口的程序）",
        "mcp.sse.skip_no_fastmcp": "未安装 fastmcp，已跳过 MCP SSE（pip install fastmcp）",
        "token.balance": "Token 余额: {balance} | MAC: {mac}",
        "token.balance.na": "Token 余额: — | MAC: {mac}",
        "msg.empty_auth": "授权码为空",
        "msg.need_auth_pack": "请输入授权码",
        "msg.auth_parse_title": "授权码",
        "msg.auth_parse": "解析失败: {err}",
        "msg.login.title": "登录",
        "msg.send.title": "发送",
        "msg.analyze.title": "分析",
        "msg.need_login": "请先登录",
        "msg.need_image": "请先截图或粘贴图片",
        "msg.invalid_session": "会话无效，请重新登录",
        "msg.chat_busy": "上一轮流式对话尚未结束。",
        "msg.chat_aborted": "已请求中断本轮对话。",
        "status.conn.title": "连接与对话",
        "status.client_ip": "本机 IP: {ip}",
        "status.control_host": "控端: {endpoint}",
        "status.control_host.na": "控端: —",
        "status.cluster_ssh": "SSH 目标: {list}",
        "status.cluster.empty": "SSH 目标: （未配置）",
        "status.license_id": "当前授权 UUID: {license_id}",
        "status.license_id.na": "当前授权 UUID: —",
        "status.license.usage": "累计消耗: {lifetime} | 消耗/额度: {used}/{quota} | 剩余到期: {remain}",
        "status.license.usage.na": "累计消耗: — | 消耗/额度: — | 剩余到期: —",
        "status.copy_uuid": "复制UUID",
        "status.switch_auth": "更换授权",
        "status.switch_auth.done": "已切换到更换授权模式，请输入新的授权码后登录。",
        "status.uuid_copied": "已复制当前授权 UUID。",
        "chat.status.idle": "对话：空闲",
        "chat.status.busy": "对话：进行中…",
        "chat.interrupt": "中断",
        "chat.attach_files": "附加图片",
        "chat.sftp": "传送文件",
        "sftp.title": "SFTP 上传到集群主机",
        "sftp.local": "本地文件",
        "sftp.target": "目标主机",
        "sftp.remote_path": "远端路径",
        "sftp.run": "上传",
        "sftp.cancel": "取消",
        "sftp.pick_local": "选择要上传的文件",
        "sftp.need_cluster": "请先在「集群」中添加主机并保存密码。",
        "sftp.need_target": "请先在「集群」中添加主机并保存密码，或使用对话中的 ssh_execute 成功连接过一台主机（上传目标中会列出该主机）。",
        "sftp.alias.chat": "对话 SSH",
        "chat.attach.title": "选择图片文件",
        "chat.attach.filter.images": "图片",
        "chat.attach.filter.all": "所有文件",
        "log.dropped.files": "已拖入 {n} 个文件到对话附图",
        "log.attached.files": "已添加 {n} 个图片文件",
        "preflight.title": "环境预检",
        "preflight.msg": "正在检查系统 DLL、网络与 .runtime 组件…",
        "preflight.fail.footer": "\n\n请按提示手动修复后重试。程序不会自动退出。",
        "log.pasted": "已从剪贴板粘贴图片。",
        "log.pasted.chat": "已粘贴到对话附图（发送后清空）。",
        "log.screen_ok": "已截取屏幕（后台）。",
        "log.screen_fail": "截图失败: {err}",
        "log.login_ok": "登录成功。",
        "lock.title": "已锁定",
        "die.msg": "[AI-Ops] 进程终止: {reason}",
        "net.err": "网络错误: {err}",
        "vision.err": "Vision 异常: {err}",
        "err.decode": "授权码格式无效（缺少分隔符）",
        "err.decode.incomplete": "授权码内容不完整",
        "err.decode.bad_url": "授权码里解析出的服务器地址无效（需要以 http:// 或 https:// 开头且含主机名），请从管理端重新复制完整授权码",
        "err.decode.bad_ip": "授权码内嵌 IP 某段超出 0～255（常为复制错 Base64），请重新在管理端生成并完整复制授权码",
        "msg.auth_fail_title": "登录失败",
        "msg.preflight_fail": "环境预检失败",
        "msg.need_new_exe": "请下载最新版 EXE",
        "auth.connected": "已连接: {url}",
        "vision.prompt": "请从运维角度描述界面与可能的问题。",
    },
    "en": {
        "lang.label": "Language",
        "lang.zh": "简体中文",
        "lang.en": "English",
        "win.title": "AI-Ops Pro Phase 2",
        "auth.label": "Auth pack (Base64)",
        "auth.login": "Login & preflight",
        "auth.hint": "Server URL is read from the auth pack",
        "preview.title": "Live SSH / Screenshot",
        "preview.tab.ssh": "Live SSH",
        "preview.tab.img": "Screenshot",
        "preview.empty": "(no image)",
        "preview.capture": "Capture screen",
        "preview.analyze": "Analyze image",
        "log.title": "Ops log",
        "chat.send": "Send",
        "chat.attachments": "Chat image bubbles (Ctrl+V; cleared after send + GC)",
        "chat.attachments.hint_empty": "(No images yet; focus the chat box and Ctrl+V, or drag images here.)",
        "chat.log.images": " [{n} image(s)]",
        "chat.context.cluster": (
            "[Cluster SSH configured in this client (no passwords here; stored locally; ssh_execute/exec_ssh_batch inject secrets)]\n"
            "{rows}\n"
            "When the user asks to test connection or run commands, call ssh_execute (one host) or exec_ssh_batch (enabled+online hosts); "
            "do not ask the user for IP/username/password."
        ),
        "chat.context.cluster.empty": (
            "[No cluster SSH hosts in this client yet; ask the user to add hosts in the Cluster section first.]"
        ),
        "chat.context.verify": (
            "[Ops discipline] After remote SSH install/config steps:\n"
            "1) Start with read-only diagnostics, then make changes: detect OS/distro, package manager, network reachability, disk, and permissions first.\n"
            "2) Validate each step via exit_code and output; on failure, find root cause first, then apply minimal fix and retry.\n"
            "3) If execution is slow/stalled, self-optimize: switch to faster mirrors, add timeout/retry options, split installs into phases, and avoid duplicate downloads.\n"
            "4) For apt/yum/dnf installs, prefer non-interactive and robust flags (for apt, include options like Dpkg::Use-Pty=0 and sane timeout/retry settings) and emit progress checkpoints.\n"
            "5) If sudo prompt waits, lock files are held, repo/DNS is unreachable, or network resets occur, proactively diagnose and switch fallback plans instead of waiting silently.\n"
            "6) Avoid filters that return non-zero on 'no match' and cause false failures (e.g., grep); prefer `docker ... --format` + `rg`, or add `|| true` for probe-only checks.\n"
            "7) At each phase end, summarize completed work, remaining risk, and next action. Full tool output is persisted to ~/.aiops/ops_log.md; keep conclusions clear.\n"
        ),
        "chat.context.trimmed": (
            "[Size guard] Outbound chat JSON exceeded a safe limit; trimmed historical images, shortened older tool/text output, and may drop oldest turns to reduce ~6MB upstream request errors."
        ),
        "chat.context.windowed": (
            "[Context upload optimization] To reduce token cost, this round sends only a recent window (~{budget:,} tokens); omitted {dropped} older message(s)."
        ),
        "chat.context.auto_trimmed": (
            "[Context] Local history (incl. system prefix, rough estimate) passed the threshold; oldest messages were dropped toward the target. Model/upstream limits still apply."
        ),
        "chat.context.meter_tip": (
            "Context ~{pct:.1f}%\nRough tokens: ~{rough:,} / {budget:,} (incl. cluster + ops system prefix)\n"
            "Above ~86% we auto-drop oldest turns toward ~72%."
        ),
        "chat.log.web_verify_omit": (
            "Page PNG captured (base64 ~{n} chars); full payload stays in chat; omitted in this log view"
        ),
        "chat.log.tool_ui_omitted_chars": "…[{omitted} chars omitted from log view]…",
        "chat.stall.wait_hint": "[Latency] Model round-trip ~{secs}s; if this is common it may be slow reasoning or network—a self-check prompt will be injected for the next round.",
        "chat.stall.user_followup": (
            "(Client auto-prompt) The last model/upstream step took over {secs}s. Decide: (1) acceptable slowness; (2) stuck / bad command / needs better strategy (timeouts, phases, mirrors). "
            "Answer briefly; if you should optimize, call the right tools and continue—do not only narrate."
        ),
        "cluster.title": "Cluster (MCP: list-servers / cluster-exec / test-servers; green=SSH ready)",
        "cluster.alias": "Alias",
        "cluster.host": "Host",
        "cluster.port": "Port",
        "cluster.user": "User",
        "cluster.password": "Password",
        "cluster.add": "Add",
        "cluster.remove": "Remove selected",
        "cluster.warn.title": "Cluster",
        "cluster.warn.host": "Enter host address",
        "cluster.warn.port": "Invalid port",
        "cluster.warn.alias_dup": "Alias already exists. Use a unique alias",
        "cluster.probe.tcp_fail": "Cannot reach {host}:{port} (closed port, firewall, or no route)",
        "cluster.probe.no_paramiko": "paramiko not installed; cannot verify SSH (pip install paramiko)",
        "cluster.probe.no_password_online": "Port open; no saved password — TCP only, SSH not verified",
        "cluster.probe.online": "SSH OK",
        "cluster.probe.auth_bad": "Invalid username or password (SSH authentication failed)",
        "cluster.probe.ssh_err": "SSH error: {err}",
        "cluster.log.auth_bad": "Cluster \"{alias}\" {host}:{port} user {user}: invalid username or password",
        "cluster.log.probe_fail": "Cluster \"{alias}\" {host}:{port}: {detail}",
        "cluster.ssh.auth_bad": "Invalid username or password",
        "cluster.mcp.test_btn": "MCP test cluster",
        "cluster.mcp.need_auth": "Enter auth pack above (same as MCP tools)",
        "cluster.mcp.batch_running": "Running MCP test-servers (multi-host)…",
        "cluster.mcp.batch_title": "[MCP test-servers result]",
        "assets.sync.pulled": "Synced {n} server asset(s) from control plane (bound to license; passwords stay local).",
        "mcp.sse.started": "MCP (SSE) listening: {url}",
        "mcp.sse.hint": "Multi-host: cluster-exec, test-servers, list-servers; same as GUI “MCP test cluster”; auth_code required.",
        "mcp.panel.title": "Local MCP (SSE, built-in)",
        "mcp.panel.url": "URL",
        "mcp.panel.copy": "Copy",
        "mcp.panel.desc": "Any MCP-over-HTTP client can connect; cluster rows still use local Paramiko; MCP is for AI tool calls.",
        "mcp.panel.off": "(SSE off; set AIOPS_MCP_SSE=1)",
        "mcp.panel.no_fastmcp": "(fastmcp not installed)",
        "mcp.panel.copied": "MCP URL copied to clipboard",
        "mcp.sse.fail": "MCP SSE failed to start: {err}",
        "mcp.sse.fail_bind": "MCP SSE cannot bind {url} — {err} (change AIOPS_MCP_PORT or free the port)",
        "mcp.sse.skip_no_fastmcp": "fastmcp not installed; MCP SSE skipped (pip install fastmcp)",
        "token.balance": "Token balance: {balance} | MAC: {mac}",
        "token.balance.na": "Token balance: — | MAC: {mac}",
        "msg.empty_auth": "Auth pack is empty",
        "msg.need_auth_pack": "Enter auth pack",
        "msg.auth_parse_title": "Auth pack",
        "msg.auth_parse": "Parse error: {err}",
        "msg.login.title": "Login",
        "msg.send.title": "Send",
        "msg.analyze.title": "Analyze",
        "msg.need_login": "Please log in first",
        "msg.need_image": "Capture or paste an image first",
        "msg.invalid_session": "Session invalid; log in again",
        "msg.chat_busy": "Previous chat round still running.",
        "msg.chat_aborted": "Interrupt requested for this chat round.",
        "status.conn.title": "Connection & chat",
        "status.client_ip": "This PC IP: {ip}",
        "status.control_host": "Control server: {endpoint}",
        "status.control_host.na": "Control server: —",
        "status.cluster_ssh": "SSH targets: {list}",
        "status.cluster.empty": "SSH targets: (none)",
        "status.license_id": "Current license UUID: {license_id}",
        "status.license_id.na": "Current license UUID: —",
        "status.license.usage": "Lifetime used: {lifetime} | Used/Quota: {used}/{quota} | Expires in: {remain}",
        "status.license.usage.na": "Lifetime used: — | Used/Quota: — | Expires in: —",
        "status.copy_uuid": "Copy UUID",
        "status.switch_auth": "Switch auth",
        "status.switch_auth.done": "Switched to auth change mode. Enter a new auth pack and log in.",
        "status.uuid_copied": "Current license UUID copied.",
        "chat.status.idle": "Chat: idle",
        "chat.status.busy": "Chat: in progress…",
        "chat.interrupt": "Interrupt",
        "chat.attach_files": "Attach images",
        "chat.sftp": "Send file (SFTP)",
        "sftp.title": "SFTP upload to cluster host",
        "sftp.local": "Local file",
        "sftp.target": "Target host",
        "sftp.remote_path": "Remote path",
        "sftp.run": "Upload",
        "sftp.cancel": "Cancel",
        "sftp.pick_local": "Choose file to upload",
        "sftp.need_cluster": "Add at least one cluster host (and password) first.",
        "sftp.need_target": "Add a cluster host with password, or run ssh_execute in chat once so that host appears as an upload target.",
        "sftp.alias.chat": "Chat SSH",
        "chat.attach.title": "Choose image files",
        "chat.attach.filter.images": "Images",
        "chat.attach.filter.all": "All files",
        "log.dropped.files": "Dropped {n} file(s) into chat attachments",
        "log.attached.files": "Added {n} image file(s)",
        "preflight.title": "Preflight",
        "preflight.msg": "Checking DLLs, network, and .runtime bundles…",
        "preflight.fail.footer": "\n\nFix the issues and retry. The app will not exit by itself.",
        "log.pasted": "Pasted image from clipboard.",
        "log.pasted.chat": "Pasted into chat attachments (cleared after send).",
        "log.screen_ok": "Screen captured (background).",
        "log.screen_fail": "Capture failed: {err}",
        "log.login_ok": "Logged in.",
        "lock.title": "Locked",
        "die.msg": "[AI-Ops] Process exit: {reason}",
        "net.err": "Network error: {err}",
        "vision.err": "Vision error: {err}",
        "err.decode": "Invalid auth pack (missing delimiter)",
        "err.decode.incomplete": "Incomplete auth pack",
        "err.decode.bad_url": "Embedded server URL is invalid (need http/https and hostname). Re-copy the full auth pack from the admin console.",
        "err.decode.bad_ip": "Embedded IPv4 has an octet outside 0–255 (often a corrupted copy). Regenerate and copy the full Base64 auth pack.",
        "msg.auth_fail_title": "Login failed",
        "msg.preflight_fail": "Preflight failed",
        "msg.need_new_exe": "Please download the latest EXE",
        "auth.connected": "Connected: {url}",
        "vision.prompt": "Describe the screen from an IT/Ops perspective and possible issues.",
    },
}
