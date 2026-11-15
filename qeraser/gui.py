# -*- coding: utf-8 -*-
from collections import defaultdict
from datetime import datetime
import logging
import math
import os
import random
import sys
import time
import traceback

from PySide6.QtCore import QPoint, QPointF, QRectF, QSettings, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QCursor, QFont, QIcon, QPainter, QPainterPath, QPen, QPolygonF, QRadialGradient
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFileDialog,
    QFileIconProvider,
    QFrame,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListView,
    QMainWindow,
    QMenu,
    QMessageBox,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QStackedLayout,
    QStyle,
    QSystemTrayIcon,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from qeraser.core import (
    DEFAULT_STANDARD,
    SHRED_STANDARDS,
    fast_calc_directory_size,
    get_passes_plan,
    multi_pass_rename,
    safe_clear_readonly,
    shred_single_file,
)

APP_NAME = "QEraser"
APP_VERSION = "1.0.0"

COLOR_BG_DARK = "#121214"
COLOR_CARD_DARK = "#1A1A1E"
COLOR_BORDER_DARK = "#2C2C35"
COLOR_TEXT_PRIMARY = "#F3F3F5"
COLOR_TEXT_SECONDARY = "#8E8E9F"
COLOR_ACCENT = "#E53935"
COLOR_ACCENT_HOVER = "#D32F2F"
COLOR_ACCENT_PRESSED = "#C62828"
COLOR_SUCCESS = "#43A047"

MODE_IMMEDIATE = "immediate"
MODE_SHAKE = "shake"

GUI_SHRED_STANDARDS = list(SHRED_STANDARDS.values())
GUI_DEFAULT_STANDARD = SHRED_STANDARDS[DEFAULT_STANDARD]


def setup_logging():
    try:
        if getattr(sys, "frozen", False):
            # 打包(PyInstaller)模式下包目录不可写，日志改存到用户目录
            base_dir = os.environ.get("APPDATA") or os.path.expanduser("~")
            log_dir = os.path.join(base_dir, "QEraser", "logs")
        else:
            log_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "logs")
        os.makedirs(log_dir, exist_ok=True)
        log_file = os.path.join(log_dir, f"QEraser_{datetime.now().strftime('%Y%m%d')}.log")
        handlers = [logging.FileHandler(log_file, encoding="utf-8")]
        if sys.stdout is not None or sys.stderr is not None:
            handlers.append(logging.StreamHandler())
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s - %(levelname)s - %(message)s",
            handlers=handlers,
        )
    except Exception:
        pass


def log_exc(e):
    logging.error(f"异常: {e}\n{traceback.format_exc()}")


def format_size(size):
    if size < 0:
        return "未知"
    for unit in ["B", "KB", "MB", "GB", "TB"]:
        if size < 1024.0:
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{size:.1f} PB"


def truncate_middle(text, max_length=50):
    if len(text) <= max_length:
        return text
    part = (max_length - 3) // 2
    return text[:part] + "..." + text[-part:]


def get_resource_path(rel):
    if hasattr(sys, "_MEIPASS"):
        return os.path.join(sys._MEIPASS, rel)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), rel)


def get_current_executable_command():
    if getattr(sys, "frozen", False):
        return f'"{os.path.abspath(sys.executable)}"'
    else:
        return f'"{os.path.abspath(sys.executable)}" "{os.path.abspath(sys.argv[0])}"'


def set_windows_autostart(enable=True):
    if sys.platform != "win32":
        return
    try:
        import winreg

        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Run", 0, winreg.KEY_SET_VALUE
        )
        if enable:
            cmd = get_current_executable_command()
            winreg.SetValueEx(key, "QEraser", 0, winreg.REG_SZ, cmd)
        else:
            try:
                winreg.DeleteValue(key, "QEraser")
            except FileNotFoundError:
                pass
        winreg.CloseKey(key)
    except Exception as e:
        logging.error(f"自启动配置失败: {e}")


def set_windows_context_menu(enable=True):
    if sys.platform != "win32":
        return
    try:
        import winreg

        targets = [r"Software\Classes\*\shell\QEraser", r"Software\Classes\Directory\shell\QEraser"]
        cmd = f'{get_current_executable_command()} "%1"'
        ico_path = get_resource_path("icon.ico")

        for target in targets:
            if enable:
                key = winreg.CreateKey(winreg.HKEY_CURRENT_USER, target)
                winreg.SetValueEx(key, "", 0, winreg.REG_SZ, "使用 QEraser 擦除")
                if os.path.exists(ico_path):
                    winreg.SetValueEx(key, "Icon", 0, winreg.REG_SZ, ico_path)
                cmd_key = winreg.CreateKey(key, "command")
                winreg.SetValueEx(cmd_key, "", 0, winreg.REG_SZ, cmd)
                winreg.CloseKey(cmd_key)
                winreg.CloseKey(key)
            else:
                try:
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, target + r"\command")
                    winreg.DeleteKey(winreg.HKEY_CURRENT_USER, target)
                except Exception:
                    pass
    except Exception as e:
        logging.error(f"右键菜单配置失败: {e}")


class FileScanWorker(QThread):
    item_scanned = Signal(str, int)
    scan_finished = Signal()

    def __init__(self, paths):
        super().__init__()
        self.paths = paths

    def run(self):
        for path in self.paths:
            if not os.path.exists(path):
                continue
            total_size = 0
            try:
                if os.path.isfile(path):
                    total_size = os.path.getsize(path)
                else:
                    total_size = fast_calc_directory_size(path)
            except Exception:
                total_size = -1
            self.item_scanned.emit(path, total_size)
        self.scan_finished.emit()


class EraseThread(QThread):
    progress = Signal(str, int)
    file_done = Signal(str)
    file_failed = Signal(str, str)
    status = Signal(str)
    finished_all = Signal(int, int)

    def __init__(self, paths, standard, parent=None):
        super().__init__(parent)
        self.paths = list(paths)
        self.standard = standard
        self._is_running = True
        self._last_progress_emit = 0.0

    def stop(self):
        self._is_running = False

    def run(self):
        success_count = 0
        fail_count = 0
        try:
            grouped_files = defaultdict(list)
            display_order = []

            for p in self.paths:
                if not os.path.exists(p):
                    self.file_failed.emit(p, "目标不存在")
                    fail_count += 1
                    continue

                safe_clear_readonly(p)
                display_order.append(p)
                if os.path.isfile(p):
                    grouped_files[p].append(p)
                else:
                    self._collect_all_files(p, grouped_files[p])

            file_sizes = {}
            for disp in display_order:
                for fp in grouped_files[disp]:
                    try:
                        sz = os.path.getsize(fp)
                        file_sizes[fp] = sz
                    except Exception:
                        file_sizes[fp] = 0

            passes_plan = get_passes_plan(self.standard)
            total_passes = len(passes_plan)

            for disp in display_order:
                if not self._is_running:
                    break

                self.status.emit(f"正在擦除: {truncate_middle(os.path.basename(disp), 32)}")
                item_success = True
                disp_total_work = max(1, sum(file_sizes.get(fp, 0) for fp in grouped_files[disp]) * total_passes)
                disp_written = 0

                for fp in grouped_files[disp]:
                    if not self._is_running:
                        item_success = False
                        break

                    f_size = file_sizes.get(fp, 0)

                    def on_chunk(chunk_sz):
                        nonlocal disp_written
                        disp_written += chunk_sz
                        now = time.time()
                        if now - self._last_progress_emit > 0.033:
                            pct = min(99, int((disp_written / disp_total_work) * 100))
                            self.progress.emit(disp, pct)
                            self._last_progress_emit = now

                    if not shred_single_file(
                        fp, f_size, passes_plan, progress_callback=on_chunk, cancel_check=lambda: not self._is_running
                    ):
                        item_success = False

                if os.path.isdir(disp):
                    self._safe_rmtree(disp)

                if item_success and not os.path.exists(disp):
                    success_count += 1
                    self.file_done.emit(disp)
                else:
                    fail_count += 1
                    self.file_failed.emit(disp, "擦除未完成")

            self.finished_all.emit(success_count, fail_count)
        except Exception as e:
            log_exc(e)
            self.finished_all.emit(success_count, fail_count + 1)

    def _collect_all_files(self, dir_path, collector):
        try:
            with os.scandir(dir_path) as it:
                for entry in it:
                    safe_clear_readonly(entry.path)
                    if entry.is_file(follow_symlinks=False):
                        collector.append(entry.path)
                    elif entry.is_dir(follow_symlinks=False):
                        self._collect_all_files(entry.path, collector)
        except Exception as e:
            logging.error(f"检索子目录异常 {dir_path}: {e}")

    def _safe_rmtree(self, path):
        if not os.path.exists(path):
            return
        for root, dirs, files in os.walk(path, topdown=False):
            for f in files:
                fp = os.path.join(root, f)
                safe_clear_readonly(fp)
                try:
                    os.remove(fp)
                except Exception:
                    pass
            for d in dirs:
                dp = os.path.join(root, d)
                safe_clear_readonly(dp)
                dp = multi_pass_rename(dp)
                try:
                    os.rmdir(dp)
                except Exception:
                    pass
        try:
            path = multi_pass_rename(path)
            if os.path.exists(path):
                os.rmdir(path)
        except Exception as e:
            logging.error(f"移除根目录失败 {path}: {e}")


