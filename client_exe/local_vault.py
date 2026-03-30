"""
B 方案：SSH 密码仅本地 Fernet 加密存储；云端永不保存密码。
心跳周期 touch 密文文件 mtime；退出时拉起 cleaner.py；启动时若超过 3600s 未 touch 则删除。
"""
from __future__ import annotations

import base64
import json
import os
import sqlite3
import sys
import time
import uuid
from pathlib import Path

from cryptography.fernet import Fernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC


def exe_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def aiops_dir() -> Path:
    p = exe_dir() / ".aiops"
    p.mkdir(parents=True, exist_ok=True)
    return p


def credentials_path() -> Path:
    return aiops_dir() / "credentials.enc"


def salt_path() -> Path:
    return aiops_dir() / ".salt"


def _derive_key() -> bytes:
    salt_path().parent.mkdir(parents=True, exist_ok=True)
    if not salt_path().exists():
        salt_path().write_bytes(os.urandom(16))
    salt = salt_path().read_bytes()
    material = str(uuid.getnode()).encode("utf-8")
    kdf = PBKDF2HMAC(algorithm=hashes.SHA256(), length=32, salt=salt, iterations=480_000)
    return base64.urlsafe_b64encode(kdf.derive(material))


def _fernet() -> Fernet:
    return Fernet(_derive_key())


def _state_db_path() -> Path:
    return aiops_dir() / "state.db"


def _state_db_conn() -> sqlite3.Connection:
    p = _state_db_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(p))
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS kv_store (
            k TEXT PRIMARY KEY,
            v BLOB NOT NULL,
            updated_at INTEGER NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS session_state (
            license_id TEXT PRIMARY KEY,
            payload BLOB NOT NULL,
            updated_at INTEGER NOT NULL
        )
        """
    )
    return conn


def _enc_json(obj: dict) -> bytes:
    return _fernet().encrypt(json.dumps(obj, ensure_ascii=False).encode("utf-8"))


def _dec_json(blob: bytes) -> dict:
    raw = _fernet().decrypt(blob)
    val = json.loads(raw.decode("utf-8"))
    return val if isinstance(val, dict) else {}


def get_saved_auth_pack() -> str:
    try:
        with _state_db_conn() as conn:
            row = conn.execute("SELECT v FROM kv_store WHERE k = ?", ("last_auth_pack",)).fetchone()
        if not row:
            return ""
        data = _dec_json(row[0] if isinstance(row[0], (bytes, bytearray)) else bytes(row[0]))
        return str(data.get("value", "")).strip()
    except Exception:
        return ""


def set_saved_auth_pack(packed: str) -> None:
    payload = {"value": (packed or "").strip()}
    token = _enc_json(payload)
    now = int(time.time())
    try:
        with _state_db_conn() as conn:
            conn.execute(
                "INSERT INTO kv_store(k, v, updated_at) VALUES(?,?,?) "
                "ON CONFLICT(k) DO UPDATE SET v=excluded.v, updated_at=excluded.updated_at",
                ("last_auth_pack", token, now),
            )
            conn.commit()
    except Exception:
        pass


def clear_saved_auth_pack() -> None:
    try:
        with _state_db_conn() as conn:
            conn.execute("DELETE FROM kv_store WHERE k = ?", ("last_auth_pack",))
            conn.commit()
    except Exception:
        pass


def load_session_state(license_id: str) -> dict:
    lid = (license_id or "").strip()
    if not lid:
        return {}
    try:
        with _state_db_conn() as conn:
            row = conn.execute("SELECT payload FROM session_state WHERE license_id = ?", (lid,)).fetchone()
        if not row:
            return {}
        return _dec_json(row[0] if isinstance(row[0], (bytes, bytearray)) else bytes(row[0]))
    except Exception:
        return {}


def save_session_state(license_id: str, payload: dict) -> None:
    lid = (license_id or "").strip()
    if not lid:
        return
    token = _enc_json(payload if isinstance(payload, dict) else {})
    now = int(time.time())
    try:
        with _state_db_conn() as conn:
            conn.execute(
                "INSERT INTO session_state(license_id, payload, updated_at) VALUES(?,?,?) "
                "ON CONFLICT(license_id) DO UPDATE SET payload=excluded.payload, updated_at=excluded.updated_at",
                (lid, token, now),
            )
            conn.commit()
    except Exception:
        pass


def load_passwords() -> dict[str, dict]:
    p = credentials_path()
    if not p.is_file():
        return {}
    try:
        raw = _fernet().decrypt(p.read_bytes())
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return {}


def save_passwords(data: dict[str, dict]) -> None:
    p = credentials_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    token = _fernet().encrypt(json.dumps(data).encode("utf-8"))
    p.write_bytes(token)
    touch_credentials_file()


def set_asset_password(asset_id: int, password: str) -> None:
    m = load_passwords()
    m[str(int(asset_id))] = {"password": password}
    save_passwords(m)


def get_asset_password(asset_id: int) -> str | None:
    ent = load_passwords().get(str(int(asset_id)))
    return ent.get("password") if ent else None


def cluster_secret_key(host: str, port: int, username: str) -> str:
    return f"cl:{(host or '').strip()}|{int(port)}|{(username or '').strip()}"


def set_cluster_password(host: str, port: int, username: str, password: str) -> None:
    m = load_passwords()
    m[cluster_secret_key(host, port, username)] = {"password": password}
    save_passwords(m)


def get_cluster_password(host: str, port: int, username: str) -> str | None:
    ent = load_passwords().get(cluster_secret_key(host, port, username))
    return ent.get("password") if ent else None


def touch_credentials_file() -> None:
    p = credentials_path()
    if p.is_file():
        os.utime(p, None)


def expire_if_stale_on_startup() -> None:
    """超过 3600 秒未 touch 的密文视为失效，启动时删除。"""
    p = credentials_path()
    if not p.is_file():
        return
    try:
        if time.time() - p.stat().st_mtime > 3600:
            p.unlink(missing_ok=True)
    except OSError:
        pass


def cleaner_script_path() -> Path | None:
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        bundled = Path(meipass) / "cleaner.py"
        if bundled.is_file():
            return bundled
    c = Path(__file__).resolve().parent / "cleaner.py"
    return c if c.is_file() else None


def spawn_cleaner_detached() -> None:
    """主程序退出时调用：若密文超过 3600s 未更新则由独立进程删除。"""
    import subprocess

    p = credentials_path()
    if not p.is_file():
        return
    script = cleaner_script_path()
    if script and script.is_file():
        args = [sys.executable, str(script), str(p)]
        kwargs: dict = {"close_fds": True}
        if sys.platform == "win32":
            kwargs["creationflags"] = subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP
        try:
            subprocess.Popen(args, **kwargs)
        except OSError:
            pass
    else:
        # 单文件打包未附带 cleaner 时，用内联方式
        try:
            if time.time() - p.stat().st_mtime > 3600:
                p.unlink(missing_ok=True)
        except OSError:
            pass
