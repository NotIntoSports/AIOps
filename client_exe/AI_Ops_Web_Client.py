from __future__ import annotations

import importlib.util
import json
import os
import sys
import threading
import time
import io
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests
import webview
from PIL import Image, ImageGrab

import local_vault as lv
import runtime_env as ren
import server_assets_api as sa


def _app_icon_ico_path() -> Path | None:
    """Runtime path to app.ico (dev or PyInstaller _MEIPASS)."""
    meipass = getattr(sys, "_MEIPASS", None)
    for base in (Path(meipass) if meipass else None, Path(__file__).resolve().parent):
        if base is None:
            continue
        p = base / "assets" / "app.ico"
        if p.is_file():
            return p
    return None


def _apply_pywebview_win32_app_icon() -> None:
    """Set WinForms window/taskbar icon from bundled app.ico."""
    if sys.platform != "win32":
        return
    try:
        from System.Drawing import Icon
        from webview.platforms.winforms import BrowserView

        _orig = BrowserView.BrowserForm.__init__

        def _patched_init(self: Any, window: Any, cache_dir: Any) -> None:
            _orig(self, window, cache_dir)
            ico = _app_icon_ico_path()
            try:
                if ico is not None:
                    self.Icon = Icon(str(ico.resolve()))
                    self.ShowIcon = True
                else:
                    self.Icon = None
                    self.ShowIcon = False
            except Exception:
                try:
                    self.Icon = None
                    self.ShowIcon = False
                except Exception:
                    pass

        BrowserView.BrowserForm.__init__ = _patched_init  # type: ignore[method-assign]
    except Exception:
        pass


_apply_pywebview_win32_app_icon()