class FloatingActionBubble(QWidget):
    confirm_clicked = Signal()
    cancel_clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setFixedSize(228, 98)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(6, 6, 6, 6)
        layout.setSpacing(0)

        container = QFrame(self)
        container.setStyleSheet(f"""
            QFrame {{
                background-color: #1E1E26;
                border: 1.8px solid {COLOR_ACCENT};
                border-radius: 12px;
            }}
        """)
        c_layout = QVBoxLayout(container)
        c_layout.setContentsMargins(10, 8, 10, 8)
        c_layout.setSpacing(6)

        self.info_label = QLabel("就绪: 0 个目标")
        self.info_label.setAlignment(Qt.AlignCenter)
        self.info_label.setStyleSheet("color: #FFFFFF; font-size: 11px; font-weight: bold; border: none;")
        c_layout.addWidget(self.info_label)

        btn_box = QHBoxLayout()
        btn_box.setSpacing(8)

        self.btn_cancel = QPushButton("撤销")
        self.btn_cancel.setCursor(Qt.PointingHandCursor)
        self.btn_cancel.setStyleSheet("""
            QPushButton {
                background-color: #2C2C35;
                color: #B0B0C0;
                border: 1px solid #3E3E4A;
                border-radius: 6px;
                font-size: 11px;
                padding: 4px;
            }
            QPushButton:hover { background-color: #3E3E4A; color: #FFFFFF; }
        """)
        self.btn_cancel.clicked.connect(self.cancel_clicked)
        btn_box.addWidget(self.btn_cancel)

        self.btn_shred = QPushButton("执行")
        self.btn_shred.setCursor(Qt.PointingHandCursor)
        self.btn_shred.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: #FFFFFF;
                border: none;
                border-radius: 6px;
                font-size: 11px;
                font-weight: bold;
                padding: 4px;
            }}
            QPushButton:hover {{ background-color: {COLOR_ACCENT_HOVER}; }}
            QPushButton:pressed {{ background-color: {COLOR_ACCENT_PRESSED}; }}
        """)
        self.btn_shred.clicked.connect(self.confirm_clicked)
        btn_box.addWidget(self.btn_shred)

        c_layout.addLayout(btn_box)
        layout.addWidget(container)

    def update_info(self, count):
        self.info_label.setText(f"已暂存: {count} 个目标")


class DropArea(QFrame):
    files_dropped = Signal(list)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setAcceptDrops(True)
        self.setFrameStyle(QFrame.NoFrame)
        self.setCursor(Qt.PointingHandCursor)
        self.setStyleSheet(f"""
            QFrame {{
                background-color: {COLOR_CARD_DARK};
                border: 2px dashed {COLOR_BORDER_DARK};
                border-radius: 12px;
            }}
            QFrame:hover {{
                background-color: #211A22;
                border: 2px dashed {COLOR_ACCENT};
            }}
        """)
        self.init_ui()

    def init_ui(self):
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(5)

        self.icon_label = QLabel("+")
        self.icon_label.setAlignment(Qt.AlignCenter)
        self.icon_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.icon_label.setStyleSheet(
            f"background: transparent; color: {COLOR_ACCENT}; font-size: 56px; border: none; font-weight: 300;"
        )
        layout.addWidget(self.icon_label)

        self.label = QLabel("拖拽文件/目录至此，或点击浏览添加")
        self.label.setAlignment(Qt.AlignCenter)
        self.label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.label.setStyleSheet(
            f"background: transparent; color: {COLOR_TEXT_PRIMARY}; font-size: 14px; font-weight: bold; border: none;"
        )
        layout.addWidget(self.label)

        self.sub_label = QLabel("警告: 数据将被底层覆写，操作不可逆")
        self.sub_label.setAlignment(Qt.AlignCenter)
        self.sub_label.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.sub_label.setStyleSheet("background: transparent; color: #E53935; font-size: 11px; border: none;")
        layout.addWidget(self.sub_label)

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
            self.setStyleSheet(f"QFrame {{ background-color: #2D1E22; border: 2px dashed {COLOR_ACCENT}; border-radius: 12px; }}")

    def dragLeaveEvent(self, event):
        self.setStyleSheet(f"""
            QFrame {{ background-color: {COLOR_CARD_DARK}; border: 2px dashed {COLOR_BORDER_DARK}; border-radius: 12px; }}
            QFrame:hover {{ background-color: #211A22; border: 2px dashed {COLOR_ACCENT}; }}
        """)

    def dropEvent(self, event):
        self.setStyleSheet(f"""
            QFrame {{ background-color: {COLOR_CARD_DARK}; border: 2px dashed {COLOR_BORDER_DARK}; border-radius: 12px; }}
            QFrame:hover {{ background-color: #211A22; border: 2px dashed {COLOR_ACCENT}; }}
        """)
        files = [url.toLocalFile() for url in event.mimeData().urls() if os.path.exists(url.toLocalFile())]
        if files:
            self.files_dropped.emit(files)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            dialog = QFileDialog(self)
            dialog.setWindowTitle("选择需要擦除的目标")
            dialog.setFileMode(QFileDialog.ExistingFiles)
            if dialog.exec():
                files = [p for p in dialog.selectedFiles() if os.path.exists(p)]
                if files:
                    self.files_dropped.emit(files)

    def show_ready(self, count):
        self.icon_label.setText("!")
        self.label.setText(f"就绪: {count} 个目标待处理")
        self.sub_label.setText("可继续添加，或点击下方开始擦除")

    def show_success(self, count):
        self.icon_label.setText("OK")
        self.icon_label.setStyleSheet(
            f"background: transparent; color: {COLOR_SUCCESS}; font-size: 42px; border: none; font-weight: bold;"
        )
        self.label.setText(f"完成: 已安全擦除 {count} 个项目")
        self.sub_label.setText("底层数据已彻底销毁")
        QTimer.singleShot(4000, self.reset)

    def reset(self):
        self.icon_label.setText("+")
        self.icon_label.setStyleSheet(
            f"background: transparent; color: {COLOR_ACCENT}; font-size: 56px; border: none; font-weight: 300;"
        )
        self.label.setText("拖拽文件/目录至此，或点击浏览添加")
        self.sub_label.setText("警告: 数据将被底层覆写，操作不可逆")


class FloatingIcon(QWidget):
    files_dropped = Signal(list)
    files_staged = Signal(list)
    clear_staged = Signal()
    show_main_requested = Signal()
    settings_requested = Signal()
    quit_requested = Signal()

    WIDTH = 176
    HEIGHT = 206

    def __init__(self, qsettings):
        super().__init__(None, Qt.FramelessWindowHint | Qt.Tool | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAcceptDrops(True)
        self.setFixedSize(self.WIDTH, self.HEIGHT)
        self.setCursor(Qt.PointingHandCursor)
        self.setMouseTracking(True)

        self._drag_pos = None
        self._last_pos = self.pos()
        self.qsettings = qsettings

        self.state = "idle"
        self.confirm_files = []
        self.progress = 0
        self.snap_edge = "none"

        self.peeking_hold_timer = 0
        self.peek_progress = 0.0
        self.head_tilt = 0.0
        self.target_tilt = 0.0

        self.body_squash = 1.0
        self.body_stretch = 1.0
        self.eye_pop_scale = 1.0

        self.flip_rotation = 0.0
        self.swallow_lump_y = -999.0
        self.frenzy_paw_angle = 0.0
        self.jaw_drop_y = 0.0
        self.paw_l_y = 0.0
        self.paw_r_y = 0.0
        self.paw_tread_phase = 0.0
        self.is_reach_out = False

        self.petting_energy = 0.0
        self.is_purring = False

        self.time_ticker = 0
        self.idle_counter = 0
        self.sleep_mode = False
        self.snore_bubble_size = 0.0
        self.breath_val = 0.0
        self.tail_phase = 0.0

        self.look_x = 0.0
        self.look_y = 0.0
        self.blink_ratio = 1.0
        self.blink_target = 1.0
        self.mouth_open = 0.0

        self.jump_y = 0.0
        self.jump_vy = 0.0
        self.jump_pending = False
        self.particles = []

        self.icon_style = self.qsettings.value("floating_icon_style", "cat")
        if not self.qsettings.value("show_floating_icon", True, type=bool):
            self.icon_style = "none"

        self.bubble = FloatingActionBubble(self)
        self.bubble.confirm_clicked.connect(self._do_confirm)
        self.bubble.cancel_clicked.connect(self._do_cancel_confirm)

        self.reset_timer = QTimer(self)
        self.reset_timer.setSingleShot(True)
        self.reset_timer.timeout.connect(self._reset_to_idle)

        self._restore_position()
        self._update_tooltip()

        self.anim_timer = QTimer(self)
        self.anim_timer.timeout.connect(self._update_cartoon_physics)
        self.anim_timer.start(20)

    def _get_available_screen(self):
        screen_obj = QApplication.primaryScreen()
        return screen_obj.availableGeometry() if screen_obj else QRectF(0, 0, 1920, 1080)

    def _restore_position(self):
        screen = self._get_available_screen()
        try:
            x = self.qsettings.value("floating_pos_x", None)
            y = self.qsettings.value("floating_pos_y", None)
            if x is not None and y is not None:
                xi = max(screen.left(), min(int(x), screen.right() - self.width()))
                yi = max(screen.top(), min(int(y), screen.bottom() - self.height()))
                self.move(int(xi), int(yi))
                self._last_pos = self.pos()
                return
        except Exception:
            pass
        self.move(int(screen.right() - self.width() - 40), int(screen.bottom() - self.height() - 80))
        self._last_pos = self.pos()

    def _save_position(self):
        self.qsettings.setValue("floating_pos_x", self.x())
        self.qsettings.setValue("floating_pos_y", self.y())

    def _update_tooltip(self):
        if self.confirm_files:
            self.setToolTip(f"已暂存 {len(self.confirm_files)} 个目标\n请在面板中确认执行或撤销")
        elif self.state == "shred_frenzy":
            self.setToolTip(f"正在覆写... [{self.progress}%]")
        else:
            self.setToolTip("QEraser 桌面悬浮窗\n拖拽添加文件 | 边缘自动吸附")

    def _reposition_bubble(self):
        if not self.bubble.isVisible():
            return

        bw = self.bubble.width()
        bh = self.bubble.height()
        margin = 10

        cat_center = self.mapToGlobal(QPoint(self.width() // 2, self.height() // 2))
        screen_obj = QApplication.screenAt(cat_center) or QApplication.primaryScreen()
        screen = screen_obj.availableGeometry() if screen_obj else QRectF(0, 0, 1920, 1080)

        if self.snap_edge == "left":
            target_x = self.x() + self.width() - 15
            target_y = self.y() + (self.height() - bh) // 2 - 10
        elif self.snap_edge == "right":
            target_x = self.x() - bw + 15
            target_y = self.y() + (self.height() - bh) // 2 - 10
        elif self.snap_edge == "top":
            target_x = self.x() + (self.width() - bw) // 2
            target_y = self.y() + self.height() - 15
        else:
            target_x = self.x() + (self.width() - bw) // 2
            target_y = self.y() + 20 - bh
            if target_y < screen.top() + margin:
                target_y = self.y() + self.height() - 10

        bx = max(screen.left() + margin, min(target_x, screen.right() - bw - margin))
        by = max(screen.top() + margin, min(target_y, screen.bottom() - bh - margin))

        self.bubble.move(int(bx), int(by))

    def _emit_particles(self, p_type="confetti"):
        count = 1 if p_type in ("heart", "steam", "star", "fish") else random.randint(5, 9)
        for _ in range(count):
            angle = random.uniform(-math.pi / 3, math.pi / 3)
            speed = random.uniform(3.0, 6.5)
            direction = random.choice([-1, 1])
            vx = direction * speed * math.cos(angle)
            vy = -speed * math.sin(angle) - random.uniform(1.2, 3.2)

            if p_type == "heart":
                color = random.choice([QColor("#FF4081"), QColor("#FF80AB")])
                vy = -1.5
            elif p_type == "steam":
                color = QColor(255, 255, 255, 180)
                vy = -2.2
                vx = random.uniform(-0.6, 0.6)
            elif p_type in ("star", "fish"):
                color = QColor("#FFD54F")
                vy = -2.5
            else:
                color = random.choice(
                    [QColor("#FF5252"), QColor("#448AFF"), QColor("#FFD740"), QColor("#69F0AE"), QColor("#FFFFFF")]
                )

            self.particles.append(
                {
                    "x": (self.look_x * 0.8) + (direction * 8.0),
                    "y": -25.0 if p_type in ("steam", "star") else 5.0,
                    "vx": vx,
                    "vy": vy,
                    "rotation": random.uniform(0, 360),
                    "v_rot": random.uniform(-15, 15),
                    "size": random.uniform(5.0, 9.0) if p_type != "steam" else 12.0,
                    "life": 1.0,
                    "type": p_type,
                    "color": color,
                }
            )

    def _update_cartoon_physics(self):
        self.time_ticker += 1
        curr_pos = self.pos()
        self._last_pos = curr_pos

        screen = self._get_available_screen()
        snap_threshold = 55

        target_stretch = 1.0
        target_squash = 1.0
        target_eye = 1.0

        if self._drag_pos is not None:
            self.state = "drag"
            self.idle_counter = 0
            self.sleep_mode = False
            self.snap_edge = "none"
            self.peeking_hold_timer = 0

            target_stretch = 1.25
            target_squash = 0.85
            target_eye = 1.2
            self._reposition_bubble()
        else:
            if self.jump_vy != 0 or self.jump_y < 0:
                target_stretch = 1.15
                target_squash = 0.85
            elif self.state == "shred_frenzy":
                target_stretch = 1.05
                target_squash = 0.95
                target_eye = 1.1
            elif self.state == "gulp_lump":
                target_stretch = 0.9
                target_squash = 1.15

            dist_left = curr_pos.x() - screen.left()
            dist_right = screen.right() - (curr_pos.x() + self.width())
            dist_top = curr_pos.y() - screen.top()

            if dist_left < snap_threshold:
                self.snap_edge = "left"
            elif dist_right < snap_threshold:
                self.snap_edge = "right"
            elif dist_top < snap_threshold:
                self.snap_edge = "top"
            else:
                self.snap_edge = "none"

        self.body_stretch += (target_stretch - self.body_stretch) * 0.15
        self.body_squash += (target_squash - self.body_squash) * 0.15
        self.eye_pop_scale += (target_eye - self.eye_pop_scale) * 0.15

        if self.snap_edge != "none" and self._drag_pos is None:
            cursor_pos = QCursor.pos()
            if self.snap_edge == "left":
                dist_to_door = max(0, cursor_pos.x() - screen.left())
            elif self.snap_edge == "right":
                dist_to_door = max(0, screen.right() - cursor_pos.x())
            else:
                dist_to_door = max(0, cursor_pos.y() - screen.top())

            is_cursor_near = (dist_to_door < 280) or self.underMouse() or (self.state in ("drag_hover", "confirming"))
            if is_cursor_near:
                self.peeking_hold_timer = 160
            elif self.peeking_hold_timer > 0:
                self.peeking_hold_timer -= 1

            is_expanded = self.peeking_hold_timer > 0
            target_peek = max(0.4, 1.0 - (dist_to_door / 300.0)) if is_expanded else 0.0
            self.peek_progress += (target_peek - self.peek_progress) * 0.18

            if self.snap_edge == "left":
                visible_w = 46 + 96 * self.peek_progress
                target_x = screen.left() - self.width() + visible_w
                target_y = curr_pos.y()
            elif self.snap_edge == "right":
                visible_w = 46 + 96 * self.peek_progress
                target_x = screen.right() - visible_w
                target_y = curr_pos.y()
            else:
                visible_h = 46 + 90 * self.peek_progress
                target_y = screen.top() - self.height() + visible_h
                target_x = curr_pos.x()

            if abs(target_x - curr_pos.x()) > 0.5 or abs(target_y - curr_pos.y()) > 0.5:
                nx = curr_pos.x() + (target_x - curr_pos.x()) * 0.25
                ny = curr_pos.y() + (target_y - curr_pos.y()) * 0.25
                self.move(int(nx), int(ny))
                self._last_pos = self.pos()

        if self.bubble.isVisible():
            self._reposition_bubble()

        if self.petting_energy > 0:
            self.petting_energy -= 0.015
            if self.petting_energy <= 0:
                self.is_purring = False
                if self.state == "purr":
                    self.state = "idle"

        if (
            self._drag_pos is None
            and self.state not in ("shred_frenzy", "confirming", "purr", "drag_hover", "gulp_lump", "victory_flip")
            and not self.is_purring
        ):
            self.idle_counter += 1
            if self.idle_counter > 380:
                self.sleep_mode = True
                self.state = "sleep_bubble"
                self.snore_bubble_size = abs(math.sin(self.time_ticker * 0.05)) * 14.0
                if self.time_ticker % 60 == 0:
                    self._emit_particles("steam")
            else:
                self.sleep_mode = False
                if self.state == "sleep_bubble":
                    self.state = "idle"
        else:
            if self.state != "sleep_bubble":
                self.idle_counter = 0

        if self.swallow_lump_y > -900:
            self.swallow_lump_y += 2.8
            if self.swallow_lump_y > 22.0:
                self.swallow_lump_y = -999.0
                self._emit_particles("confetti")

        if self.state == "victory_flip":
            self.flip_rotation += 22.5
            if self.flip_rotation >= 360.0:
                self.flip_rotation = 0.0
                self.state = "idle"

        if self.jump_y < 0 or self.jump_vy != 0:
            self.jump_y += self.jump_vy
            self.jump_vy += 1.3
            if self.jump_y >= 0:
                self.jump_y = 0
                self.jump_vy = 0

        self.breath_val = math.sin(self.time_ticker * 0.05) * 2.8
        self.tail_phase += 0.28 if self.state == "shred_frenzy" else 0.06

        if self.state != "sleep_bubble" and not self.is_purring:
            cursor_pos = QCursor.pos()
            cat_center = self.mapToGlobal(QPoint(self.width() // 2, self.height() - 50))
            mx = cursor_pos.x() - cat_center.x()
            my = cursor_pos.y() - cat_center.y()
            dist = math.hypot(mx, my)
            if dist > 8.0:
                target_look_x = (mx / dist) * min(6.0, dist * 0.04)
                target_look_y = (my / dist) * min(5.0, dist * 0.04)
                self.target_tilt = (mx / dist) * min(10.0, dist * 0.03)
            else:
                target_look_x, target_look_y, self.target_tilt = 0.0, 0.0, 0.0
        else:
            target_look_x, target_look_y, self.target_tilt = 0.0, 2.0, 0.0

        self.look_x += (target_look_x - self.look_x) * 0.18
        self.look_y += (target_look_y - self.look_y) * 0.18
        self.head_tilt += (self.target_tilt - self.head_tilt) * 0.15

        if self.state not in ("sleep_bubble", "purr", "drag_hover", "shred_frenzy") and self.time_ticker % 160 == 0:
            self.blink_target = 0.0
            QTimer.singleShot(100, lambda: setattr(self, "blink_target", 1.0))
        elif self.state in ("sleep_bubble", "purr"):
            self.blink_target = 0.0
        elif self.state in ("drag_hover", "shred_frenzy"):
            self.blink_target = 1.0
        self.blink_ratio += (self.blink_target - self.blink_ratio) * 0.38

        if self.state == "shred_frenzy":
            self.frenzy_paw_angle += 38.0
            self.jaw_drop_y += (15.0 - self.jaw_drop_y) * 0.4
            if self.time_ticker % 8 == 0:
                self._emit_particles("confetti")
                self._emit_particles("steam")
        elif self.state == "drag_hover":
            self.jaw_drop_y += (14.0 - self.jaw_drop_y) * 0.25
        else:
            self.jaw_drop_y += (0.0 - self.jaw_drop_y) * 0.2

        for p in self.particles[:]:
            p["x"] += p["vx"]
            p["y"] += p["vy"]
            p["rotation"] += p["v_rot"]
            if p["type"] == "confetti":
                p["vy"] += 0.24
            p["life"] -= 0.038
            if p["life"] <= 0:
                self.particles.remove(p)

        self.update()

    def feed_fish(self):
        self.state = "gulp_lump"
        self.swallow_lump_y = -22.0
        self.jump_vy = -8.5
        self._emit_particles("fish")
        self._emit_particles("heart")
        QTimer.singleShot(1500, lambda: setattr(self, "state", "purr"))

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)

        cx = self.width() / 2
        cy = self.height() - 45

        if self.icon_style != "cat":
            self._draw_emoji_icon(p, cx, cy)
            if self.particles:
                self._draw_particles(p, cx, cy)
            return

        if self.snap_edge != "none" and self._drag_pos is None:
            self._draw_tom_rubber_peeking(p, cx, cy)
            return

        shadow_w = 68.0 - (self.jump_y * 0.6)
        shadow_h = 10.0 - (self.jump_y / 14.0)
        if shadow_w > 0 and shadow_h > 0:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(0, 0, 0, int(max(0, 50 + self.jump_y * 0.5))))
            p.drawEllipse(QPointF(self.width() / 2, self.height() - 45 + 20), shadow_w / 2, shadow_h / 2)

        p.save()
        p.translate(cx, cy + self.jump_y)
        if self.flip_rotation > 0:
            p.rotate(self.flip_rotation)
        p.scale(self.body_squash, self.body_stretch)

        p.save()
        tail_path = QPainterPath()
        tail_path.moveTo(22, 10)
        t_wave1 = math.sin(self.tail_phase) * 18.0
        t_wave2 = math.cos(self.tail_phase) * 26.0
        tail_path.cubicTo(46, 15, 48 + t_wave1, -15 + t_wave1, 54 + t_wave2, -38 + t_wave2)
        p.setPen(QPen(QColor("#4E342E"), 11, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        p.drawPath(tail_path)
        p.restore()

        p.save()
        p.translate(0, self.breath_val)
        body_rect = QRectF(-33, -26, 66, 48)
        p.setPen(QPen(QColor("#D7CCC8"), 1.5))
        p.setBrush(QColor("#FAF8F5"))
        p.drawRoundedRect(body_rect, 24, 24)

        body_clip = QPainterPath()
        body_clip.addRoundedRect(body_rect, 24, 24)
        p.save()
        p.setClipPath(body_clip)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#6D4C41"))
        p.drawEllipse(QPointF(26, -14), 22, 26)
        p.drawEllipse(QPointF(-26, -14), 22, 26)
        p.restore()

        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QRectF(-20, -18, 40, 36))

        if self.swallow_lump_y > -900:
            p.setBrush(QColor("#FFB74D"))
            p.setPen(QPen(QColor("#E65100"), 1.5))
            p.drawRoundedRect(QRectF(-12, self.swallow_lump_y, 24, 18), 6, 6)

        if self.state == "shred_frenzy":
            prog_ratio = self.progress / 100.0
            fill_h = 48 * prog_ratio
            prog_rect = QRectF(-33, 22 - fill_h, 66, fill_h)
            p.save()
            p.setClipPath(body_clip)
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(67, 160, 71, 150))
            p.drawRect(prog_rect)
            p.restore()
        p.restore()

        p.save()
        p.translate(0, -28 + self.breath_val * 0.5)
        p.rotate(self.head_tilt)

        ear_l = QPolygonF([QPointF(-28, -6), QPointF(-36, -38), QPointF(-10, -20)])
        ear_r = QPolygonF([QPointF(28, -6), QPointF(36, -38), QPointF(10, -20)])
        p.setPen(QPen(QColor("#3E2723"), 1.5))
        p.setBrush(QColor("#4E342E"))
        p.drawPolygon(ear_l)
        p.drawPolygon(ear_r)

        inner_l = QPolygonF([QPointF(-26, -8), QPointF(-32, -32), QPointF(-14, -18)])
        inner_r = QPolygonF([QPointF(26, -8), QPointF(32, -32), QPointF(14, -18)])
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#FF8A80"))
        p.drawPolygon(inner_l)
        p.drawPolygon(inner_r)

        head_rect = QRectF(-35, -25, 70, 46)
        p.setPen(QPen(QColor("#D7CCC8"), 1.5))
        p.setBrush(QColor("#FAF8F5"))
        p.drawRoundedRect(head_rect, 24, 22)

        head_clip = QPainterPath()
        head_clip.addRoundedRect(head_rect, 24, 22)
        p.save()
        p.setClipPath(head_clip)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#4E342E"))
        p.drawEllipse(QPointF(-24, -12), 22, 26)
        p.drawEllipse(QPointF(24, -12), 22, 26)
        mask_v = QPainterPath()
        mask_v.moveTo(0, -26)
        mask_v.lineTo(-14, 22)
        mask_v.lineTo(14, 22)
        mask_v.closeSubpath()
        p.setBrush(QColor("#FAF8F5"))
        p.drawPath(mask_v)
        p.restore()

        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 138, 128, 160))
        p.drawEllipse(QPointF(-20, 5), 7, 4.5)
        p.drawEllipse(QPointF(20, 5), 7, 4.5)

        eye_y = -2 + self.look_y
        eye_x = 14

        p.save()
        p.scale(self.eye_pop_scale, self.eye_pop_scale)
        if self.state in ("purr", "victory_flip"):
            p.setPen(QPen(QColor("#212121"), 3.2, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            p.drawArc(int(-eye_x - 6), int(eye_y - 4), 12, 10, 0, 180 * 16)
            p.drawArc(int(eye_x - 6), int(eye_y - 4), 12, 10, 0, 180 * 16)
        elif self.blink_ratio < 0.2 or self.state == "sleep_bubble":
            p.setPen(QPen(QColor("#212121"), 2.8, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(int(-eye_x - 5), int(eye_y), int(-eye_x + 5), int(eye_y))
            p.drawLine(int(eye_x - 5), int(eye_y), int(eye_x + 5), int(eye_y))
        else:
            p.setPen(Qt.NoPen)
            blue_grad = QRadialGradient(QPointF(-eye_x, eye_y), 6.5)
            blue_grad.setColorAt(0.0, QColor("#4FC3F7"))
            blue_grad.setColorAt(0.5, QColor("#0288D1"))
            blue_grad.setColorAt(1.0, QColor("#01579B"))
            p.setBrush(blue_grad)
            eh = 7.5 * self.blink_ratio
            p.drawEllipse(QPointF(-eye_x, eye_y), 5.5, eh)

            p.setBrush(QColor("#1A237E"))
            p.drawEllipse(QPointF(-eye_x + self.look_x * 0.1, eye_y), 3.5, eh * 0.7)
            p.drawEllipse(QPointF(eye_x + self.look_x * 0.1, eye_y), 3.5, eh * 0.7)

            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(
                QPointF(-eye_x - 1.8 + self.look_x * 0.15, eye_y - 2.0 * self.blink_ratio), 2.2, 2.6 * self.blink_ratio
            )
            p.drawEllipse(
                QPointF(eye_x - 1.8 + self.look_x * 0.15, eye_y - 2.0 * self.blink_ratio), 2.2, 2.6 * self.blink_ratio
            )
            p.drawEllipse(QPointF(-eye_x + 1.8, eye_y + 2.0 * self.blink_ratio), 1.0, 1.0 * self.blink_ratio)
            p.drawEllipse(QPointF(eye_x + 1.8, eye_y + 2.0 * self.blink_ratio), 1.0, 1.0 * self.blink_ratio)
        p.restore()

        p.setBrush(QColor("#FF8A80"))
        p.setPen(Qt.NoPen)
        p.drawPolygon([QPointF(0, 3 + self.look_y), QPointF(-2.5, 1 + self.look_y), QPointF(2.5, 1 + self.look_y)])

        m_y = 6.5 + self.look_y
        if self.jaw_drop_y > 2.0 or self.state == "shred_frenzy":
            mw = 18.0 + self.jaw_drop_y * 0.8
            mh = 14.0 + self.jaw_drop_y
            p.setPen(QPen(QColor("#212121"), 2.0))
            p.setBrush(QColor("#D32F2F"))
            p.drawEllipse(QRectF(-mw / 2, m_y, mw, mh))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FF8A80"))
            p.drawEllipse(QRectF(-mw * 0.3, m_y + mh * 0.4, mw * 0.6, mh * 0.6))
        else:
            p.setPen(QPen(QColor("#212121"), 2.0, Qt.SolidLine, Qt.RoundCap))
            p.setBrush(Qt.NoBrush)
            m_path = QPainterPath()
            m_path.moveTo(-8, m_y)
            m_path.quadTo(-4, m_y + 3.5, 0, m_y + 1.0)
            m_path.quadTo(4, m_y + 3.5, 8, m_y)
            p.drawPath(m_path)

        if self.state == "sleep_bubble" and self.snore_bubble_size > 1.0:
            p.setPen(QPen(QColor(128, 216, 255, 180), 1.5))
            p.setBrush(QColor(128, 216, 255, 80))
            p.drawEllipse(QPointF(0, -1), self.snore_bubble_size, self.snore_bubble_size)

        p.setPen(QPen(QColor("#212121"), 1.5, Qt.SolidLine, Qt.RoundCap))
        p.drawLine(-22, 2, -36, 0)
        p.drawLine(-22, 5, -35, 7)
        p.drawLine(22, 2, 36, 0)
        p.drawLine(22, 5, 35, 7)

        if self.state == "shred_frenzy":
            p.setPen(QColor(COLOR_ACCENT))
            font = p.font()
            font.setBold(True)
            font.setPixelSize(11)
            p.setFont(font)
            p.drawText(QRectF(-30, -42, 60, 16), Qt.AlignCenter, f"{self.progress}%")

        p.restore()

        p.save()
        if self.state == "shred_frenzy":
            for angle_offset in (0, 90, 180, 270):
                p.save()
                p.translate(-14, 12)
                p.rotate(self.frenzy_paw_angle + angle_offset)
                self._draw_ragdoll_paw(p, 0, 12, 7.5, alpha=140)
                p.restore()
                p.save()
                p.translate(14, 12)
                p.rotate(-self.frenzy_paw_angle + angle_offset)
                self._draw_ragdoll_paw(p, 0, 12, 7.5, alpha=140)
                p.restore()
        elif self.state == "drag_hover":
            self._draw_ragdoll_paw(p, -24, -18, 9.5)
            self._draw_ragdoll_paw(p, 24, -18, 9.5)
        else:
            self._draw_ragdoll_paw(p, -14, 15 + self.breath_val, 8.5)
            self._draw_ragdoll_paw(p, 14, 15 + self.breath_val, 8.5)
        p.restore()

        if self.confirm_files:
            p.save()
            p.setPen(QPen(QColor("#FFFFFF"), 1.5))
            p.setBrush(QColor(COLOR_ACCENT))
            p.drawEllipse(QPointF(24, -40), 9, 9)
            p.setPen(QColor("#FFFFFF"))
            font = p.font()
            font.setBold(True)
            font.setPixelSize(10)
            p.setFont(font)
            p.drawText(QRectF(15, -49, 18, 18), Qt.AlignCenter, str(len(self.confirm_files)))
            p.restore()

        p.restore()
        if self.particles:
            self._draw_particles(p, cx, cy)

    def _draw_emoji_icon(self, p, cx, cy):
        p.save()
        if self.snap_edge != "none" and self._drag_pos is None:
            offset = (1.0 - self.peek_progress) * 45
            if self.snap_edge == "left":
                cx -= offset
            elif self.snap_edge == "right":
                cx += offset
            elif self.snap_edge == "top":
                cy -= offset

        cx += self.look_x * 0.5
        cy += self.jump_y

        radius = 36
        p.setPen(QPen(QColor(COLOR_BORDER_DARK), 2))
        p.setBrush(QColor(COLOR_CARD_DARK))

        if self.confirm_files:
            p.setPen(QPen(QColor(COLOR_ACCENT), 2))

        p.drawEllipse(QPointF(cx, cy), radius, radius)

        emoji = {"trash": "🗑", "rocket": "🚀", "bomb": "💣"}.get(self.icon_style, "🗑")
        font = p.font()
        font.setPixelSize(32)
        p.setFont(font)
        p.setPen(QColor(COLOR_TEXT_PRIMARY))
        p.drawText(QRectF(cx - radius, cy - radius, radius * 2, radius * 2), Qt.AlignCenter, emoji)

        if self.state == "shred_frenzy":
            p.setPen(QPen(QColor(COLOR_ACCENT), 3))
            p.setBrush(Qt.NoBrush)
            angle = int(-self.progress * 3.6 * 16)
            p.drawArc(int(cx - radius), int(cy - radius), int(radius * 2), int(radius * 2), 90 * 16, angle)

        if self.confirm_files:
            p.setPen(Qt.NoPen)
            p.setBrush(QColor(COLOR_ACCENT))
            p.drawEllipse(QPointF(cx + 18, cy - 32), 11, 11)
            p.setPen(QColor("#FFFFFF"))
            font.setPixelSize(10)
            font.setBold(True)
            p.setFont(font)
            p.drawText(QRectF(cx + 8, cy - 42, 20, 20), Qt.AlignCenter, str(len(self.confirm_files)))

        p.restore()

    def _draw_particles(self, p, cx, cy):
        p.save()
        for pt in self.particles:
            alpha = int(255 * pt["life"])
            c = pt["color"]
            p.setBrush(QColor(c.red(), c.green(), c.blue(), alpha))
            p.setPen(Qt.NoPen)
            size = pt["size"]
            p.save()
            p.translate(pt["x"] + cx, pt["y"] + (cy + self.jump_y))
            p.rotate(pt["rotation"])

            if pt["type"] == "heart":
                hp = QPainterPath()
                hp.moveTo(0, 0)
                hp.cubicTo(-size, -size * 0.8, -size * 1.2, size * 0.4, 0, size * 1.2)
                hp.cubicTo(size * 1.2, size * 0.4, size, -size * 0.8, 0, 0)
                p.drawPath(hp)
            elif pt["type"] == "steam":
                p.drawEllipse(QPointF(0, 0), size, size * 0.8)
            elif pt["type"] == "star":
                p.drawPolygon(
                    [
                        QPointF(0, -size),
                        QPointF(size * 0.3, -size * 0.3),
                        QPointF(size, 0),
                        QPointF(size * 0.3, size * 0.3),
                        QPointF(0, size),
                        QPointF(-size * 0.3, size * 0.3),
                        QPointF(-size, 0),
                        QPointF(-size * 0.3, -size * 0.3),
                    ]
                )
            else:
                dp = QPainterPath()
                dp.moveTo(0, -size)
                dp.lineTo(size * 0.7, 0)
                dp.lineTo(0, size)
                dp.lineTo(-size * 0.7, 0)
                dp.closeSubpath()
                p.drawPath(dp)
            p.restore()
        p.restore()

    def _draw_ragdoll_paw(self, painter, x, y, r, alpha=255, angle=0):
        painter.save()
        painter.translate(x, y)
        if angle != 0:
            painter.rotate(angle)
        painter.setPen(QPen(QColor(215, 204, 200, alpha), 1.2))
        painter.setBrush(QColor(255, 255, 255, alpha))
        painter.drawEllipse(QPointF(0, 0), r, r * 0.85)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QColor(255, 138, 128, alpha))
        painter.drawEllipse(QPointF(0, 1), r * 0.48, r * 0.38)
        painter.restore()

    def _draw_tom_rubber_peeking(self, p, cx, cy):
        p.save()
        p.translate(cx, cy)

        is_left = self.snap_edge == "left"
        is_right = self.snap_edge == "right"
        is_top = self.snap_edge == "top"

        stretch_factor = self.peek_progress * 16.0

        p.save()
        if is_left:
            p.rotate(18.0 * self.peek_progress)
            p.translate(stretch_factor, -3 * self.peek_progress)
        elif is_right:
            p.rotate(-18.0 * self.peek_progress)
            p.translate(-stretch_factor, -3 * self.peek_progress)
        elif is_top:
            p.rotate(180.0)

        if self.peek_progress > 0.15:
            p.setPen(QPen(QColor("#D7CCC8"), 1.5))
            p.setBrush(QColor("#6D4C41"))
            p.drawEllipse(QRectF(-26, -14, 52, 46))
            p.setPen(Qt.NoPen)
            p.setBrush(QColor("#FFFFFF"))
            p.drawEllipse(QRectF(-18, -10, 36, 36))

        head_rect = QRectF(-33, -26, 66, 46)
        p.setPen(QPen(QColor("#D7CCC8"), 1.5))
        p.setBrush(QColor("#FAF8F5"))
        p.drawRoundedRect(head_rect, 22, 22)

        ear_l = QPolygonF([QPointF(-26, -8), QPointF(-34, -36), QPointF(-10, -20)])
        ear_r = QPolygonF([QPointF(26, -8), QPointF(34, -36), QPointF(10, -20)])
        p.setPen(QPen(QColor("#3E2723"), 1.5))
        p.setBrush(QColor("#4E342E"))
        p.drawPolygon(ear_l)
        p.drawPolygon(ear_r)

        head_clip = QPainterPath()
        head_clip.addRoundedRect(head_rect, 24, 22)
        p.save()
        p.setClipPath(head_clip)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#4E342E"))
        p.drawEllipse(QPointF(-24, -12), 22, 26)
        p.drawEllipse(QPointF(24, -12), 22, 26)
        mask_v = QPainterPath()
        mask_v.moveTo(0, -26)
        mask_v.lineTo(-12, 20)
        mask_v.lineTo(12, 20)
        mask_v.closeSubpath()
        p.setBrush(QColor("#FAF8F5"))
        p.drawPath(mask_v)
        p.restore()

        p.setPen(Qt.NoPen)
        p.setBrush(QColor(255, 138, 128, 160))
        p.drawEllipse(QPointF(-16, 5), 6, 4)
        p.drawEllipse(QPointF(16, 5), 6, 4)

        eye_sly_x = 3.2 if is_left else (-3.2 if is_right else 0)
        eye_y = -2
        eye_x = 12

        p.setPen(Qt.NoPen)
        blue_grad = QRadialGradient(QPointF(-eye_x, eye_y), 5.5)
        blue_grad.setColorAt(0.0, QColor("#4FC3F7"))
        blue_grad.setColorAt(1.0, QColor("#0288D1"))
        p.setBrush(blue_grad)
        p.drawEllipse(QPointF(-eye_x, eye_y), 5.2, 7.0 * self.blink_ratio)
        p.drawEllipse(QPointF(eye_x, eye_y), 5.2, 7.0 * self.blink_ratio)

        p.setBrush(QColor("#1A237E"))
        p.drawEllipse(QPointF(-eye_x + eye_sly_x, eye_y), 3.2, 5.0 * self.blink_ratio)
        p.drawEllipse(QPointF(eye_x + eye_sly_x, eye_y), 3.2, 5.0 * self.blink_ratio)

        p.setBrush(QColor("#FFFFFF"))
        p.drawEllipse(QPointF(-eye_x + eye_sly_x - 1.2, eye_y - 2.0 * self.blink_ratio), 1.8, 2.2 * self.blink_ratio)
        p.drawEllipse(QPointF(eye_x + eye_sly_x - 1.2, eye_y - 2.0 * self.blink_ratio), 1.8, 2.2 * self.blink_ratio)

        p.setBrush(QColor("#FF8A80"))
        p.drawPolygon([QPointF(0, 3), QPointF(-2.2, 1), QPointF(2.2, 1)])
        p.restore()

        reach_offset = (14.0 * self.peek_progress) if self.state == "drag_hover" else 0.0

        if is_left:
            wall_x = self.width() - (46 + 96 * self.peek_progress) - cx
            paw_x = wall_x + 14 + reach_offset
            self._draw_ragdoll_paw(p, paw_x, -16, 9.5, angle=-75)
            self._draw_ragdoll_paw(p, paw_x + 2, 16, 9.5, angle=-105)
        elif is_right:
            wall_x = (46 + 96 * self.peek_progress) - cx
            paw_x = wall_x - 14 - reach_offset
            self._draw_ragdoll_paw(p, paw_x, -16, 9.5, angle=75)
            self._draw_ragdoll_paw(p, paw_x - 2, 16, 9.5, angle=105)
        else:
            wall_y = self.height() - (46 + 90 * self.peek_progress) - cy
            paw_y = wall_y + 14 + reach_offset
            self._draw_ragdoll_paw(p, -16, paw_y, 9.5, angle=-15)
            self._draw_ragdoll_paw(p, 16, paw_y, 9.5, angle=15)

        p.restore()

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()
        elif event.button() == Qt.RightButton:
            self._show_menu(event.globalPosition().toPoint())
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and (event.buttons() & Qt.LeftButton):
            screen = self._get_available_screen()
            new_pos = event.globalPosition().toPoint() - self._drag_pos
            margin_bound = 150 if self.snap_edge != "none" else 20
            nx = max(screen.left() - margin_bound, min(new_pos.x(), screen.right() - self.width() + margin_bound))
            ny = max(screen.top() - margin_bound, min(new_pos.y(), screen.bottom() - self.height() + margin_bound))
            self.move(int(nx), int(ny))
            self._reposition_bubble()
            event.accept()
        else:
            if self.icon_style == "cat":
                self.petting_energy += 0.08
                if self.petting_energy > 1.0:
                    self.is_purring = True
                    self.idle_counter = 0
                    if self.time_ticker % 16 == 0:
                        self._emit_particles("heart")

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.LeftButton and self._drag_pos is not None:
            curr_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            dist = (curr_pos - self._drag_pos).manhattanLength()
            self._drag_pos = None
            self._save_position()

            if dist < 8:
                if self.snap_edge != "none":
                    self.snap_edge = "none"
                    screen = self._get_available_screen()
                    px = max(screen.left() + 15, min(self.x(), screen.right() - self.width() - 15))
                    py = max(screen.top() + 15, min(self.y(), screen.bottom() - self.height() - 15))
                    self.move(int(px), int(py))
                    self._reposition_bubble()
                elif self.confirm_files:
                    self.jump_vy = -6.0
                    self._reposition_bubble()
                    self.bubble.show()
                    self.bubble.raise_()
                elif self.state in ("idle", "sleep_bubble") and self.jump_y == 0:
                    self.jump_vy = -12.0
            event.accept()

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.show_main_requested.emit()
            event.accept()

    def _reset_to_idle(self):
        if self.state not in ("shred_frenzy", "confirming"):
            self.state = "idle"

    def _do_confirm(self):
        if not self.confirm_files:
            return
        files = self.confirm_files.copy()
        self.confirm_files.clear()
        self.bubble.hide()
        self._update_tooltip()
        self.files_dropped.emit(files)

    def _do_cancel_confirm(self):
        self.confirm_files.clear()
        self.bubble.hide()
        self.state = "idle"
        self._update_tooltip()
        self._emit_particles("confetti")
        self.clear_staged.emit()

    def _show_menu(self, global_pos):
        menu = QMenu(self)
        menu.setStyleSheet(f"""
            QMenu {{
                background-color: {COLOR_BG_DARK};
                border: 1px solid {COLOR_BORDER_DARK};
                border-radius: 8px;
                padding: 4px;
            }}
            QMenu::item {{
                padding: 6px 20px;
                border-radius: 4px;
                color: {COLOR_TEXT_PRIMARY};
            }}
            QMenu::item:selected {{
                background-color: {COLOR_BORDER_DARK};
                color: {COLOR_ACCENT};
            }}
            QMenu::separator {{
                height: 1px;
                background-color: {COLOR_BORDER_DARK};
                margin: 4px 6px;
            }}
        """)

        a_cancel = None
        if self.confirm_files:
            a_cancel = menu.addAction(f"撤销暂存 ({len(self.confirm_files)})")
            menu.addSeparator()

        a_fish = None
        if self.icon_style == "cat":
            a_fish = menu.addAction("触发互动")
            menu.addSeparator()

        a_show = menu.addAction("控制中心")
        a_set = menu.addAction("设置")
        menu.addSeparator()
        a_quit = menu.addAction("退出")

        chosen = menu.exec(global_pos)
        if chosen == a_cancel:
            self._do_cancel_confirm()
        elif a_fish and chosen == a_fish:
            self.feed_fish()
        elif chosen == a_show:
            self.show_main_requested.emit()
        elif chosen == a_set:
            self.settings_requested.emit()
        elif chosen == a_quit:
            self.quit_requested.emit()

    def dragEnterEvent(self, event):
        if event.mimeData().hasUrls() and self.state != "shred_frenzy":
            event.acceptProposedAction()
            self.state = "drag_hover"

    def dragLeaveEvent(self, event):
        if not self.confirm_files and self.state != "shred_frenzy":
            self.state = "idle"

    def dropEvent(self, event):
        files = [u.toLocalFile() for u in event.mimeData().urls() if os.path.exists(u.toLocalFile())]
        if not files:
            return

        conf_mode = self.qsettings.value("confirmation_mode", MODE_SHAKE)
        if conf_mode == MODE_IMMEDIATE:
            self.state = "idle"
            self.files_dropped.emit(files)
        else:
            self.confirm_files.extend(files)
            self.confirm_files = list(set(self.confirm_files))

            self.state = "gulp_lump"
            self.swallow_lump_y = -24.0
            self.jump_vy = -8.0

            self.bubble.update_info(len(self.confirm_files))
            self._reposition_bubble()
            self.bubble.show()
            self.bubble.raise_()
            self._update_tooltip()

            self.files_staged.emit(self.confirm_files)

            QTimer.singleShot(1400, lambda: setattr(self, "state", "confirming"))

        event.acceptProposedAction()

    def start_shredding(self, file_count):
        self.state = "shred_frenzy"
        self.progress = 0
        self.bubble.hide()
        self.particles.clear()
        self._update_tooltip()

    def set_progress(self, pct):
        self.progress = pct
        self._update_tooltip()

    def end_shredding(self, ok):
        self.progress = 0
        self.bubble.hide()
        if ok:
            self.state = "victory_flip"
            self.jump_vy = -10.0
            self._emit_particles("star")
            self._emit_particles("confetti")
            self.reset_timer.start(2800)
        else:
            self.state = "idle"
        self._update_tooltip()


class SettingsPanel(QWidget):
    def __init__(self, parent_window):
        super().__init__()
        self.parent_window = parent_window
        self.qsettings = QSettings("QEraser", "QEraser")

        self.setStyleSheet(f"""
            QWidget {{ background-color: {COLOR_BG_DARK}; }}
            QLabel {{ color: {COLOR_TEXT_PRIMARY}; font-size: 13px; font-weight: normal; }}
            
            QComboBox {{
                color: #FFFFFF;
                font-size: 13px;
                padding: 4px 10px;
                border: 1px solid {COLOR_BORDER_DARK};
                border-radius: 6px;
                background-color: {COLOR_CARD_DARK};
                min-width: 230px;
                min-height: 28px;
            }}
            QComboBox:hover {{ border-color: {COLOR_ACCENT}; }}
            QComboBox::drop-down {{
                subcontrol-origin: padding;
                subcontrol-position: top right;
                width: 20px;
                border-left-width: 0px;
            }}
            
            QGroupBox {{
                border: 1px solid {COLOR_BORDER_DARK};
                border-radius: 8px;
                margin-top: 15px;
                padding-top: 15px;
                background-color: {COLOR_CARD_DARK};
            }}
            QGroupBox::title {{
                subcontrol-origin: margin;
                subcontrol-position: top left;
                left: 15px;
                top: 0px;
                color: {COLOR_ACCENT};
                font-weight: bold;
                font-size: 13px;
                padding: 0 5px;
            }}
            QRadioButton, QCheckBox {{
                color: {COLOR_TEXT_PRIMARY};
                font-size: 13px;
                spacing: 8px;
                padding: 4px 0;
            }}
        """)
        self._init_ui()

    def _init_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(15, 15, 15, 15)
        outer.setSpacing(12)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QScrollArea.NoFrame)
        scroll.setStyleSheet("QScrollArea { border: none; background: transparent; }")

        content = QWidget()
        content.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(content)
        layout.setSpacing(10)
        layout.setContentsMargins(0, 0, 0, 0)

        std_group = QGroupBox("擦除算法")
        std_l = QVBoxLayout()
        std_l.setContentsMargins(15, 15, 15, 15)
        row = QHBoxLayout()
        lab = QLabel("算法:")
        lab.setFixedWidth(100)
        row.addWidget(lab)

        self.std_combo = QComboBox()
        combo_view = QListView()
        combo_view.setStyleSheet("""
            QListView {
                background-color: #1A1A1E;
                color: #FFFFFF;
                border: 1px solid #2C2C35;
                padding: 4px;
                outline: none;
            }
            QListView::item {
                color: #FFFFFF;
                min-height: 28px;
                padding: 4px 8px;
                border-radius: 4px;
            }
            QListView::item:hover {
                background-color: #2C2C35;
                color: #FFFFFF;
            }
            QListView::item:selected {
                background-color: #E53935;
                color: #FFFFFF;
            }
        """)
        self.std_combo.setView(combo_view)
        self.std_combo.addItems(GUI_SHRED_STANDARDS)
        cur = self.qsettings.value("shred_standard", GUI_DEFAULT_STANDARD)
        if cur in GUI_SHRED_STANDARDS:
            self.std_combo.setCurrentText(cur)
        row.addWidget(self.std_combo)
        row.addStretch()
        std_l.addLayout(row)
        std_group.setLayout(std_l)
        layout.addWidget(std_group)

        cf_group = QGroupBox("悬浮窗行为")
        cf_l = QVBoxLayout()
        cf_l.setContentsMargins(15, 15, 15, 15)
        cf_l.setSpacing(6)
        info = QLabel("拖拽文件至悬浮窗时的默认行为:")
        info.setStyleSheet(f"color: {COLOR_TEXT_SECONDARY}; font-size: 11px;")
        info.setWordWrap(True)
        cf_l.addWidget(info)

        self.btn_group = QButtonGroup(self)
        self.r_immediate = QRadioButton("立即执行 (跳过确认)")
        self.r_shake = QRadioButton("暂存至队列 (需二次确认)")
        self.btn_group.addButton(self.r_immediate)
        self.btn_group.addButton(self.r_shake)
        cf_l.addWidget(self.r_immediate)
        cf_l.addWidget(self.r_shake)

        if self.qsettings.value("confirmation_mode", MODE_IMMEDIATE) == MODE_IMMEDIATE:
            self.r_immediate.setChecked(True)
        else:
            self.r_shake.setChecked(True)

        cf_group.setLayout(cf_l)
        layout.addWidget(cf_group)

        sys_group = QGroupBox("系统集成")
        sys_l = QVBoxLayout()
        sys_l.setContentsMargins(15, 15, 15, 15)
        sys_l.setSpacing(6)

        style_row = QHBoxLayout()
        style_lab = QLabel("悬浮窗样式:")
        style_lab.setFixedWidth(100)
        style_row.addWidget(style_lab)

        self.icon_style_combo = QComboBox()
        self.icon_style_combo.setView(QListView())
        self.icon_style_combo.view().setStyleSheet(combo_view.styleSheet())

        self.icon_style_combo.addItem("关闭 (Disabled)", "none")
        self.icon_style_combo.addItem("布偶猫 (Cat)", "cat")
        self.icon_style_combo.addItem("🗑 垃圾桶 (Trash)", "trash")
        self.icon_style_combo.addItem("🚀 火箭 (Rocket)", "rocket")
        self.icon_style_combo.addItem("💣 炸弹 (Bomb)", "bomb")

        cur_style = self.qsettings.value("floating_icon_style", "cat")
        if not self.qsettings.value("show_floating_icon", True, type=bool):
            cur_style = "none"

        index = self.icon_style_combo.findData(cur_style)
        if index >= 0:
            self.icon_style_combo.setCurrentIndex(index)

        style_row.addWidget(self.icon_style_combo)
        style_row.addStretch()
        sys_l.addLayout(style_row)

        self.cb_context_menu = QCheckBox("添加至资源管理器右键菜单")
        self.cb_context_menu.setChecked(self.qsettings.value("enable_context_menu", False, type=bool))
        sys_l.addWidget(self.cb_context_menu)

        self.cb_autostart = QCheckBox("开机自动启动")
        self.cb_autostart.setChecked(self.qsettings.value("enable_autostart", False, type=bool))
        sys_l.addWidget(self.cb_autostart)

        self.cb_auto_clear = QCheckBox("任务完成后自动清空列表")
        self.cb_auto_clear.setChecked(self.qsettings.value("auto_clear", True, type=bool))
        sys_l.addWidget(self.cb_auto_clear)

        self.cb_show_size = QCheckBox("显示文件/目录大小")
        self.cb_show_size.setChecked(self.qsettings.value("show_file_size", True, type=bool))
        sys_l.addWidget(self.cb_show_size)

        sys_group.setLayout(sys_l)
        layout.addWidget(sys_group)
        layout.addStretch()

        scroll.setWidget(content)
        outer.addWidget(scroll)

        btns = QHBoxLayout()
        btns.setSpacing(10)
        btns.setContentsMargins(0, 5, 0, 0)

        self.reset_btn = QPushButton("恢复默认")
        self.reset_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLOR_CARD_DARK};
                color: {COLOR_TEXT_PRIMARY};
                border: 1px solid {COLOR_BORDER_DARK};
                border-radius: 6px;
                min-height: 34px;
                padding: 0 12px;
            }}
            QPushButton:hover {{ background-color: {COLOR_BORDER_DARK}; }}
        """)
        self.reset_btn.clicked.connect(self.reset_default)
        btns.addWidget(self.reset_btn)

        self.apply_btn = QPushButton("应用")
        self.apply_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: white;
                border: none;
                border-radius: 6px;
                font-weight: bold;
                min-height: 34px;
                min-width: 100px;
            }}
            QPushButton:hover {{ background-color: {COLOR_ACCENT_HOVER}; }}
            QPushButton:pressed {{ background-color: {COLOR_ACCENT_PRESSED}; }}
        """)
        self.apply_btn.clicked.connect(self.save)
        btns.addWidget(self.apply_btn)

        self.back_btn = QPushButton("返回")
        self.back_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLOR_CARD_DARK};
                color: {COLOR_TEXT_PRIMARY};
                border: 1px solid {COLOR_BORDER_DARK};
                border-radius: 6px;
                min-height: 34px;
                padding: 0 12px;
            }}
            QPushButton:hover {{ background-color: {COLOR_BORDER_DARK}; }}
        """)
        self.back_btn.clicked.connect(self.go_back)
        btns.addWidget(self.back_btn)

        outer.addLayout(btns)

    def reset_default(self):
        self.std_combo.setCurrentText(GUI_DEFAULT_STANDARD)
        self.r_shake.setChecked(True)
        self.cb_context_menu.setChecked(False)
        self.cb_autostart.setChecked(False)
        self.icon_style_combo.setCurrentIndex(self.icon_style_combo.findData("cat"))
        self.cb_auto_clear.setChecked(True)
        self.cb_show_size.setChecked(True)

    def save(self):
        self.qsettings.setValue("shred_standard", self.std_combo.currentText())
        self.qsettings.setValue("confirmation_mode", MODE_IMMEDIATE if self.r_immediate.isChecked() else MODE_SHAKE)

        ctx_enabled = self.cb_context_menu.isChecked()
        auto_enabled = self.cb_autostart.isChecked()
        self.qsettings.setValue("enable_context_menu", ctx_enabled)
        self.qsettings.setValue("enable_autostart", auto_enabled)
        set_windows_context_menu(ctx_enabled)
        set_windows_autostart(auto_enabled)

        val = self.icon_style_combo.currentData()
        self.qsettings.setValue("floating_icon_style", val)
        self.qsettings.setValue("show_floating_icon", val != "none")

        self.qsettings.setValue("auto_clear", self.cb_auto_clear.isChecked())
        self.qsettings.setValue("show_file_size", self.cb_show_size.isChecked())
        self.qsettings.sync()
        self.parent_window.on_settings_changed()
        self.go_back()

    def go_back(self):
        self.parent_window.show_main_panel()


