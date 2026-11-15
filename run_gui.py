# -*- coding: utf-8 -*-
"""PyInstaller 入口: 窗口版 (纯 GUI, 无控制台)"""
import sys

from qeraser.cli import main_cli

if __name__ == "__main__":
    # 输出流编码容错（窗口模式下 stdout/stderr 可能为 None）
    for _stream in (sys.stdout, sys.stderr):
        if _stream is not None:
            try:
                _stream.reconfigure(errors="replace")
            except Exception:
                pass
    sys.exit(main_cli(["--gui"]))
