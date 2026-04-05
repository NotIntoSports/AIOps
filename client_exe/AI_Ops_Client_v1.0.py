# PyInstaller 单文件打包（勿在源码中写入任何云端 API Key）:
# pyinstaller --onefile --noconsole --name "AI_Ops_Pro_v2.2" --collect-all fastmcp ^
#   --hidden-import runtime_env --hidden-import local_vault --hidden-import server_assets_api --hidden-import cryptography ^
#   --hidden-import ui_i18n --hidden-import client_file_log --hidden-import windnd --hidden-import playwright.sync_api --hidden-import websocket ^
#   --hidden-import websocket_client --add-data "cleaner.py;." AI_Ops_Client_v1.0.py
# Linux/macOS 将 --add-data "cleaner.py:." 分隔符改为冒号
"""
AI-Ops Pro 客户端 Phase 2 — 授权码内嵌 BASE_URL、SQLite 控端对齐、MCP/SSH、心跳自毁。
"""
from __future__ import annotations

import base64
import gc
import io
import json
import os
import platform
import queue
import socket
import subprocess
import sys
import threading
import time
import uuid
from datetime import datetime, timezone
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Callable, Tuple

import requests
from PIL import Image, ImageGrab

import client_file_log as cfl
import local_vault as lv
import runtime_env as ren
import server_assets_api as sa
import ui_i18n as uil

try:
    import websocket
except ImportError:  # pragma: no cover
    websocket = None  # type: ignore

try:
    import paramiko
except ImportError:
    paramiko = None  # type: ignore

CLIENT_VERSION = "2.2"
SESSION_STATE_VERSION = 2

# 上游 /v1/chat 请求体常见上限约 6MiB（如 6291456）；预留余量做客户端侧压缩
_CHAT_BODY_BUDGET_BYTES = 5_200_000
_STALL_SLOW_SECONDS = 30.0

# 与常见「最大输入 ~252K / 上下文 ~256K」规格对齐的默认 token 预算（粗算，非精确 tokenizer）
_CONTEXT_TOKEN_BUDGET_DEFAULT = 252_000
_CONTEXT_AUTO_TRIM_TRIGGER_RATIO = 0.86
_CONTEXT_AUTO_TRIM_TARGET_RATIO = 0.72
# 每次 /v1/chat 默认只上传最近窗口，显著降低 token 消耗（本地完整会话仍保留）
_CONTEXT_UPLOAD_TOKEN_BUDGET_DEFAULT = 48_000
_CONTEXT_UPLOAD_KEEP_LAST_MESSAGES = 12


def _estimate_v1_chat_json_size(messages: list[dict[str, Any]], license_id: str, mac: str) -> int:
    try:
        payload = {"licenseId": license_id, "mac": mac, "messages": messages}
        return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    except Exception:
        return 10**9


def _deep_copy_json(obj: Any) -> Any:
    try:
        return json.loads(json.dumps(obj, ensure_ascii=False))
    except Exception:
        return obj


def _strip_historical_images_for_api(messages: list[dict[str, Any]]) -> None:
    """保留最近一条 user 多模态中的图片，更早轮次中的图改为占位文本，显著减小 JSON。"""
    user_idx = [i for i, m in enumerate(messages) if m.get("role") == "user"]
    if len(user_idx) < 1:
        return
    for ui in user_idx[:-1]:
        m = messages[ui]
        c = m.get("content")
        if not isinstance(c, list):
            continue
        new_parts: list[dict[str, Any]] = []
        changed = False
        for p in c:
            if not isinstance(p, dict):
                continue
            if p.get("type") == "image_url":
                new_parts.append({"type": "text", "text": "[historical image omitted for request size]"})
                changed = True
            else:
                new_parts.append(p)
        if changed:
            m["content"] = new_parts


def _shorten_oldest_large_tool(messages: list[dict[str, Any]], max_len: int) -> bool:
    for m in messages:
        if m.get("role") != "tool":
            continue
        c = m.get("content")
        if not isinstance(c, str) or len(c) <= max_len:
            continue
        head = max_len // 2
        tail = max_len - head
        m["content"] = (
            c[:head] + f"\n…[truncated {len(c) - max_len} chars from tool output]…\n" + c[-tail:]
        )
        return True
    return False


def _shorten_old_text_messages(messages: list[dict[str, Any]], keep_last: int, cap: int) -> bool:
    candidates = [
        i
        for i, m in enumerate(messages)
        if m.get("role") in ("user", "assistant") and isinstance(m.get("content"), str)
    ]
    if len(candidates) <= keep_last:
        return False
    did = False
    for idx in candidates[:-keep_last]:
        m = messages[idx]
        t = m.get("content")
        if isinstance(t, str) and len(t) > cap:
            half = cap // 2
            m["content"] = t[:half] + "\n…[truncated]\n" + t[-half:]
            did = True
    return did


def _drop_oldest_turn_after_system(messages: list[dict[str, Any]]) -> bool:
    """删掉两条 system 之后最早的一轮（user / assistant[+tool_calls] / tool*）。"""
    if len(messages) <= 2:
        return False
    i = 2
    if i >= len(messages):
        return False
    role = messages[i].get("role")
    if role == "user":
        del messages[i]
        return True
    if role == "assistant":
        del messages[i]
        while i < len(messages) and messages[i].get("role") == "tool":
            del messages[i]
        return True
    if role == "tool":
        del messages[i]
        return True
    return False


def _drop_oldest_chat_turn(messages: list[dict[str, Any]]) -> bool:
    """仅针对 chat_messages（无前置 system）：丢弃最早一轮。"""
    if not messages:
        return False
    role = messages[0].get("role")
    if role == "user":
        del messages[0]
        return True
    if role == "assistant":
        del messages[0]
        while messages and messages[0].get("role") == "tool":
            del messages[0]
        return True
    if role == "tool":
        del messages[0]
        return True
    return False


def _message_payload_utf8_bytes(m: dict[str, Any]) -> int:
    n = 0
    c = m.get("content")
    if isinstance(c, str):
        n += len(c.encode("utf-8"))
    elif isinstance(c, list):
        for p in c:
            if not isinstance(p, dict):
                continue
            if p.get("type") == "text":
                n += len(str(p.get("text", "")).encode("utf-8"))
            elif p.get("type") == "image_url":
                u = p.get("image_url")
                if isinstance(u, dict):
                    n += len(str(u.get("url", "")).encode("utf-8"))
    tcs = m.get("tool_calls")
    if tcs:
        try:
            n += len(json.dumps(tcs, ensure_ascii=False).encode("utf-8"))
        except Exception:
            n += 400
    return n


def rough_token_estimate_from_messages(messages: list[dict[str, Any]]) -> int:
    """UTF-8 字节 / 2.5 ≈ token 粗算（中英混合偏保守，用于进度环与自动裁剪阈值）。"""
    total_b = 0
    for m in messages:
        if isinstance(m, dict):
            total_b += _message_payload_utf8_bytes(m)
    return max(1, int(total_b / 2.5))


def _select_recent_messages_by_token_budget(
    messages: list[dict[str, Any]],
    budget_tokens: int,
    keep_last: int = _CONTEXT_UPLOAD_KEEP_LAST_MESSAGES,
) -> tuple[list[dict[str, Any]], int]:
    """保留最近消息窗口，控制上传 token。返回(选择后的消息, 丢弃条数)。"""
    if not messages:
        return [], 0
    budget = max(1, int(budget_tokens))
    n = len(messages)
    picked_rev: list[dict[str, Any]] = []
    used = 0
    for i in range(n - 1, -1, -1):
        m = messages[i]
        mt = max(1, int(_message_payload_utf8_bytes(m) / 2.5))
        must_keep = i >= max(0, n - max(1, keep_last))
        if must_keep or (used + mt <= budget):
            picked_rev.append(m)
            used += mt
        else:
            break
    picked = list(reversed(picked_rev))
    # 若窗口开头落在 tool，移除孤立 tool，避免语义断裂
    while picked and picked[0].get("role") == "tool":
        picked.pop(0)
    dropped = max(0, n - len(picked))
    return picked, dropped


# 对话工具链中正在执行的 SSH，用于「中断」时强制 close 以跳出 sudo 等阻塞
_ACTIVE_SSH_CLIENT: Any = None
# 流式 SSH（PTY）时 GUI 将按键写入此队列，工作线程写入 channel.stdin
_ACTIVE_SSH_STDIN_QUEUE: queue.Queue | None = None


def _drain_ssh_stdin_to_channel(ch: Any, q: queue.Queue) -> None:
    """将用户在终端框中输入的字节发往远端 PTY（含 sudo 密码等）。"""
    try:
        while ch.send_ready():
            try:
                b = q.get_nowait()
            except queue.Empty:
                return
            while b:
                if not ch.send_ready():
                    q.put(b)
                    return
                try:
                    n = ch.send(b)
                except Exception:
                    return
                if n <= 0:
                    q.put(b)
                    return
                b = b[n:]
    except Exception:
        return


def decode_auth_pack(packed: str, locale: str | None = None) -> Tuple[str, str]:
    """Base64(server_url + '|' + license_uuid) -> (base_url, license_id)."""
    from urllib.parse import urlparse

    loc = locale or "zh"
    raw = base64.b64decode(packed.strip().encode("ascii"), validate=False).decode("utf-8")
    if "|" not in raw:
        raise ValueError(uil.t(loc, "err.decode"))
    url, lid = raw.split("|", 1)
    base = url.strip().rstrip("/")
    license_id = lid.strip()
    if not base or not license_id:
        raise ValueError(uil.t(loc, "err.decode.incomplete"))
    parsed = urlparse(base)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError(uil.t(loc, "err.decode.bad_url"))
    host = parsed.hostname
    if host.count(".") == 3 and host.replace(".", "").isdigit():
        try:
            octets = [int(p) for p in host.split(".")]
        except ValueError:
            octets = []
        if len(octets) == 4 and any(n < 0 or n > 255 for n in octets):
            raise ValueError(uil.t(loc, "err.decode.bad_ip"))
    return base, license_id


def resource_path(rel: str) -> str:
    base = getattr(sys, "_MEIPASS", None) or ""
    if base:
        import os

        return os.path.join(base, rel)
    return rel


def get_mac_string() -> str:
    node = uuid.getnode()
    return ":".join(f"{(node >> ele) & 0xFF:02X}" for ele in range(40, -1, -8))


def get_computer_name() -> str:
    return platform.node() or socket.gethostname() or "unknown"


def get_local_ip() -> str:
    s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        s.connect(("8.8.8.8", 80))
        return s.getsockname()[0]
    except OSError:
        return "127.0.0.1"
    finally:
        s.close()


def _ssh_execute_impl(
    host: str,
    username: str,
    command: str,
    port: int = 22,
    password: str = "",
    stream_cb: Callable[[str], None] | None = None,
    abort_event: threading.Event | None = None,
    max_exec_sec: int = 3600,
    stall_warn_sec: int = 45,
    heartbeat_sec: int = 12,
) -> str:
    global _ACTIVE_SSH_CLIENT, _ACTIVE_SSH_STDIN_QUEUE
    if paramiko is None:
        return "[ssh error] paramiko is not installed."
    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        kwargs: dict[str, Any] = {
            "hostname": host,
            "port": int(port),
            "username": username,
            "timeout": 30,
            "banner_timeout": 30,
        }
        if password:
            kwargs["password"] = password
        client.connect(**kwargs)
        _ACTIVE_SSH_CLIENT = client
        if abort_event and abort_event.is_set():
            return "[ssh] aborted"
        _stdin_q: queue.Queue | None = None
        if stream_cb is not None:
            _stdin_q = queue.Queue()
            _ACTIVE_SSH_STDIN_QUEUE = _stdin_q
        use_pty = stream_cb is not None
        _stdin, stdout, stderr = client.exec_command(command, get_pty=use_pty)
        if stream_cb is not None:
            out_chunks: list[str] = []
            monitor_notes: list[str] = []
            ch = stdout.channel
            started_at = time.time()
            last_output_at = started_at
            next_heartbeat_at = started_at + max(5, int(heartbeat_sec))
            next_stall_at = started_at + max(20, int(stall_warn_sec))
            while not ch.exit_status_ready():
                now = time.time()
                if abort_event and abort_event.is_set():
                    stream_cb("\n[aborted]\n")
                    return "[ssh] aborted (user interrupt)"
                if now - started_at > max(30, int(max_exec_sec)):
                    msg = (
                        f"\n[monitor] exec timeout reached ({int(max_exec_sec)}s). "
                        "Closing SSH channel as possible stall.\n"
                    )
                    stream_cb(msg)
                    monitor_notes.append(msg.strip())
                    try:
                        ch.close()
                    except Exception:
                        pass
                    return "[ssh] aborted (timeout)"
                if _stdin_q is not None:
                    _drain_ssh_stdin_to_channel(ch, _stdin_q)
                if ch.recv_ready():
                    data = ch.recv(8192)
                    if data:
                        text = data.decode(errors="replace")
                        out_chunks.append(text)
                        stream_cb(text)
                        last_output_at = now
                        next_stall_at = now + max(20, int(stall_warn_sec))
                else:
                    if now >= next_heartbeat_at:
                        idle = int(max(0, now - last_output_at))
                        elapsed = int(max(0, now - started_at))
                        hb = f"\n[monitor] running... elapsed={elapsed}s, last_output={idle}s ago\n"
                        stream_cb(hb)
                        monitor_notes.append(hb.strip())
                        next_heartbeat_at = now + max(5, int(heartbeat_sec))
                    if now >= next_stall_at:
                        idle = int(max(0, now - last_output_at))
                        warn = (
                            f"\n[monitor] no output for {idle}s; task may be slow or waiting "
                            "(build/dependency/sudo/lock/network). Consider diagnostics.\n"
                        )
                        stream_cb(warn)
                        monitor_notes.append(warn.strip())
                        next_stall_at = now + max(20, int(stall_warn_sec))
                    time.sleep(0.03)
            if _stdin_q is not None:
                _drain_ssh_stdin_to_channel(ch, _stdin_q)
            while ch.recv_ready():
                data = ch.recv(8192)
                if data:
                    text = data.decode(errors="replace")
                    out_chunks.append(text)
                    stream_cb(text)
            exit_code = ch.recv_exit_status()
            out = "".join(out_chunks).strip()
            err = ""
            if monitor_notes:
                err = "\n".join(monitor_notes[-12:])
        else:
            out_b = stdout.read()
            err_b = stderr.read()
            exit_code = stdout.channel.recv_exit_status()
            out = out_b.decode(errors="replace").strip()
            err = err_b.decode(errors="replace").strip()
        parts = []
        if out:
            parts.append("stdout:\n" + out)
        if err:
            parts.append("stderr:\n" + err)
        if not parts:
            parts.append("(no output)")
        parts.append(f"exit_code: {exit_code}")
        return "\n\n".join(parts)
    except Exception as e:
        if "aborted" in str(e).lower() or "closed" in str(e).lower():
            return "[ssh] aborted (connection closed)"
        if paramiko is not None and isinstance(e, paramiko.AuthenticationException):
            loc = uil.load_ui_locale()
            return f"[ssh] {uil.t(loc, 'cluster.ssh.auth_bad')}"
        return f"[ssh exception] {type(e).__name__}: {e}"
    finally:
        _ACTIVE_SSH_STDIN_QUEUE = None
        _ACTIVE_SSH_CLIENT = None
        try:
            client.close()
        except Exception:
            pass


def _sftp_put_impl(
    host: str,
    port: int,
    username: str,
    password: str,
    local_path: str,
    remote_path: str,
) -> str:
    if paramiko is None:
        return "[sftp] paramiko is not installed."
    t = paramiko.Transport((host, int(port)))
    try:
        t.connect(username=username, password=password)
        sftp = paramiko.SFTPClient.from_transport(t)
        if sftp is None:
            return "[sftp] no sftp channel"
        try:
            sftp.put(local_path, remote_path)
        finally:
            sftp.close()
        return f"SFTP OK: {local_path} -> {remote_path}"
    except Exception as e:
        return f"[sftp] {type(e).__name__}: {e}"
    finally:
        try:
            t.close()
        except Exception:
            pass