def _load_legacy_module() -> Any:
    """Load legacy module from filename with dot.
    In a PyInstaller bundle the .py source is extracted to _MEIPASS."""
    meipass = getattr(sys, "_MEIPASS", None)
    candidates = []
    if meipass:
        candidates.append(Path(meipass) / "AI_Ops_Client_v1.0.py")
    candidates.append(Path(__file__).resolve().parent / "AI_Ops_Client_v1.0.py")
    file_path = next((p for p in candidates if p.is_file()), None)
    if file_path is None:
        raise RuntimeError(
            f"Unable to find legacy client module. Searched: {[str(p) for p in candidates]}"
        )
    spec = importlib.util.spec_from_file_location("aiops_legacy_client", str(file_path))
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load legacy client module: {file_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


_LEGACY = _load_legacy_module()

# ---------------------------------------------------------------------------
#  Context-management constants
# ---------------------------------------------------------------------------
_CTX_TOKEN_BUDGET = 252_000
_CTX_SUMMARIZE_TRIGGER_RATIO = 0.70
_CTX_SUMMARIZE_TARGET_RATIO = 0.40
_CTX_KEEP_RECENT_MESSAGES = 8

_SUMMARIZE_SYSTEM_PROMPT = (
    "你是一个对话摘要助手。请把下面的多轮对话精简为一段中文摘要，"
    "保留所有关键事实（主机名、IP、命令、结论、用户偏好等），"
    "去掉寒暄和重复内容。输出只包含摘要正文，不加标题。"
)


def _rough_token_estimate(messages: list[dict[str, Any]]) -> int:
    return _LEGACY.rough_token_estimate_from_messages(messages)


def _redact_control_origin(url: str) -> str:
    """Show only scheme for UI/logs; hide host/IP and port."""
    u = (url or "").strip()
    if not u:
        return ""
    try:
        p = urlparse(u)
        if p.scheme and p.netloc:
            return f"{p.scheme}://***"
        return "***"
    except Exception:
        return "（已脱敏）"


def _redact_urls_for_base(text: str, raw_base: str) -> str:
    """Replace occurrences of the control-plane base URL in arbitrary log text."""
    if not text or not (raw_base or "").strip():
        return text
    t = str(text)
    b = raw_base.strip().rstrip("/")
    red = _redact_control_origin(raw_base)
    for v in sorted({raw_base, b, b + "/", raw_base.rstrip("/") + "/"}, key=len, reverse=True):
        if v:
            t = t.replace(v, red)
    return t


class WebShellApi:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._logs: list[dict[str, Any]] = []
        self._session_base = ""
        self._session_license_id = ""
        self._mac = _LEGACY.get_mac_string()
        # Multi-session: each chat session is stored in _chat_sessions
        self._chat_sessions: dict[int, dict[str, Any]] = {}
        self._active_session_id: int = 0
        self._session_id_seq: int = 0
        self._chat_messages: list[dict[str, Any]] = []
        self._ctx_summary_prefix: str = ""
        self._cluster_rows: list[dict[str, Any]] = []
        self._cluster_row_id_seq = 0
        self._ssh_live_abort = threading.Event()
        self._ssh_live_thread: threading.Thread | None = None
        self._current_pil: Image.Image | None = None
        self._stop_hb = threading.Event()
        self._hb_thread: threading.Thread | None = None
        self._token_balance = 0
        self._window: Any = None
        self._win_is_maximized = False

    def set_window(self, window: Any) -> None:
        self._window = window

    def win_minimize(self) -> dict[str, Any]:
        if self._window is not None:
            self._window.minimize()
        return {"ok": True}

    def win_toggle_maximize(self) -> dict[str, Any]:
        if self._window is None:
            return {"ok": False}
        try:
            if self._win_is_maximized:
                self._window.restore()
                self._win_is_maximized = False
            else:
                self._window.maximize()
                self._win_is_maximized = True
        except Exception:
            pass
        return {"ok": True}

    def win_close(self) -> dict[str, Any]:
        if self._window is not None:
            self._window.destroy()
        return {"ok": True}

    def _append_log(self, level: str, message: str) -> None:
        entry = {
            "ts": int(time.time() * 1000),
            "level": level,
            "message": str(message),
        }
        sid = self._active_session_id
        if sid and sid in self._chat_sessions:
            logs = self._chat_sessions[sid].setdefault("logs", [])
            logs.append(entry)
            if len(logs) > 1000:
                self._chat_sessions[sid]["logs"] = logs[-600:]
        else:
            with self._lock:
                self._logs.append(entry)
                if len(self._logs) > 1000:
                    self._logs = self._logs[-600:]

    def bootstrap(self) -> dict[str, Any]:
        _LEGACY._MCP_APP_INSTANCE = self
        return {
            "ok": True,
            "clientVersion": getattr(_LEGACY, "CLIENT_VERSION", "2.2"),
            "mac": self._mac,
            "status": self.status(),
        }

    def poll_logs(self, since_ts: int = 0) -> dict[str, Any]:
        sid = self._active_session_id
        if sid and sid in self._chat_sessions:
            logs = self._chat_sessions[sid].get("logs") or []
        else:
            with self._lock:
                logs = list(self._logs)
        items = [x for x in logs if int(x.get("ts", 0)) > int(since_ts or 0)]
        return {"ok": True, "items": items}

    # ------------------------------------------------------------------
    #  Multi-session management
    # ------------------------------------------------------------------
    def _save_active_session(self) -> None:
        """Persist current chat state into the session store."""
        sid = self._active_session_id
        if sid and sid in self._chat_sessions:
            sess = self._chat_sessions[sid]
            sess["messages"] = self._chat_messages
            sess["summary_prefix"] = self._ctx_summary_prefix

    def _load_session(self, sid: int) -> None:
        """Load a session's chat state into the active fields."""
        sess = self._chat_sessions.get(sid)
        if sess is None:
            return
        self._active_session_id = sid
        self._chat_messages = sess.get("messages") or []
        self._ctx_summary_prefix = sess.get("summary_prefix") or ""

    def _create_session(self, name: str = "") -> int:
        self._session_id_seq += 1
        sid = self._session_id_seq
        self._chat_sessions[sid] = {
            "id": sid,
            "name": name or f"会话 {sid}",
            "messages": [],
            "summary_prefix": "",
            "logs": [],
            "created_at": time.time(),
        }
        return sid

    def _auto_rename_session(self, sid: int, first_msg: str) -> None:
        """Auto-rename the session based on the first user message."""
        sess = self._chat_sessions.get(sid)
        if not sess:
            return
        if sess["name"].startswith("会话 ") and first_msg.strip():
            preview = first_msg.strip()[:20]
            if len(first_msg.strip()) > 20:
                preview += "…"
            sess["name"] = preview

    def session_new(self) -> dict[str, Any]:
        if not self._session_base:
            return {"ok": False, "message": "请先登录"}
        self._save_active_session()
        sid = self._create_session()
        self._load_session(sid)
        self._append_log("info", f"新会话已就绪，开始对话吧。")
        return {"ok": True, "activeId": sid, "sessions": self._session_list_payload()}

    def session_list(self) -> dict[str, Any]:
        return {
            "ok": True,
            "activeId": self._active_session_id,
            "sessions": self._session_list_payload(),
        }

    def session_switch(self, sid: int) -> dict[str, Any]:
        sid = int(sid)
        if sid not in self._chat_sessions:
            return {"ok": False, "message": "会话不存在"}
        if sid == self._active_session_id:
            return {"ok": True, "activeId": sid, "sessions": self._session_list_payload()}
        self._save_active_session()
        self._load_session(sid)
        return {"ok": True, "activeId": sid, "sessions": self._session_list_payload()}

    def session_delete(self, sid: int) -> dict[str, Any]:
        sid = int(sid)
        if sid not in self._chat_sessions:
            return {"ok": False, "message": "会话不存在"}
        if len(self._chat_sessions) <= 1:
            return {"ok": False, "message": "至少保留一个会话"}
        del self._chat_sessions[sid]
        switched = False
        if sid == self._active_session_id:
            next_sid = max(self._chat_sessions.keys())
            self._load_session(next_sid)
            switched = True
        return {
            "ok": True,
            "switched": switched,
            "activeId": self._active_session_id,
            "sessions": self._session_list_payload(),
        }

    def session_rename(self, sid: int, name: str) -> dict[str, Any]:
        sid = int(sid)
        sess = self._chat_sessions.get(sid)
        if not sess:
            return {"ok": False, "message": "会话不存在"}
        new_name = (name or "").strip()
        if not new_name:
            return {"ok": False, "message": "名称不能为空"}
        sess["name"] = new_name[:30]
        return {"ok": True, "activeId": self._active_session_id, "sessions": self._session_list_payload()}

    def _session_list_payload(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for sid in sorted(self._chat_sessions.keys()):
            s = self._chat_sessions[sid]
            out.append({
                "id": sid,
                "name": s.get("name", f"会话 {sid}"),
                "msgCount": len(s.get("messages") or []),
                "createdAt": int(s.get("created_at", 0) * 1000),
            })
        return out

    def status(self) -> dict[str, Any]:
        rough = _rough_token_estimate(self._chat_messages)
        budget = _CTX_TOKEN_BUDGET
        return {
            "loggedIn": bool(self._session_base and self._session_license_id),
            "base": _redact_control_origin(self._session_base) if self._session_base else "",
            "licenseId": self._session_license_id,
            "tokenBalance": self._token_balance,
            "localIp": _LEGACY.get_local_ip(),
            "clusterCount": len(self._cluster_rows),
            "onlineClusterCount": len([r for r in self._cluster_rows if r.get("online")]),
            "ctxUsedTokens": rough,
            "ctxBudgetTokens": budget,
            "ctxPct": round(100.0 * rough / max(1, budget), 1),
            "activeSessionId": self._active_session_id,
            "sessionCount": len(self._chat_sessions),
        }

    def login(self, auth_pack: str) -> dict[str, Any]:
        packed = (auth_pack or "").strip()
        if not packed:
            return {"ok": False, "message": "授权码为空"}
        try:
            base, license_id = _LEGACY.decode_auth_pack(packed, "zh")
        except Exception as e:
            return {"ok": False, "message": f"授权码解析失败: {e}"}

        self._append_log("info", "开始环境预检...")

        def preflight_log(s: str) -> None:
            self._append_log("info", _redact_urls_for_base(s, base))

        def preflight_progress(done: int, total: int) -> None:
            if total > 0:
                pct = round((done / total) * 100, 1)
                self._append_log("info", f"下载组件进度: {pct}% ({done}/{total})")

        ok, title, details, _manifest = ren.run_preflight(base, preflight_log, preflight_progress)
        if not ok:
            msg = "\n".join([title] + details) if details else title
            return {"ok": False, "message": _redact_urls_for_base(f"预检失败: {msg}", base)}

        try:
            r = requests.post(
                f"{base}/auth",
                json={
                    "licenseId": license_id,
                    "mac": self._mac,
                    "computerName": _LEGACY.get_computer_name(),
                    "localIp": _LEGACY.get_local_ip(),
                    "clientVersion": getattr(_LEGACY, "CLIENT_VERSION", "2.2"),
                },
                timeout=30,
            )
            data = r.json() if r.content else {}
        except Exception as e:
            return {"ok": False, "message": _redact_urls_for_base(f"登录请求失败: {e}", base)}

        if r.status_code != 200 or not data.get("ok"):
            return {"ok": False, "message": data.get("message") or f"登录失败（HTTP {r.status_code}）"}

        self._session_base = base
        self._session_license_id = license_id
        self._token_balance = int(data.get("tokenBalance", 0))
        self._chat_sessions = {}
        self._session_id_seq = 0
        sid = self._create_session()
        self._load_session(sid)
        with self._lock:
            if self._logs:
                self._chat_sessions[sid].setdefault("logs", []).extend(self._logs)
                self._logs = []
        self._cluster_rows = []
        self._cluster_row_id_seq = 0
        self._restore_cluster_state()
        self._pull_server_assets()
        self._start_heartbeat()
        self._append_log(
            "success",
            f"登录成功，控端已连接（{_redact_control_origin(base)}）",
        )
        return {
            "ok": True,
            "message": "登录成功",
            "status": self.status(),
        }

    def logout(self) -> dict[str, Any]:
        self._stop_hb.set()
        self._session_base = ""
        self._session_license_id = ""
        self._chat_messages = []
        self._ctx_summary_prefix = ""
        self._chat_sessions = {}
        self._session_id_seq = 0
        self._active_session_id = 0
        self._cluster_rows = []
        self._cluster_row_id_seq = 0
        _LEGACY._MCP_APP_INSTANCE = None
        self._append_log("info", "已退出当前授权会话。")
        return {"ok": True}

    def clusters_list(self) -> dict[str, Any]:
        return {"ok": True, "items": [self._export_cluster_row(r) for r in self._cluster_rows]}

    def cluster_add(self, alias: str, host: str, port: int, username: str, password: str = "") -> dict[str, Any]:
        if not self._session_base or not self._session_license_id:
            return {"ok": False, "message": "请先登录"}
        host_v = (host or "").strip()
        if not host_v:
            return {"ok": False, "message": "主机地址不能为空"}
        try:
            port_v = max(1, min(65535, int(port or 22)))
        except Exception:
            return {"ok": False, "message": "端口无效"}
        user_v = (username or "root").strip() or "root"
        alias_v = (alias or "node").strip() or "node"
        used_aliases = {str(r.get("alias", "")).strip().casefold() for r in self._cluster_rows}
        if alias_v.casefold() in used_aliases:
            base = alias_v
            idx = 2
            while f"{base}{idx}".casefold() in used_aliases:
                idx += 1
            alias_v = f"{base}{idx}"
        self._cluster_row_id_seq += 1
        row = {
            "_rid": self._cluster_row_id_seq,
            "alias": alias_v,
            "host": host_v,
            "port": port_v,
            "username": user_v,
            "password": (password or "").strip(),
            "enabled": True,
            "online": False,
            "status_tip": "待检测",
            "_server_asset_id": None,
        }
        if row["password"]:
            try:
                lv.set_cluster_password(host_v, port_v, user_v, row["password"])
            except Exception:
                pass
        self._cluster_rows.append(row)
        self._persist_cluster_state()
        self._queue_asset_create(row)
        self._probe_cluster_row_async(row)
        self._append_log("info", f"已添加主机: {alias_v} {user_v}@{host_v}:{port_v}")
        return {"ok": True, "item": self._export_cluster_row(row)}

    def cluster_remove(self, rid: int) -> dict[str, Any]:
        target = next((r for r in self._cluster_rows if int(r.get("_rid", 0)) == int(rid)), None)
        if target is None:
            return {"ok": False, "message": "主机不存在"}
        self._cluster_rows = [r for r in self._cluster_rows if int(r.get("_rid", 0)) != int(rid)]
        self._persist_cluster_state()
        self._queue_asset_delete(target)
        self._append_log("info", f"已删除主机: {target.get('alias')} {target.get('host')}")
        return {"ok": True}

    def cluster_test(self) -> dict[str, Any]:
        for row in self._cluster_rows:
            self._probe_cluster_row_async(row)
        self._append_log("info", f"已发起主机检测，共 {len(self._cluster_rows)} 台。")
        return {"ok": True}

    def cluster_exec(self, command: str) -> dict[str, Any]:
        cmd = (command or "").strip()
        if not cmd:
            return {"ok": False, "message": "命令为空"}
        pack = self._auth_pack_for_mcp()
        if not pack:
            return {"ok": False, "message": "授权码不可用"}
        self._append_log("info", f"[MCP cluster-exec] $ {cmd}")

        def work() -> None:
            out = _LEGACY.mcp_exec_cluster_batch(pack, cmd)
            self._append_log("assistant", out)

        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def cluster_mcp_test(self) -> dict[str, Any]:
        pack = self._auth_pack_for_mcp()
        if not pack:
            return {"ok": False, "message": "授权码不可用"}

        def work() -> None:
            out = _LEGACY.mcp_cluster_test_servers_json(pack)
            self._append_log("assistant", "[MCP test-servers]\n" + out)

        threading.Thread(target=work, daemon=True).start()
        return {"ok": True}

    def ssh_live_start(self, rid: int, command: str) -> dict[str, Any]:
        cmd = (command or "").strip()
        if not cmd:
            return {"ok": False, "message": "命令为空"}
        row = next((r for r in self._cluster_rows if int(r.get("_rid", 0)) == int(rid)), None)
        if row is None:
            return {"ok": False, "message": "请选择有效主机"}
        host = str(row.get("host", ""))
        user = str(row.get("username", ""))
        port = int(row.get("port", 22) or 22)
        pw = lv.get_cluster_password(host, port, user) or str(row.get("password", "") or "")
        self._ssh_live_abort.set()
        if self._ssh_live_thread and self._ssh_live_thread.is_alive():
            self._ssh_live_thread.join(timeout=1.5)
        self._ssh_live_abort = threading.Event()

        def work() -> None:
            self._append_log("info", f"[SSH实时] {user}@{host}:{port} $ {cmd}")
            out = _LEGACY._ssh_execute_impl(
                host=host,
                username=user,
                command=cmd,
                port=port,
                password=pw,
                stream_cb=lambda t: self._append_log("assistant", t.rstrip("\n")),
                abort_event=self._ssh_live_abort,
            )
            self._append_log("assistant", out)

        self._ssh_live_thread = threading.Thread(target=work, daemon=True)
        self._ssh_live_thread.start()
        return {"ok": True}

    def ssh_live_interrupt(self) -> dict[str, Any]:
        self._ssh_live_abort.set()
        c = getattr(_LEGACY, "_ACTIVE_SSH_CLIENT", None)
        if c is not None:
            try:
                c.close()
            except Exception:
                pass
        self._append_log("info", "已请求中断 SSH 实时会话。")
        return {"ok": True}

    def capture_screen(self) -> dict[str, Any]:
        try:
            im = ImageGrab.grab(all_screens=True).convert("RGB")
            self._current_pil = im
            disp = im.copy()
            disp.thumbnail((960, 560), Image.Resampling.LANCZOS)
            buf = io.BytesIO()
            disp.save(buf, format="JPEG", quality=85, optimize=True)
            b64 = __import__("base64").b64encode(buf.getvalue()).decode("ascii")
            self._append_log("info", "已截取屏幕。")
            return {"ok": True, "imageDataUrl": "data:image/jpeg;base64," + b64}
        except Exception as e:
            return {"ok": False, "message": f"截图失败: {e}"}

    def analyze_screen(self) -> dict[str, Any]:
        if not self._session_base or not self._session_license_id:
            return {"ok": False, "message": "请先登录"}
        if self._current_pil is None:
            return {"ok": False, "message": "请先截图"}
        try:
            b64 = _LEGACY.image_to_jpeg_base64(self._current_pil.copy())
            r = requests.post(
                f"{self._session_base}/v1/vision",
                json={
                    "licenseId": self._session_license_id,
                    "mac": self._mac,
                    "imageBase64": b64,
                    "prompt": "请从运维角度描述界面与可能的问题。",
                },
                timeout=120,
            )
            data = r.json() if r.content else {}
            if r.status_code != 200 or not data.get("ok"):
                return {"ok": False, "message": data.get("message") or f"Vision失败（HTTP {r.status_code}）"}
            content = str(data.get("content", "") or "")
            if "tokenBalance" in data:
                self._token_balance = int(data.get("tokenBalance", self._token_balance))
            self._append_log("assistant", content)
            return {"ok": True, "content": content, "status": self.status()}
        except Exception as e:
            safe = _redact_urls_for_base(str(e), self._session_base)
            return {"ok": False, "message": f"Vision异常: {safe}"}

    # ------------------------------------------------------------------
    #  Context auto-summarization
    # ------------------------------------------------------------------
    def _maybe_summarize_context(self) -> None:
        """When context approaches the token budget, summarize older
        messages via the model and replace them with a condensed summary,
        preserving the most recent messages as-is."""
        rough = _rough_token_estimate(self._chat_messages)
        trigger = int(_CTX_TOKEN_BUDGET * _CTX_SUMMARIZE_TRIGGER_RATIO)
        if rough <= trigger:
            return

        n = len(self._chat_messages)
        keep = min(n, _CTX_KEEP_RECENT_MESSAGES)
        if keep >= n:
            return

        old_msgs = self._chat_messages[: n - keep]
        recent_msgs = self._chat_messages[n - keep :]

        conversation_text = self._format_messages_for_summary(old_msgs)
        if self._ctx_summary_prefix:
            conversation_text = (
                "【上一次摘要】\n" + self._ctx_summary_prefix + "\n\n"
                "【后续对话】\n" + conversation_text
            )

        self._append_log("info", "上下文接近上限，正在自动精简摘要...")

        summary = self._call_summarize(conversation_text)
        if not summary:
            self._append_log("warn", "摘要请求失败，回退为截断旧消息")
            target_tokens = int(_CTX_TOKEN_BUDGET * _CTX_SUMMARIZE_TARGET_RATIO)
            while (
                _rough_token_estimate(self._chat_messages) > target_tokens
                and len(self._chat_messages) > 2
            ):
                self._chat_messages.pop(0)
                if self._chat_messages and self._chat_messages[0].get("role") == "tool":
                    self._chat_messages.pop(0)
            return

        self._ctx_summary_prefix = summary
        self._chat_messages = [
            {"role": "system", "content": f"[之前对话摘要]\n{summary}"},
        ] + recent_msgs

        new_rough = _rough_token_estimate(self._chat_messages)
        pct = round(100.0 * new_rough / max(1, _CTX_TOKEN_BUDGET), 1)
        self._append_log(
            "success",
            f"上下文已精简：{rough:,} → {new_rough:,} tokens（{pct}%），关键信息已保留",
        )

    @staticmethod
    def _format_messages_for_summary(messages: list[dict[str, Any]]) -> str:
        parts: list[str] = []
        for m in messages:
            role = m.get("role", "unknown")
            content = m.get("content", "")
            if isinstance(content, list):
                text_segs = [
                    seg.get("text", "")
                    for seg in content
                    if isinstance(seg, dict) and seg.get("type") == "text"
                ]
                content = "\n".join(text_segs)
            if not content:
                continue
            label = {"user": "用户", "assistant": "助手", "system": "系统", "tool": "工具"}.get(role, role)
            parts.append(f"[{label}] {content}")
        return "\n".join(parts)

    def _call_summarize(self, conversation_text: str) -> str:
        """Send a summarization request to the control plane."""
        if not self._session_base or not self._session_license_id:
            return ""
        try:
            r = requests.post(
                f"{self._session_base}/v1/chat",
                json={
                    "licenseId": self._session_license_id,
                    "mac": self._mac,
                    "messages": [
                        {"role": "system", "content": _SUMMARIZE_SYSTEM_PROMPT},
                        {"role": "user", "content": conversation_text},
                    ],
                },
                timeout=60,
            )
            if r.status_code != 200:
                return ""
            data = r.json() if r.content else {}
            if not data.get("ok"):
                return ""
            content = (data.get("content") or "").strip()
            if "tokenBalance" in data:
                self._token_balance = int(data.get("tokenBalance", self._token_balance))
            return content
        except Exception:
            return ""

    # ------------------------------------------------------------------
    #  Chat
    # ------------------------------------------------------------------
    def send_chat(self, text: str) -> dict[str, Any]:
        if not self._session_base or not self._session_license_id:
            return {"ok": False, "message": "请先登录"}
        prompt = (text or "").strip()
        if not prompt:
            return {"ok": False, "message": "请输入内容"}

        is_first = len(self._chat_messages) == 0
        self._chat_messages.append({"role": "user", "content": prompt})
        self._append_log("user", f"> {prompt}")

        if is_first and self._active_session_id:
            self._auto_rename_session(self._active_session_id, prompt)

        self._maybe_summarize_context()

        try:
            r = requests.post(
                f"{self._session_base}/v1/chat",
                json={
                    "licenseId": self._session_license_id,
                    "mac": self._mac,
                    "messages": self._chat_messages,
                },
                timeout=90,
            )
            data = r.json() if r.content else {}
            if r.status_code != 200 or not data.get("ok"):
                return {"ok": False, "message": data.get("message") or f"请求失败（HTTP {r.status_code}）"}
            if "tokenBalance" in data:
                self._token_balance = int(data.get("tokenBalance", self._token_balance))
            content = (data.get("content") or "").strip()
            tool_calls = data.get("toolCalls") or []
            if content:
                self._chat_messages.append({"role": "assistant", "content": content})
                self._append_log("assistant", content)
            elif not tool_calls:
                self._append_log("assistant", "(空响应)")
            if tool_calls:
                self._handle_tool_calls(content, tool_calls)
            self._save_active_session()
            return {"ok": True, "reply": content, "status": self.status()}
        except Exception as e:
            safe = _redact_urls_for_base(str(e), self._session_base)
            self._append_log("error", f"对话失败: {safe}")
            return {"ok": False, "message": safe}

    def _handle_tool_calls(self, assistant_content: str, tool_calls: list[dict[str, Any]]) -> None:
        """Execute tool calls returned by the model, then do a follow-up
        POST so the model can see the results."""
        oai_tools: list[dict[str, Any]] = []
        for tc in tool_calls:
            oai_tools.append({
                "id": tc.get("id") or "",
                "type": "function",
                "function": {
                    "name": tc.get("name") or "",
                    "arguments": tc.get("arguments") or "{}",
                },
            })
        asst_msg: dict[str, Any] = {"role": "assistant", "tool_calls": oai_tools}
        if assistant_content:
            asst_msg["content"] = assistant_content
        else:
            asst_msg["content"] = None
        self._chat_messages.append(asst_msg)

        for tc in tool_calls:
            name = tc.get("name") or ""
            args_raw = tc.get("arguments") or "{}"
            tid = tc.get("id") or ""
            try:
                args = json.loads(args_raw)
            except json.JSONDecodeError:
                args = {}

            if name == "ssh_execute":
                host = str(args.get("host", ""))
                user = str(args.get("username", ""))
                port = int(args.get("port", 22) or 22)
                cmd = str(args.get("command", ""))
                pw = str(args.get("password", "") or "")
                if not pw:
                    pw = lv.get_cluster_password(host, port, user) or ""
                self._append_log("info", f"[tool] ssh_execute {user}@{host}:{port} $ {cmd}")
                out = _LEGACY._ssh_execute_impl(
                    host=host, username=user, command=cmd,
                    port=port, password=pw,
                    stream_cb=lambda t: self._append_log("assistant", t.rstrip("\n")),
                    abort_event=threading.Event(),
                )
                self._append_log("assistant", out)
            else:
                out = f"未知工具: {name}"
                self._append_log("warn", out)

            self._chat_messages.append({"role": "tool", "tool_call_id": tid, "content": out})

        try:
            r = requests.post(
                f"{self._session_base}/v1/chat",
                json={
                    "licenseId": self._session_license_id,
                    "mac": self._mac,
                    "messages": self._chat_messages,
                },
                timeout=120,
            )
            data = r.json() if r.content else {}
            if r.status_code == 200 and data.get("ok"):
                follow_content = (data.get("content") or "").strip()
                if "tokenBalance" in data:
                    self._token_balance = int(data.get("tokenBalance", self._token_balance))
                if follow_content:
                    self._chat_messages.append({"role": "assistant", "content": follow_content})
                    self._append_log("assistant", follow_content)
                follow_tools = data.get("toolCalls") or []
                if follow_tools:
                    self._handle_tool_calls(follow_content, follow_tools)
        except Exception as e:
            safe = _redact_urls_for_base(str(e), self._session_base)
            self._append_log("error", f"工具后续对话失败: {safe}")

    def _start_heartbeat(self) -> None:
        self._stop_hb.set()
        if self._hb_thread and self._hb_thread.is_alive():
            self._hb_thread.join(timeout=2)
        self._stop_hb = threading.Event()
        self._hb_thread = threading.Thread(target=self._heartbeat_loop, daemon=True)
        self._hb_thread.start()

    def _heartbeat_loop(self) -> None:
        while not self._stop_hb.wait(30):
            base = self._session_base
            lid = self._session_license_id
            if not base or not lid:
                continue
            try:
                r = requests.post(
                    f"{base}/heartbeat",
                    json={
                        "licenseId": lid,
                        "mac": self._mac,
                        "clientVersion": getattr(_LEGACY, "CLIENT_VERSION", "2.2"),
                    },
                    timeout=20,
                )
                data = r.json() if r.content else {}
                if data.get("ok") and "tokenBalance" in data:
                    self._token_balance = int(data.get("tokenBalance", self._token_balance))
            except Exception:
                continue

    def _export_cluster_row(self, row: dict[str, Any]) -> dict[str, Any]:
        return {
            "rid": int(row.get("_rid", 0)),
            "alias": str(row.get("alias", "")),
            "host": str(row.get("host", "")),
            "port": int(row.get("port", 22) or 22),
            "username": str(row.get("username", "")),
            "enabled": bool(row.get("enabled", True)),
            "online": bool(row.get("online", False)),
            "statusTip": str(row.get("status_tip", "")),
        }

    def _rows_for_ssh_batch(self) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        for row in self._cluster_rows:
            if bool(row.get("enabled", True)) and bool(row.get("online", False)):
                out.append(row)
        return out

    def _auth_pack_for_mcp(self) -> str:
        if not self._session_base or not self._session_license_id:
            return ""
        raw = f"{self._session_base}|{self._session_license_id}"
        return __import__("base64").b64encode(raw.encode("utf-8")).decode("ascii")

    def _probe_cluster_row_async(self, row: dict[str, Any]) -> None:
        def work() -> None:
            host = str(row.get("host", ""))
            port = int(row.get("port", 22) or 22)
            user = str(row.get("username", ""))
            pw = lv.get_cluster_password(host, port, user) or str(row.get("password", "") or "")
            ok, tip, _auth_bad = _LEGACY.cluster_ssh_probe(host, port, user, pw, "zh")
            row["online"] = bool(ok)
            row["status_tip"] = tip

        threading.Thread(target=work, daemon=True).start()

    def _persist_cluster_state(self) -> None:
        lid = (self._session_license_id or "").strip()
        if not lid:
            return
        payload = lv.load_session_state(lid)
        payload["clusterRows"] = [
            {
                "alias": str(r.get("alias", "")),
                "host": str(r.get("host", "")),
                "port": int(r.get("port", 22) or 22),
                "username": str(r.get("username", "")),
                "enabled": bool(r.get("enabled", True)),
                "_server_asset_id": r.get("_server_asset_id"),
            }
            for r in self._cluster_rows
        ]
        lv.save_session_state(lid, payload)

    def _restore_cluster_state(self) -> None:
        lid = (self._session_license_id or "").strip()
        if not lid:
            return
        state = lv.load_session_state(lid)
        raw_rows = state.get("clusterRows") or []
        if not isinstance(raw_rows, list):
            return
        for x in raw_rows:
            if not isinstance(x, dict):
                continue
            host = str(x.get("host", "")).strip()
            if not host:
                continue
            self._cluster_row_id_seq += 1
            row = {
                "_rid": self._cluster_row_id_seq,
                "alias": str(x.get("alias", "node") or "node"),
                "host": host,
                "port": int(x.get("port", 22) or 22),
                "username": str(x.get("username", "root") or "root"),
                "password": "",
                "enabled": bool(x.get("enabled", True)),
                "online": False,
                "status_tip": "待检测",
                "_server_asset_id": x.get("_server_asset_id"),
            }
            self._cluster_rows.append(row)
            self._probe_cluster_row_async(row)

    def _pull_server_assets(self) -> None:
        base = self._session_base
        lid = self._session_license_id
        if not base or not lid:
            return

        def work() -> None:
            ok, items = sa.fetch_assets(base, lid, self._mac)
            if not ok:
                return
            for a in items:
                if not isinstance(a, dict):
                    continue
                host = str(a.get("ip", "")).strip()
                if not host:
                    continue
                try:
                    port = int(a.get("port", 22) or 22)
                except Exception:
                    port = 22
                user = str(a.get("username", "root")).strip() or "root"
                dup = next(
                    (
                        r
                        for r in self._cluster_rows
                        if str(r.get("host")) == host
                        and int(r.get("port", 22) or 22) == port
                        and str(r.get("username")) == user
                    ),
                    None,
                )
                if dup is not None:
                    continue
                self._cluster_row_id_seq += 1
                row = {
                    "_rid": self._cluster_row_id_seq,
                    "alias": str(a.get("alias", "node")).strip() or "node",
                    "host": host,
                    "port": port,
                    "username": user,
                    "password": "",
                    "enabled": True,
                    "online": False,
                    "status_tip": "待检测",
                    "_server_asset_id": a.get("id"),
                }
                self._cluster_rows.append(row)
                self._probe_cluster_row_async(row)
            self._persist_cluster_state()

        threading.Thread(target=work, daemon=True).start()

    def _queue_asset_create(self, row: dict[str, Any]) -> None:
        if not self._session_base or not self._session_license_id:
            return

        def work() -> None:
            new_id = sa.create_asset(
                self._session_base,
                self._session_license_id,
                self._mac,
                str(row.get("alias", "node")),
                str(row.get("host", "")),
                int(row.get("port", 22) or 22),
                str(row.get("username", "")),
            )
            if new_id is not None:
                row["_server_asset_id"] = int(new_id)
                self._persist_cluster_state()

        threading.Thread(target=work, daemon=True).start()

    def _queue_asset_delete(self, row: dict[str, Any]) -> None:
        aid = row.get("_server_asset_id")
        if aid is None or not self._session_base or not self._session_license_id:
            return

        def work() -> None:
            sa.delete_asset(self._session_base, self._session_license_id, self._mac, int(aid))

        threading.Thread(target=work, daemon=True).start()


def _ui_path() -> str:
    base_dir = Path(getattr(__import__("sys"), "_MEIPASS", Path(__file__).resolve().parent))
    return str(base_dir / "webui" / "index.html")


def main() -> None:
    api = WebShellApi()
    window = webview.create_window(
        title="AI-Ops Pro",
        url=_ui_path(),
        width=1360,
        height=860,
        min_size=(1080, 700),
        js_api=api,
        background_color="#070d19",
        frameless=True,
        easy_drag=False,
        shadow=False,
        text_select=True,
    )
    api.set_window(window)
    webview.start(debug=bool(os.environ.get("AIOPS_WEB_DEBUG")), http_server=True)
    try:
        api.logout()
    except Exception:
        pass


if __name__ == "__main__":
    main()
