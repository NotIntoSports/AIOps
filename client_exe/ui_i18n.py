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
        "preview.title": "截图预览",
        "preview.empty": "(无图片)",
        "preview.capture": "隐藏截图",
        "preview.analyze": "分析图片",
        "log.title": "运维日志",
        "chat.send": "发送对话",
        "cluster.title": "集群 SSH（MCP exec_ssh_batch 对下方多选主机并发执行）",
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
        "preflight.title": "环境预检",
        "preflight.msg": "正在检查系统 DLL、网络与 .runtime 组件…",
        "preflight.fail.footer": "\n\n请按提示手动修复后重试。程序不会自动退出。",
        "log.pasted": "已从剪贴板粘贴图片。",
        "log.screen_ok": "已截取屏幕（后台）。",
        "log.screen_fail": "截图失败: {err}",
        "log.login_ok": "登录成功。",
        "lock.title": "已锁定",
        "die.msg": "[AI-Ops] 进程终止: {reason}",
        "net.err": "网络错误: {err}",
        "vision.err": "Vision 异常: {err}",
        "err.decode": "授权码格式无效（缺少分隔符）",
        "err.decode.incomplete": "授权码内容不完整",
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
        "preview.title": "Screenshot",
        "preview.empty": "(no image)",
        "preview.capture": "Capture screen",
        "preview.analyze": "Analyze image",
        "log.title": "Ops log",
        "chat.send": "Send",
        "cluster.title": "Cluster SSH (MCP exec_ssh_batch uses multi-select below)",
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
        "preflight.title": "Preflight",
        "preflight.msg": "Checking DLLs, network, and .runtime bundles…",
        "preflight.fail.footer": "\n\nFix the issues and retry. The app will not exit by itself.",
        "log.pasted": "Pasted image from clipboard.",
        "log.screen_ok": "Screen captured (background).",
        "log.screen_fail": "Capture failed: {err}",
        "log.login_ok": "Logged in.",
        "lock.title": "Locked",
        "die.msg": "[AI-Ops] Process exit: {reason}",
        "net.err": "Network error: {err}",
        "vision.err": "Vision error: {err}",
        "err.decode": "Invalid auth pack (missing delimiter)",
        "err.decode.incomplete": "Incomplete auth pack",
        "msg.auth_fail_title": "Login failed",
        "msg.preflight_fail": "Preflight failed",
        "msg.need_new_exe": "Please download the latest EXE",
        "auth.connected": "Connected: {url}",
        "vision.prompt": "Describe the screen from an IT/Ops perspective and possible issues.",
    },
}
