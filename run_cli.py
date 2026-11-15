# -*- coding: utf-8 -*-
"""PyInstaller 入口: 控制台版 (CLI + --gui)"""
import sys

from qeraser.cli import main_cli

if __name__ == "__main__":
    # 打包后输出流使用系统区域编码(如 GBK)，emoji 等字符会导致
    # UnicodeEncodeError 崩溃，改为无法编码时替换而不是报错
    for _stream in (sys.stdout, sys.stderr):
        if _stream is not None:
            try:
                _stream.reconfigure(errors="replace")
            except Exception:
                pass
    sys.exit(main_cli())