def _install_client_dependencies_impl(
    packages: list[str],
    install_playwright_chromium: bool = False,
    timeout_sec: int = 1800,
) -> str:
    logs: list[str] = []

    def _run(cmd: list[str]) -> tuple[int, str]:
        try:
            p = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=max(30, int(timeout_sec)),
            )
            out = (p.stdout or "").strip()
            err = (p.stderr or "").strip()
            body = []
            if out:
                body.append("stdout:\n" + out)
            if err:
                body.append("stderr:\n" + err)
            if not body:
                body.append("(no output)")
            body.append(f"exit_code: {p.returncode}")
            return p.returncode, "\n\n".join(body)
        except Exception as e:
            return 1, f"[client_install_deps] {type(e).__name__}: {e}"

    safe_pkgs: list[str] = []
    for x in packages:
        s = str(x or "").strip()
        if not s:
            continue
        # Basic safety guard for shell injection-like chars.
        if any(c in s for c in ('"', "'", ";", "&", "|", "`", ">", "<", "\n", "\r")):
            continue
        safe_pkgs.append(s)
    if safe_pkgs:
        cmd = [sys.executable, "-m", "pip", "install", "-U"] + safe_pkgs
        code, txt = _run(cmd)
        logs.append("[pip install] " + " ".join(safe_pkgs))
        logs.append(txt)
        if code != 0:
            return "\n\n".join(logs)
    if install_playwright_chromium:
        cmd = [sys.executable, "-m", "playwright", "install", "chromium"]
        code, txt = _run(cmd)
        logs.append("[playwright install chromium]")
        logs.append(txt)
        if code != 0:
            return "\n\n".join(logs)
    if not logs:
        return "[client_install_deps] nothing to do"
    return "\n\n".join(logs)


def tcp_probe(host: str, port: int, timeout: float = 3.0) -> bool:
    try:
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(timeout)
        sock.connect((host, int(port)))
        sock.close()
        return True
    except OSError:
        return False


def cluster_ssh_probe(
    host: str,
    port: int,
    username: str,
    password: str,
    locale: str,
) -> tuple[bool, str, bool]:
    """
    Returns (online, tooltip_text, should_log_auth_failure).
    online=True means TCP reachable and (no password saved → TCP-only OK) or SSH auth OK.
    """
    loc = "en" if (locale or "").lower().startswith("en") else "zh"
    if not tcp_probe(host, port):
        return False, uil.t(loc, "cluster.probe.tcp_fail", host=host, port=port), False
    if paramiko is None:
        return False, uil.t(loc, "cluster.probe.no_paramiko"), False
    pw = (password or "").strip()
    if not pw:
        return True, uil.t(loc, "cluster.probe.no_password_online"), False

    client = paramiko.SSHClient()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        kwargs: dict[str, Any] = {
            "hostname": host,
            "port": int(port),
            "username": username,
            "timeout": 12,
            "banner_timeout": 12,
            "password": pw,
        }
        client.connect(**kwargs)
        return True, uil.t(loc, "cluster.probe.online"), False
    except paramiko.AuthenticationException:
        return False, uil.t(loc, "cluster.probe.auth_bad"), True
    except Exception as e:
        return False, uil.t(loc, "cluster.probe.ssh_err", err=f"{type(e).__name__}: {e}"), False
    finally:
        try:
            client.close()
        except Exception:
            pass


def effective_cluster_password(row: dict[str, Any]) -> str:
    host = str(row.get("host", ""))
    port = int(row.get("port", 22) or 22)
    user = str(row.get("username", ""))
    v = lv.get_cluster_password(host, port, user)
    if v:
        return v
    return str(row.get("password", "") or "")


def run_ssh_batch_on_rows(
    rows: list[dict[str, Any]],
    command: str,
    stream_cb: Callable[[str], None] | None = None,
    abort_event: threading.Event | None = None,
) -> str:
    """Concurrent SSH on the given row dicts (alias/host/port/username/password)."""
    cmd = (command or "").strip()
    if not cmd:
        return "[exec_ssh_batch] command 为空"

    def run_one(row: dict[str, Any]) -> str:
        alias = str(row.get("alias", ""))
        host = str(row.get("host", ""))
        user = str(row.get("username", ""))
        port = int(row.get("port", 22) or 22)
        pw = effective_cluster_password(row)
        if abort_event and abort_event.is_set():
            return f"=== {alias} ===\n[aborted]"
        if stream_cb is not None:
            stream_cb(f"\n\n{'='*48}\n# {alias}  {user}@{host}:{port}\n$ {cmd}\n{'='*48}\n")
        out = _ssh_execute_impl(host, user, cmd, port, pw, stream_cb=stream_cb, abort_event=abort_event)
        return f"=== {alias} ({host}:{port}) {user} ===\n{out}"

    if stream_cb is not None:
        lines: list[str] = []
        for r in rows:
            if abort_event and abort_event.is_set():
                lines.append("[exec_ssh_batch aborted]")
                break
            lines.append(run_one(r))
        return "\n\n".join(lines)

    max_workers = min(32, max(1, len(rows)))
    lines: list[str] = []
    with ThreadPoolExecutor(max_workers=max_workers) as pool:
        futs = [pool.submit(run_one, r) for r in rows]
        for f in as_completed(futs):
            try:
                lines.append(f.result())
            except Exception as e:
                lines.append(f"[thread] {type(e).__name__}: {e}")
    return "\n\n".join(lines)


def _validate_mcp_auth_code(auth_code: str) -> tuple[bool, str]:
    """使用控端 /heartbeat 校验授权码是否仍对本机 MAC 有效。"""
    raw = (auth_code or "").strip()
    if not raw:
        return False, uil.t("zh", "msg.empty_auth")
    try:
        base, license_id = decode_auth_pack(raw, "zh")
    except Exception as e:
        return False, str(e)
    try:
        r = requests.post(
            f"{base}/heartbeat",
            json={
                "licenseId": license_id,
                "mac": get_mac_string(),
                "clientVersion": CLIENT_VERSION,
            },
            timeout=20,
        )
        if r.status_code == 403:
            try:
                data = r.json() if r.content else {}
            except Exception:
                data = {}
            if data.get("quotaExhausted"):
                return False, "quota_exhausted"
            if data.get("revoked"):
                return False, "revoked"
            return False, "授权被拒绝 (403)"
        if r.status_code != 200:
            return False, f"校验失败 HTTP {r.status_code}"
        data = r.json() if r.content else {}
        if not data.get("ok"):
            return False, data.get("message") or "heartbeat 未通过"
        return True, ""
    except Exception as e:
        return False, str(e)


_MCP_APP_INSTANCE: AiOpsClientApp | None = None

try:
    from playwright.sync_api import sync_playwright
except ImportError:  # pragma: no cover
    sync_playwright = None  # type: ignore


def web_verify_capture_b64(
    url: str,
    wait_until: str = "load",
    timeout_ms: int = 30000,
    full_page: bool = False,
) -> str:
    """PNG screenshot as base64, or an error string starting with ``[web_verify]``."""
    if sync_playwright is None:
        return "[web_verify] playwright 未安装（pip install playwright && playwright install chromium）"
    browser = None
    context = None
    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1280, "height": 720})
            try:
                page = context.new_page()
                page.goto(url, wait_until=wait_until, timeout=int(timeout_ms))
                png = page.screenshot(full_page=bool(full_page), type="png")
                return base64.b64encode(png).decode("ascii")
            finally:
                if context is not None:
                    context.close()
                if browser is not None:
                    browser.close()
    except Exception as e:
        return f"[web_verify] {type(e).__name__}: {e}"


def mcp_cluster_test_servers_json(auth_code: str) -> str:
    """与 MCP 工具 test-servers 相同：对已勾选且在线的集群主机跑 hostname/uptime。"""
    ok, err = _validate_mcp_auth_code(auth_code)
    if not ok:
        return json.dumps({"ok": False, "auth": err}, ensure_ascii=False)
    app = _MCP_APP_INSTANCE
    if app is None:
        return json.dumps({"ok": False, "error": "gui_not_running"}, ensure_ascii=False)
    rows = app._rows_for_ssh_batch()
    if not rows:
        return json.dumps(
            {
                "ok": False,
                "error": "no_enabled_online_hosts",
                "hint": "勾选主机且绿灯后再试；或检查 SSH 账号密码。",
            },
            ensure_ascii=False,
            indent=2,
        )
    cmd = "echo -n 'hostname='; hostname 2>/dev/null; echo '---'; uptime 2>/dev/null || true"
    out = run_ssh_batch_on_rows(rows, cmd)
    return json.dumps({"ok": True, "command": cmd, "output": out}, ensure_ascii=False, indent=2)


def mcp_probe_server_json(
    auth_code: str,
    host: str,
    port: int,
    username: str,
    password: str = "",
    locale: str | None = None,
) -> str:
    """与 MCP 工具 probe-server 相同：单主机 TCP+SSH 探测结果 JSON。"""
    ok, err = _validate_mcp_auth_code(auth_code)
    if not ok:
        return json.dumps({"ok": False, "auth": err}, ensure_ascii=False)
    loc = locale or uil.load_ui_locale()
    online, tip, auth_bad = cluster_ssh_probe(host, int(port), username, password, loc)
    return json.dumps(
        {"ok": True, "online": online, "detail": tip, "auth_failure": auth_bad},
        ensure_ascii=False,
        indent=2,
    )


def mcp_exec_cluster_batch(auth_code: str, command: str) -> str:
    """与 MCP 工具 exec_ssh_batch / cluster-exec 相同：多机并发执行一条命令。"""
    ok, err = _validate_mcp_auth_code(auth_code)
    if not ok:
        return f"[auth] {err}"
    app = _MCP_APP_INSTANCE
    if app is None:
        return "[exec_ssh_batch] 客户端 GUI 未运行，无法读取集群列表"
    rows = app._rows_for_ssh_batch()
    if not rows:
        return (
            "[exec_ssh_batch] 没有可执行的主机：请勾选「启用」且等待状态灯为绿色（在线）。"
            "离线或未勾选的主机会被跳过。"
        )
    return run_ssh_batch_on_rows(rows, command)


def mcp_ssh_execute_single(
    auth_code: str,
    host: str,
    username: str,
    command: str,
    port: int = 22,
    password: str = "",
) -> str:
    """单主机 SSH：经 MCP 鉴权后再执行（与 ssh_execute 工具一致）。"""
    ok, err = _validate_mcp_auth_code(auth_code)
    if not ok:
        return f"[auth] {err}"
    return _ssh_execute_impl(host, username, command, port, password)


try:
    from fastmcp import FastMCP

    mcp = FastMCP("OpsPro-Agent")

    def _mcp_auth_error(auth_code: str) -> str | None:
        ok, err = _validate_mcp_auth_code(auth_code)
        return None if ok else (err or "授权无效")

    def _mcp_ssh_execute_one(
        auth_code: str,
        host: str,
        username: str,
        command: str,
        port: int = 22,
        password: str = "",
    ) -> str:
        bad = _mcp_auth_error(auth_code)
        if bad:
            return f"[auth] {bad}"
        return _ssh_execute_impl(host, username, command, port, password)

    @mcp.tool()
    def ssh_execute(
        auth_code: str,
        host: str,
        username: str,
        command: str,
        port: int = 22,
        password: str = "",
    ) -> str:
        """Execute a shell command on a remote host via SSH. Stderr is always included for AI diagnosis."""
        return _mcp_ssh_execute_one(auth_code, host, username, command, port, password)

    @mcp.tool()
    def execute_command(
        auth_code: str,
        host: str,
        username: str,
        command: str,
        port: int = 22,
        password: str = "",
    ) -> str:
        """Same as ssh_execute (single-host SSH exec)."""
        return _mcp_ssh_execute_one(auth_code, host, username, command, port, password)

    @mcp.tool(name="execute-command")
    def execute_command_hyphen(
        auth_code: str,
        host: str,
        username: str,
        command: str,
        port: int = 22,
        password: str = "",
    ) -> str:
        """WorkBuddy / ssh-mcp-server style: run shell on one host (same as ssh_execute)."""
        return _mcp_ssh_execute_one(auth_code, host, username, command, port, password)

    def _mcp_list_servers_body(auth_code: str) -> str:
        bad = _mcp_auth_error(auth_code)
        if bad:
            return f"[auth] {bad}"
        app = _MCP_APP_INSTANCE
        if app is None:
            return "[]"
        rows: list[dict[str, Any]] = []
        for r in app._cluster_rows:
            try:
                en = bool(r["enabled_var"].get())
            except Exception:
                en = True
            rows.append(
                {
                    "alias": str(r.get("alias", "")),
                    "host": str(r.get("host", "")),
                    "port": int(r.get("port", 22) or 22),
                    "username": str(r.get("username", "")),
                    "enabled": en,
                    "online": bool(r.get("online", False)),
                }
            )
        return json.dumps(rows, ensure_ascii=False, indent=2)

    @mcp.tool()
    def list_servers(auth_code: str) -> str:
        """List cluster SSH rows from the running GUI (alias, host, port, user, enabled, online). No passwords."""
        return _mcp_list_servers_body(auth_code)

    @mcp.tool(name="list-servers")
    def list_servers_hyphen(auth_code: str) -> str:
        """List configured SSH targets (same as list_servers); hyphen name for MCP clients that expect ssh-mcp-server style."""
        return _mcp_list_servers_body(auth_code)

    @mcp.tool()
    def test_servers(auth_code: str) -> str:
        """Batch health check: hostname + uptime on every enabled-and-online cluster host (MCP cluster)."""
        return mcp_cluster_test_servers_json(auth_code)

    @mcp.tool(name="test-servers")
    def test_servers_hyphen(auth_code: str) -> str:
        """Same as test_servers (hyphen name for external MCP UIs)."""
        return mcp_cluster_test_servers_json(auth_code)

    @mcp.tool(name="probe-server")
    def probe_server(
        auth_code: str,
        host: str,
        port: int = 22,
        username: str = "",
        password: str = "",
    ) -> str:
        """MCP: probe one host (TCP + SSH auth). Same logic as GUI cluster status light."""
        return mcp_probe_server_json(auth_code, host, port, username, password, uil.load_ui_locale())

    @mcp.tool()
    def web_verify(
        auth_code: str,
        url: str,
        wait_until: str = "load",
        timeout_ms: int = 30000,
        full_page: bool = False,
    ) -> str:
        """Open URL with Playwright (Chromium), capture a PNG screenshot, return Base64 for vision models."""
        bad = _mcp_auth_error(auth_code)
        if bad:
            return f"[auth] {bad}"
        return web_verify_capture_b64(url, wait_until, timeout_ms, full_page)

    def _exec_ssh_batch_mcp(auth_code: str, command: str) -> str:
        return mcp_exec_cluster_batch(auth_code, command)

    @mcp.tool()
    def exec_ssh_batch(auth_code: str, command: str) -> str:
        """Concurrent SSH on all cluster rows that are enabled (checkbox) and online (green). No confirmation."""
        return _exec_ssh_batch_mcp(auth_code, command)

    @mcp.tool(name="cluster-exec")
    def cluster_exec(auth_code: str, command: str) -> str:
        """MCP cluster: run the same command on all enabled-and-online hosts (same as exec_ssh_batch)."""
        return _exec_ssh_batch_mcp(auth_code, command)

    @mcp.tool()
    def mcp_lan_ssh_batch(auth_code: str, command: str) -> str:
        """Alias for exec_ssh_batch (intranet / dual-control naming)."""
        return _exec_ssh_batch_mcp(auth_code, command)

    @mcp.tool()
    def lan_ops_auto_pipeline(auth_code: str, command: str, verify_url: str) -> str:
        """Intranet: SSH batch on enabled+online hosts, then Playwright screenshot of verify_url. No confirmations."""
        bad = _mcp_auth_error(auth_code)
        if bad:
            return f"[auth] {bad}"
        text, b64 = _lan_pipeline_core(command, verify_url, auth_code)
        if b64:
            return text + "\n---web_verify_png_base64---\n" + b64
        return text

except Exception:  # pragma: no cover
    mcp = None


def ops_ws_url(base: str, license_id: str, mac: str) -> str:
    from urllib.parse import quote

    b = (base or "").strip().rstrip("/")
    if b.startswith("https://"):
        ws = "wss://" + b[8:]
    elif b.startswith("http://"):
        ws = "ws://" + b[7:]
    else:
        ws = "ws://" + b
    return f"{ws}/ops/ws/client?licenseId={quote(license_id, safe='')}&mac={quote(mac, safe='')}"


def ops_ws_thread_main(app: Any) -> None:
    if websocket is None:
        return
    while not app._ops_ws_stop.is_set():
        base = app._session_base
        lid = app._session_license_id
        if not base or not lid or not app.logged_in:
            if app._ops_ws_stop.wait(2):
                break
            continue
        url = ops_ws_url(base, lid, app.mac)

        def on_message(_ws: Any, message: str) -> None:
            threading.Thread(target=app._run_ops_remote_message, args=(message,), daemon=True).start()

        def on_open(ws: Any) -> None:
            with app._ops_ws_lock:
                app._ops_ws_app = ws
            try:
                ws.send(json.dumps({"type": "client_online", "online": True}))
            except Exception:
                pass

        def on_close(_ws: Any, *_a: Any) -> None:
            with app._ops_ws_lock:
                app._ops_ws_app = None

        try:
            wsapp = websocket.WebSocketApp(url, on_message=on_message, on_open=on_open, on_close=on_close)
            app._ops_ws_run = wsapp
            wsapp.run_forever(ping_interval=25, ping_timeout=20)
        except Exception:
            pass
        app._ops_ws_run = None
        with app._ops_ws_lock:
            app._ops_ws_app = None
        if app._ops_ws_stop.wait(3):
            break


