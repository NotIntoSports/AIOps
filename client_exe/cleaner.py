#!/usr/bin/env python3
"""独立清理进程：若凭据文件 mtime 距今超过 3600 秒则物理删除。"""
from __future__ import annotations

import os
import sys
import time


def main() -> None:
    if len(sys.argv) < 2:
        return
    path = sys.argv[1]
    if os.path.isfile(path):
        try:
            if time.time() - os.path.getmtime(path) > 3600:
                os.remove(path)
        except OSError:
            pass


if __name__ == "__main__":
    main()
