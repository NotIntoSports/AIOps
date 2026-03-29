# PyInstaller 单文件打包（勿在源码中写入任何云端 API Key）:
# pyinstaller --onefile --noconsole --name "AI_Ops_Pro_v2.1" --collect-all fastmcp ^
#   --hidden-import runtime_env --hidden-import local_vault --hidden-import cryptography ^
#   --hidden-import ui_i18n --hidden-import playwright.sync_api --add-data "cleaner.py;." AI_Ops_Client_v1.0.py
# Linux/macOS 将 --add-data "cleaner.py:." 分隔符改为冒号
"""
AI-Ops Pro 客户端 Phase 2 — 授权码内嵌 BASE_URL、SQLite 控端对齐、MCP/SSH、心跳自毁。
"""
from __future__ import annotations

import base64
import io
import json
import platform
import queue
import socket
import sys
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor, as_completed
from typing import Any, Tuple

import requests
from PIL import Image, ImageGrab

import local_vault as lv
import runtime_env as ren
import ui_i18n as uil

try:
    import paramiko
except ImportError:
    paramiko = None  # type: ignore

CLIENT_VERSION = "2.1"


def decode_auth_pack(packed: str, locale: str | None = None) -> Tuple[str, str]:
    """Base64(server_url + '|' + license_uuid) -> (base_url, license_id)."""
    loc = locale or "zh"
    raw = base64.b64decode(packed.strip().encode("ascii"), validate=False).decode("utf-8")
    if "|" not in raw:
        raise ValueError(uil.t(loc, "err.decode"))
    url, lid = raw.split("|", 1)
    base = url.strip().rstrip("/")
    license_id = lid.strip()
    if not base or not license_id:
        raise ValueError(uil.t(loc, "err.decode.incomplete"))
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
) -> str:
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
        _stdin, stdout, stderr = client.exec_command(command, get_pty=False)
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
        return f"[ssh exception] {type(e).__name__}: {e}"
    finally:
        try:
            client.close()
        except Exception:
            pass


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

try:
    from fastmcp import FastMCP

    mcp = FastMCP("OpsPro-Agent")

    def _mcp_auth_error(auth_code: str) -> str | None:
        ok, err = _validate_mcp_auth_code(auth_code)
        return None if ok else (err or "授权无效")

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
        bad = _mcp_auth_error(auth_code)
        if bad:
            return f"[auth] {bad}"
        return _ssh_execute_impl(host, username, command, port, password)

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

    @mcp.tool()
    def exec_ssh_batch(auth_code: str, command: str) -> str:
        """Concurrent SSH on hosts selected in the client UI cluster list (ThreadPoolExecutor)."""
        bad = _mcp_auth_error(auth_code)
        if bad:
            return f"[auth] {bad}"
        app = _MCP_APP_INSTANCE
        if app is None:
            return "[exec_ssh_batch] 客户端 GUI 未运行，无法读取集群列表"
        rows = list(getattr(app, "_mcp_cluster_selection_cache", []) or [])
        if not rows:
            return "[exec_ssh_batch] 未选中任何集群节点，请在主界面「集群 SSH」列表中多选主机"
        cmd = (command or "").strip()
        if not cmd:
            return "[exec_ssh_batch] command 为空"

        def run_one(row: dict[str, Any]) -> str:
            alias = str(row.get("alias", ""))
            host = str(row.get("host", ""))
            user = str(row.get("username", ""))
            port = int(row.get("port", 22) or 22)
            pw = str(row.get("password", "") or "")
            out = _ssh_execute_impl(host, user, cmd, port, pw)
            return f"=== {alias} ({host}:{port}) {user} ===\n{out}"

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