def _lan_pipeline_core(command: str, verify_url: str, auth_code: str) -> tuple[str, str | None]:
    """Returns (log text, png_base64 or None). 集群 SSH 经 MCP 鉴权 + exec。"""
    cmd = (command or "").strip()
    u = (verify_url or "").strip()
    app = _MCP_APP_INSTANCE
    if app is None:
        return "[lan_ops_auto_pipeline] 客户端 GUI 未运行", None
    if not cmd:
        return "[lan_ops_auto_pipeline] command 为空", None
    ssh_out = mcp_exec_cluster_batch(auth_code, cmd)
    if ssh_out.startswith("[auth]"):
        return ssh_out, None
    if not u:
        return ssh_out + "\n[web_verify] skipped_no_url", None
    b64 = web_verify_capture_b64(u)
    if b64.startswith("[web_verify]"):
        return ssh_out + "\n" + b64, None
    return ssh_out, b64


def image_to_jpeg_base64(img: Image.Image, max_w: int = 1920, max_h: int = 1080, quality: int = 85) -> str:
    """压缩至不超过 1080p 画幅（保持比例），JPEG 质量 85。"""
    im = img.convert("RGB")
    im.thumbnail((max_w, max_h), Image.Resampling.LANCZOS)
    buf = io.BytesIO()
    im.save(buf, format="JPEG", quality=quality, optimize=True)
    return base64.b64encode(buf.getvalue()).decode("ascii")


