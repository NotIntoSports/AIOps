from __future__ import annotations

import json
from typing import Any


def estimate_v1_chat_json_size(messages: list[dict[str, Any]], license_id: str, mac: str) -> int:
    try:
        payload = {"licenseId": license_id, "mac": mac, "messages": messages}
        return len(json.dumps(payload, ensure_ascii=False).encode("utf-8"))
    except Exception:
        return 10**9


def deep_copy_json(obj: Any) -> Any:
    try:
        return json.loads(json.dumps(obj, ensure_ascii=False))
    except Exception:
        return obj


def strip_historical_images_for_api(messages: list[dict[str, Any]]) -> None:
    """Keep only the latest user image payload; replace older image parts with text placeholders."""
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


def shorten_oldest_large_tool(messages: list[dict[str, Any]], max_len: int) -> bool:
    for m in messages:
        if m.get("role") != "tool":
            continue
        c = m.get("content")
        if not isinstance(c, str) or len(c) <= max_len:
            continue
        head = max_len // 2
        tail = max_len - head
        m["content"] = c[:head] + f"\n…[truncated {len(c) - max_len} chars from tool output]…\n" + c[-tail:]
        return True
    return False


def shorten_old_text_messages(messages: list[dict[str, Any]], keep_last: int, cap: int) -> bool:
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


def drop_oldest_turn_after_system(messages: list[dict[str, Any]]) -> bool:
    """Drop the oldest turn after the leading 2 system messages."""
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


def drop_oldest_chat_turn(messages: list[dict[str, Any]]) -> bool:
    """Drop the oldest chat turn in plain chat history (without prepended system entries)."""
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


def message_payload_utf8_bytes(m: dict[str, Any]) -> int:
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
    """Rough estimate: utf8-bytes / 2.5 ~= tokens."""
    total_b = 0
    for m in messages:
        if isinstance(m, dict):
            total_b += message_payload_utf8_bytes(m)
    return max(1, int(total_b / 2.5))


def select_recent_messages_by_token_budget(
    messages: list[dict[str, Any]],
    budget_tokens: int,
    keep_last: int = 12,
) -> tuple[list[dict[str, Any]], int]:
    """Keep a recent message window under token budget. Returns (messages, dropped_count)."""
    if not messages:
        return [], 0
    budget = max(1, int(budget_tokens))
    n = len(messages)
    picked_rev: list[dict[str, Any]] = []
    used = 0
    for i in range(n - 1, -1, -1):
        m = messages[i]
        mt = max(1, int(message_payload_utf8_bytes(m) / 2.5))
        must_keep = i >= max(0, n - max(1, keep_last))
        if must_keep or (used + mt <= budget):
            picked_rev.append(m)
            used += mt
        else:
            break
    picked = list(reversed(picked_rev))
    while picked and picked[0].get("role") == "tool":
        picked.pop(0)
    dropped = max(0, n - len(picked))
    return picked, dropped
