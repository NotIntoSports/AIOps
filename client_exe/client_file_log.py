"""
客户端落盘日志：便于分发后根据文件排查（不含授权包原文或密码）。
目录与 local_vault.aiops_dir() 一致，通常为可执行文件旁 /.aiops/logs/
环境变量 AIOPS_CLIENT_LOG_DEBUG=1 时记录 DEBUG 级别。
"""
from __future__ import annotations

import logging
import logging.handlers
import os
import sys
import threading
from pathlib import Path

import local_vault as lv

_LOGGER_NAME = "aiops.client"
_setup_done: bool = False


def log_file_path() -> Path:
    """当前写入的日志文件路径（轮转时会产生 client.log.1 …）。"""
    d = lv.aiops_dir() / "logs"
    d.mkdir(parents=True, exist_ok=True)
    return d / "client.log"


def get_logger() -> logging.Logger:
    return logging.getLogger(_LOGGER_NAME)


def setup_client_logging(version: str) -> Path:
    """配置按体积轮转的文件日志、主线程与（若支持）工作线程未捕获异常。返回主日志路径。"""
    global _setup_done
    path = log_file_path()
    log = logging.getLogger(_LOGGER_NAME)
    if _setup_done:
        return path
    _setup_done = True

    debug = os.environ.get("AIOPS_CLIENT_LOG_DEBUG", "").strip().lower() in ("1", "true", "yes", "on")
    log.setLevel(logging.DEBUG if debug else logging.INFO)
    log.propagate = False
    log.handlers.clear()

    handler = logging.handlers.RotatingFileHandler(
        str(path),
        maxBytes=2_000_000,
        backupCount=5,
        encoding="utf-8",
    )
    handler.setLevel(logging.DEBUG)
    handler.setFormatter(
        logging.Formatter(
            "%(asctime)s | %(levelname)-5s | %(threadName)s | %(message)s",
            datefmt="%Y-%m-%d %H:%M:%S",
        )
    )
    log.addHandler(handler)

    orig_excepthook = sys.excepthook

    def excepthook(tp: type, val: BaseException, tb: object) -> None:
        try:
            log.error("Uncaught exception (main thread)", exc_info=(tp, val, tb))
        except Exception:
            pass
        orig_excepthook(tp, val, tb)

    sys.excepthook = excepthook

    if hasattr(threading, "excepthook"):
        prev_thread = threading.excepthook

        def thread_excepthook(args: threading.ExceptHookArgs) -> None:
            try:
                log.error(
                    "Uncaught exception (thread %r)",
                    args.thread.name,
                    exc_info=(args.exc_type, args.exc_value, args.exc_traceback),
                )
            except Exception:
                pass
            try:
                prev_thread(args)
            except Exception:
                pass

        threading.excepthook = thread_excepthook

    log.info(
        "AI-Ops client start version=%s python=%s platform=%s frozen=%s file=%s",
        version,
        sys.version.split()[0],
        sys.platform,
        bool(getattr(sys, "frozen", False)),
        path,
    )
    return path
