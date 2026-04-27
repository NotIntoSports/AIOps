from __future__ import annotations

import base64
from urllib.parse import urlparse

import ui_i18n as uil


def decode_auth_pack(packed: str, locale: str | None = None) -> tuple[str, str]:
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
