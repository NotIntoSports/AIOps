"""
本地 .runtime 运维组件：预检、流式下载、MD5 校验、按需解压与执行。
无云端 API Key；仅通过 HTTPS 拉取控端 /api/sys/* 资源。
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import zipfile
from pathlib import Path
from typing import Any, Callable, Optional

import requests

LogFn = Callable[[str], None]
ProgressFn = Callable[[int, int], None]


def _reject_manifest_if_html(text: str, base_url: str) -> None:
    t = text.lstrip()
    if not (t[:9].lower().startswith("<!doctype") or t[:5].lower() == "<html"):
        return
    m = re.search(r"<title[^>]*>\s*([^<]{0,240})", text, re.I | re.S)
    title = m.group(1).strip().replace("\n", " ") if m else ""
    hint = f"（页面标题含: {title!r}）" if title else ""
    raise ValueError(
        "控端返回了 HTML 而不是 JSON，说明请求没有进到 AI-Ops 管理端的 /api/sys/manifest。"
        f"{hint} 请检查：① 内网穿透/Nginx 是否把「整路径」转发到 Spring（例如不只是首页）；"
        f"② 浏览器打开 {base_url.rstrip('/')}/api/sys/manifest 必须能看到 JSON。"
    )


def exe_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def runtime_root() -> Path:
    p = exe_dir() / ".runtime"
    p.mkdir(parents=True, exist_ok=True)
    cache = p / "_cache"
    cache.mkdir(parents=True, exist_ok=True)
    return p


def check_windows_core_dlls() -> list[str]:
    """检查常见 Windows 系统 DLL 是否存在。"""
    issues: list[str] = []
    if sys.platform != "win32":
        return []
    root = os.environ.get("SYSTEMROOT", r"C:\Windows")
    for dll in ("kernel32.dll", "ntdll.dll", "user32.dll"):
        fp = os.path.join(root, "System32", dll)
        if not os.path.isfile(fp):
            issues.append(f"系统 DLL 缺失或不可访问: {dll}（期望路径 {fp}）")
    return issues


def check_network_reachable(base_url: str, timeout: float = 12.0) -> Optional[str]:
    try:
        r = requests.get(f"{base_url.rstrip('/')}/api/sys/manifest", timeout=timeout)
        if r.status_code != 200:
            return f"无法拉取 manifest（HTTP {r.status_code}），请检查控端地址与防火墙。"
        body = (r.text or "").strip()
        if not body:
            return (
                "manifest 响应体为空（HTTP 200）：多为反向代理/内网穿透未把请求转到 AI-Ops 管理端，"
                "或命中了错误的上游服务。请用浏览器打开 "
                f"{base_url.rstrip('/')}/api/sys/manifest 确认能看到 JSON。"
            )
        try:
            _reject_manifest_if_html(body, base_url)
        except ValueError as e:
            return str(e)
    except requests.RequestException as e:
        return f"网络不可达或 TLS 失败: {e}"
    return None


def fetch_manifest(base_url: str) -> dict[str, Any]:
    r = requests.get(f"{base_url.rstrip('/')}/api/sys/manifest", timeout=30)
    r.raise_for_status()
    text = (r.text or "").strip()
    if not text:
        raise ValueError(
            "manifest 响应体为空（HTTP 200）：请检查内网穿透/反代是否完整转发到管理端，"
            "并确认管理端已启动；浏览器访问同一 URL 应返回 JSON（即使无组件也至少有 version/artifacts）。"
        )
    _reject_manifest_if_html(text, base_url)
    try:
        out = json.loads(text)
    except json.JSONDecodeError as e:
        head = text[:160].replace("\n", " ")
        raise ValueError(f"manifest 不是合法 JSON（{e}），响应开头: {head!r}") from e
    if not isinstance(out, dict):
        raise ValueError("manifest 顶层必须是 JSON 对象")
    return out


def _md5_file(path: Path) -> str:
    h = hashlib.md5()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(256 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def download_streaming(
    url: str,
    dest: Path,
    expected_md5: Optional[str],
    progress: Optional[ProgressFn],
) -> tuple[bool, str]:
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_suffix(dest.suffix + ".part")
    try:
        with requests.get(url, stream=True, timeout=120) as r:
            if r.status_code != 200:
                return False, f"下载失败 HTTP {r.status_code}"
            total = int(r.headers.get("Content-Length") or 0)
            h = hashlib.md5()
            done = 0
            with open(tmp, "wb") as f:
                for chunk in r.iter_content(chunk_size=256 * 1024):
                    if not chunk:
                        continue
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    if progress and total > 0:
                        progress(done, total)
            if total and done != total:
                return False, f"下载不完整: {done}/{total}"
        digest = h.hexdigest()
        if expected_md5 and expected_md5.strip() and digest.lower() != expected_md5.strip().lower():
            tmp.unlink(missing_ok=True)
            return False, f"MD5 不匹配（期望 {expected_md5}，实际 {digest}）"
        tmp.replace(dest)
        return True, ""
    except Exception as e:
        tmp.unlink(missing_ok=True)
        return False, str(e)


def extract_zip(zip_path: Path, target_dir: Path) -> None:
    target_dir.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(zip_path, "r") as z:
        z.extractall(target_dir)


def artifact_dir(artifact_id: str) -> Path:
    return runtime_root() / artifact_id


def marker_path(artifact_id: str) -> Path:
    return artifact_dir(artifact_id) / ".runtime_ok"


def is_artifact_ready(artifact_id: str, expected_md5: Optional[str]) -> bool:
    mp = marker_path(artifact_id)
    if not mp.is_file():
        return False
    try:
        got = mp.read_text(encoding="utf-8").strip()
        if expected_md5 and expected_md5.strip():
            return got.lower() == expected_md5.strip().lower()
        return bool(got)
    except OSError:
        return False


def ensure_artifact(
    base_url: str,
    art: dict[str, Any],
    log: LogFn,
    progress: ProgressFn,
) -> tuple[bool, str]:
    aid = str(art.get("id", "")).strip()
    if not aid:
        return False, "manifest 中缺少 id"
    expected_md5 = (art.get("md5") or "").strip() or None
    if is_artifact_ready(aid, expected_md5):
        log(f"组件已就绪: {aid}")
        return True, ""

    log(f"拉取组件: {aid} …")
    url = f"{base_url.rstrip('/')}/api/sys/download/{aid}"
    dest_zip = runtime_root() / "_cache" / f"{aid}.zip"
    ok, err = download_streaming(url, dest_zip, expected_md5, progress)
    if not ok:
        return False, err

    tdir = artifact_dir(aid)
    if tdir.exists():
        shutil.rmtree(tdir, ignore_errors=True)
    tdir.mkdir(parents=True, exist_ok=True)
    try:
        extract_zip(dest_zip, tdir)
    except Exception as e:
        return False, f"解压失败: {e}"

    digest = expected_md5 or _md5_file(dest_zip)
    marker_path(aid).write_text(digest, encoding="utf-8")
    log(f"组件安装完成: {aid}")
    return True, ""


def run_preflight(
    base_url: str,
    log: LogFn,
    progress: ProgressFn,
) -> tuple[bool, str, list[str], Optional[dict[str, Any]]]:
    """
    返回 (成功, 简短标题, 详细行列表, manifest 或 None)。
    失败时不抛异常，供 UI 弹窗。
    """
    details: list[str] = []
    log("=== 环境预检开始 ===")
    if sys.platform != "win32":
        log("非 Windows：已跳过 Windows 系统 DLL 检查。")
    dll_issues = check_windows_core_dlls()
    for x in dll_issues:
        log(x)
        if "缺失" in x or "不可访问" in x:
            details.append(x)

    net_err = check_network_reachable(base_url)
    if net_err:
        log(net_err)
        return False, "网络或控端不可用", [net_err, "请检查授权码解析出的服务器是否可达、公司代理与防火墙。"], None

    try:
        manifest = fetch_manifest(base_url)
    except Exception as e:
        msg = f"读取 manifest 失败: {e}"
        log(msg)
        return False, "无法读取运维组件清单", [msg], None

    arts = manifest.get("artifacts") or []
    log(f"manifest 版本: {manifest.get('version', '?')}，组件数: {len(arts)}")

    for art in arts:
        if not art.get("required"):
            continue
        ok, err = ensure_artifact(base_url, art, log, progress)
        if not ok:
            aid = art.get("id", "?")
            lines = [
                f"组件 [{aid}] 自动修复失败: {err}",
                "手动修复: 在控端服务器 `runtime-repo` 目录放置对应 zip，并核对 manifest.json 中的 md5 与 fileName。",
                f"或将 zip 放到本机: {runtime_root() / '_cache'} 后联系管理员更新清单。",
            ]
            return False, f"组件下载/校验失败: {aid}", lines, None

    log("=== 环境预检通过 ===")
    return True, "", [], manifest


def ensure_artifact_on_demand(
    base_url: str,
    artifact_id: str,
    manifest: dict[str, Any],
    log: LogFn,
    progress: ProgressFn,
) -> tuple[bool, str]:
    """对话热加载：按 manifest 元数据拉取单个组件。"""
    for art in manifest.get("artifacts") or []:
        if str(art.get("id")) == artifact_id:
            return ensure_artifact(base_url, art, log, progress)
    return False, f"manifest 中未找到组件: {artifact_id}"


def runtime_exec_local(
    artifact_id: str,
    command_line: str,
    base_url: str,
    manifest: dict[str, Any],
    log: LogFn,
    progress: ProgressFn,
) -> str:
    """在 .runtime/<id>/ 目录下执行命令（Windows: cmd /c）。"""
    aid = artifact_id.strip()
    if not aid:
        return "[runtime] empty artifact_id"

    ready = is_artifact_ready(aid, None)
    if not ready:
        ok, err = ensure_artifact_on_demand(base_url, aid, manifest, log, progress)
        if not ok:
            return f"[runtime] 按需下载失败: {err}"

    cwd = artifact_dir(aid)
    if not cwd.is_dir():
        return f"[runtime] 目录不存在: {cwd}"

    if sys.platform == "win32":
        cmd = ["cmd.exe", "/c", command_line]
    else:
        cmd = ["sh", "-c", command_line]
    try:
        p = subprocess.run(
            cmd,
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=600,
            encoding="utf-8",
            errors="replace",
        )
        out = []
        if p.stdout:
            out.append("stdout:\n" + p.stdout.strip())
        if p.stderr:
            out.append("stderr:\n" + p.stderr.strip())
        out.append(f"exit_code: {p.returncode}")
        return "\n\n".join(out) if out else "(no output)"
    except subprocess.TimeoutExpired:
        return "[runtime] command timeout"
    except Exception as e:
        return f"[runtime] exec error: {e}"
