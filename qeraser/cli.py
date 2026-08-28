# -*- coding: utf-8 -*-
import argparse
import os
import sys

from qeraser.core import (
    DEFAULT_STANDARD,
    SHRED_STANDARDS,
    get_passes_plan,
    multi_pass_rename,
    safe_clear_readonly,
    shred_single_file,
)


def print_progress(filename, pct):
    if len(filename) > 25:
        filename = filename[:22] + "..."
    bar_len = 30
    filled = int(bar_len * pct // 100)
    bar = "=" * filled + "-" * (bar_len - filled)
    sys.stdout.write(f"\r\033[K[\033[31m{bar}\033[0m] {pct:>3}% | 正在覆写: {filename}")
    sys.stdout.flush()


def collect_all_targets(paths):
    all_files = []
    all_dirs = []
    for p in paths:
        abs_p = os.path.abspath(p)
        if not os.path.exists(abs_p):
            print(f"⚠️  警告: 目标不存在，已跳过: {p}")
            continue
        if os.path.isfile(abs_p):
            all_files.append(abs_p)
        elif os.path.isdir(abs_p):
            for root, dirs, files in os.walk(abs_p, topdown=False):
                for f in files:
                    all_files.append(os.path.join(root, f))
                for d in dirs:
                    all_dirs.append(os.path.join(root, d))
            all_dirs.append(abs_p)
    return all_files, all_dirs


def main_cli(args=None):
    parser = argparse.ArgumentParser(prog="qeraser", description="QEraser - 基于工业级标准的终端数据深度粉碎工具")
    parser.add_argument("paths", nargs="*", help="需要粉碎的文件或目录路径")
    parser.add_argument(
        "-s",
        "--standard",
        choices=["1pass", "dod", "dod-ece", "bsi", "gutmann"],
        default=DEFAULT_STANDARD,
        help="覆写擦除算法标准 (默认: dod / 美军标 3-Pass)",
    )
    parser.add_argument("-y", "--yes", action="store_true", help="跳过二次确认，直接执行物理粉碎")
    parser.add_argument("--gui", action="store_true", help="启动图形界面 / 桌面悬浮窗模式")

    parsed = parser.parse_args(args)

    if parsed.gui or not parsed.paths:
        try:
            from qeraser.gui import main_gui

            return main_gui(initial_files=parsed.paths)
        except ImportError as e:
            print(f"❌ 无法启动 GUI 界面: 缺失图形库依赖 ({e})")
            print("💡 提示: 您可以在终端直接运行 `qeraser <文件路径>` 进行命令行粉碎。")
            return 1

    files, dirs = collect_all_targets(parsed.paths)
    if not files and not dirs:
        print("❌ 未找到有效的文件或文件夹。")
        return 1

    print("\n🚨 【QEraser 安全警告】")
    print(f"  • 待粉碎文件数: {len(files)} 个")
    print(f"  • 待清理目录数: {len(dirs)} 个")
    print(f"  • 选定擦除算法: {SHRED_STANDARDS.get(parsed.standard, parsed.standard)}")
    print("  • 操作不可逆: 数据将被底层物理覆写，任何恢复软件均无法找回！\n")

    if not parsed.yes:
        confirm = input("❓ 确认彻底销毁上述所有文件吗？(输入 yes 确认 / 回车取消): ").strip().lower()
        if confirm != "yes":
            print("🚫 操作已主动取消。")
            return 0

    print("🚀 开始执行数据擦除...")
    success_count = 0
    fail_count = 0
    passes_plan = get_passes_plan(parsed.standard)

    for fp in files:
        try:
            f_size = os.path.getsize(fp)
        except Exception:
            f_size = 0
        total_work = max(1, f_size * len(passes_plan))
        written = 0

        def on_prog(chunk_sz):
            nonlocal written
            written += chunk_sz
            pct = min(99, int((written / total_work) * 100))
            print_progress(os.path.basename(fp), pct)

        if shred_single_file(fp, f_size, passes_plan, progress_callback=on_prog):
            success_count += 1
        else:
            fail_count += 1

    for dp in dirs:
        safe_clear_readonly(dp)
        try:
            dp_renamed = multi_pass_rename(dp)
            if os.path.exists(dp_renamed):
                os.rmdir(dp_renamed)
        except Exception:
            pass

    sys.stdout.write("\r\033[K")
    print(f"✅ 任务完成: 成功销毁 {success_count} 个文件" + (f"，失败 {fail_count} 个" if fail_count else "。"))
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main_cli())