except Exception:  # pragma: no cover
    mcp = None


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
        self._token_balance: int = 0
        self._chat_busy = threading.Lock()
        self._runtime_manifest: dict[str, Any] | None = None
        self._pf_win: Any = None
        self._pf_log: Any = None
        self._pf_bar: Any = None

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

        top = ttk.Frame(main)
        top.pack(fill=tk.X, pady=(0, 6))
        self._lbl_auth_pack = ttk.Label(top)
        self._lbl_auth_pack.pack(side=tk.LEFT)
        ttk.Entry(top, textvariable=self.auth_pack_var, width=64).pack(side=tk.LEFT, padx=6, fill=tk.X, expand=True)
        self._btn_login = ttk.Button(top, command=self._on_login)
        self._btn_login.pack(side=tk.LEFT, padx=4)
        self.url_hint = ttk.Label(top, foreground="#666")
        self.url_hint.pack(side=tk.LEFT, padx=8)

        body = ttk.Frame(main)
        body.pack(fill=tk.BOTH, expand=True)

        self._lf_preview = ttk.LabelFrame(body, padding=4)
        self._lf_preview.pack(side=tk.LEFT, fill=tk.BOTH, expand=False, padx=(0, 6))
        self.preview_label = tk.Label(self._lf_preview, width=48, height=22, bg="#1e1e1e", fg="#ccc")
        self.preview_label.pack()
        self._preview_photo: Any = None
        btns = ttk.Frame(self._lf_preview)
        btns.pack(fill=tk.X, pady=6)
        self._btn_capture = ttk.Button(btns, command=self._capture_screen)
        self._btn_capture.pack(side=tk.LEFT, padx=2)
        self._btn_analyze = ttk.Button(btns, command=self._send_vision)
        self._btn_analyze.pack(side=tk.LEFT, padx=2)

        self._lf_log = ttk.LabelFrame(body, padding=4)
        self._lf_log.pack(side=tk.LEFT, fill=tk.BOTH, expand=True)
        self.log = scrolledtext.ScrolledText(self._lf_log, height=22, wrap=tk.WORD, font=("Consolas", 10))
        self.log.pack(fill=tk.BOTH, expand=True)
        self.log.tag_configure("red", foreground="#c62828")
        self.log.tag_configure("normal", foreground="#1a1a1a")

        chat_row = ttk.Frame(main)
        chat_row.pack(fill=tk.X, pady=6)
        self.chat_var = tk.StringVar()
        ttk.Entry(chat_row, textvariable=self.chat_var).pack(side=tk.LEFT, fill=tk.X, expand=True, padx=(0, 6))
        self._btn_send = ttk.Button(chat_row, command=self._on_send_chat)
        self._btn_send.pack(side=tk.LEFT)

        self.cluster_alias_var = tk.StringVar(value="node")
        self.cluster_host_var = tk.StringVar(value="")
        self.cluster_port_var = tk.StringVar(value="22")
        self.cluster_user_var = tk.StringVar(value="root")
        self.cluster_pass_var = tk.StringVar(value="")
        self._cluster_rows: list[dict[str, Any]] = []
        self._mcp_cluster_selection_cache: list[dict[str, Any]] = []

        self._lf_cluster = ttk.LabelFrame(main, padding=4)
        self._lf_cluster.pack(fill=tk.X, pady=4)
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
        self._btn_cluster_remove = ttk.Button(cr, command=self._on_cluster_remove)
        self._btn_cluster_remove.pack(side=tk.LEFT, padx=2)
        self.cluster_listbox = tk.Listbox(self._lf_cluster, height=5, selectmode=tk.EXTENDED, exportselection=False)
        self.cluster_listbox.pack(fill=tk.BOTH, expand=True, pady=4)
        self.cluster_listbox.bind("<<ListboxSelect>>", lambda _e: self._refresh_cluster_mcp_cache())

        bottom = ttk.Frame(main)
        bottom.pack(fill=tk.X)
        self.token_label = ttk.Label(bottom)
        self.token_label.pack(side=tk.LEFT)

        self.root.bind_all("<Control-v>", self._on_paste)
        self.root.protocol("WM_DELETE_WINDOW", self._on_close)
        global _MCP_APP_INSTANCE
        _MCP_APP_INSTANCE = self
        self._apply_i18n()
        self._poll_ui()

    def _tr(self, key: str, **kwargs: Any) -> str:
        return uil.t(self._ui_locale, key, **kwargs)

    def _on_lang_select(self, _evt: Any = None) -> None:
        self._ui_locale = uil.locale_from_combo_label(self._lang_combo.get())
        uil.save_ui_locale(self._ui_locale)
        self._apply_i18n()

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
        if not getattr(self, "_preview_photo", None):
            self.preview_label.configure(text=self._tr("preview.empty"))
        self._btn_capture.configure(text=self._tr("preview.capture"))
        self._btn_analyze.configure(text=self._tr("preview.analyze"))
        self._lf_log.configure(text=self._tr("log.title"))
        self._btn_send.configure(text=self._tr("chat.send"))
        self._lf_cluster.configure(text=self._tr("cluster.title"))
        self._lbl_cluster_alias.configure(text=self._tr("cluster.alias"))
        self._lbl_cluster_host.configure(text=self._tr("cluster.host"))
        self._lbl_cluster_port.configure(text=self._tr("cluster.port"))
        self._lbl_cluster_user.configure(text=self._tr("cluster.user"))
        self._lbl_cluster_pass.configure(text=self._tr("cluster.password"))
        self._btn_cluster_add.configure(text=self._tr("cluster.add"))
        self._btn_cluster_remove.configure(text=self._tr("cluster.remove"))
        if self.logged_in and self._session_base:
            self.url_hint.configure(text=self._tr("auth.connected", url=self._session_base))
        self._refresh_token_label()

    def _refresh_cluster_mcp_cache(self) -> None:
        sel = self.cluster_listbox.curselection()
        self._mcp_cluster_selection_cache = [
            self._cluster_rows[i] for i in sel if 0 <= i < len(self._cluster_rows)
        ]

    def _on_cluster_add(self) -> None:
        alias = self.cluster_alias_var.get().strip() or "node"
        host = self.cluster_host_var.get().strip()
        if not host:
            self._messagebox.showwarning(self._tr("cluster.warn.title"), self._tr("cluster.warn.host"))
            return
        try:
            port = max(1, min(65535, int((self.cluster_port_var.get() or "22").strip())))
        except ValueError:
            self._messagebox.showwarning(self._tr("cluster.warn.title"), self._tr("cluster.warn.port"))
            return
        user = (self.cluster_user_var.get() or "root").strip() or "root"
        pw = self.cluster_pass_var.get()
        row: dict[str, Any] = {
            "alias": alias,
            "host": host,
            "port": port,
            "username": user,
            "password": pw,
        }
        self._cluster_rows.append(row)
        self.cluster_listbox.insert(self._tk.END, f"{alias} | {host}:{port} | {user}")
        self._refresh_cluster_mcp_cache()

    def _on_cluster_remove(self) -> None:
        sel = list(self.cluster_listbox.curselection())
        if not sel:
            return
        for i in reversed(sel):
            self.cluster_listbox.delete(i)
            del self._cluster_rows[i]
        self._refresh_cluster_mcp_cache()

    def _append_log(self, text: str, force_red: bool = False) -> None:
        tag = "red" if force_red or self._is_stderr_line(text) else "normal"
        self.log.insert(self._tk.END, text + "\n", (tag,))
        self.log.see(self._tk.END)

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
                self._uiq.put(("log", uil.t(loc, "log.screen_ok")))
            except Exception as e:
                self._uiq.put(("log", uil.t(loc, "log.screen_fail", err=e)))

        threading.Thread(target=work, daemon=True).start()

    def _on_paste(self, event: Any) -> None:
        try:
            im = ImageGrab.grabclipboard()
        except Exception:
            return
        if isinstance(im, Image.Image):
            self._set_preview(im)
            self._append_log(self._tr("log.pasted"))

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
            self._messagebox.showwarning(self._tr("msg.login.title"), self._tr("msg.need_auth_pack"))
            return
        try:
            base, license_id = decode_auth_pack(packed, self._ui_locale)
        except Exception as e:
            self._messagebox.showerror(self._tr("msg.auth_parse_title"), self._tr("msg.auth_parse", err=e))
            return

        self._open_preflight_window()

        def work() -> None:
            def log_fn(s: str) -> None:
                self._uiq.put(("preflight_log", s))

            def prog_fn(done: int, total: int) -> None:
                self._uiq.put(("preflight_progress", done, total))

            ok, title, details, manifest = ren.run_preflight(base, log_fn, prog_fn)
            if not ok:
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
                                "min_v": data.get("serverMinClientVersion"),
                            },
                        )
                    )
                else:
                    msg = data.get("message", r.text or "失败")
                    self._uiq.put(("auth_fail_after_preflight", msg))
            except Exception as e:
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
            except Exception:
                pass
            if self._stop_hb.wait(30):
                break

    def _on_send_chat(self) -> None:
        if not self.logged_in:
            self._messagebox.showwarning(self._tr("msg.send.title"), self._tr("msg.need_login"))
            return
        text = self.chat_var.get().strip()
        if not text:
            return
        self.chat_var.set("")
        self._append_log("> " + text)

        base = self._session_base
        lid = self._session_license_id
        if not base or not lid:
            self._messagebox.showwarning(self._tr("msg.send.title"), self._tr("msg.invalid_session"))
            return

        def work() -> None:
            if not self._chat_busy.acquire(blocking=False):
                self._uiq.put(("log", uil.t(self._ui_locale, "msg.chat_busy"), True))
                return
            try:
                self._run_chat_tool_loop(text, base, lid)
            finally:
                self._chat_busy.release()

        threading.Thread(target=work, daemon=True).start()

    def _run_chat_tool_loop(self, user_text: str, base: str, license_id: str) -> None:
        self.chat_messages.append({"role": "user", "content": user_text})
        max_rounds = 8
        for _ in range(max_rounds):
            try:
                r = requests.post(
                    f"{base}/v1/chat",
                    json={
                        "licenseId": license_id,
                        "mac": self.mac,
                        "messages": self.chat_messages,
                    },
                    timeout=120,
                )
            except Exception as e:
                self._uiq.put(("log", uil.t(self._ui_locale, "net.err", err=e), True))
                return
            if r.status_code == 403:
                self._uiq.put(("die", "对话 403"))
                return
            try:
                data = r.json()
            except Exception:
                self._uiq.put(("log", r.text[:500], True))
                return
            if not data.get("ok"):
                msg = data.get("message", "chat 失败")
                if msg in ("revoked", "quota_exhausted"):
                    self._uiq.put(("die", msg))
                else:
                    self._uiq.put(("log", msg, True))
                return
            if "tokenBalance" in data:
                self._uiq.put(("tokens", int(data["tokenBalance"])))
            content = (data.get("content") or "").strip()
            tool_calls = data.get("toolCalls") or []
            if content:
                self._uiq.put(("log", content))
            if not tool_calls:
                if content:
                    self.chat_messages.append({"role": "assistant", "content": content})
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
                tid = tc.get("id") or ""
                name = tc.get("name") or ""
                args_raw = tc.get("arguments") or "{}"
                try:
                    args = json.loads(args_raw)
                except json.JSONDecodeError:
                    args = {}
                if name == "ssh_execute":
                    out = _ssh_execute_impl(
                        str(args.get("host", "")),
                        str(args.get("username", "")),
                        str(args.get("command", "")),
                        int(args.get("port", 22) or 22),
                        str(args.get("password", "") or ""),
                    )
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
                        lambda s: self._uiq.put(("log", s)),
                        lambda d, tt: self._uiq.put(("preflight_progress", d, tt)),
                    )
                else:
                    out = f"unknown tool: {name}"
                self._uiq.put(("log", f"[tool {name}] {out}"))
                self.chat_messages.append({"role": "tool", "tool_call_id": tid, "content": out})

    def _send_vision(self) -> None:
        if not self.logged_in:
            self._messagebox.showwarning(self._tr("msg.analyze.title"), self._tr("msg.need_login"))
            return
        if not getattr(self, "_current_pil", None):
            self._messagebox.showinfo(self._tr("msg.analyze.title"), self._tr("msg.need_image"))
            return
        pil_copy = self._current_pil.copy()
        base = self._session_base
        lid = self._session_license_id
        if not base or not lid:
            self._messagebox.showwarning(self._tr("msg.analyze.title"), self._tr("msg.need_login"))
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
                        self._uiq.put(("log", msg, True))
                    return
                if "tokenBalance" in data:
                    self._uiq.put(("tokens", int(data["tokenBalance"])))
                self._uiq.put(("log", data.get("content", "")))
            except Exception as e:
                self._uiq.put(("log", uil.t(self._ui_locale, "vision.err", err=e), True))

        threading.Thread(target=work, daemon=True).start()

    def _lock_ui(self, reason: str) -> None:
        self.logged_in = False
        self._session_base = ""
        self._session_license_id = ""
        self._stop_hb.set()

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
        self._messagebox.showerror(self._tr("lock.title"), reason)

    def _force_exit(self, reason: str) -> None:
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
                    red = len(rest) > 1 and rest[1]
                    self._append_log(str(text), force_red=bool(red))
                elif kind == "preview":
                    self._set_preview(rest[0])
                elif kind == "tokens":
                    self._token_balance = int(rest[0])
                    self._refresh_token_label()
                elif kind == "lock":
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
                    self._messagebox.showerror(title, body + self._tr("preflight.fail.footer"))
                elif kind == "runtime_manifest":
                    self._runtime_manifest = rest[0] if rest else {}
                elif kind == "auth_fail_after_preflight":
                    self._close_preflight_window()
                    self._messagebox.showerror(self._tr("msg.auth_fail_title"), str(rest[0]) if rest else "")
                elif kind == "auth_ok":
                    self._close_preflight_window()
                    d = rest[0]
                    self._session_base = str(d.get("base", ""))
                    self._session_license_id = str(d.get("licenseId", ""))
                    self.logged_in = True
                    self._token_balance = int(d.get("balance", 0))
                    self._refresh_token_label()
                    self.url_hint.configure(text=self._tr("auth.connected", url=self._session_base))
                    self._append_log(self._tr("log.login_ok"))
                    min_v = d.get("min_v")
                    if min_v and compare_semver(CLIENT_VERSION, str(min_v)) < 0:
                        self._lock_ui(self._tr("msg.need_new_exe"))
                    else:
                        self._start_heartbeat()
        except queue.Empty:
            pass
        self.root.after(120, self._poll_ui)

    def _on_close(self) -> None:
        global _MCP_APP_INSTANCE
        if _MCP_APP_INSTANCE is self:
            _MCP_APP_INSTANCE = None
        self._stop_hb.set()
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
    import os

    if os.environ.get("AIOPS_MCP_STDIO") == "1":
        if mcp is None:
            sys.stderr.write("FastMCP 不可用，无法以 MCP 模式启动。\n")
            sys.exit(1)
        mcp.run()
    else:
        try:
            lv.expire_if_stale_on_startup()
        except Exception:
            pass
        app = AiOpsClientApp()
        app.run()
