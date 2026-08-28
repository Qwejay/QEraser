# -*- coding: utf-8 -*-
import logging
import os
import random
import stat
import string
import sys

IO_CHUNK_SIZE = 4 * 1024 * 1024  # 4MB I/O 缓冲区

SHRED_STANDARDS = {
    "1pass": "[1-Pass] 快速伪随机覆盖 (Pseudorandom)",
    "dod": "[3-Pass] 美军标 DoD 5220.22-M",
    "dod-ece": "[7-Pass] 美军标 DoD 5220.22-M ECE",
    "bsi": "[7-Pass] 德国 BSI / VSITR",
    "gutmann": "[35-Pass] Peter Gutmann 算法",
}
DEFAULT_STANDARD = "dod"


class ShredBufferPool:
    _zero_chunk = None
    _ff_chunk = None
    _rnd_pool = None
    _rnd_pool_size = 16 * 1024 * 1024
    _rnd_offset = 0

    @classmethod
    def get_zero_chunk(cls):
        if cls._zero_chunk is None:
            cls._zero_chunk = b"\x00" * IO_CHUNK_SIZE
        return cls._zero_chunk

    @classmethod
    def get_ff_chunk(cls):
        if cls._ff_chunk is None:
            cls._ff_chunk = b"\xFF" * IO_CHUNK_SIZE
        return cls._ff_chunk

    @classmethod
    def get_pattern_chunk(cls, byte_val: int):
        return bytes([byte_val]) * IO_CHUNK_SIZE

    @classmethod
    def get_random_chunk(cls, size):
        if cls._rnd_pool is None or cls._rnd_offset + size > cls._rnd_pool_size:
            cls._rnd_pool = os.urandom(cls._rnd_pool_size)
            cls._rnd_offset = 0
        chunk = cls._rnd_pool[cls._rnd_offset : cls._rnd_offset + size]
        cls._rnd_offset += size
        return chunk


def safe_clear_readonly(path):
    try:
        if os.path.exists(path):
            if os.path.isdir(path):
                for root, dirs, files in os.walk(path):
                    for f in files:
                        try:
                            os.chmod(os.path.join(root, f), stat.S_IWRITE | stat.S_IREAD)
                        except Exception:
                            pass
                    for d in dirs:
                        try:
                            os.chmod(os.path.join(root, d), stat.S_IWRITE | stat.S_IREAD)
                        except Exception:
                            pass
            os.chmod(path, stat.S_IWRITE | stat.S_IREAD)
            if sys.platform == "win32":
                import ctypes

                ctypes.windll.kernel32.SetFileAttributesW(path, 0x80)
    except Exception as e:
        logging.warning(f"清除只读属性失败 {path}: {e}")


def wipe_ntfs_ads(file_path):
    if sys.platform != "win32":
        return
    try:
        common_streams = [":Zone.Identifier", ":favicon", ":SummaryInformation", ":DocumentSummaryInformation"]
        for st in common_streams:
            stream_path = file_path + st
            if os.path.exists(stream_path):
                try:
                    with open(stream_path, "wb") as f:
                        f.write(b"\x00" * 512)
                        f.truncate(0)
                except Exception:
                    pass
    except Exception:
        pass


def multi_pass_rename(file_path):
    try:
        dir_name = os.path.dirname(file_path)
        curr_path = file_path
        for length in (16, 8, 4, 1):
            rand_name = "".join(random.choices(string.ascii_letters + string.digits, k=length))
            new_path = os.path.join(dir_name, rand_name)
            try:
                os.rename(curr_path, new_path)
                curr_path = new_path
            except Exception:
                break
        return curr_path
    except Exception:
        return file_path


def fast_calc_directory_size(path):
    total = 0
    try:
        with os.scandir(path) as it:
            for entry in it:
                try:
                    if entry.is_file(follow_symlinks=False):
                        total += entry.stat().st_size
                    elif entry.is_dir(follow_symlinks=False):
                        total += fast_calc_directory_size(entry.path)
                except Exception:
                    pass
    except (Exception, RecursionError):
        pass
    return total