class FileTableWidget(QTableWidget):
    file_remove_requested = Signal(int)
    clear_requested = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setContextMenuPolicy(Qt.CustomContextMenu)
        self.customContextMenuRequested.connect(self._show_menu)
        self.setEditTriggers(QTableWidget.NoEditTriggers)
        self.setSelectionBehavior(QTableWidget.SelectRows)

    def _show_menu(self, pos):
        menu = QMenu(self)
        menu.setStyleSheet(f"""
            QMenu {{
                background-color: {COLOR_BG_DARK};
                border: 1px solid {COLOR_BORDER_DARK};
                border-radius: 6px;
                padding: 4px;
            }}
            QMenu::item {{
                padding: 5px 18px;
                color: {COLOR_TEXT_PRIMARY};
            }}
            QMenu::item:selected {{
                background-color: {COLOR_BORDER_DARK};
                color: {COLOR_ACCENT};
            }}
        """)
        row = self.rowAt(pos.y())
        if row >= 0:
            del_act = QAction("移出队列", self)
            del_act.triggered.connect(lambda _=False, r=row: self.file_remove_requested.emit(r))
            menu.addAction(del_act)
            menu.addSeparator()
        clr = QAction("清空队列", self)
        clr.triggered.connect(lambda _=False: self.clear_requested.emit())
        menu.addAction(clr)
        menu.exec(self.mapToGlobal(pos))


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f"{APP_NAME} v{APP_VERSION}")
        self.setMinimumSize(540, 600)

        self.qsettings = QSettings("QEraser", "QEraser")
        self.files = []
        self.row_map = {}

        self.thread = None
        self.scan_worker = None

        self.has_shredded = False
        self._is_quitting = False
        self.confirm_pending = False

        ico_path = get_resource_path("icon.ico")
        if os.path.exists(ico_path):
            self.setWindowIcon(QIcon(ico_path))

        self.setStyleSheet(f"""
            QMainWindow {{ background-color: {COLOR_BG_DARK}; }}
            QTableWidget {{
                border: 1px solid {COLOR_BORDER_DARK};
                border-radius: 8px;
                background-color: {COLOR_CARD_DARK};
                font-size: 12px;
                gridline-color: {COLOR_BORDER_DARK};
                color: {COLOR_TEXT_PRIMARY};
                outline: none;
            }}
            QTableWidget::item {{
                padding: 6px;
            }}
            QTableWidget::item:selected {{
                background-color: #2F1F24;
                color: {COLOR_ACCENT};
            }}
            QHeaderView::section {{
                background-color: {COLOR_BG_DARK};
                color: {COLOR_TEXT_SECONDARY};
                padding: 6px;
                border: none;
                border-bottom: 1px solid {COLOR_BORDER_DARK};
                font-weight: bold;
            }}
            QStatusBar {{
                background-color: {COLOR_CARD_DARK};
                color: {COLOR_TEXT_SECONDARY};
                border-top: 1px solid {COLOR_BORDER_DARK};
            }}
        """)

        self._init_ui()

    def _init_ui(self):
        central = QWidget()
        self.setCentralWidget(central)
        self.stacked = QStackedLayout(central)

        self.main_panel = QWidget()
        layout = QVBoxLayout(self.main_panel)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(10)

        self.drop_area = DropArea(self)
        self.drop_area.setMinimumHeight(150)
        self.drop_area.files_dropped.connect(self.add_files)
        layout.addWidget(self.drop_area)

        list_container = QWidget()
        list_layout = QVBoxLayout(list_container)
        list_layout.setContentsMargins(0, 0, 0, 0)
        list_layout.setSpacing(8)

        self.file_list = FileTableWidget(self)
        self.file_list.setColumnCount(4)
        self.file_list.setHorizontalHeaderLabels(["路径", "大小", "进度", "状态"])
        self.file_list.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.file_list.horizontalHeader().setSectionResizeMode(1, QHeaderView.Fixed)
        self.file_list.horizontalHeader().setSectionResizeMode(2, QHeaderView.Fixed)
        self.file_list.horizontalHeader().setSectionResizeMode(3, QHeaderView.Fixed)
        self.file_list.setColumnWidth(1, 95)
        self.file_list.setColumnWidth(2, 75)
        self.file_list.setColumnWidth(3, 75)
        self.file_list.verticalHeader().setVisible(False)
        self.file_list.setShowGrid(False)
        self.file_list.setMinimumHeight(160)

        self.file_list.file_remove_requested.connect(self.remove_file_at)
        self.file_list.clear_requested.connect(self.clear_files)
        list_layout.addWidget(self.file_list)

        self.global_progress = QProgressBar()
        self.global_progress.setFixedHeight(6)
        self.global_progress.setTextVisible(False)
        self.global_progress.setStyleSheet(f"""
            QProgressBar {{
                background-color: {COLOR_BORDER_DARK};
                border: none;
                border-radius: 3px;
            }}
            QProgressBar::chunk {{
                background-color: {COLOR_ACCENT};
                border-radius: 3px;
            }}
        """)
        self.global_progress.hide()
        list_layout.addWidget(self.global_progress)

        list_container.hide()
        layout.addWidget(list_container)
        self.list_container = list_container

        btn_row = QHBoxLayout()
        btn_row.setSpacing(10)

        self.toggle_list_btn = QPushButton("v")
        self.toggle_list_btn.setToolTip("展开/折叠任务队列视图")
        self.toggle_list_btn.setStyleSheet(self._button_style(COLOR_CARD_DARK))
        self.toggle_list_btn.setFixedSize(40, 40)
        self.toggle_list_btn.clicked.connect(self.toggle_file_list)
        btn_row.addWidget(self.toggle_list_btn)

        self.action_btn = QPushButton("开始擦除")
        self.action_btn.setStyleSheet(f"""
            QPushButton {{
                background-color: {COLOR_ACCENT};
                color: white;
                border: none;
                border-radius: 6px;
                font-size: 14px;
                font-weight: bold;
                min-height: 40px;
            }}
            QPushButton:hover {{ background-color: {COLOR_ACCENT_HOVER}; }}
            QPushButton:pressed {{ background-color: {COLOR_ACCENT_PRESSED}; }}
            QPushButton:disabled {{ background-color: #555; color: #888; }}
        """)
        self.action_btn.clicked.connect(self.toggle_action)
        btn_row.addWidget(self.action_btn)

        self.settings_btn = QPushButton("设置")
        self.settings_btn.setToolTip("设置")
        self.settings_btn.setStyleSheet(self._button_style(COLOR_CARD_DARK))
        self.settings_btn.setFixedSize(40, 40)
        self.settings_btn.clicked.connect(self.show_settings)
        btn_row.addWidget(self.settings_btn)

        layout.addLayout(btn_row)
        self.stacked.addWidget(self.main_panel)

        self.settings_panel = SettingsPanel(self)
        self.stacked.addWidget(self.settings_panel)
        self.stacked.setCurrentWidget(self.main_panel)

        self.status_label = QLabel(" 就绪")
        self.statusBar().addWidget(self.status_label)

    def _button_style(self, bg_color):
        return f"""
            QPushButton {{
                background-color: {bg_color};
                color: {COLOR_TEXT_PRIMARY};
                border: 1px solid {COLOR_BORDER_DARK};
                border-radius: 6px;
                font-size: 12px;
                font-weight: bold;
            }}
            QPushButton:hover {{ background-color: {COLOR_BORDER_DARK}; }}
        """

    def add_files(self, paths):
        if self.has_shredded:
            self.clear_files()
            self.has_shredded = False

        new_paths = []
        for p in paths:
            if not os.path.exists(p):
                continue
            if p in self.row_map:
                continue
            new_paths.append(p)
            self.files.append(p)
            self._append_row_loading(p)

        if new_paths:
            if not self.list_container.isVisible():
                self._show_list()
            self.drop_area.show_ready(len(self.files))
            self._update_status()

            self.scan_worker = FileScanWorker(new_paths)
            self.scan_worker.item_scanned.connect(self._on_item_scanned)
            self.scan_worker.start()

    def _append_row_loading(self, path):
        row = self.file_list.rowCount()
        self.file_list.insertRow(row)
        self.row_map[path] = row

        name_item = QTableWidgetItem(os.path.basename(path))
        name_item.setToolTip(path)
        name_item.setForeground(QColor(COLOR_TEXT_PRIMARY))
        self.file_list.setItem(row, 0, name_item)

        size_item = QTableWidgetItem("解析中...")
        size_item.setTextAlignment(Qt.AlignCenter)
        size_item.setForeground(QColor(COLOR_TEXT_SECONDARY))
        self.file_list.setItem(row, 1, size_item)

        prog_item = QTableWidgetItem("0%")
        prog_item.setTextAlignment(Qt.AlignCenter)
        prog_item.setForeground(QColor(COLOR_TEXT_SECONDARY))
        self.file_list.setItem(row, 2, prog_item)

        status_item = QTableWidgetItem("等待")
        status_item.setTextAlignment(Qt.AlignCenter)
        status_item.setForeground(QColor("#757575"))
        self.file_list.setItem(row, 3, status_item)

    def _on_item_scanned(self, path, size):
        row = self.row_map.get(path)
        if row is not None:
            show_size = self.qsettings.value("show_file_size", True, type=bool)
            size_str = format_size(size) if (show_size and size >= 0) else "-"
            item = self.file_list.item(row, 1)
            if item:
                item.setText(size_str)

    def remove_file_at(self, row):
        if 0 <= row < len(self.files):
            path = self.files.pop(row)
            self.row_map.pop(path, None)
            self.file_list.removeRow(row)
            self.row_map = {p: i for i, p in enumerate(self.files)}
            self._update_status()
            if not self.files:
                self.list_container.hide()
                self.toggle_list_btn.setText("v")
                self.drop_area.reset()
                self.global_progress.hide()

    def clear_files(self):
        self.files.clear()
        self.row_map.clear()
        self.file_list.setRowCount(0)
        self.list_container.hide()
        self.toggle_list_btn.setText("v")
        self.drop_area.reset()
        self.global_progress.hide()
        self._update_status()

    def toggle_file_list(self):
        if self.list_container.isVisible():
            self.list_container.hide()
            self.toggle_list_btn.setText("v")
        else:
            self._show_list()

    def _show_list(self):
        self.list_container.show()
        self.toggle_list_btn.setText("^")
        if self.file_list.rowCount() > 0:
            self.file_list.scrollToBottom()

    def _update_status(self):
        if not self.files:
            self.status_label.setText(" 提示: 队列为空")
        else:
            self.status_label.setText(f" 队列: {len(self.files)} 项任务")

    def show_settings(self):
        self.stacked.setCurrentWidget(self.settings_panel)

    def show_main_panel(self):
        self.stacked.setCurrentWidget(self.main_panel)

    def on_settings_changed(self):
        app = QApplication.instance()
        if hasattr(app, "floating_icon"):
            style = self.qsettings.value("floating_icon_style", "cat")
            if style == "none":
                app.floating_icon.hide()
                app.floating_icon.bubble.hide()
            else:
                app.floating_icon.icon_style = style
                app.floating_icon.show()
                app.floating_icon.update()

    def toggle_action(self):
        if self.thread and self.thread.isRunning():
            self.thread.stop()
            self.action_btn.setEnabled(False)
            self.action_btn.setText("正在中止...")
            return

        if not self.files:
            self.status_label.setText(" 提示: 队列为空")
            return

        if not self.confirm_pending:
            self.confirm_pending = True
            self.action_btn.setText("确认擦除 (不可逆)")
            self.action_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLOR_ACCENT_HOVER};
                    color: white;
                    border: none;
                    border-radius: 6px;
                    font-size: 14px;
                    font-weight: bold;
                    min-height: 40px;
                }}
            """)
            self.status_label.setText(" 警告: 请再次点击以确认擦除。")
            QTimer.singleShot(6000, self._reset_confirm_pending)
            return

        self.confirm_pending = False
        self._start_shred(self.files.copy())

    def _reset_confirm_pending(self):
        if self.confirm_pending:
            self.confirm_pending = False
            self.action_btn.setText("开始擦除")
            self.action_btn.setStyleSheet(f"""
                QPushButton {{
                    background-color: {COLOR_ACCENT};
                    color: white;
                    border: none;
                    border-radius: 6px;
                    font-size: 14px;
                    font-weight: bold;
                    min-height: 40px;
                }}
                QPushButton:hover {{ background-color: {COLOR_ACCENT_HOVER}; }}
            """)

    def shred_from_floating(self, paths):
        if self.thread and self.thread.isRunning():
            self.add_files(paths)
            self.show()
            self.raise_()
            return
        self.add_files(paths)
        self._start_shred(paths)

    def _start_shred(self, paths):
        if not paths:
            return
        if not self.list_container.isVisible():
            self._show_list()

        standard = self.qsettings.value("shred_standard", GUI_DEFAULT_STANDARD)
        if standard not in GUI_SHRED_STANDARDS:
            standard = GUI_DEFAULT_STANDARD

        self.global_progress.setValue(0)
        self.global_progress.show()

        self.thread = EraseThread(paths, standard)
        self.thread.progress.connect(self._on_progress)
        self.thread.file_done.connect(self._on_file_done)
        self.thread.file_failed.connect(self._on_file_failed)
        self.thread.status.connect(lambda s: self.status_label.setText(f" {s}"))
        self.thread.finished_all.connect(self._on_all_finished)

        self.action_btn.setText("中止任务")
        self.action_btn.setStyleSheet("""
            QPushButton {
                background-color: #373740;
                color: #FF5252;
                border: 1px solid #FF5252;
                border-radius: 6px;
                font-size: 14px;
                font-weight: bold;
                min-height: 40px;
            }
            QPushButton:hover { background-color: #D32F2F; color: white; }
        """)

        app = QApplication.instance()
        if hasattr(app, "floating_icon"):
            app.floating_icon.start_shredding(len(paths))

        self.thread.start()

    def _on_progress(self, path, percent):
        row = self.row_map.get(path)
        if row is not None:
            item = self.file_list.item(row, 2)
            if item:
                item.setText(f"{percent}%")

        total_p = 0
        for p in self.files:
            r = self.row_map.get(p)
            if r is not None:
                txt = self.file_list.item(r, 2).text()
                if txt == "100%":
                    total_p += 100
                elif txt.endswith("%"):
                    try:
                        total_p += int(txt[:-1])
                    except Exception:
                        pass
        avg_pct = int(total_p / len(self.files)) if self.files else 0
        self.global_progress.setValue(avg_pct)

        app = QApplication.instance()
        if hasattr(app, "floating_icon"):
            app.floating_icon.set_progress(avg_pct)

    def _on_file_done(self, path):
        row = self.row_map.get(path)
        if row is not None:
            self.file_list.item(row, 2).setText("100%")
            s = self.file_list.item(row, 3)
            s.setText("完成")
            s.setForeground(QColor(COLOR_SUCCESS))

    def _on_file_failed(self, path, reason):
        row = self.row_map.get(path)
        if row is not None:
            s = self.file_list.item(row, 3)
            s.setText("失败")
            s.setForeground(QColor("#E53935"))
            s.setToolTip(reason)

    def _on_all_finished(self, success, fail):
        self.action_btn.setText("开始擦除")
        self._reset_confirm_pending()
        self.action_btn.setEnabled(True)
        self.global_progress.hide()

        app = QApplication.instance()
        if hasattr(app, "floating_icon"):
            app.floating_icon.end_shredding(success > 0)

        if fail == 0 and success > 0:
            self.status_label.setText(f" 完成: 已擦除 {success} 个目标。")
            self.drop_area.show_success(success)
            self.has_shredded = True
            if self.qsettings.value("auto_clear", True, type=bool):
                QTimer.singleShot(1500, self.clear_files)
        elif success == 0:
            self.status_label.setText(f" 失败: {fail} 个目标无法完全擦除。")
        else:
            self.status_label.setText(f" 完成 (成功 {success} / 失败 {fail})")
            self.has_shredded = True

    def closeEvent(self, event):
        if self.thread and self.thread.isRunning():
            reply = QMessageBox.question(
                self,
                "任务执行中",
                "当前任务尚未结束，确认中止并退出吗？",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if reply != QMessageBox.Yes:
                event.ignore()
                return
            self.thread.stop()
            self.thread.wait(2000)

        if self._is_quitting:
            event.accept()
            return

        style = self.qsettings.value("floating_icon_style", "cat")
        if style != "none":
            app = QApplication.instance()
            if hasattr(app, "floating_icon") and app.floating_icon.isVisible():
                event.ignore()
                self.hide()
                self.status_label.setText(" 隐藏至后台")
                return
        event.accept()

    def quit_app(self):
        self._is_quitting = True
        if self.thread and self.thread.isRunning():
            self.thread.stop()
            self.thread.wait(2000)
        app = QApplication.instance()
        if hasattr(app, "floating_icon"):
            app.floating_icon.bubble.close()
            app.floating_icon.close()
        if hasattr(app, "tray_icon"):
            app.tray_icon.hide()
        app.quit()


def main_gui(initial_files=None):
    setup_logging()
    logging.info(f"{APP_NAME} {APP_VERSION} Init...")

    app = QApplication(sys.argv)
    app.setApplicationName(APP_NAME)
    app.setQuitOnLastWindowClosed(False)

    ico_path = get_resource_path("icon.ico")
    app_icon = QIcon(ico_path) if os.path.exists(ico_path) else app.style().standardIcon(QStyle.SP_TrashIcon)
    app.setWindowIcon(app_icon)

    app.setStyle("Fusion")
    app.setFont(QFont("Microsoft YaHei", 9))

    app.setStyleSheet(f"""
        QListView, QMenu {{
            background-color: #1A1A1E;
            color: #FFFFFF;
            border: 1px solid #2C2C35;
            selection-background-color: {COLOR_ACCENT};
            selection-color: #FFFFFF;
        }}
    """)

    qsettings = QSettings("QEraser", "QEraser")

    main_window = MainWindow()

    floating_icon = FloatingIcon(qsettings)
    app.floating_icon = floating_icon

    floating_icon.files_staged.connect(main_window.add_files)
    floating_icon.clear_staged.connect(main_window.clear_files)

    tray_icon = QSystemTrayIcon(app_icon, app)
    tray_menu = QMenu()
    tray_menu.setStyleSheet(f"""
        QMenu {{
            background-color: {COLOR_BG_DARK};
            border: 1px solid {COLOR_BORDER_DARK};
            border-radius: 8px;
            padding: 4px;
        }}
        QMenu::item {{
            padding: 6px 20px;
            border-radius: 4px;
            color: {COLOR_TEXT_PRIMARY};
        }}
        QMenu::item:selected {{
            background-color: {COLOR_BORDER_DARK};
            color: {COLOR_ACCENT};
        }}
        QMenu::separator {{
            height: 1px;
            background-color: {COLOR_BORDER_DARK};
            margin: 4px 6px;
        }}
    """)
    t_show = tray_menu.addAction("控制中心")
    t_cat = tray_menu.addAction("切换悬浮窗")
    tray_menu.addSeparator()
    t_quit = tray_menu.addAction("退出")

    t_show.triggered.connect(lambda: (main_window.showNormal(), main_window.raise_(), main_window.activateWindow()))
    t_cat.triggered.connect(lambda floating_icon=floating_icon: floating_icon.setVisible(not floating_icon.isVisible()))
    t_quit.triggered.connect(main_window.quit_app)

    tray_icon.setContextMenu(tray_menu)
    tray_icon.activated.connect(
        lambda r: (main_window.showNormal(), main_window.raise_(), main_window.activateWindow())
        if r == QSystemTrayIcon.DoubleClick
        else None
    )
    tray_icon.show()
    app.tray_icon = tray_icon

    floating_icon.files_dropped.connect(main_window.shred_from_floating)
    floating_icon.show_main_requested.connect(
        lambda: (main_window.showNormal(), main_window.raise_(), main_window.activateWindow())
    )
    floating_icon.settings_requested.connect(
        lambda: (main_window.showNormal(), main_window.raise_(), main_window.activateWindow(), main_window.show_settings())
    )
    floating_icon.quit_requested.connect(main_window.quit_app)

    paths_to_load = initial_files or []
    if len(sys.argv) > 1:
        external_paths = [arg for arg in sys.argv[1:] if os.path.exists(arg)]
        if external_paths:
            paths_to_load.extend(external_paths)

    if paths_to_load:
        main_window.add_files(paths_to_load)

    main_window.show()
    style = qsettings.value("floating_icon_style", "cat")
    if style != "none" and qsettings.value("show_floating_icon", True, type=bool):
        floating_icon.show()

    try:
        return app.exec()
    except Exception as e:
        log_exc(e)
        return 1


if __name__ == "__main__":
    sys.exit(main_gui())