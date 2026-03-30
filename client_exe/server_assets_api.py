"""控端 /api/assets：与授权码（licenseId）+ MAC 绑定的服务器清单（不含密码）。"""
from __future__ import annotations

from typing import Any

import requests


def fetch_assets(base_url: str, license_id: str, mac: str) -> tuple[bool, list[dict[str, Any]]]:
    try:
        r = requests.post(
            f"{base_url.rstrip('/')}/api/assets/list",
            json={"licenseId": license_id.strip(), "mac": mac.strip()},
            timeout=30,
        )
        if r.status_code != 200:
            return False, []
        data = r.json()
        if not data.get("ok"):
            return False, []
        raw = data.get("assets") or []
        out: list[dict[str, Any]] = []
        for x in raw:
            if isinstance(x, dict):
                out.append(x)
        return True, out
    except Exception:
        return False, []


def create_asset(
    base_url: str,
    license_id: str,
    mac: str,
    alias: str,
    ip: str,
    port: int,
    username: str,
) -> int | None:
    try:
        r = requests.post(
            f"{base_url.rstrip('/')}/api/assets",
            json={
                "licenseId": license_id.strip(),
                "mac": mac.strip(),
                "alias": (alias or "node").strip(),
                "ip": ip.strip(),
                "port": int(port),
                "username": (username or "").strip(),
            },
            timeout=25,
        )
        if r.status_code != 200:
            return None
        data = r.json()
        if not data.get("ok"):
            return None
        asset = data.get("asset") or {}
        i = asset.get("id")
        return int(i) if i is not None else None
    except Exception:
        return None


def delete_asset(base_url: str, license_id: str, mac: str, asset_id: int) -> bool:
    try:
        r = requests.delete(
            f"{base_url.rstrip('/')}/api/assets/{int(asset_id)}",
            params={"licenseId": license_id.strip(), "mac": mac.strip()},
            timeout=20,
        )
        if r.status_code != 200:
            return False
        try:
            data = r.json() if r.content else {}
        except Exception:
            return False
        return bool(data.get("ok"))
    except Exception:
        return False