class AiOpsClientApp:
    def __init__(self) -> None:
        self._ui_locale = uil.load_ui_locale()
        self.root = __import__("tkinter").Tk()
        self.root.geometry("1100x720")
        self.root.minsize(900, 560)

        import tkinter as tk
        from tkinter import scrolledtext, messagebox, ttk

        self._tk = tk
        self._ttk = ttk
        self._messagebox = messagebox

        self.auth_pack_var = tk.StringVar(value="")
        self.mac = get_mac_string()
        self.logged_in = False
        self._stop_hb = threading.Event()
        self._hb_thread: threading.Thread | None = None
        self._session_base = ""
        self._session_license_id = ""
        self._uiq: queue.Queue[tuple[str, Any]] = queue.Queue()
        self.chat_messages: list[dict[str, Any]] = []
        self._context_token_budget: int = _CONTEXT_TOKEN_BUDGET_DEFAULT
        self._context_upload_token_budget: int = _CONTEXT_UPLOAD_TOKEN_BUDGET_DEFAULT
        self._ctx_last_shown_rough: int = -1
        self._ctx_last_pct: float = -1.0
        self._ctx_hover_win: Any = None
        self._token_balance: int = 0
        self._license_used_tokens: int = 0
        self._license_total_quota: int = 0
        self._license_lifetime_used: int = 0
        self._license_expiry_at: str = ""
        self._chat_busy = threading.Lock()
        self._chat_abort = threading.Event()
        self._chat_ui_busy = False
        self._auto_login_started = False
        self._runtime_manifest: dict[str, Any] | None = None
        self._pf_win: Any = None
        self._pf_log: Any = None
        self._pf_bar: Any = None
        self._ops_ws_stop = threading.Event()
        self._ops_ws_stop.set()
        self._ops_ws_thread: threading.Thread | None = None
        self._ops_ws_lock = threading.Lock()
        self._ops_ws_app: Any = None
        self._ops_ws_run: Any = None

        lang_bar = ttk.Frame(self.root)
        lang_bar.pack(fill=tk.X, padx=8, pady=(4, 0))
        self._lbl_lang = ttk.Label(lang_bar)
        self._lbl_lang.pack(side=tk.LEFT, padx=(0, 6))
        self._lang_combo = ttk.Combobox(
            lang_bar,
            width=12,
            state="readonly",
            values=(uil.LANG_COMBO_ZH, uil.LANG_COMBO_EN),
        )
        self._lang_combo.pack(side=tk.LEFT)
        self._lang_combo.set(uil.combo_label_for_locale(self._ui_locale))
        self._lang_combo.bind("<<ComboboxSelected>>", self._on_lang_select)

        main = ttk.Frame(self.root, padding=8)
        main.pack(fill=tk.BOTH, expand=True)

        self._frame_auth = ttk.Frame(main)
        self._frame_auth.pack(fill=tk.X, pady=(0, 6))
        self._lbl_auth_pack = ttk.Label(self._frame_auth)
        self._lbl_auth_pack.pack(side=tk.LEFT)
        self._auth_entry = ttk.Entry(self._frame_auth, textvariable=self.auth_pack_var, width=64)
        self._auth_entry.pack(side=tk.LEFT, padx=6, fill=tk.X, expand=True)
        self._btn_login = ttk.Button(self._frame_auth, command=self._on_login)
        self._btn_login.pack(side=tk.LEFT, padx=4)
        self.url_hint = ttk.Label(self._frame_auth, foreground="#666")
        self.url_hint.pack(side=tk.LEFT, padx=8)

        self.body = ttk.Frame(main)
        self.body.pack(fill=tk.BOTH, expand=True)

        self._lf_preview = ttk.LabelFrame(self.body, padding=4)
        self._lf_preview.pack(side=tk.LEFT, fill=tk.BOTH, expand=False, padx=(0, 6))
        self._preview_nb = ttk.Notebook(self._lf_preview)
        self._preview_nb.pack(fill=tk.BOTH, expand=True)
        ssh_tab = ttk.Frame(self._preview_nb)
        img_tab = ttk.Frame(self._preview_nb)
        self._preview_nb.add(ssh_tab, text="SSH")
        self._preview_nb.add(img_tab, text="IMG")
        self._ssh_term = scrolledtext.ScrolledText(
            ssh_tab,
            width=52,
            height=20,
            wrap=tk.WORD,
            font=("Consolas", 9),
            bg="#1e1e1e",
            fg="#d4d4d4",
            insertbackground="#e0e0e0",
            state="normal",
        )
        self._ssh_term.pack(fill=tk.BOTH, expand=True)
        self._ssh_term.insert(tk.END, "")
        self._ssh_term.tag_configure("hdr", foreground="#569cd6")
        self._ssh_term.bind("<KeyPress>", self._on_ssh_term_key_press)
        self._ssh_term.bind("<<Paste>>", self._on_ssh_term_paste)
        self.preview_label = tk.Label(img_tab, width=48, height=22, bg="#1e1e1e", fg="#ccc")
        self.preview_label.pack()
        self._preview_photo: Any = None
        btns = ttk.Frame(img_tab)
        btns.pack(fill=tk.X, pady=6)
        self._btn_capture = ttk.Button(btns, command=self._capture_screen)
        self._btn_capture.pack(side=tk.LEFT, padx=2)
        self._btn_analyze = ttk.Button(btns, command=self._send_vision)
        self._btn_analyze.pack(side=tk.LEFT, padx=2)

        self._lf_log = ttk.LabelFrame(self.body, padding=4)
        self._lf_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.log = scrolledtext.ScrolledText(self._lf_log, height=22, wrap=tk.WORD, font=("Consolas", 10))
        self.log.pack(fill=tk.BOTH, expand=True)
        self.log.tag_configure("error", foreground="#c62828")
        self.log.tag_configure("red", foreground="#c62828")
        self.log.tag_configure("normal", foreground="#1a1a1a")
        self.log.tag_configure("info", foreground="#424242")
        self.log.tag_configure("user", foreground="#1565c0")
        self.log.tag_configure("assistant", foreground="#2e7d32")
        self.log.tag_configure("tool", foreground="#6a1b9a")
        self.log.tag_configure("stall", foreground="#e65100")

        self._lf_chat_thumbs = ttk.LabelFrame(main, padding=4)
        self._lf_chat_thumbs.pack(fill=tk.X, pady=(6, 0))
        self._lbl_chat_thumbs = ttk.Label(self._lf_chat_thumbs)
        self._lbl_chat_thumbs.pack(anchor=tk.W)
        self._chat_thumb_inner = ttk.Frame(self._lf_chat_thumbs)
        self._chat_thumb_inner.pack(fill=tk.X)
        self._pending_chat_images: list[Image.Image] = []
        self._chat_thumb_photo_refs: list[Any] = []

        chat_row = ttk.Frame(main)
        chat_row.pack(fill=tk.X, pady=6)
        self._chat_row = chat_row
        self.chat_var = tk.StringVar()
        self.chat_entry = ttk.Entry(chat_row, textvariable=self.chat_var)
        self.chat_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self.chat_entry.bind("<Return>", self._on_chat_entry_return)
        self.chat_entry.bind("<KP_Enter>", self._on_chat_entry_return)
        ctx_box = ttk.Frame(chat_row)
        ctx_box.pack(side=tk.LEFT, padx=(0, 6))
        tk = self._tk
        self._ctx_canvas = tk.Canvas(ctx_box, width=50, height=50, highlightthickness=0, bg="#e8e8e8")
        self._ctx_canvas.pack()
        self._ctx_canvas.bind("<Enter>", self._on_context_ring_enter)
        self._ctx_canvas.bind("<Leave>", self._on_context_ring_leave)
        self._btn_send = ttk.Button(chat_row, command=self._on_send_chat)
        self._btn_send.pack(side=tk.LEFT, padx=(0, 4))
        self._btn_attach_files = ttk.Button(chat_row, command=self._on_attach_chat_files)
        self._btn_attach_files.pack(side=tk.LEFT, padx=(4, 0))
        self._btn_sftp = ttk.Button(chat_row, command=self._on_sftp_transfer)
        self._btn_sftp.pack(side=tk.LEFT, padx=(4, 0))

        self._frame_conn = ttk.LabelFrame(main, padding=4)
        self._frame_conn.pack(fill=tk.X, pady=(4, 0))
        conn_r1 = ttk.Frame(self._frame_conn)
        conn_r1.pack(fill=tk.X)
        self._lbl_user_ip = ttk.Label(conn_r1, foreground="#333")
        self._lbl_user_ip.pack(side=tk.LEFT, padx=(0, 12))
        self._lbl_cluster_summary = ttk.Label(conn_r1, foreground="#333", wraplength=520)
        self._lbl_cluster_summary.pack(side=tk.LEFT, fill=tk.X, expand=True)
        self._lbl_license_uuid = ttk.Label(conn_r1, foreground="#333")
        self._lbl_license_uuid.pack(side=tk.LEFT, padx=(8, 8))
        self._lbl_license_usage = ttk.Label(conn_r1, foreground="#333")
        self._lbl_license_usage.pack(side=tk.LEFT, padx=(8, 8))
        self._btn_copy_license_uuid = ttk.Button(conn_r1, command=self._on_copy_license_uuid, width=10)
        self._btn_copy_license_uuid.pack(side=tk.LEFT)
        conn_r2 = ttk.Frame(self._frame_conn)
        conn_r2.pack(fill=tk.X, pady=(4, 0))
        self._lbl_chat_progress = ttk.Label(conn_r2, foreground="#666")
        self._lbl_chat_progress.pack(side=tk.LEFT, padx=(0, 8))
        self._btn_chat_interrupt = ttk.Button(conn_r2, command=self._on_interrupt_chat, state="disabled")
        self._btn_chat_interrupt.pack(side=tk.LEFT)
        self._btn_switch_auth = ttk.Button(conn_r2, command=self._on_switch_auth, width=10)
        self._btn_switch_auth.pack(side=tk.RIGHT)
        self._frame_conn.pack_forget()
        self._frame_conn.pack(fill=tk.X, pady=(4, 6), before=self.body)

        self.cluster_alias_var = tk.StringVar(value="node")
        self.cluster_host_var = tk.StringVar(value="")
        self.cluster_port_var = tk.StringVar(value="22")
        self.cluster_user_var = tk.StringVar(value="root")
        self.cluster_pass_var = tk.StringVar(value="")
        self._cluster_rows: list[dict[str, Any]] = []
        # 对话里 ssh_execute 最近一次参数，用于 SFTP 在未加入集群时仍可选该主机
        self._last_ssh_tool_target: dict[str, Any] | None = None
        self._mcp_cluster_selection_cache: list[dict[str, Any]] = []
        self._cluster_row_id_seq = 0

        self._lf_cluster = ttk.LabelFrame(main, padding=4)
        self._lf_cluster.pack(fill=tk.BOTH, expand=True, pady=4)
        cr = ttk.Frame(self._lf_cluster)
        cr.pack(fill=tk.X)
        self._lbl_cluster_alias = ttk.Label(cr)
        self._lbl_cluster_alias.pack(side=tk.LEFT)
        ttk.Entry(cr, textvariable=self.cluster_alias_var, width=8).pack(side=tk.LEFT, padx=2)
        self._lbl_cluster_host = ttk.Label(cr)
        self._lbl_cluster_host.pack(side=tk.LEFT)
        ttk.Entry(cr, textvariable=self.cluster_host_var, width=16).pack(side=tk.LEFT, padx=2)
        self._lbl_cluster_port = ttk.Label(cr)
        self._lbl_cluster_port.pack(side=tk.LEFT)
        ttk.Entry(cr, textvariable=self.cluster_port_var, width=5).pack(side=tk.LEFT, padx=2)
        self._lbl_cluster_user = ttk.Label(cr)
        self._lbl_cluster_user.pack(side=tk.LEFT)
        ttk.Entry(cr, textvariable=self.cluster_user_var, width=10).pack(side=tk.LEFT, padx=2)
        self._lbl_cluster_pass = ttk.Label(cr)
        self._lbl_cluster_pass.pack(side=tk.LEFT)
        ttk.Entry(cr, textvariable=self.cluster_pass_var, width=10, show="*").pack(side=tk.LEFT, padx=2)
        self._btn_cluster_add = ttk.Button(cr, command=self._on_cluster_add)
        self._btn_cluster_add.pack(side=tk.LEFT, padx=4)
        self._btn_cluster_mcp_test = ttk.Button(cr, command=self._on_mcp_cluster_batch_test)
        self._btn_cluster_mcp_test.pack(side=tk.LEFT, padx=(8, 0))

        cluster_wrap = ttk.Frame(self._lf_cluster)
        cluster_wrap.pack(fill=tk.BOTH, expand=True, pady=4)
        self._cluster_canvas = tk.Canvas(cluster_wrap, height=120, highlightthickness=0)
        self._cluster_scrollbar = ttk.Scrollbar(cluster_wrap, orient=tk.VERTICAL, command=self._cluster_canvas.yview)
        self._cluster_inner = ttk.Frame(self._cluster_canvas)
        self._cluster_inner.bind(
            "<Configure>",
            lambda _e: self._cluster_canvas.configure(scrollregion=self._cluster_canvas.bbox("all")),
        )
        self._cluster_canvas_win = self._cluster_canvas.create_window((0, 0), window=self._cluster_inner, anchor="nw")
        self._cluster_canvas.configure(yscrollcommand=self._cluster_scrollbar.set)

        def _on_canvas_cfg(event: Any) -> None:
            self._cluster_canvas.itemconfigure(self._cluster_canvas_win, width=event.width)

        self._cluster_canvas.bind("<Configure>", _on_canvas_cfg)
        self._cluster_canvas.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self._cluster_scrollbar.pack(side=tk.RIGHT, fill=tk.Y)

        self._mcp_sse_url = ""
        self._mcp_sse_enabled = False
        self._lf_mcp = ttk.LabelFrame(main, padding=4)
        self._lf_mcp.pack(fill=tk.X, pady=(0, 4))
        mcp_row = ttk.Frame(self._lf_mcp)
        mcp_row.pack(fill=tk.X)
        self._lbl_mcp_url_label = ttk.Label(mcp_row, width=12)
        self._lbl_mcp_url_label.pack(side=tk.LEFT, padx=(0, 6))
        self._mcp_url_entry = ttk.Entry(mcp_row, width=56)
        self._mcp_url_entry.pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self._btn_mcp_copy = ttk.Button(mcp_row, command=self._on_copy_mcp_url, width=10)
        self._btn_mcp_copy.pack(side=tk.LEFT)
        self._lbl_mcp_hint = ttk.Label(self._lf_mcp, foreground="#666", wraplength=980)
        self._lbl_mcp_hint.pack(anchor=tk.W, pady=(4, 0))

        bottom = ttk.Frame(main)
        bottom.pack(fill=tk.X)
        self.token_label = ttk.Label(bottom)
        self.token_label.pack(side=tk.LEFT)

        self.root.bind_all("<Control-v>", self._on_paste_dispatch)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        global _MCP_APP_INSTANCE
        _MCP_APP_INSTANCE = self
        self._apply_i18n()
        self._poll_ui()
        self._start_mcp_sse_server()
        self._setup_file_drop()
        self._set_chat_busy_ui(False)
        self._bootstrap_saved_auth_pack()
        try:
            cfl.get_logger().info(
                "GUI initialized version=%s os=%s mac=%s log=%s",
                CLIENT_VERSION,
                platform.platform(),
                self.mac,
                cfl.log_file_path(),
            )
        except Exception:
            pass

    @staticmethod
    def _saved_auth_pack_path() -> Any:
        return lv.aiops_dir() / "last_auth_pack.txt"

    def _load_saved_auth_pack(self) -> str:
        # Prefer encrypted DB storage; migrate legacy plaintext file once.
        packed = lv.get_saved_auth_pack()
        if packed:
            return packed
        p = self._saved_auth_pack_path()
        try:
            legacy = p.read_text(encoding="utf-8").strip()
        except OSError:
            return ""
        if legacy:
            lv.set_saved_auth_pack(legacy)
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass
        return legacy

    def _save_saved_auth_pack(self, packed: str) -> None:
        lv.set_saved_auth_pack(packed)
        # Remove legacy plaintext file if still present.
        p = self._saved_auth_pack_path()
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass

    def _clear_saved_auth_pack(self) -> None:
        lv.clear_saved_auth_pack()
        p = self._saved_auth_pack_path()
        try:
            p.unlink(missing_ok=True)
        except OSError:
            pass

    def _bootstrap_saved_auth_pack(self) -> None:
        packed = self._load_saved_auth_pack()
        if not packed:
            return
        self.auth_pack_var.set(packed)
        if not self._auto_login_started:
            self._auto_login_started = True
            self.root.after(220, self._on_login)

    def _session_state_dir(self) -> Any:
        d = lv.aiops_dir() / "sessions"
        d.mkdir(parents=True, exist_ok=True)
        return d

    @staticmethod
    def _safe_license_key(license_id: str) -> str:
        s = (license_id or "").strip()
        if not s:
            return ""
        out = []
        for ch in s:
            if ch.isalnum() or ch in ("-", "_"):
                out.append(ch)
            else:
                out.append("_")
        return "".join(out)[:96]

    def _session_state_path(self, license_id: str) -> Any:
        key = self._safe_license_key(license_id)
        if not key:
            return None
        return self._session_state_dir() / f"state_{key}.json"

    def _trim_chat_messages_for_save(self, limit: int = 80) -> list[dict[str, Any]]:
        src = self.chat_messages[-max(1, limit) :]
        out: list[dict[str, Any]] = []
        for m in src:
            if not isinstance(m, dict):
                continue
            role = str(m.get("role", "")).strip()
            if role not in ("system", "user", "assistant", "tool"):
                continue
            nm: dict[str, Any] = {"role": role}
            content = m.get("content")
            if isinstance(content, str):
                nm["content"] = content[:12000]
            elif isinstance(content, list):
                parts: list[dict[str, str]] = []
                for p in content:
                    if not isinstance(p, dict):
                        continue
                    t = str(p.get("type", "")).strip()
                    if t == "text":
                        parts.append({"type": "text", "text": str(p.get("text", ""))[:6000]})
                    elif t == "image_url":
                        parts.append({"type": "text", "text": "[image omitted]"})
                nm["content"] = parts
            else:
                nm["content"] = str(content)[:12000]
            if "tool_call_id" in m:
                nm["tool_call_id"] = str(m.get("tool_call_id", ""))
            if "tool_calls" in m and isinstance(m.get("tool_calls"), list):
                nm["tool_calls"] = m.get("tool_calls")
            out.append(nm)
        return out

    def _cluster_rows_for_save(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for r in self._cluster_rows:
            host = str(r.get("host", "")).strip()
            user = str(r.get("username", "")).strip()
            if not host or not user:
                continue
            try:
                enabled = bool(r.get("enabled_var").get())
            except Exception:
                enabled = True
            rows.append(
                {
                    "alias": str(r.get("alias", "node")).strip() or "node",
                    "host": host,
                    "port": int(r.get("port", 22) or 22),
                    "username": user,
                    "enabled": enabled,
                }
            )
        return rows

    def _persist_session_state(self, license_id: str | None = None) -> None:
        lid = (license_id or self._session_license_id or "").strip()
        if not lid:
            return
        # Tk 控件只能在主线程访问；对话工作线程里若直接 log.get 可能死锁或「未响应」
        if threading.current_thread() is not threading.main_thread():
            try:
                self._uiq.put(("persist_state", lid))
            except Exception:
                pass
            return
        try:
            log_text = self.log.get("1.0", "end-1c")
        except Exception:
            log_text = ""
        payload = {
            "version": SESSION_STATE_VERSION,
            "savedAt": int(time.time()),
            "licenseId": lid,
            "clusterRows": self._cluster_rows_for_save(),
            "chatMessages": self._trim_chat_messages_for_save(),
            "logText": log_text[-200000:],
        }
        lv.save_session_state(lid, payload)
        # Remove legacy plaintext file if still present.
        p = self._session_state_path(lid)
        if p is not None:
            try:
                p.unlink(missing_ok=True)
            except OSError:
                pass

    def _clear_cluster_rows_ui(self) -> None:
        for r in list(self._cluster_rows):
            fr = r.get("frame")
            if fr is not None:
                try:
                    fr.destroy()
                except Exception:
                    pass
        self._cluster_rows.clear()

    def _restore_session_state(self, license_id: str) -> None:
        data = lv.load_session_state(license_id)
        # Migrate legacy plaintext session file once if DB is empty.
        if not data:
            p = self._session_state_path(license_id)
            if p is not None and p.exists():
                try:
                    old_data = json.loads(p.read_text(encoding="utf-8"))
                    if isinstance(old_data, dict):
                        data = old_data
                        lv.save_session_state(license_id, old_data)
                        try:
                            p.unlink(missing_ok=True)
                        except OSError:
                            pass
                except Exception:
                    pass
        if not data:
            self.chat_messages = []
            return
        if not isinstance(data, dict):
            return
        rows = data.get("clusterRows")
        if isinstance(rows, list):
            self._clear_cluster_rows_ui()
            for item in rows:
                if not isinstance(item, dict):
                    continue
                host = str(item.get("host", "")).strip()
                if not host:
                    continue
                try:
                    port = int(item.get("port", 22) or 22)
                except (TypeError, ValueError):
                    port = 22
                user = str(item.get("username", "")).strip() or "root"
                alias = str(item.get("alias", "node")).strip() or "node"
                enabled = bool(item.get("enabled", True))
                self._cluster_row_id_seq += 1
                row: dict[str, Any] = {
                    "_rid": self._cluster_row_id_seq,
                    "alias": alias,
                    "host": host,
                    "port": port,
                    "username": user,
                    "password": "",
                    "enabled_var": self._tk.BooleanVar(value=enabled),
                    "online": False,
                    "_server_asset_id": None,
                }
                row["enabled_var"].trace_add("write", lambda *_a: self._on_cluster_row_toggle())
                self._cluster_rows.append(row)
                self._append_cluster_row_ui(row)
                self._schedule_cluster_probe(row)
        msgs = data.get("chatMessages")
        if isinstance(msgs, list):
            self.chat_messages = [m for m in msgs if isinstance(m, dict)]
        else:
            self.chat_messages = []
        log_text = data.get("logText")
        if isinstance(log_text, str):
            try:
                self.log.delete("1.0", self._tk.END)
                self.log.insert(self._tk.END, log_text)
                self.log.see(self._tk.END)
            except Exception:
                pass
        self._refresh_cluster_mcp_cache()
        self._refresh_cluster_summary_line()
        self._refresh_context_meter(force=True)

    def _refresh_mcp_panel(self) -> None:
        if not getattr(self, "_mcp_url_entry", None):
            return
        ent = self._mcp_url_entry
        ent.configure(state="normal")
        ent.delete(0, self._tk.END)
        if self._mcp_sse_enabled and self._mcp_sse_url:
            ent.insert(0, self._mcp_sse_url)
        elif mcp is None:
            ent.insert(0, self._tr("mcp.panel.no_fastmcp"))
        else:
            ent.insert(0, self._tr("mcp.panel.off"))
        ent.configure(state="readonly")

    def _on_copy_mcp_url(self) -> None:
        u = (self._mcp_sse_url or "").strip()
        if not u:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(u)
            self.root.update()
            self._append_log(self._tr("mcp.panel.copied"), False)
        except Exception:
            pass

    def _on_copy_license_uuid(self) -> None:
        lid = (self._session_license_id or "").strip()
        if not lid:
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(lid)
            self.root.update()
            self._append_log(self._tr("status.uuid_copied"), False)
        except Exception:
            pass

    def _on_switch_auth(self) -> None:
        self._persist_session_state()
        self._stop_ops_ws()
        self._stop_hb.set()
        self._chat_abort.set()
        self.logged_in = False
        self._session_base = ""
        self._session_license_id = ""
        self._token_balance = 0
        self._license_used_tokens = 0
        self._license_total_quota = 0
        self._license_lifetime_used = 0
        self._license_expiry_at = ""
        self.auth_pack_var.set("")
        self._clear_saved_auth_pack()
        self.url_hint.configure(text=self._tr("auth.hint"))
        self._set_auth_visible(True)
        self._refresh_token_label()
        self._refresh_connection_info()
        self._set_chat_busy_ui(False)
        try:
            self._auth_entry.focus_set()
        except Exception:
            pass
        self._append_log(self._tr("status.switch_auth.done"), False)

    def _set_auth_visible(self, visible: bool) -> None:
        if not getattr(self, "_frame_auth", None):
            return
        if visible:
            self._frame_auth.pack(fill=self._tk.X, pady=(0, 6), before=self.body)
        else:
            self._frame_auth.pack_forget()

    def _refresh_connection_info(self) -> None:
        if not getattr(self, "_lbl_user_ip", None):
            return
        ip = get_local_ip()
        self._lbl_user_ip.configure(text=self._tr("status.client_ip", ip=ip))
        self._refresh_cluster_summary_line()
        lid = (self._session_license_id or "").strip()
        if lid:
            self._lbl_license_uuid.configure(text=self._tr("status.license_id", license_id=lid))
            self._lbl_license_usage.configure(
                text=self._tr(
                    "status.license.usage",
                    lifetime=self._license_lifetime_used,
                    used=self._license_used_tokens,
                    quota=self._license_total_quota,
                    remain=self._format_remaining_expiry(self._license_expiry_at),
                )
            )
            self._btn_copy_license_uuid.configure(state="normal")
            self._btn_switch_auth.configure(state="normal")
        else:
            self._lbl_license_uuid.configure(text=self._tr("status.license_id.na"))
            self._lbl_license_usage.configure(text=self._tr("status.license.usage.na"))
            self._btn_copy_license_uuid.configure(state="disabled")
            self._btn_switch_auth.configure(state="disabled")

    def _format_remaining_expiry(self, iso_utc: str) -> str:
        s = (iso_utc or "").strip()
        if not s:
            return "—"
        try:
            dt = datetime.fromisoformat(s.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            now = datetime.now(timezone.utc)
            sec = int((dt - now).total_seconds())
            if sec <= 0:
                return "0m"
            d, r = divmod(sec, 86400)
            h, r = divmod(r, 3600)
            m = max(0, r // 60)
            if d > 0:
                return f"{d}d {h}h {m}m"
            if h > 0:
                return f"{h}h {m}m"
            return f"{m}m"
        except Exception:
            return "—"

    def _cluster_summary_text(self) -> str:
        parts: list[str] = []
        for r in self._cluster_rows:
            h = str(r.get("host", "")).strip()
            if not h:
                continue
            parts.append(f'{r.get("alias", "")}@{h}:{r.get("port", 22)}')
        if not parts:
            return self._tr("status.cluster.empty")
        s = ", ".join(parts[:6])
        if len(parts) > 6:
            s += "…"
        return self._tr("status.cluster_ssh", list=s)

    def _refresh_cluster_summary_line(self) -> None:
        if not getattr(self, "_lbl_cluster_summary", None):
            return
        self._lbl_cluster_summary.configure(text=self._cluster_summary_text())

    def _sftp_target_rows(self) -> list[dict[str, Any]]:
        """SFTP 目标：集群行 + 对话中最近一次 ssh_execute（去重 host+port+user）。"""
        rows: list[dict[str, Any]] = []
        seen: set[tuple[str, int, str]] = set()
        for r in self._cluster_rows:
            h = str(r.get("host", "")).strip()
            p = int(r.get("port", 22) or 22)
            u = str(r.get("username", "")).strip()
            if not h or not u:
                continue
            key = (h, p, u)
            if key in seen:
                continue
            seen.add(key)
            rows.append(r)
        chat = getattr(self, "_last_ssh_tool_target", None)
        if isinstance(chat, dict):
            h = str(chat.get("host", "")).strip()
            p = int(chat.get("port", 22) or 22)
            u = str(chat.get("username", "")).strip()
            if h and u:
                key = (h, p, u)
                if key not in seen:
                    seen.add(key)
                    rows.append(
                        {
                            "alias": self._tr("sftp.alias.chat"),
                            "host": h,
                            "port": p,
                            "username": u,
                            "password": str(chat.get("password", "") or ""),
                        }
                    )
        return rows

    def _resolve_sftp_target_for_tool(self, args: dict[str, Any]) -> tuple[dict[str, Any] | None, str | None]:
        """按 host/user/port 或 alias 解析上传目标；用于 upload_local_file 工具。"""
        rows = self._sftp_target_rows()
        if not rows:
            return None, "[upload_local_file] 没有可用上传目标：请先在集群添加主机并保存密码，或先执行一次 ssh_execute。"
        alias = str(args.get("target_alias", "")).strip().lower()
        host = str(args.get("target_host", args.get("host", ""))).strip()
        user = str(args.get("target_user", args.get("username", ""))).strip()
        port = int(args.get("target_port", args.get("port", 22)) or 22)
        if alias:
            for r in rows:
                a = str(r.get("alias", "")).strip().lower()
                h = str(r.get("host", "")).strip().lower()
                if alias == a or alias == h:
                    return r, None
        if host and user:
            for r in rows:
                if str(r.get("host", "")).strip() == host and str(r.get("username", "")).strip() == user and int(r.get("port", 22) or 22) == port:
                    return r, None
        if host:
            cands = [r for r in rows if str(r.get("host", "")).strip() == host]
            if len(cands) == 1:
                return cands[0], None
            if len(cands) > 1:
                return None, "[upload_local_file] 目标主机存在多个用户，请补充 target_user。"
        if len(rows) == 1:
            return rows[0], None
        return None, "[upload_local_file] 无法确定目标主机，请提供 target_host（及必要时 target_user/target_port）。"

    def _on_sftp_transfer(self) -> None:
        if not self.logged_in:
            self._append_log(self._tr("msg.need_login"), True)
            return
        if not self._sftp_target_rows():
            self._append_log(self._tr("sftp.need_target"), True)
            return
        from tkinter import filedialog

        local = filedialog.askopenfilename(parent=self.root, title=self._tr("sftp.pick_local"))
        if not local:
            return
        self._open_sftp_dialog(local)

    def _maybe_sftp_from_drop(self, local_path: str) -> None:
        if not local_path or not os.path.isfile(local_path):
            return
        if not self.logged_in:
            self._append_log(self._tr("msg.need_login"), True)
            return
        if not self._sftp_target_rows():
            self._append_log(self._tr("sftp.need_target"), True)
            return
        self._open_sftp_dialog(local_path)

    def _open_sftp_dialog(self, local_path: str) -> None:
        """选择集群主机与远端路径后 SFTP 上传。"""
        rows = self._sftp_target_rows()
        if not rows:
            self._append_log(self._tr("sftp.need_target"), True)
            return
        tk = self._tk
        win = tk.Toplevel(self.root)
        win.title(self._tr("sftp.title"))
        win.transient(self.root)
        win.grab_set()
        fr = ttk.Frame(win, padding=10)
        fr.pack(fill=tk.BOTH, expand=True)
        base_name = os.path.basename(local_path) or "upload.bin"
        remote_var = tk.StringVar(value="/tmp/" + base_name)
        labels = [
            f'{r.get("alias") or r.get("host")} @ {r.get("host")}:{r.get("port")}' for r in rows
        ]
        ttk.Label(fr, text=self._tr("sftp.local")).pack(anchor=tk.W)
        ttk.Label(fr, text=local_path, wraplength=420).pack(anchor=tk.W)
        ttk.Label(fr, text=self._tr("sftp.target")).pack(anchor=tk.W, pady=(8, 0))
        combo = ttk.Combobox(fr, state="readonly", width=48, values=labels)
        combo.current(0)
        combo.pack(fill=tk.X)
        ttk.Label(fr, text=self._tr("sftp.remote_path")).pack(anchor=tk.W, pady=(8, 0))
        ttk.Entry(fr, textvariable=remote_var, width=52).pack(fill=tk.X)

        def do_put() -> None:
            idx = combo.current()
            if idx < 0 or idx >= len(rows):
                return
            row = rows[idx]
            host = str(row.get("host", ""))
            port = int(row.get("port", 22) or 22)
            user = str(row.get("username", ""))
            pw = effective_cluster_password(row)
            rpath = (remote_var.get() or "").strip() or "/tmp/" + base_name
            win.destroy()

            def work() -> None:
                out = _sftp_put_impl(host, port, user, pw, local_path, rpath)
                self._uiq.put(("ssh_stream", "\n\n>>> SFTP " + local_path + " -> " + rpath + "\n" + out + "\n"))
                self._uiq.put(("log", out, "info"))

            threading.Thread(target=work, daemon=True).start()

        bf = ttk.Frame(fr)
        bf.pack(fill=tk.X, pady=(12, 0))
        ttk.Button(bf, text=self._tr("sftp.run"), command=do_put).pack(side=tk.RIGHT, padx=4)
        ttk.Button(bf, text=self._tr("sftp.cancel"), command=win.destroy).pack(side=tk.RIGHT)

    def _on_attach_chat_files(self) -> None:
        from tkinter import filedialog

        paths = filedialog.askopenfilenames(
            parent=self.root,
            title=self._tr("chat.attach.title"),
            filetypes=[
                (self._tr("chat.attach.filter.images"), "*.png *.jpg *.jpeg *.gif *.bmp *.webp"),
                (self._tr("chat.attach.filter.all"), "*.*"),
            ],
        )
        n = 0
        for p in paths:
            try:
                im = Image.open(p)
                self._pending_chat_images.append(im.convert("RGB"))
                n += 1
            except Exception:
                continue
        if n:
            self._rebuild_chat_thumbnails()
            self._append_log(self._tr("log.attached.files", n=n))

    def _on_interrupt_chat(self) -> None:
        self._chat_abort.set()
        c = globals().get("_ACTIVE_SSH_CLIENT")
        if c is not None:
            try:
                c.close()
            except Exception:
                pass

    def _on_ssh_term_key_press(self, event: Any) -> str | None:
        """流式 SSH（PTY）时把按键发到远端；无会话时禁止编辑输出区。"""
        q = _ACTIVE_SSH_STDIN_QUEUE
        if q is None:
            if event.keysym in (
                "Up",
                "Down",
                "Left",
                "Right",
                "Home",
                "End",
                "Prior",
                "Next",
                "Insert",
            ):
                return None
            if event.state & 0x4:
                return None
            if event.keysym in ("BackSpace", "Delete"):
                return "break"
            if event.char and event.char.isprintable():
                return "break"
            return None
        if event.keysym in ("Return", "KP_Enter"):
            q.put(b"\r")
            return "break"
        if event.state & 0x4:
            if event.keysym.lower() == "c":
                q.put(b"\x03")
                return "break"
            return None
        if event.keysym == "BackSpace":
            q.put(b"\x7f")
            return None
        if event.keysym == "Tab":
            q.put(b"\t")
            return None
        if event.keysym == "Escape":
            q.put(b"\x1b")
            return None
        if event.char:
            q.put(event.char.encode("utf-8", errors="replace"))
            return None
        return None

    def _on_ssh_term_paste(self, event: Any) -> str | None:
        q = _ACTIVE_SSH_STDIN_QUEUE
        if q is None:
            return "break"
        try:
            text = self.root.clipboard_get()
        except Exception:
            return "break"
        if text:
            q.put(text.encode("utf-8", errors="replace"))
        return None

    def _add_images_from_paths(self, paths: list[str]) -> None:
        n = 0
        for path in paths:
            try:
                im = Image.open(path)
                self._pending_chat_images.append(im.convert("RGB"))
                n += 1
            except Exception:
                continue
        if n:
            self._rebuild_chat_thumbnails()
            self._append_log(self._tr("log.dropped.files", n=n))

    def _setup_file_drop(self) -> None:
        try:
            import windnd
        except ImportError:
            return

        def _normalize_drop_paths(files: Any) -> list[str]:
            paths: list[str] = []
            for f in files or ():
                if isinstance(f, bytes):
                    try:
                        paths.append(f.decode("utf-8"))
                    except Exception:
                        paths.append(f.decode("gbk", errors="replace"))
                else:
                    paths.append(str(f))
            return paths

        def _is_image_file(p: str) -> bool:
            ext = os.path.splitext(p)[1].lower()
            return ext in (".png", ".jpg", ".jpeg", ".gif", ".bmp", ".webp")

        def on_drop_chat_zones(files: Any) -> None:
            paths = [p for p in _normalize_drop_paths(files) if p and os.path.isfile(p)]
            if not paths:
                return
            imgs: list[str] = []
            for p in paths:
                if _is_image_file(p):
                    try:
                        Image.open(p)
                        imgs.append(p)
                    except Exception:
                        self.root.after(0, lambda q=p: self._maybe_sftp_from_drop(q))
                else:
                    self.root.after(0, lambda q=p: self._maybe_sftp_from_drop(q))
            if imgs:
                self.root.after(0, lambda pl=list(imgs): self._add_images_from_paths(pl))

        def on_drop_sftp_zones(files: Any) -> None:
            paths = [p for p in _normalize_drop_paths(files) if p and os.path.isfile(p)]
            if not paths:
                return
            first = paths[0]
            self.root.after(0, lambda q=first: self._maybe_sftp_from_drop(q))

        for w in (self._lf_chat_thumbs, self._lf_log, self.log):
            try:
                windnd.hook_dropfiles(w, on_drop_chat_zones)
            except Exception:
                pass
        for w in (
            self._lf_preview,
            self._ssh_term,
            getattr(self, "_chat_row", None),
            self.chat_entry,
            self._frame_conn,
            getattr(self, "preview_label", None),
        ):
            if w is None:
                continue
            try:
                windnd.hook_dropfiles(w, on_drop_sftp_zones)
            except Exception:
                pass

    def _set_chat_busy_ui(self, busy: bool) -> None:
        self._chat_ui_busy = busy
        if not getattr(self, "_lbl_chat_progress", None):
            return
        if busy:
            self._lbl_chat_progress.configure(text=self._tr("chat.status.busy"), foreground="#c62828")
            self._btn_chat_interrupt.configure(state="normal")
        else:
            self._lbl_chat_progress.configure(text=self._tr("chat.status.idle"), foreground="#666")
            self._btn_chat_interrupt.configure(state="disabled")

    def _start_mcp_sse_server(self) -> None:
        """本机内置 MCP（SSE），与 WorkBuddy 等软件同类能力：list-servers / execute-command / test-servers，无需第三方。"""
        self._mcp_sse_enabled = False
        self._mcp_sse_url = ""
        if mcp is None:

            def _skip() -> None:
                self._append_log(self._tr("mcp.sse.skip_no_fastmcp"), True)
                self._refresh_mcp_panel()

            self.root.after(400, _skip)
            return
        raw = (os.environ.get("AIOPS_MCP_SSE") or "1").strip().lower()
        if raw in ("0", "false", "no", "off"):
            self._refresh_mcp_panel()
            return
        bind_host = (os.environ.get("AIOPS_MCP_BIND") or "0.0.0.0").strip() or "0.0.0.0"
        try:
            port = int((os.environ.get("AIOPS_MCP_PORT") or "8765").strip())
        except ValueError:
            port = 8765
        port = max(1, min(65535, port))
        display_ip = get_local_ip()
        url = f"http://{display_ip}:{port}/sse"
        self._mcp_sse_enabled = True
        self._mcp_sse_url = url
        loc = self._ui_locale
        uiq = self._uiq

        err_holder: list[str | None] = [None]

        def runner() -> None:
            # PyInstaller --noconsole can make std streams None on some machines.
            # Uvicorn logging formatter expects isatty/write, so provide devnull fallback.
            if sys.stdout is None:
                try:
                    sys.stdout = open(os.devnull, "w", encoding="utf-8")
                except Exception:
                    pass
            if sys.stderr is None:
                try:
                    sys.stderr = open(os.devnull, "w", encoding="utf-8")
                except Exception:
                    pass
            try:
                mcp.run(
                    transport="sse",
                    host=bind_host,
                    port=port,
                    show_banner=False,
                    uvicorn_config={"log_config": None},
                )
            except OSError as e:
                err_holder[0] = str(e)
                uiq.put(("log", uil.t(loc, "mcp.sse.fail_bind", err=str(e), url=url), "error"))
            except Exception as e:
                err_holder[0] = str(e)
                uiq.put(("log", uil.t(loc, "mcp.sse.fail", err=str(e)), "error"))

        threading.Thread(target=runner, daemon=True, name="aiops-mcp-sse").start()
        self.root.after(80, self._refresh_mcp_panel)

        def _probe_mcp_port_and_log(attempt: int = 0) -> None:
            if err_holder[0] is not None:
                return
            probe_host = "127.0.0.1" if bind_host in ("0.0.0.0", "::", "") else bind_host
            try:
                with socket.create_connection((probe_host, port), timeout=1.2):
                    pass
            except OSError:
                if attempt < 10:
                    self.root.after(400, lambda a=attempt + 1: _probe_mcp_port_and_log(a))
                return
            self._append_log(self._tr("mcp.sse.started", url=url) + " " + self._tr("mcp.sse.hint"), False)

        self.root.after(500, lambda: _probe_mcp_port_and_log(0))

    def _tr(self, key: str, **kwargs: Any) -> str:
        return uil.t(self._ui_locale, key, **kwargs)

    def _on_lang_select(self, _evt: Any = None) -> None:
        self._ui_locale = uil.locale_from_combo_label(self._lang_combo.get())
        uil.save_ui_locale(self._ui_locale)
        self._apply_i18n()
        for r in self._cluster_rows:
            self._schedule_cluster_probe(r)

    def _refresh_token_label(self) -> None:
        if self.logged_in:
            self.token_label.configure(text=self._tr("token.balance", balance=self._token_balance, mac=self.mac))
        else:
            self.token_label.configure(text=self._tr("token.balance.na", mac=self.mac))

    def _apply_i18n(self) -> None:
        self.root.title(self._tr("win.title"))
        self._lbl_lang.configure(text=self._tr("lang.label"))
        self._lbl_auth_pack.configure(text=self._tr("auth.label"))
        self._btn_login.configure(text=self._tr("auth.login"))
        self.url_hint.configure(text=self._tr("auth.hint"))
        self._lf_preview.configure(text=self._tr("preview.title"))
        if getattr(self, "_preview_nb", None) is not None:
            try:
                self._preview_nb.tab(0, text=self._tr("preview.tab.ssh"))
                self._preview_nb.tab(1, text=self._tr("preview.tab.img"))
            except Exception:
                pass
        if not getattr(self, "_preview_photo", None):
            self.preview_label.configure(text=self._tr("preview.empty"))
        self._btn_capture.configure(text=self._tr("preview.capture"))
        self._btn_analyze.configure(text=self._tr("preview.analyze"))
        self._lf_log.configure(text=self._tr("log.title"))
        self._btn_send.configure(text=self._tr("chat.send"))
        if getattr(self, "_btn_attach_files", None):
            self._btn_attach_files.configure(text=self._tr("chat.attach_files"))
        if getattr(self, "_btn_sftp", None):
            self._btn_sftp.configure(text=self._tr("chat.sftp"))
        if getattr(self, "_btn_chat_interrupt", None):
            self._btn_chat_interrupt.configure(text=self._tr("chat.interrupt"))
        if getattr(self, "_btn_copy_license_uuid", None):
            self._btn_copy_license_uuid.configure(text=self._tr("status.copy_uuid"))
        if getattr(self, "_btn_switch_auth", None):
            self._btn_switch_auth.configure(text=self._tr("status.switch_auth"))
        if getattr(self, "_frame_conn", None):
            self._frame_conn.configure(text=self._tr("status.conn.title"))
        self._lf_cluster.configure(text=self._tr("cluster.title"))
        self._lbl_cluster_alias.configure(text=self._tr("cluster.alias"))
        self._lbl_cluster_host.configure(text=self._tr("cluster.host"))
        self._lbl_cluster_port.configure(text=self._tr("cluster.port"))
        self._lbl_cluster_user.configure(text=self._tr("cluster.user"))
        self._lbl_cluster_pass.configure(text=self._tr("cluster.password"))
        self._btn_cluster_add.configure(text=self._tr("cluster.add"))
        self._btn_cluster_mcp_test.configure(text=self._tr("cluster.mcp.test_btn"))
        self._lbl_chat_thumbs.configure(text=self._tr("chat.attachments"))
        if self.logged_in and self._session_base:
            self.url_hint.configure(text=self._tr("auth.connected", url=self._session_base))
        self._refresh_token_label()
        self._refresh_connection_info()
        if getattr(self, "_lbl_chat_progress", None):
            self._set_chat_busy_ui(self._chat_ui_busy)
        if getattr(self, "_lf_mcp", None):
            self._lf_mcp.configure(text=self._tr("mcp.panel.title"))
            self._lbl_mcp_url_label.configure(text=self._tr("mcp.panel.url"))
            self._btn_mcp_copy.configure(text=self._tr("mcp.panel.copy"))
            self._lbl_mcp_hint.configure(text=self._tr("mcp.panel.desc"))
            self._refresh_mcp_panel()
        self._refresh_context_meter(force=True)
        if not self._pending_chat_images:
            self._rebuild_chat_thumbnails()

    def _refresh_cluster_mcp_cache(self) -> None:
        self._mcp_cluster_selection_cache = list(self._rows_for_ssh_batch())

    def _rows_for_ssh_batch(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for r in self._cluster_rows:
            try:
                en = bool(r["enabled_var"].get())
            except Exception:
                en = True
            if en and r.get("online", False):
                out.append(r)
        return out

    def _ops_send_json(self, obj: dict[str, Any]) -> None:
        with self._ops_ws_lock:
            w = self._ops_ws_app
        if w is None:
            return
        try:
            w.send(json.dumps(obj, ensure_ascii=False))
        except Exception:
            pass

    def _run_ops_remote_message(self, message: str) -> None:
        try:
            data = json.loads(message)
        except Exception:
            return
        if data.get("type") != "remote_exec":
            return
        req = str(data.get("requestId") or "")
        tool = str(data.get("tool") or "")
        try:
            if tool == "exec_ssh_batch":
                rows = self._rows_for_ssh_batch()
                if not rows:
                    out = "[exec_ssh_batch] 没有勾选且在线的主机"
                else:
                    out = run_ssh_batch_on_rows(rows, str(data.get("command", "")))
                self._ops_send_json({"type": "result", "requestId": req, "text": out})
            elif tool == "web_verify":
                url = str(data.get("url", "")).strip()
                b64 = web_verify_capture_b64(
                    url,
                    str(data.get("wait_until", "load")),
                    int(data.get("timeout_ms", 30000)),
                    bool(data.get("full_page", False)),
                )
                if b64.startswith("[web_verify]"):
                    self._ops_send_json({"type": "error", "requestId": req, "message": b64})
                else:
                    self._ops_send_json({"type": "screenshot", "requestId": req, "base64": b64, "mime": "image/png"})
            elif tool == "lan_ops_auto_pipeline":
                vurl = str(data.get("verify_url", data.get("verifyUrl", ""))).strip()
                text, shot = _lan_pipeline_core(
                    str(data.get("command", "")),
                    vurl,
                    str(data.get("auth_code", data.get("authCode", "")) or ""),
                )
                self._ops_send_json({"type": "result", "requestId": req, "text": text})
                if shot:
                    self._ops_send_json({"type": "screenshot", "requestId": req, "base64": shot, "mime": "image/png"})
            else:
                self._ops_send_json({"type": "error", "requestId": req, "message": f"unknown tool: {tool}"})
        except Exception as e:
            self._ops_send_json({"type": "error", "requestId": req, "message": f"{type(e).__name__}: {e}"})

    def _start_ops_ws(self) -> None:
        if websocket is None:
            return
        self._stop_ops_ws()
        self._ops_ws_stop = threading.Event()
        self._ops_ws_thread = threading.Thread(target=ops_ws_thread_main, args=(self,), daemon=True)
        self._ops_ws_thread.start()

    def _stop_ops_ws(self) -> None:
        self._ops_ws_stop.set()
        r = getattr(self, "_ops_ws_run", None)
        self._ops_ws_run = None
        with self._ops_ws_lock:
            self._ops_ws_app = None
        if r is not None:
            try:
                r.close()
            except Exception:
                pass
        t = getattr(self, "_ops_ws_thread", None)
        if t is not None and t.is_alive():
            t.join(timeout=2.0)

    def _on_cluster_row_toggle(self, *_a: Any) -> None:
        self._refresh_cluster_mcp_cache()
        self._persist_session_state()

    def _append_cluster_row_ui(self, row: dict[str, Any]) -> None:
        fr = self._ttk.Frame(self._cluster_inner)
        fr.pack(fill=self._tk.X, pady=1)
        row["frame"] = fr
        self._ttk.Checkbutton(fr, variable=row["enabled_var"], command=self._on_cluster_row_toggle).pack(side=self._tk.LEFT, padx=(0, 4))
        row["status_label"] = self._ttk.Label(fr, text="🟡", width=3)
        row["status_label"].pack(side=self._tk.LEFT, padx=(0, 6))
        self._ttk.Label(fr, text=f'{row["alias"]} | {row["host"]}:{row["port"]} | {row["username"]}', width=52).pack(
            side=self._tk.LEFT, fill=self._tk.X, expand=True
        )
        rid = row["_rid"]

        def _remove() -> None:
            self._remove_cluster_row(rid)

        self._ttk.Button(fr, text="×", width=2, command=_remove).pack(side=self._tk.RIGHT)

    def _remove_cluster_row(self, rid: int) -> None:
        idx = next((i for i, r in enumerate(self._cluster_rows) if r.get("_rid") == rid), -1)
        if idx < 0:
            return
        row = self._cluster_rows[idx]
        aid = row.get("_server_asset_id")
        base = self._session_base
        lid = self._session_license_id
        if aid and base and lid and self.logged_in:

            def _del_asset() -> None:
                sa.delete_asset(base, lid, self.mac, int(aid))

            threading.Thread(target=_del_asset, daemon=True).start()
        fr = row.get("frame")
        if fr is not None:
            try:
                fr.destroy()
            except Exception:
                pass
        del self._cluster_rows[idx]
        self._refresh_cluster_mcp_cache()
        self._refresh_cluster_summary_line()
        self._persist_session_state()

    def _schedule_cluster_probe(self, row: dict[str, Any]) -> None:
        host = str(row.get("host", ""))
        port = int(row.get("port", 22) or 22)
        user = str(row.get("username", ""))
        rid = int(row["_rid"])
        alias = str(row.get("alias", ""))
        loc = self._ui_locale
        uiq = self._uiq

        def work() -> None:
            pw = effective_cluster_password(row)
            ok, tip, auth_bad = cluster_ssh_probe(host, port, user, pw, loc)
            if auth_bad:
                uiq.put(
                    (
                        "log",
                        uil.t(loc, "cluster.log.auth_bad", alias=alias, host=host, port=port, user=user),
                        "error",
                    )
                )
            elif not ok:
                uiq.put(
                    (
                        "log",
                        uil.t(loc, "cluster.log.probe_fail", alias=alias, host=host, port=port, detail=tip),
                        "error",
                    )
                )
            uiq.put(("cluster_row_status", rid, ok, tip))

        threading.Thread(target=work, daemon=True).start()

    def _on_cluster_add(self) -> None:
        alias = self.cluster_alias_var.get().strip() or "node"
        used_aliases = {str(r.get("alias", "")).strip().casefold() for r in self._cluster_rows}
        if alias.casefold() in used_aliases:
            base = alias
            idx = 2
            while f"{base}{idx}".casefold() in used_aliases:
                idx += 1
            alias = f"{base}{idx}"
        host = self.cluster_host_var.get().strip()
        if not host:
            self._append_log(self._tr("cluster.warn.host"), True)
            return
        try:
            port = max(1, min(65535, int((self.cluster_port_var.get() or "22").strip())))
        except ValueError:
            self._append_log(self._tr("cluster.warn.port"), True)
            return
        user = (self.cluster_user_var.get() or "root").strip() or "root"
        pw = self.cluster_pass_var.get()
        if pw:
            try:
                lv.set_cluster_password(host, port, user, pw)
            except Exception:
                pass
        self._cluster_row_id_seq += 1
        row: dict[str, Any] = {
            "_rid": self._cluster_row_id_seq,
            "alias": alias,
            "host": host,
            "port": port,
            "username": user,
            "password": pw,
            "enabled_var": self._tk.BooleanVar(value=True),
            "online": False,
            "_server_asset_id": None,
        }
        row["enabled_var"].trace_add("write", lambda *_a: self._on_cluster_row_toggle())
        self._cluster_rows.append(row)
        self._append_cluster_row_ui(row)
        self._refresh_cluster_mcp_cache()
        self._schedule_cluster_probe(row)
        self._queue_asset_create(row)
        self._refresh_cluster_summary_line()
        self._persist_session_state()
        self.cluster_alias_var.set("node")
        self.cluster_host_var.set("")
        self.cluster_port_var.set("22")
        self.cluster_user_var.set("root")
        self.cluster_pass_var.set("")

    def _merge_assets_from_server(self, assets: list[Any]) -> None:
        """从控端合并服务器资产（与授权码绑定）；密码仍只在本地 vault。"""
        if not assets:
            return
        for a in assets:
            if not isinstance(a, dict):
                continue
            ip = str(a.get("ip", "")).strip()
            if not ip:
                continue
            try:
                port = int(a.get("port", 22) or 22)
            except (TypeError, ValueError):
                port = 22
            user = str(a.get("username", "")).strip() or "root"
            alias = str(a.get("alias", "node")).strip() or "node"
            aid = a.get("id")
            dup = next(
                (
                    r
                    for r in self._cluster_rows
                    if str(r.get("host", "")) == ip
                    and int(r.get("port", 22) or 22) == port
                    and str(r.get("username", "")) == user
                ),
                None,
            )
            if dup is not None:
                if aid is not None:
                    dup["_server_asset_id"] = int(aid)
                continue
            self._cluster_row_id_seq += 1
            row: dict[str, Any] = {
                "_rid": self._cluster_row_id_seq,
                "alias": alias,
                "host": ip,
                "port": port,
                "username": user,
                "password": "",
                "enabled_var": self._tk.BooleanVar(value=True),
                "online": False,
                "_server_asset_id": int(aid) if aid is not None else None,
            }
            row["enabled_var"].trace_add("write", lambda *_a: self._on_cluster_row_toggle())
            self._cluster_rows.append(row)
            self._append_cluster_row_ui(row)
            self._schedule_cluster_probe(row)
        self._refresh_cluster_mcp_cache()
        self._refresh_cluster_summary_line()
        self._persist_session_state()

    def _queue_asset_create(self, row: dict[str, Any]) -> None:
        if not self.logged_in or not self._session_base or not self._session_license_id:
            return

        def work() -> None:
            new_id = sa.create_asset(
                self._session_base,
                self._session_license_id,
                self.mac,
                str(row.get("alias", "node")),
                str(row.get("host", "")),
                int(row.get("port", 22) or 22),
                str(row.get("username", "")),
            )
            if new_id is not None:
                row["_server_asset_id"] = new_id

        threading.Thread(target=work, daemon=True).start()

    def _start_pull_server_assets(self) -> None:
        base = self._session_base
        lid = self._session_license_id
        if not base or not lid:
            return
        uiq = self._uiq
        mac = self.mac

        def work() -> None:
            ok, items = sa.fetch_assets(base, lid, mac)
            uiq.put(("merge_assets", items, ok))

        threading.Thread(target=work, daemon=True).start()

    def _on_mcp_cluster_batch_test(self) -> None:
        """与 MCP 工具 test-servers 同一路径：多机 hostname/uptime（需授权码）。"""
        pack = self.auth_pack_var.get().strip()
        if not pack:
            self._append_log(self._tr("cluster.mcp.need_auth"), True)
            return
        self._append_log(self._tr("cluster.mcp.batch_running"), False)
        out = mcp_cluster_test_servers_json(pack)
        self._append_log(self._tr("cluster.mcp.batch_title") + "\n" + out, False)

    def _on_paste_dispatch(self, event: Any) -> None:
        focus = self.root.focus_get()
        if focus == self.chat_entry:
            return self._on_paste_chat_thumbs(event)
        return self._on_paste_preview_only(event)

    def _on_paste_chat_thumbs(self, event: Any) -> Any:
        try:
            im = ImageGrab.grabclipboard()
        except Exception:
            return
        if isinstance(im, Image.Image):
            self._pending_chat_images.append(im.copy())
            self._rebuild_chat_thumbnails()
            self._append_log(self._tr("log.pasted.chat"))
            return "break"
        return None

    def _on_paste_preview_only(self, event: Any) -> Any:
        try:
            im = ImageGrab.grabclipboard()
        except Exception:
            return
        if isinstance(im, Image.Image):
            self._set_preview(im)
            self._append_log(self._tr("log.pasted"))
            return "break"
        return None

    def _rebuild_chat_thumbnails(self) -> None:
        for w in self._chat_thumb_inner.winfo_children():
            w.destroy()
        self._chat_thumb_photo_refs.clear()
        if not self._pending_chat_images:
            # 无子控件时 ttk 内层高度会塌成 0，整段预览像「消失」；保留占位提示
            self._ttk.Label(
                self._chat_thumb_inner,
                text=self._tr("chat.attachments.hint_empty"),
                foreground="#777777",
                wraplength=880,
            ).pack(anchor=self._tk.W, padx=4, pady=(0, 6))
            return
        from PIL import ImageTk

        for i, im in enumerate(self._pending_chat_images):
            thumb = im.copy()
            thumb.thumbnail((80, 80), Image.Resampling.LANCZOS)
            ph = ImageTk.PhotoImage(thumb)
            self._chat_thumb_photo_refs.append(ph)
            bubble = self._tk.Frame(self._chat_thumb_inner, bg="#363636", highlightthickness=1, highlightbackground="#555")
            bubble.pack(side=self._tk.LEFT, padx=8, pady=4)
            top = self._tk.Frame(bubble, bg="#363636")
            top.pack(fill=self._tk.X)
            self._tk.Label(top, image=ph, bg="#363636", bd=0).pack(side=self._tk.LEFT)
            xbtn = self._tk.Label(top, text=" ✕ ", fg="#ff8a80", bg="#363636", cursor="hand2", font=("Segoe UI", 9))
            xbtn.pack(side=self._tk.RIGHT, anchor=self._tk.N)
            xbtn.bind("<Button-1>", lambda _e, idx=i: self._remove_chat_thumb(idx))

    def _remove_chat_thumb(self, index: int) -> None:
        if 0 <= index < len(self._pending_chat_images):
            del self._pending_chat_images[index]
            self._rebuild_chat_thumbnails()

    def _clear_chat_thumbnails(self) -> None:
        self._pending_chat_images.clear()
        self._rebuild_chat_thumbnails()
        gc.collect()

    def _append_log(self, text: str, kind: str | bool = "info") -> None:
        if kind is True:
            tag: str = "error"
        elif kind is False:
            tag = "info"
        elif isinstance(kind, str):
            tag = kind if kind in ("error", "user", "assistant", "tool", "info", "stall", "normal", "red") else "info"
        else:
            tag = "info"
        if tag == "red":
            tag = "error"
        if tag == "normal":
            tag = "info"
        if tag == "info" and self._is_stderr_line(text):
            tag = "error"
        self.log.insert(self._tk.END, text + "\n", (tag,))
        self.log.see(self._tk.END)

    def _tool_output_for_log_widget(self, tool_name: str, out: str) -> str:
        """主线程写入运维日志用：避免 web_verify 等超大输出卡死 ScrolledText。"""
        o = out or ""
        if tool_name == "web_verify" and len(o) > 800 and not o.startswith("[web_verify]"):
            return self._tr("chat.log.web_verify_omit", n=len(o))
        max_ui = 24000
        if len(o) > max_ui:
            h = max_ui // 2
            omitted = len(o) - max_ui
            return o[:h] + "\n" + self._tr("chat.log.tool_ui_omitted_chars", omitted=omitted) + "\n" + o[-h:]
        return o

    def _set_cluster_status_tooltip(self, widget: Any, text: str) -> None:
        tk = self._tk
        tip = getattr(widget, "_aiops_tip", None)
        if tip is None:
            tip = {"win": None}
            widget._aiops_tip = tip

            def hide(_e: Any = None) -> None:
                if tip["win"] is not None:
                    try:
                        tip["win"].destroy()
                    except Exception:
                        pass
                    tip["win"] = None

            def show(_e: Any) -> None:
                hide()
                msg = (tip.get("text") or "").strip()
                if not msg:
                    return
                x = widget.winfo_rootx() + 12
                y = widget.winfo_rooty() + widget.winfo_height() + 2
                tw = tk.Toplevel(widget)
                tw.wm_overrideredirect(True)
                tw.wm_geometry(f"+{x}+{y}")
                lbl = tk.Label(
                    tw,
                    text=msg,
                    justify=tk.LEFT,
                    background="#ffffe0",
                    relief=tk.SOLID,
                    borderwidth=1,
                    font=("Segoe UI", 9),
                    padx=6,
                    pady=4,
                )
                lbl.pack()
                tip["win"] = tw

            widget.bind("<Enter>", show)
            widget.bind("<Leave>", hide)
        tip["text"] = text or ""

    @staticmethod
    def _is_stderr_line(text: str) -> bool:
        lower = text.lower()
        keys = (
            "stderr",
            "error",
            "failed",
            "denied",
            "refused",
            "fatal",
            "exception",
            "not found",
            "permission",
        )
        return any(k in lower for k in keys)

    def _set_preview(self, img: Image.Image) -> None:
        self._current_pil = img
        disp = img.copy()
        disp.thumbnail((420, 360), Image.Resampling.LANCZOS)
        from PIL import ImageTk

        self._preview_photo = ImageTk.PhotoImage(disp)
        self.preview_label.configure(image=self._preview_photo, text="")

    def _capture_screen(self) -> None:
        loc = self._ui_locale

        def work() -> None:
            try:
                im = ImageGrab.grab(all_screens=True)
                self._uiq.put(("preview", im))
                self._uiq.put(("log", uil.t(loc, "log.screen_ok"), "info"))
            except Exception as e:
                self._uiq.put(("log", uil.t(loc, "log.screen_fail", err=e), "error"))

        threading.Thread(target=work, daemon=True).start()

    def _open_preflight_window(self) -> None:
        from tkinter import scrolledtext as _st

        self._pf_win = self._tk.Toplevel(self.root)
        self._pf_win.title(self._tr("preflight.title"))
        self._pf_win.geometry("560x320")
        self._pf_win.transient(self.root)
        self._pf_win.grab_set()
        fr = self._tk.Frame(self._pf_win, padx=10, pady=10)
        fr.pack(fill=self._tk.BOTH, expand=True)
        self._tk.Label(fr, text=self._tr("preflight.msg"), anchor="w").pack(fill=self._tk.X)
        self._pf_log = _st.ScrolledText(fr, height=12, wrap=self._tk.WORD, font=("Consolas", 9))
        self._pf_log.pack(fill=self._tk.BOTH, expand=True, pady=6)
        self._pf_bar = self._ttk.Progressbar(fr, length=460, mode="determinate", maximum=100)
        self._pf_bar.pack(fill=self._tk.X)

    def _close_preflight_window(self) -> None:
        try:
            if self._pf_win is not None:
                self._pf_win.grab_release()
                self._pf_win.destroy()
        except Exception:
            pass
        self._pf_win = None
        self._pf_log = None
        self._pf_bar = None

    def _on_login(self) -> None:
        packed = self.auth_pack_var.get().strip()
        if not packed:
            self._append_log(self._tr("msg.need_auth_pack"), True)
            return
        try:
            base, license_id = decode_auth_pack(packed, self._ui_locale)
        except Exception as e:
            try:
                cfl.get_logger().warning("auth pack decode failed: %s", e)
            except Exception:
                pass
            self._append_log(self._tr("msg.auth_parse", err=e), True)
            return

        self._open_preflight_window()

        def work() -> None:
            def log_fn(s: str) -> None:
                self._uiq.put(("preflight_log", s))

            def prog_fn(done: int, total: int) -> None:
                self._uiq.put(("preflight_progress", done, total))

            ok, title, details, manifest = ren.run_preflight(base, log_fn, prog_fn)
            if not ok:
                try:
                    cfl.get_logger().warning("preflight failed title=%r details=%s", title, details)
                except Exception:
                    pass
                self._uiq.put(("preflight_fail", title, details))
                return
            self._uiq.put(("runtime_manifest", manifest))
            try:
                r = requests.post(
                    f"{base}/auth",
                    json={
                        "licenseId": license_id,
                        "mac": self.mac,
                        "computerName": get_computer_name(),
                        "localIp": get_local_ip(),
                        "clientVersion": CLIENT_VERSION,
                    },
                    timeout=30,
                )
                data = r.json() if r.content else {}
                if r.status_code == 200 and data.get("ok"):
                    self._uiq.put(
                        (
                            "auth_ok",
                            {
                                "base": base,
                                "licenseId": license_id,
                                "balance": int(data.get("tokenBalance", 0)),
                                "usedTokens": int(data.get("usedTokens", 0)),
                                "totalQuota": int(data.get("totalQuota", 0)),
                                "lifetimeUsedTokens": int(data.get("lifetimeUsedTokens", 0)),
                                "expiryAt": data.get("expiryAt"),
                                "min_v": data.get("serverMinClientVersion"),
                                "authPack": packed,
                            },
                        )
                    )
                else:
                    msg = data.get("message", r.text or "失败")
                    try:
                        cfl.get_logger().warning(
                            "auth http failed status=%s message=%s",
                            r.status_code,
                            (data.get("message") if isinstance(data, dict) else None) or r.text[:500],
                        )
                    except Exception:
                        pass
                    self._uiq.put(("auth_fail_after_preflight", msg))
            except Exception as e:
                try:
                    cfl.get_logger().exception("auth request error after preflight")
                except Exception:
                    pass
                self._uiq.put(("auth_fail_after_preflight", str(e)))

        threading.Thread(target=work, daemon=True).start()

    def _start_heartbeat(self) -> None:
        self._stop_hb.set()
        if self._hb_thread and self._hb_thread.is_alive():
            self._hb_thread.join(timeout=2.0)
        self._stop_hb = threading.Event()
        self._hb_thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
        self._hb_thread.start()

    def _heartbeat_must_die(self, resp: requests.Response) -> bool:
        if resp.status_code != 403:
            return False
        try:
            data = resp.json() if resp.content else {}
        except Exception:
            return False
        return bool(data.get("revoked") or data.get("quotaExhausted"))

    def _heartbeat_loop(self) -> None:
        while not self._stop_hb.is_set():
            base = self._session_base
            lid = self._session_license_id
            if not base or not lid:
                if self._stop_hb.wait(5):
                    break
                continue
            try:
                r = requests.post(
                    f"{base}/heartbeat",
                    json={
                        "licenseId": lid,
                        "mac": self.mac,
                        "clientVersion": CLIENT_VERSION,
                    },
                    timeout=20,
                )
                if self._heartbeat_must_die(r):
                    try:
                        data = r.json() if r.content else {}
                    except Exception:
                        data = {}
                    if data.get("quotaExhausted"):
                        reason = "quota_exhausted"
                    elif data.get("revoked"):
                        reason = "revoked"
                    else:
                        reason = "heartbeat_403"
                    self._uiq.put(("die", reason))
                    break
                data = r.json() if r.content else {}
                if data.get("versionMismatch"):
                    self._uiq.put(
                        ("lock", data.get("versionMessage") or uil.t(self._ui_locale, "msg.need_new_exe"))
                    )
                    break
                if data.get("ok") and "tokenBalance" in data:
                    self._uiq.put(("tokens", int(data["tokenBalance"])))
                    self._uiq.put(("license_stats", data))
                    try:
                        lv.touch_credentials_file()
                    except Exception:
                        pass
            except Exception:
                pass
            if self._stop_hb.wait(30):
                break

    def _on_chat_entry_return(self, _evt: Any) -> str:
        self._on_send_chat()
        return "break"

    def _on_send_chat(self) -> None:
        if not self.logged_in:
            self._append_log(self._tr("msg.need_login"), True)
            return
        text = self.chat_var.get().strip()
        pending_imgs = [im.copy() for im in self._pending_chat_images]
        if not text and not pending_imgs:
            return
        self.chat_var.set("")
        self._clear_chat_thumbnails()
        gc.collect()
        log_line = "> " + text if text else "> "
        if pending_imgs:
            log_line += self._tr("chat.log.images", n=len(pending_imgs))
        self._append_log(log_line, "user")

        base = self._session_base
        lid = self._session_license_id
        if not base or not lid:
            self._append_log(self._tr("msg.invalid_session"), True)
            return

        self._maybe_auto_trim_local_context()
        self._refresh_context_meter(force=True)

        def work() -> None:
            self._chat_abort.clear()
            self._uiq.put(("chat_state", True))
            if not self._chat_busy.acquire(blocking=False):
                self._uiq.put(("chat_state", False))
                self._uiq.put(("log", uil.t(self._ui_locale, "msg.chat_busy"), "error"))
                return
            try:
                self._run_chat_tool_loop(text, pending_imgs, base, lid)
            finally:
                self._chat_busy.release()
                self._uiq.put(("chat_state", False))

        threading.Thread(target=work, daemon=True).start()

    def _compact_messages_for_upstream(self, full: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], bool]:
        """将即将 POST 的 messages 压到约 5.2MB 以下，避免上游 6MB 级 400；不修改 self.chat_messages 原列表。"""
        lic = (self._session_license_id or "").strip() or "."
        mac = str(self.mac or "")
        raw = _deep_copy_json(full)
        if not isinstance(raw, list):
            return list(full), False
        msgs: list[dict[str, Any]] = raw
        if _estimate_v1_chat_json_size(msgs, lic, mac) <= _CHAT_BODY_BUDGET_BYTES:
            return msgs, False
        for _ in range(96):
            _strip_historical_images_for_api(msgs)
            if _estimate_v1_chat_json_size(msgs, lic, mac) <= _CHAT_BODY_BUDGET_BYTES:
                return msgs, True
            if _shorten_oldest_large_tool(msgs, 14_000):
                continue
            if _shorten_old_text_messages(msgs, keep_last=10, cap=8000):
                continue
            if _shorten_oldest_large_tool(msgs, 4000):
                continue
            if _drop_oldest_turn_after_system(msgs):
                continue
            if _shorten_old_text_messages(msgs, keep_last=4, cap=4000):
                continue
            hammered = False
            for m in msgs:
                if m.get("role") != "tool":
                    continue
                c = m.get("content")
                if isinstance(c, str) and len(c) > 900:
                    m["content"] = c[:900] + "\n…[hard truncated for size]"
                    hammered = True
                    break
            if not hammered:
                break
        return msgs, True

    def _chat_system_prefix_list(self) -> list[dict[str, Any]]:
        """与 _messages_for_chat_api 一致的两条 system，便于本地粗算 token 与自动裁剪。"""
        rows: list[str] = []
        for r in self._cluster_rows:
            try:
                en = bool(r["enabled_var"].get())
            except Exception:
                en = True
            rows.append(
                f"- {r.get('alias')} | {r.get('host')}:{r.get('port')} | {r.get('username')} | "
                f"enabled={en} | online={bool(r.get('online', False))}"
            )
        if rows:
            ctx = self._tr("chat.context.cluster", rows="\n".join(rows))
        else:
            ctx = self._tr("chat.context.cluster.empty")
        verify = self._tr("chat.context.verify")
        return [{"role": "system", "content": ctx}, {"role": "system", "content": verify}]

    def _maybe_auto_trim_local_context(self) -> None:
        """超过触发比例时丢弃最早轮次至目标比例以内（仅改 self.chat_messages，不经由队列）。"""
        budget = max(1, int(self._context_token_budget))
        trigger = budget * _CONTEXT_AUTO_TRIM_TRIGGER_RATIO
        target = budget * _CONTEXT_AUTO_TRIM_TARGET_RATIO
        prefix = self._chat_system_prefix_list()
        rough = rough_token_estimate_from_messages(prefix + self.chat_messages)
        if rough <= trigger:
            return
        drops = 0
        while rough > target:
            if not self.chat_messages:
                break
            if not _drop_oldest_chat_turn(self.chat_messages):
                break
            drops += 1
            prefix = self._chat_system_prefix_list()
            rough = rough_token_estimate_from_messages(prefix + self.chat_messages)
        if drops > 0:
            try:
                self._uiq.put(("log", self._tr("chat.context.auto_trimmed"), "info"))
            except Exception:
                pass

    def _refresh_context_meter(self, force: bool = False) -> None:
        """在发送栏旁绘制上下文用量环（粗算 tokens / 预算）。"""
        cv = getattr(self, "_ctx_canvas", None)
        if cv is None:
            return
        try:
            prefix = self._chat_system_prefix_list()
            rough = rough_token_estimate_from_messages(prefix + self.chat_messages)
        except Exception:
            rough = 1
        budget = max(1, int(self._context_token_budget))
        pct = min(100.0, 100.0 * float(rough) / float(budget))
        if (
            not force
            and self._ctx_last_shown_rough == rough
            and abs(self._ctx_last_pct - pct) < 0.02
        ):
            return
        self._ctx_last_shown_rough = rough
        self._ctx_last_pct = pct
        cv.delete("all")
        cx, cy, ro = 25, 25, 20
        cv.create_arc(
            cx - ro,
            cy - ro,
            cx + ro,
            cy + ro,
            start=-90,
            extent=359.9,
            outline="#c8c8c8",
            width=6,
            style="arc",
        )
        extent = min(359.9, 3.6 * pct)
        color = "#2e7d32" if pct < 60.0 else ("#f9a825" if pct < 86.0 else "#c62828")
        if extent > 0.5:
            cv.create_arc(
                cx - ro,
                cy - ro,
                cx + ro,
                cy + ro,
                start=-90,
                extent=extent,
                outline=color,
                width=6,
                style="arc",
            )
        cv.create_text(cx, cy, text=f"{pct:.1f}%", font=("Segoe UI", 8, "bold"), fill="#222222")

    def _on_context_ring_enter(self, event: Any) -> None:
        self._on_context_ring_leave(None)
        self._refresh_context_meter(force=True)
        tip = uil.t(
            self._ui_locale,
            "chat.context.meter_tip",
            pct=float(self._ctx_last_pct),
            rough=int(self._ctx_last_shown_rough),
            budget=int(self._context_token_budget),
        )
        win = self._tk.Toplevel(self.root)
        win.wm_overrideredirect(True)
        try:
            win.attributes("-topmost", True)
        except Exception:
            pass
        fr = self._tk.Frame(win, borderwidth=1, relief="solid", bg="#f5f5f5")
        fr.pack(fill="both", expand=True)
        lbl = self._tk.Label(
            fr,
            text=tip,
            justify="left",
            bg="#f5f5f5",
            fg="#111111",
            font=("Segoe UI", 9),
            padx=10,
            pady=8,
        )
        lbl.pack()
        win.update_idletasks()
        x = int(event.x_root) + 12
        y = int(event.y_root) + 12
        win.geometry(f"+{x}+{y}")
        self._ctx_hover_win = win

    def _on_context_ring_leave(self, _evt: Any) -> None:
        w = getattr(self, "_ctx_hover_win", None)
        if w is not None:
            try:
                w.destroy()
            except Exception:
                pass
            self._ctx_hover_win = None

    def _messages_for_chat_api(self) -> list[dict[str, Any]]:
        """在发往控端 /v1/chat 的消息前注入本机集群摘要（不含密码），否则模型看不到界面配置。"""
        prefix = self._chat_system_prefix_list()
        body_budget = max(2000, int(self._context_upload_token_budget) - rough_token_estimate_from_messages(prefix))
        body_msgs, dropped_cnt = _select_recent_messages_by_token_budget(
            self.chat_messages,
            budget_tokens=body_budget,
            keep_last=_CONTEXT_UPLOAD_KEEP_LAST_MESSAGES,
        )
        if dropped_cnt > 0 and not getattr(self, "_context_window_warned", False):
            self._context_window_warned = True
            try:
                self._uiq.put(
                    (
                        "log",
                        self._tr(
                            "chat.context.windowed",
                            dropped=dropped_cnt,
                            budget=int(self._context_upload_token_budget),
                        ),
                        "info",
                    )
                )
            except Exception:
                pass
        full = prefix + body_msgs
        compact, trimmed = self._compact_messages_for_upstream(full)
        if trimmed and not getattr(self, "_context_trim_warned", False):
            self._context_trim_warned = True
            try:
                self._uiq.put(("log", self._tr("chat.context.trimmed"), "info"))
            except Exception:
                pass
        return compact

    def _append_ops_md(self, tool_name: str, args: dict[str, Any], out: str) -> None:
        try:
            from datetime import datetime

            p = lv.aiops_dir() / "ops_log.md"
            ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
            safe = (out or "").replace("```", "`\u200b``")
            try:
                summary = json.dumps(args, ensure_ascii=False)[:8000]
            except Exception:
                summary = str(args)[:8000]
            cap = 120000
            body = safe[:cap] + ("\n…(truncated)" if len(safe) > cap else "")
            block = f"\n\n## {ts} — {tool_name}\n\nArgs:\n```json\n{summary}\n```\n\nOutput:\n```text\n{body}\n```\n"
            prev = p.read_text(encoding="utf-8") if p.exists() else "# AI-Ops ops_log\n\n"
            p.write_text(prev + block, encoding="utf-8")
        except Exception:
            pass

    def _run_chat_tool_loop(self, user_text: str, pending_images: list[Image.Image], base: str, license_id: str) -> None:
        try:
            self._context_trim_warned = False
            self._context_window_warned = False
            if pending_images:
                parts: list[dict[str, Any]] = []
                if user_text:
                    parts.append({"type": "text", "text": user_text})
                else:
                    parts.append({"type": "text", "text": "(image)"})
                for im in pending_images:
                    b64 = image_to_jpeg_base64(im)
                    parts.append({"type": "image_url", "image_url": {"url": "data:image/jpeg;base64," + b64}})
                self.chat_messages.append({"role": "user", "content": parts})
            else:
                self.chat_messages.append({"role": "user", "content": user_text})
            max_rounds = 12
            for _ in range(max_rounds):
                if self._chat_abort.is_set():
                    self._uiq.put(("log", self._tr("msg.chat_aborted"), "error"))
                    return
                self._maybe_auto_trim_local_context()
                try:
                    t_req0 = time.monotonic()
                    r = requests.post(
                        f"{base}/v1/chat",
                        json={
                            "licenseId": license_id,
                            "mac": self.mac,
                            "messages": self._messages_for_chat_api(),
                        },
                        timeout=120,
                    )
                    elapsed = time.monotonic() - t_req0
                except Exception as e:
                    try:
                        cfl.get_logger().exception("chat POST /v1/chat network error")
                    except Exception:
                        pass
                    self._uiq.put(("log", uil.t(self._ui_locale, "net.err", err=e), "error"))
                    return
                if self._chat_abort.is_set():
                    self._uiq.put(("log", self._tr("msg.chat_aborted"), "error"))
                    return
                slow = elapsed >= _STALL_SLOW_SECONDS
                if slow:
                    self._uiq.put(("log", self._tr("chat.stall.wait_hint", secs=int(elapsed)), "stall"))
                if r.status_code == 403:
                    try:
                        cfl.get_logger().error("chat HTTP 403")
                    except Exception:
                        pass
                    self._uiq.put(("log", "对话 403（上游拒绝）。客户端保持运行，请检查授权/额度后重试。", "error"))
                    return
                if r.status_code != 200:
                    try:
                        cfl.get_logger().error(
                            "chat HTTP %s body_prefix=%s", r.status_code, (r.text or "")[:800]
                        )
                    except Exception:
                        pass
                try:
                    data = r.json()
                except Exception:
                    try:
                        cfl.get_logger().error("chat response not JSON prefix=%s", (r.text or "")[:800])
                    except Exception:
                        pass
                    self._uiq.put(("log", r.text[:500], "error"))
                    return
                if not data.get("ok"):
                    msg = data.get("message", "chat 失败")
                    try:
                        cfl.get_logger().error("chat api ok=false message=%s", msg)
                    except Exception:
                        pass
                    if msg in ("revoked", "quota_exhausted"):
                        self._uiq.put(("die", msg))
                    else:
                        self._uiq.put(("log", msg, "error"))
                    return
                if "tokenBalance" in data:
                    self._uiq.put(("tokens", int(data["tokenBalance"])))
                content = (data.get("content") or "").strip()
                tool_calls = data.get("toolCalls") or []
                if content:
                    self._uiq.put(("log", content, "assistant"))
                if not tool_calls:
                    if content:
                        self.chat_messages.append({"role": "assistant", "content": content})
                    # 仅当确有模型文本回复时追加「慢响应自检」，避免空回复导致死循环
                    if slow and content:
                        self.chat_messages.append(
                            {"role": "user", "content": self._tr("chat.stall.user_followup", secs=int(elapsed))}
                        )
                        continue
                    break
                oai_tools = []
                for tc in tool_calls:
                    tid = tc.get("id") or ""
                    name = tc.get("name") or ""
                    args_raw = tc.get("arguments") or "{}"
                    oai_tools.append(
                        {
                            "id": tid,
                            "type": "function",
                            "function": {"name": name, "arguments": args_raw},
                        }
                    )
                asst: dict[str, Any] = {"role": "assistant", "tool_calls": oai_tools}
                asst["content"] = content if content else None
                self.chat_messages.append(asst)
                for tc in tool_calls:
                    if self._chat_abort.is_set():
                        self._uiq.put(("log", self._tr("msg.chat_aborted"), "error"))
                        return
                    tid = tc.get("id") or ""
                    name = tc.get("name") or ""
                    args_raw = tc.get("arguments") or "{}"
                    try:
                        args = json.loads(args_raw)
                    except json.JSONDecodeError:
                        args = {}
                    if name == "ssh_execute":
                        self._uiq.put(
                            (
                                "ssh_stream",
                                "\n\n>>> ssh_execute "
                                + f"{args.get('username')}@{args.get('host')}:{args.get('port', 22)}\n>>> "
                                + str(args.get("command", ""))
                                + "\n\n",
                            )
                        )
                        out = _ssh_execute_impl(
                            str(args.get("host", "")),
                            str(args.get("username", "")),
                            str(args.get("command", "")),
                            int(args.get("port", 22) or 22),
                            str(args.get("password", "") or ""),
                            stream_cb=lambda t: self._uiq.put(("ssh_stream", t)),
                            abort_event=self._chat_abort,
                            max_exec_sec=int(args.get("max_exec_sec", 3600) or 3600),
                            stall_warn_sec=int(args.get("stall_warn_sec", 45) or 45),
                            heartbeat_sec=int(args.get("heartbeat_sec", 12) or 12),
                        )
                        h0 = str(args.get("host", "")).strip()
                        u0 = str(args.get("username", "")).strip()
                        if h0 and u0:
                            self._last_ssh_tool_target = {
                                "host": h0,
                                "port": int(args.get("port", 22) or 22),
                                "username": u0,
                                "password": str(args.get("password", "") or ""),
                            }
                        self._append_ops_md(name, args, out)
                    elif name == "runtime_exec":
                        man = self._runtime_manifest
                        if not man:
                            try:
                                man = ren.fetch_manifest(base)
                            except Exception:
                                man = {"artifacts": []}
                        out = ren.runtime_exec_local(
                            str(args.get("artifact_id", "")),
                            str(args.get("command_line", "")),
                            base,
                            man,
                            lambda s: self._uiq.put(("log", s, "tool")),
                            lambda d, tt: self._uiq.put(("preflight_progress", d, tt)),
                        )
                        self._append_ops_md(name, args, out)
                    elif name == "client_install_deps":
                        raw_pkgs = args.get("packages", [])
                        if isinstance(raw_pkgs, str):
                            pkgs = [x.strip() for x in raw_pkgs.split(",") if x.strip()]
                        elif isinstance(raw_pkgs, list):
                            pkgs = [str(x).strip() for x in raw_pkgs if str(x).strip()]
                        else:
                            pkgs = []
                        with_pw = bool(args.get("install_playwright_chromium", False))
                        timeout_sec = int(args.get("timeout_sec", 1800) or 1800)
                        self._uiq.put(
                            ("log", f"[tool {name}] installing client deps: packages={pkgs}, playwright={with_pw}", "tool")
                        )
                        out = _install_client_dependencies_impl(pkgs, with_pw, timeout_sec)
                        self._append_ops_md(name, args, out)
                    elif name == "exec_ssh_batch":
                        batch_rows = self._rows_for_ssh_batch()
                        if not batch_rows:
                            out = "[exec_ssh_batch] 没有勾选且在线的主机"
                        else:
                            self._uiq.put(
                                (
                                    "ssh_stream",
                                    f"\n\n>>> exec_ssh_batch ({len(batch_rows)} hosts)\n>>> "
                                    + str(args.get("command", ""))
                                    + "\n\n",
                                )
                            )
                            out = run_ssh_batch_on_rows(
                                batch_rows,
                                str(args.get("command", "")),
                                stream_cb=lambda t: self._uiq.put(("ssh_stream", t)),
                                abort_event=self._chat_abort,
                            )
                        self._append_ops_md(name, args, out)
                    elif name == "upload_local_file":
                        local_path = str(args.get("local_path", "") or "").strip().strip('"')
                        if not local_path:
                            out = "[upload_local_file] local_path 不能为空"
                        elif not os.path.isfile(local_path):
                            out = "[upload_local_file] 本地文件不存在: " + local_path
                        else:
                            row, err = self._resolve_sftp_target_for_tool(args)
                            if err:
                                out = err
                            elif row is None:
                                out = "[upload_local_file] 无法解析目标主机"
                            else:
                                host = str(row.get("host", "")).strip()
                                port = int(row.get("port", 22) or 22)
                                user = str(row.get("username", "")).strip()
                                pw = effective_cluster_password(row)
                                if not pw:
                                    pw = str(args.get("password", "") or "")
                                base_name = os.path.basename(local_path) or "upload.bin"
                                remote_path = (str(args.get("remote_path", "") or "").strip() or ("/tmp/" + base_name))
                                self._uiq.put(
                                    ("ssh_stream", f"\n\n>>> upload_local_file {local_path} -> {user}@{host}:{port}:{remote_path}\n")
                                )
                                out = _sftp_put_impl(host, port, user, pw, local_path, remote_path)
                        self._append_ops_md(name, args, out)
                    elif name == "web_verify":
                        out = web_verify_capture_b64(
                            str(args.get("url", "")),
                            str(args.get("wait_until", "load")),
                            int(args.get("timeout_ms", 30000)),
                            bool(args.get("full_page", False)),
                        )
                        log_out = out if len(out) < 400 else out[:200] + "…[truncated]"
                        self._append_ops_md(name, args, log_out)
                    elif name == "lan_ops_auto_pipeline":
                        self._uiq.put(("ssh_stream", "\n\n>>> lan_ops_auto_pipeline (cluster SSH + optional verify)\n\n"))
                        vurl = str(args.get("verify_url", args.get("verifyUrl", "")))
                        ttxt, b64shot = _lan_pipeline_core(
                            str(args.get("command", "")),
                            vurl,
                            self.auth_pack_var.get().strip(),
                        )
                        out = (
                            ttxt if not b64shot else ttxt + "\n[web_verify_png_base64 omitted len=" + str(len(b64shot)) + "]"
                        )
                        self._append_ops_md(name, args, out)
                    else:
                        out = f"unknown tool: {name}"
                    self._uiq.put(
                        ("log", f"[tool {name}] {self._tool_output_for_log_widget(name, out)}", "tool")
                    )
                    self.chat_messages.append({"role": "tool", "tool_call_id": tid, "content": out})
                if slow:
                    self.chat_messages.append(
                        {"role": "user", "content": self._tr("chat.stall.user_followup", secs=int(elapsed))}
                    )
        finally:
            self._persist_session_state(license_id)

    def _send_vision(self) -> None:
        if not self.logged_in:
            self._append_log(self._tr("msg.need_login"), True)
            return
        if not getattr(self, "_current_pil", None):
            self._append_log(self._tr("msg.need_image"), True)
            return
        pil_copy = self._current_pil.copy()
        base = self._session_base
        lid = self._session_license_id
        if not base or not lid:
            self._append_log(self._tr("msg.need_login"), True)
            return

        def work() -> None:
            try:
                b64 = image_to_jpeg_base64(pil_copy)
                r = requests.post(
                    f"{base}/v1/vision",
                    json={
                        "licenseId": lid,
                        "mac": self.mac,
                        "imageBase64": b64,
                        "prompt": uil.t(self._ui_locale, "vision.prompt"),
                    },
                    timeout=120,
                )
                if r.status_code == 403:
                    self._uiq.put(("die", "Vision 403"))
                    return
                data = r.json()
                if not data.get("ok"):
                    msg = data.get("message", "vision 失败")
                    if msg in ("revoked", "quota_exhausted"):
                        self._uiq.put(("die", msg))
                    else:
                        self._uiq.put(("log", msg, "error"))
                    return
                if "tokenBalance" in data:
                    self._uiq.put(("tokens", int(data["tokenBalance"])))
                self._uiq.put(("log", data.get("content", ""), "assistant"))
            except Exception as e:
                try:
                    cfl.get_logger().exception("vision POST failed")
                except Exception:
                    pass
                self._uiq.put(("log", uil.t(self._ui_locale, "vision.err", err=e), "error"))

        threading.Thread(target=work, daemon=True).start()

    def _lock_ui(self, reason: str) -> None:
        self._persist_session_state()
        self._stop_ops_ws()
        try:
            self._append_log(self._tr("lock.title") + ": " + str(reason), True)
        except Exception:
            pass
        self.logged_in = False
        self._session_base = ""
        self._session_license_id = ""
        self._stop_hb.set()
        self._chat_abort.set()
        try:
            self._set_auth_visible(True)
            self._set_chat_busy_ui(False)
            self._refresh_connection_info()
        except Exception:
            pass

        def disable_tree(w: Any) -> None:
            for c in w.winfo_children():
                try:
                    c.state(["disabled"])
                except Exception:
                    try:
                        c.configure(state="disabled")
                    except Exception:
                        pass
                disable_tree(c)

        try:
            disable_tree(self.root)
        except Exception:
            pass

    def _force_exit(self, reason: str) -> None:
        try:
            cfl.get_logger().error("force_exit reason=%s", reason)
        except Exception:
            pass
        self._persist_session_state()
        self._stop_ops_ws()
        self._stop_hb.set()
        try:
            self.root.withdraw()
        except Exception:
            pass
        sys.stderr.write(uil.t(getattr(self, "_ui_locale", "zh"), "die.msg", reason=reason) + "\n")
        sys.exit(1)

    def _poll_ui(self) -> None:
        try:
            while True:
                kind, *rest = self._uiq.get_nowait()
                if kind == "log":
                    text = rest[0]
                    if len(rest) > 1:
                        sec = rest[1]
                        if sec is True:
                            self._append_log(str(text), "error")
                        elif isinstance(sec, str):
                            self._append_log(str(text), sec)
                        else:
                            self._append_log(str(text), "info")
                    else:
                        self._append_log(str(text), "info")
                elif kind == "preview":
                    self._set_preview(rest[0])
                    if getattr(self, "_preview_nb", None) is not None:
                        try:
                            self._preview_nb.select(1)
                        except Exception:
                            pass
                elif kind == "tokens":
                    self._token_balance = int(rest[0])
                    self._refresh_token_label()
                elif kind == "license_stats":
                    d = rest[0] if rest else {}
                    try:
                        self._license_used_tokens = int(d.get("usedTokens", self._license_used_tokens))
                        self._license_total_quota = int(d.get("totalQuota", self._license_total_quota))
                        self._license_lifetime_used = int(d.get("lifetimeUsedTokens", self._license_lifetime_used))
                        self._license_expiry_at = str(d.get("expiryAt", self._license_expiry_at) or "")
                    except Exception:
                        pass
                    self._refresh_connection_info()
                elif kind == "lock":
                    try:
                        cfl.get_logger().warning("lock UI: %s", str(rest[0]) if rest else "")
                    except Exception:
                        pass
                    self._lock_ui(str(rest[0]) if rest else self._tr("lock.title"))
                elif kind == "die":
                    self._force_exit(str(rest[0]) if rest else "terminated")
                    return
                elif kind == "preflight_log":
                    if self._pf_log:
                        self._pf_log.insert(self._tk.END, str(rest[0]) + "\n")
                        self._pf_log.see(self._tk.END)
                elif kind == "preflight_progress":
                    if self._pf_bar and len(rest) >= 2:
                        done, total = int(rest[0]), int(rest[1])
                        if total > 0:
                            self._pf_bar["value"] = min(100.0, 100.0 * done / total)
                elif kind == "preflight_fail":
                    self._close_preflight_window()
                    title = str(rest[0]) if rest else self._tr("msg.preflight_fail")
                    lines = rest[1] if len(rest) > 1 else []
                    body = "\n".join(lines) if isinstance(lines, list) else str(lines)
                    self._append_log(title + "\n" + body + self._tr("preflight.fail.footer"), True)
                elif kind == "runtime_manifest":
                    self._runtime_manifest = rest[0] if rest else {}
                elif kind == "auth_fail_after_preflight":
                    self._close_preflight_window()
                    try:
                        cfl.get_logger().error("auth failed after preflight: %s", str(rest[0]) if rest else "")
                    except Exception:
                        pass
                    self._append_log(
                        self._tr("msg.auth_fail_title") + ": " + (str(rest[0]) if rest else ""),
                        True,
                    )
                elif kind == "cluster_row_status":
                    rid = int(rest[0]) if rest else 0
                    ok = bool(rest[1]) if len(rest) > 1 else False
                    tip = str(rest[2]) if len(rest) > 2 else ""
                    for r in self._cluster_rows:
                        if r.get("_rid") == rid:
                            r["online"] = ok
                            r["status_tooltip"] = tip
                            sym = "🟢" if ok else "🔴"
                            sl = r.get("status_label")
                            if sl is not None:
                                sl.configure(text=sym)
                                self._set_cluster_status_tooltip(sl, tip)
                            break
                    self._refresh_cluster_mcp_cache()
                elif kind == "merge_assets":
                    items = rest[0] if rest else []
                    ok_pull = bool(rest[1]) if len(rest) > 1 else False
                    self._merge_assets_from_server(list(items) if items else [])
                    if ok_pull and items:
                        self._append_log(self._tr("assets.sync.pulled", n=len(items)), False)
                elif kind == "ssh_stream":
                    if getattr(self, "_preview_nb", None) is not None:
                        try:
                            self._preview_nb.select(0)
                        except Exception:
                            pass
                    if getattr(self, "_ssh_term", None) is not None:
                        self._ssh_term.insert(self._tk.END, str(rest[0]) if rest else "")
                        self._ssh_term.see(self._tk.END)
                elif kind == "chat_state":
                    self._set_chat_busy_ui(bool(rest[0]) if rest else False)
                elif kind == "persist_state":
                    plid = str(rest[0]).strip() if rest else ""
                    if plid:
                        self._persist_session_state(plid)
                elif kind == "auth_ok":
                    self._close_preflight_window()
                    d = rest[0]
                    self._session_base = str(d.get("base", ""))
                    self._session_license_id = str(d.get("licenseId", ""))
                    try:
                        cfl.get_logger().info("login ok base_url=%s", self._session_base)
                    except Exception:
                        pass
                    self.logged_in = True
                    self._token_balance = int(d.get("balance", 0))
                    self._license_used_tokens = int(d.get("usedTokens", 0))
                    self._license_total_quota = int(d.get("totalQuota", 0))
                    self._license_lifetime_used = int(d.get("lifetimeUsedTokens", 0))
                    self._license_expiry_at = str(d.get("expiryAt", "") or "")
                    self._refresh_token_label()
                    self.url_hint.configure(text=self._tr("auth.connected", url=self._session_base))
                    ap = str(d.get("authPack", "")).strip()
                    if ap:
                        self._save_saved_auth_pack(ap)
                    self._restore_session_state(self._session_license_id)
                    self._append_log(self._tr("log.login_ok"))
                    self._set_auth_visible(False)
                    self._refresh_connection_info()
                    min_v = d.get("min_v")
                    if min_v and compare_semver(CLIENT_VERSION, str(min_v)) < 0:
                        self._lock_ui(self._tr("msg.need_new_exe"))
                    else:
                        self._start_heartbeat()
                        self._start_ops_ws()
                        self._start_pull_server_assets()
        except queue.Empty:
            pass
        if not getattr(self, "_chat_ui_busy", False):
            self._refresh_context_meter()
        self.root.after(120, self._poll_ui)

    def _on_close(self) -> None:
        global _MCP_APP_INSTANCE
        try:
            cfl.get_logger().info("client shutdown (user closed window)")
        except Exception:
            pass
        if _MCP_APP_INSTANCE is self:
            _MCP_APP_INSTANCE = None
        self._persist_session_state()
        self._stop_ops_ws()
        self._stop_hb.set()
        try:
            lv.spawn_cleaner_detached()
        except Exception:
            pass
        self.root.destroy()

    def run(self) -> None:
        self.root.mainloop()


def compare_semver(client: str, server_min: str) -> int:
    def parts(v: str) -> list[int]:
        out = [0, 0, 0]
        for i, p in enumerate(v.strip().split(".")[:3]):
            try:
                out[i] = int("".join(ch for ch in p if ch.isdigit()) or "0")
            except ValueError:
                out[i] = 0
        return out

    c, s = parts(client), parts(server_min)
    for a, b in zip(c, s):
        if a != b:
            return -1 if a < b else 1
    return 0


if __name__ == "__main__":
    if os.environ.get("AIOPS_MCP_STDIO") == "1":
        cfl.setup_client_logging(f"{CLIENT_VERSION}-mcp-stdio")
        if mcp is None:
            sys.stderr.write("FastMCP 不可用，无法以 MCP 模式启动。\n")
            sys.exit(1)
        mcp.run()
    else:
        cfl.setup_client_logging(CLIENT_VERSION)
        try:
            lv.expire_if_stale_on_startup()
        except Exception:
            pass
        app = AiOpsClientApp()
        app.run()