def get_passes_plan(standard):
    std = str(standard).lower().strip()
    if std.startswith("[1-pass]") or std in ("1pass", "quick", "fast"):
        return [("RANDOM", None)]
    if std.startswith("[3-pass]") or std in ("dod", "3pass"):
        return [("ZERO", None), ("FF", None), ("RANDOM", None)]
    if (std.startswith("[7-pass]") and "ece" in std) or std in ("dod-ece", "7pass-ece"):
        return [
            ("ZERO", None),
            ("FF", None),
            ("RANDOM", None),
            ("ZERO", None),
            ("FF", None),
            ("RANDOM", None),
            ("ZERO", None),
        ]
    if std.startswith("[7-pass]") or std in ("bsi", "7pass"):
        return [
            ("ZERO", None),
            ("FF", None),
            ("ZERO", None),
            ("FF", None),
            ("ZERO", None),
            ("FF", None),
            ("RANDOM", None),
        ]
    if std.startswith("[35-pass]") or std in ("gutmann", "35pass"):
        plan = [("RANDOM", None)] * 4
        byte_patterns = [
            0x55,
            0xAA,
            0x92,
            0x49,
            0x24,
            0x00,
            0x11,
            0x22,
            0x33,
            0x44,
            0x55,
            0x66,
            0x77,
            0x88,
            0x99,
            0xAA,
            0xBB,
            0xCC,
            0xDD,
            0xEE,
            0xFF,
            0x92,
            0x49,
            0x24,
            0x6D,
            0xB6,
            0xDB,
        ]
        for b in byte_patterns:
            plan.append(("BYTE", ShredBufferPool.get_pattern_chunk(b)))
        plan.extend([("RANDOM", None)] * 4)
        return plan
    return [("ZERO", None), ("FF", None), ("RANDOM", None)]


def shred_single_file(fp, file_size, passes, progress_callback=None, cancel_check=None):
    try:
        safe_clear_readonly(fp)
        wipe_ntfs_ads(fp)

        if file_size > 0:
            with open(fp, "r+b") as f:
                for pass_type, pattern_data in passes:
                    if cancel_check and cancel_check():
                        return False
                    f.seek(0)
                    remaining = file_size
                    while remaining > 0:
                        if cancel_check and cancel_check():
                            return False
                        chunk_sz = min(IO_CHUNK_SIZE, remaining)
                        if pass_type == "ZERO":
                            buf = ShredBufferPool.get_zero_chunk()[:chunk_sz]
                        elif pass_type == "FF":
                            buf = ShredBufferPool.get_ff_chunk()[:chunk_sz]
                        elif pass_type == "BYTE":
                            buf = pattern_data[:chunk_sz]
                        else:
                            buf = ShredBufferPool.get_random_chunk(chunk_sz)

                        f.write(buf)
                        remaining -= chunk_sz
                        if progress_callback:
                            progress_callback(chunk_sz)

                    f.flush()
                    try:
                        os.fsync(f.fileno())
                    except Exception:
                        pass

        try:
            with open(fp, "wb") as f:
                f.truncate(0)
        except Exception:
            pass

        try:
            os.utime(fp, (315532800, 315532800))
        except Exception:
            pass

        curr_fp = multi_pass_rename(fp)
        if os.path.exists(curr_fp):
            os.remove(curr_fp)
        return True
    except Exception as e:
        logging.error(f"覆写失败 {fp}: {e}")
        if os.path.exists(fp):
            try:
                os.remove(fp)
            except Exception:
                pass
        return False


def shred_file(fp, standard="dod", progress_callback=None, cancel_check=None):
    """便捷单文件擦除包装函数"""
    passes = get_passes_plan(standard)
    try:
        f_size = os.path.getsize(fp) if os.path.exists(fp) else 0
    except Exception:
        f_size = 0
    return shred_single_file(fp, f_size, passes, progress_callback=progress_callback, cancel_check=cancel_check)

