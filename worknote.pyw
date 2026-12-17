# -*- coding: utf-8 -*-
"""桌面工作备忘：贴在桌面的轻量便签，边输入边自动保存，自动分点，支持开机自启。"""

import ctypes
from ctypes import wintypes
import faulthandler
import json
import os
import re
import shutil
import sys
import tempfile
import traceback
import winreg
from datetime import datetime

import tkinter as tk
from tkinter import filedialog

TITLE = "工作备忘"
APP_ID = "WorkNoteDesktop"
RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"

DEFAULT_DIR = os.path.join(os.environ.get("APPDATA") or os.path.expanduser("~"), APP_ID)
CONFIG_FILE = os.path.join(DEFAULT_DIR, "config.json")
UI_FILE = os.path.join(DEFAULT_DIR, "ui.json")
DATA_DIR = DEFAULT_DIR
DATA_FILE = os.path.join(DATA_DIR, "note.json")
BAK_FILE = os.path.join(DATA_DIR, "note.bak.json")
ERROR_LOG = os.path.join(DEFAULT_DIR, "error.log")

TRAY_CALLBACK_MSG = 0x8000 + 0x20


class _NOTIFYICONDATAW(ctypes.Structure):
    _fields_ = [
        ("cbSize", wintypes.DWORD),
        ("hWnd", ctypes.c_void_p),
        ("uID", wintypes.UINT),
        ("uFlags", wintypes.UINT),
        ("uCallbackMessage", wintypes.UINT),
        ("hIcon", ctypes.c_void_p),
        ("szTip", ctypes.c_wchar * 128),
        ("dwState", wintypes.DWORD),
        ("dwStateMask", wintypes.DWORD),
        ("szInfo", ctypes.c_wchar * 256),
        ("uVersion", wintypes.UINT),
        ("szInfoTitle", ctypes.c_wchar * 64),
        ("dwInfoFlags", wintypes.DWORD),
        ("guidItem", ctypes.c_byte * 16),
        ("hBalloonIcon", ctypes.c_void_p),
    ]


_user32 = ctypes.windll.user32
_kernel32 = ctypes.windll.kernel32
_shell32 = ctypes.windll.shell32
try:
    _user32.GetParent.argtypes = [ctypes.c_void_p]
    _user32.GetParent.restype = ctypes.c_void_p
    _user32.GetForegroundWindow.restype = ctypes.c_void_p
    _user32.SetWindowPos.argtypes = [
        ctypes.c_void_p, ctypes.c_void_p, ctypes.c_int, ctypes.c_int,
        ctypes.c_int, ctypes.c_int, ctypes.c_uint,
    ]
    _user32.SetWindowPos.restype = ctypes.c_int
    _user32.FindWindowW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
    _user32.FindWindowW.restype = ctypes.c_void_p
    _user32.ShowWindow.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _user32.ShowWindow.restype = ctypes.c_int
    _user32.SetForegroundWindow.argtypes = [ctypes.c_void_p]
    _user32.SetForegroundWindow.restype = ctypes.c_int
    _kernel32.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
    _kernel32.CreateMutexW.restype = ctypes.c_void_p
    _kernel32.GetLastError.restype = ctypes.c_uint
    _user32.GetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int]
    _user32.GetWindowLongW.restype = ctypes.c_long
    _user32.SetWindowLongW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_long]
    _user32.SetWindowLongW.restype = ctypes.c_long
    _user32.LoadIconW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    _user32.LoadIconW.restype = ctypes.c_void_p
    _user32.RegisterWindowMessageW.argtypes = [ctypes.c_wchar_p]
    _user32.RegisterWindowMessageW.restype = ctypes.c_uint
    _user32.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    _user32.GetCursorPos.restype = ctypes.c_int
    _shell32.Shell_NotifyIconW.argtypes = [wintypes.DWORD, ctypes.POINTER(_NOTIFYICONDATAW)]
    _shell32.Shell_NotifyIconW.restype = ctypes.c_int
except Exception:
    pass

PAPER = "#FFFDF5"
BG = "#FFF8E7"
FG = "#2F2A24"
MUTED = "#9A8F7A"
ACCENT = "#B5651D"
BORDER = "#E6D9BC"
BTN_BG = "#F0E4C8"
BTN_ACTIVE = "#E6D6AE"
OK_COLOR = "#5B8C5A"
ERR_COLOR = "#C0392B"

SAVE_DELAY_MS = 400
WINDOW_ALPHA = 0.88
DEFAULT_FONT_SIZE = 12
MIN_FONT_SIZE = 8
MAX_FONT_SIZE = 24

BULLET = "• "
BULLET_RE = re.compile(r"^([ \t]*)([•\-\*·])([ \t]+)(.*)$")
BULLET_ONLY_RE = re.compile(r"^[ \t]*[•\-\*·][ \t]*$")
NUMBER_RE = re.compile(r"^([ \t]*)(\d+)\.([ \t]+)(.*)$")
NUMBER_ONLY_RE = re.compile(r"^[ \t]*\d+\.[ \t]*$")
BACKSPACE_MARKER_RE = re.compile(r"^[ \t]*(?:[•\-\*·][ \t]+|\d+\.[ \t]+)$")
TIME_LINE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} (?:周[一二三四五六日] )?\d{2}:\d{2}$")
OLD_TIME_LINE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) (\d{2}:\d{2})$")
WEEKDAYS = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")


def format_time_line(dt):
    return f"{dt:%Y-%m-%d} {WEEKDAYS[dt.weekday()]} {dt:%H:%M}"


def upgrade_time_lines(content):
    """把旧格式时间行补上周几，返回 (新内容, 是否有改动)。"""
    out = []
    changed = False
    for line in content.split("\n"):
        if OLD_TIME_LINE_RE.match(line):
            try:
                dt = datetime.strptime(line, "%Y-%m-%d %H:%M")
                out.append(format_time_line(dt))
                changed = True
                continue
            except ValueError:
                pass
        out.append(line)
    return "\n".join(out), changed


# ---------- 配置与数据保存位置 ----------

def load_config():
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    return {}


def save_config(cfg):
    _atomic_write(CONFIG_FILE, json.dumps(cfg, ensure_ascii=False, indent=1))


def apply_data_dir(path):
    global DATA_DIR, DATA_FILE, BAK_FILE
    DATA_DIR = path
    DATA_FILE = os.path.join(path, "note.json")
    BAK_FILE = os.path.join(path, "note.bak.json")


def init_data_dir():
    """启动时按配置切换数据保存位置，目录不可用时回退默认位置。"""
    d = load_config().get("data_dir")
    if isinstance(d, str) and d.strip():
        try:
            os.makedirs(d, exist_ok=True)
            apply_data_dir(os.path.abspath(d))
        except OSError:
            pass


def switch_data_dir(new_dir, content):
    """把当前内容与旧数据备份迁移到新目录，并记住该位置。失败抛异常。"""
    new_dir = os.path.abspath(new_dir)
    os.makedirs(new_dir, exist_ok=True)
    new_data = os.path.join(new_dir, "note.json")
    new_bak = os.path.join(new_dir, "note.bak.json")
    src = DATA_FILE if os.path.exists(DATA_FILE) else (BAK_FILE if os.path.exists(BAK_FILE) else None)
    if src and os.path.normcase(os.path.abspath(src)) != os.path.normcase(new_data):
        try:
            shutil.copyfile(src, new_bak)
        except OSError:
            pass
    payload = {"content": content, "updated_at": datetime.now().isoformat(timespec="seconds")}
    _atomic_write(new_data, json.dumps(payload, ensure_ascii=False, indent=1))
    apply_data_dir(new_dir)
    cfg = load_config()
    cfg["data_dir"] = new_dir
    save_config(cfg)


# ---------- 数据存储 ----------

def _atomic_write(path, text):
    folder = os.path.dirname(path)
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=folder, suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            f.write(text)
            f.flush()
            os.fsync(f.fileno())
        os.replace(tmp, path)
    except Exception:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


def save_note(content):
    if os.path.exists(DATA_FILE):
        try:
            shutil.copyfile(DATA_FILE, BAK_FILE)
        except OSError:
            pass
    payload = {"content": content, "updated_at": datetime.now().isoformat(timespec="seconds")}
    _atomic_write(DATA_FILE, json.dumps(payload, ensure_ascii=False, indent=1))


def load_note():
    """返回 (内容, 最后保存时间字符串或 None)，主文件损坏时回退到备份文件。"""
    for path in (DATA_FILE, BAK_FILE):
        try:
            with open(path, "r", encoding="utf-8") as f:
                data = json.load(f)
            if isinstance(data, dict) and isinstance(data.get("content"), str):
                return data["content"], data.get("updated_at")
        except Exception:
            continue
    return "", None


# ---------- 开机自启（当前用户注册表 Run 项） ----------

def autostart_command():
    exe = sys.executable
    pyw = os.path.join(os.path.dirname(exe), "pythonw.exe")
    if os.path.exists(pyw):
        exe = pyw
    return f'"{exe}" "{os.path.abspath(__file__)}"'


def is_autostart_enabled():
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_READ) as k:
            val, _ = winreg.QueryValueEx(k, APP_ID)
        return os.path.normcase(str(val)) == os.path.normcase(autostart_command())
    except OSError:
        return False


def set_autostart(enable):
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY, 0, winreg.KEY_SET_VALUE) as k:
        if enable:
            winreg.SetValueEx(k, APP_ID, 0, winreg.REG_SZ, autostart_command())
        else:
            try:
                winreg.DeleteValue(k, APP_ID)
            except FileNotFoundError:
                pass


# ---------- 窗口位置与偏好记忆 ----------

def load_ui_state():
    try:
        with open(UI_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        if isinstance(data, dict) and all(isinstance(data.get(k), int) for k in ("x", "y", "w", "h")):
            return data
    except Exception:
        pass
    return {}


def save_ui_state(x, y, w, h, auto_bullet, hide_titlebar, alpha=WINDOW_ALPHA,
                  font_size=DEFAULT_FONT_SIZE, lock_window=False):
    try:
        payload = {
            "x": x,
            "y": y,
            "w": w,
            "h": h,
            "auto_bullet": bool(auto_bullet),
            "hide_titlebar": bool(hide_titlebar),
            "alpha": round(float(alpha), 2),
            "font_size": int(font_size),
            "lock_window": bool(lock_window),
        }
        _atomic_write(UI_FILE, json.dumps(payload))
    except Exception:
        pass


def clamp_alpha(value, default=WINDOW_ALPHA):
    try:
        v = float(value)
    except (TypeError, ValueError):
        return default
    return max(0.4, min(1.0, round(v, 2)))


def clamp_font_size(value, default=DEFAULT_FONT_SIZE):
    try:
        v = int(round(float(value)))
    except (TypeError, ValueError):
        return default
    return max(MIN_FONT_SIZE, min(MAX_FONT_SIZE, v))


# ---------- 单实例 ----------

_mutex_handle = None


def already_running():
    global _mutex_handle
    _mutex_handle = _kernel32.CreateMutexW(None, False, "Local\\" + APP_ID)
    return _kernel32.GetLastError() == 183


def focus_existing_window():
    hwnd = _user32.FindWindowW(None, TITLE)
    if hwnd:
        _user32.ShowWindow(hwnd, 9)
        _user32.SetForegroundWindow(hwnd)


# ---------- 错误日志（pythonw 无控制台，避免回调异常导致静默退出） ----------

_log_file_handle = None


def log_error(text):
    try:
        os.makedirs(DEFAULT_DIR, exist_ok=True)
        if os.path.exists(ERROR_LOG) and os.path.getsize(ERROR_LOG) > 512 * 1024:
            try:
                os.replace(ERROR_LOG, ERROR_LOG + ".old")
            except OSError:
                pass
        with open(ERROR_LOG, "a", encoding="utf-8") as f:
            f.write(f"[{datetime.now():%Y-%m-%d %H:%M:%S}] {str(text).rstrip()}\n")
    except Exception:
        pass


def setup_error_logging():
    """pythonw 下 sys.stdout/sys.stderr 为 None：改写到日志文件，并开启崩溃转储。"""
    global _log_file_handle
    try:
        os.makedirs(DEFAULT_DIR, exist_ok=True)
        if _log_file_handle is None:
            _log_file_handle = open(ERROR_LOG, "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = _log_file_handle
        if sys.stderr is None:
            sys.stderr = _log_file_handle
        try:
            faulthandler.enable(file=_log_file_handle, all_threads=True)
        except Exception:
            pass
    except Exception:
        pass

    def hook(exc_type, exc, tb):
        try:
            log_error("".join(traceback.format_exception(exc_type, exc, tb)))
        except Exception:
            pass

    sys.excepthook = hook


# ---------- 界面 ----------

class NoteApp:
    def __init__(self, root):
        self.root = root
        self.save_job = None
        self.focus_job = None
        self.date_job = None
        self.back_job = None
        self._drag_off = None
        self._resize_origin = None
        self.settings_win = None
        self.path_label = None
        self.settings_msg = None
        self.alpha_label = None
        self.font_label = None
        self._old_proc = None
        self._wndproc_cb = None
        self._hook_hwnd = None
        self.tray_job = None
        self._tray_added = False
        self._tray_nid = None
        self._tray_icon = None
        self._tray_event = None
        self._tray_menu = None
        self._taskbar_created_msg = 0
        self.ui_state = load_ui_state()
        self.auto_bullet_var = tk.BooleanVar(value=bool(self.ui_state.get("auto_bullet", True)))
        self.hide_titlebar_var = tk.BooleanVar(value=bool(self.ui_state.get("hide_titlebar", False)))
        self.lock_var = tk.BooleanVar(value=bool(self.ui_state.get("lock_window", False)))
        self.alpha_var = tk.DoubleVar(value=clamp_alpha(self.ui_state.get("alpha", WINDOW_ALPHA)))
        self.editor_font_size = clamp_font_size(self.ui_state.get("font_size", DEFAULT_FONT_SIZE))
        self.autostart_var = tk.BooleanVar(value=is_autostart_enabled())
        self.frameless = bool(self.hide_titlebar_var.get())
        self._locked = bool(self.lock_var.get())
        root.report_callback_exception = self._report_callback_exception

        root.title(TITLE)
        root.configure(bg=BG)
        try:
            root.attributes("-alpha", self.alpha_var.get())
        except Exception:
            pass
        if self.frameless:
            root.overrideredirect(True)
        self._restore_geometry()
        root.minsize(360, 240)
        root.resizable(not self.lock_var.get(), not self.lock_var.get())
        root.protocol("WM_DELETE_WINDOW", self.on_close)

        self.title_font = ("Microsoft YaHei UI", 11, "bold")
        self.body_font = ("Microsoft YaHei UI", self.editor_font_size)
        self.small_font = ("Microsoft YaHei UI", 9)

        self._build_header()
        self._build_footer()
        self._build_editor()
        self._update_frame_controls()
        self._load_content()

        # 失去焦点时沉到所有窗口下方，保持贴在桌面上
        root.bind("<FocusOut>", self.on_window_focus_out)
        self._schedule_back(120)
        try:
            self._taskbar_created_msg = _user32.RegisterWindowMessageW("TaskbarCreated")
        except Exception:
            self._taskbar_created_msg = 0
        self.tray_job = self.root.after(120, self._poll_tray)

    def _restore_geometry(self):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        state = self.ui_state
        if all(k in state for k in ("x", "y", "w", "h")):
            w = max(360, min(state["w"], sw))
            h = max(240, min(state["h"], sh))
            x = max(0, min(state["x"], sw - w))
            y = max(0, min(state["y"], sh - h))
        else:
            w, h = 440, 540
            x, y = sw - w - 60, 80
        self.root.geometry(f"{w}x{h}+{x}+{y}")

    def _build_header(self):
        header = tk.Frame(self.root, bg=BG, cursor="fleur")
        header.pack(side="top", fill="x", padx=14, pady=(10, 6))
        title_label = tk.Label(header, text=TITLE, font=self.title_font, bg=BG, fg=ACCENT, cursor="fleur")
        title_label.pack(side="left")
        today = datetime.now().strftime("%Y-%m-%d  %a")
        self.date_label = tk.Label(header, text=today, font=self.small_font, bg=BG, fg=MUTED, cursor="fleur")
        self.date_label.pack(side="right", padx=(6, 0))
        self.close_btn = tk.Label(header, text="×", font=self.title_font, bg=BG, fg=MUTED, cursor="hand2")
        self.close_btn.bind("<Button-1>", lambda e: self.on_close())
        self.close_btn.bind("<Enter>", lambda e: self.close_btn.configure(fg=ERR_COLOR))
        self.close_btn.bind("<Leave>", lambda e: self.close_btn.configure(fg=MUTED))
        self.header_drag_widgets = (header, title_label, self.date_label)
        for widget in self.header_drag_widgets:
            widget.bind("<ButtonPress-1>", self._start_drag)
            widget.bind("<B1-Motion>", self._on_drag)
            widget.bind("<ButtonRelease-1>", self._end_drag)

    def _build_editor(self):
        wrap = tk.Frame(self.root, bg=BG)
        wrap.pack(fill="both", expand=True, padx=14, pady=(0, 6))

        self.text = tk.Text(
            wrap,
            height=1,
            width=1,
            wrap="word",
            undo=True,
            maxundo=-1,
            autoseparators=True,
            font=self.body_font,
            bg=PAPER,
            fg=FG,
            insertbackground=ACCENT,
            insertwidth=2,
            selectbackground="#F3D9A4",
            selectforeground=FG,
            relief="flat",
            bd=0,
            highlightthickness=1,
            highlightbackground=BORDER,
            highlightcolor=ACCENT,
            padx=14,
            pady=12,
            spacing1=2,
            spacing3=4,
        )
        scroll = tk.Scrollbar(
            wrap,
            orient="vertical",
            command=self.text.yview,
            bg=BG,
            troughcolor=BG,
            activebackground=ACCENT,
            relief="flat",
            bd=0,
            highlightthickness=0,
            width=10,
        )
        self.text.configure(yscrollcommand=scroll.set)
        self.text.tag_configure("time", foreground=ACCENT, font=("Microsoft YaHei UI", self.editor_font_size, "bold"))
        scroll.pack(side="right", fill="y")
        self.text.pack(side="left", fill="both", expand=True)

        self.text.bind("<<Modified>>", self.on_modified)
        self.text.bind("<FocusOut>", self.on_focus_out)
        self.text.bind("<Control-s>", self.on_manual_save)
        self.text.bind("<Control-S>", self.on_manual_save)
        self.text.bind("<Return>", self.on_return)
        self.text.bind("<BackSpace>", self.on_backspace)
        self.text.bind("<KeyPress>", self.on_keypress)
        self.text.bind("<Delete>", self.on_delete_key)
        self.text.bind("<<Cut>>", self.on_cut)
        self.text.bind("<<Clear>>", self.on_clear)
        self.text.bind("<<Paste>>", self.on_paste)

    def _build_footer(self):
        footer = tk.Frame(self.root, bg=BG)
        footer.pack(side="bottom", fill="x", padx=14, pady=(0, 8))

        # 右下角拖拽调整大小
        self.grip = tk.Canvas(footer, width=12, height=12, bg=BG, highlightthickness=0, bd=0, cursor="size_nw_se")
        self.grip.create_line(11, 5, 5, 11, fill=MUTED)
        self.grip.create_line(11, 9, 9, 11, fill=MUTED)
        self.grip.pack(side="right", padx=(4, 0))
        self.grip.bind("<ButtonPress-1>", self._start_resize)
        self.grip.bind("<B1-Motion>", self._on_resize)

        tk.Button(
            footer,
            text="设置",
            command=self.open_settings,
            font=self.small_font,
            bg=BTN_BG,
            fg=FG,
            activebackground=BTN_ACTIVE,
            activeforeground=FG,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=8,
            pady=2,
            cursor="hand2",
        ).pack(side="right", padx=(0, 6))

        tk.Button(
            footer,
            text="插入时间",
            command=self.insert_time,
            font=self.small_font,
            bg=BTN_BG,
            fg=FG,
            activebackground=BTN_ACTIVE,
            activeforeground=FG,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=6,
            pady=2,
            cursor="hand2",
        ).pack(side="right", padx=(0, 6))

        # 状态放最后打包，空间不足时只裁剪状态文字，不挤掉按钮
        self.status_label = tk.Label(footer, text="", font=self.small_font, bg=BG, fg=MUTED, anchor="w")
        self.status_label.pack(side="left")

    # ---------- 内容加载与保存 ----------

    def _load_content(self):
        content, updated_at = load_note()
        content, migrated = upgrade_time_lines(content)
        if migrated:
            try:
                save_note(content)
            except Exception:
                pass
        if content:
            self.text.insert("1.0", content)
            self._highlight_times()
            self.text.edit_reset()
            self.text.edit_modified(False)
            self.text.mark_set("insert", "end-1c")
            self.text.see("insert")
            try:
                t = datetime.fromisoformat(updated_at).strftime("%H:%M")
                self.set_status(f"上次保存 {t}", MUTED)
            except Exception:
                self.set_status("已恢复上次内容", MUTED)
        else:
            self.set_status("内容会自动保存", MUTED)
        self.update_date()
        self.text.focus_set()

    def set_status(self, msg, color=MUTED):
        self.status_label.configure(text=msg, fg=color)

    def update_date(self):
        self.date_label.configure(text=datetime.now().strftime("%Y-%m-%d  %a"))
        self.date_job = self.root.after(60000, self.update_date)

    def schedule_save(self, delay=SAVE_DELAY_MS):
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
        self.save_job = self.root.after(delay, self.save_now)

    def save_now(self):
        self.save_job = None
        content = self.text.get("1.0", "end-1c")
        try:
            save_note(content)
        except Exception as e:
            self.set_status(f"保存失败：{e}", ERR_COLOR)
            self.schedule_save(2000)
            return
        self.set_status("已保存 " + datetime.now().strftime("%H:%M"), OK_COLOR)

    def on_modified(self, event=None):
        if not self.text.edit_modified():
            return
        self.text.edit_modified(False)
        self._highlight_times()
        self.set_status("正在保存…", MUTED)
        self.schedule_save()

    def on_focus_out(self, event=None):
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
            self.save_now()

    def on_manual_save(self, event=None):
        if self.save_job is not None:
            self.root.after_cancel(self.save_job)
        self.save_now()
        return "break"

    # ---------- 自动分点 ----------

    def on_return(self, event=None):
        text = self.text
        if text.tag_ranges("sel"):
            if not self._check_selection_replace("\n"):
                self._blocked_feedback()
                return "break"
            text.delete("sel.first", "sel.last")
        insert_pos = text.index("insert")
        if not self._insert_allowed(insert_pos, "\n"):
            self._blocked_feedback()
            return "break"
        if not self.auto_bullet_var.get():
            text.insert(insert_pos, "\n")
            return "break"
        line_start = text.index("insert linestart")
        line_end = text.index("insert lineend")
        full = text.get(line_start, line_end)
        before = text.get(line_start, "insert")

        # 空条目再回车：结束列表并去掉标记
        if BULLET_ONLY_RE.match(full) or NUMBER_ONLY_RE.match(full):
            indent_len = len(full) - len(full.lstrip(" \t"))
            text.delete(f"{line_start}+{indent_len}c", line_end)
            return "break"

        m_b = BULLET_RE.match(before)
        if m_b:
            indent, marker, space, _ = m_b.groups()
            if marker != "•" or space != " ":
                start = f"{line_start}+{len(indent)}c"
                end = f"{line_start}+{len(indent) + 1 + len(space)}c"
                text.delete(start, end)
                text.insert(start, BULLET)
            text.insert("insert", "\n" + indent + BULLET)
            return "break"

        m_n = NUMBER_RE.match(before)
        if m_n:
            indent, num, _, _ = m_n.groups()
            text.insert("insert", f"\n{indent}{int(num) + 1}. ")
            return "break"

        # 空行正常换行，避免空行也陷入列表
        if full.strip() == "":
            return None
        indent = before[:len(before) - len(before.lstrip(" \t"))]
        text.insert("insert", "\n" + indent + BULLET)
        return "break"

    def on_backspace(self, event=None):
        text = self.text
        if text.tag_ranges("sel"):
            s, e = text.index("sel.first"), text.index("sel.last")
            es, ee = self._expand_delete_range(s, e)
            if (str(es), str(ee)) != (s, e):
                text.delete(es, ee)
                return "break"
            return None
        insert = text.index("insert")
        if text.compare(insert, "<=", "1.0"):
            return "break"
        # 时间行行首退格会把它和上一行粘连，直接拦截
        ranges = text.tag_ranges("locked")
        for j in range(0, len(ranges), 2):
            if text.compare(insert, "==", str(ranges[j])):
                self._blocked_feedback()
                return "break"
        s = text.index(f"{insert} - 1c")
        es, ee = self._expand_delete_range(s, insert)
        if (str(es), str(ee)) != (s, insert):
            # 删到时间行时整行删除，不允许只改其中一部分
            text.delete(es, ee)
            return "break"
        if self.auto_bullet_var.get():
            line_start = text.index("insert linestart")
            before = text.get(line_start, "insert")
            # 光标紧跟行首标记时，退格一次删掉整个标记
            if BACKSPACE_MARKER_RE.match(before):
                text.delete(line_start, "insert")
                return "break"
        return None

    def _report_callback_exception(self, exc, val, tb):
        """界面回调异常只记录日志并在状态栏提示，不再让进程退出。"""
        try:
            log_error("".join(traceback.format_exception(exc, val, tb)))
        except Exception:
            pass
        try:
            self.set_status("出现异常，已记录日志", ERR_COLOR)
        except Exception:
            pass

    # ---------- 贴桌面（沉底，不覆盖其他窗口） ----------

    def _top_hwnd(self):
        wid = self.root.winfo_id()
        return _user32.GetParent(wid) or wid

    def _schedule_back(self, delay):
        if self.back_job is not None:
            try:
                self.root.after_cancel(self.back_job)
            except Exception:
                pass
        self.back_job = self.root.after(delay, self._do_send_to_back)

    def _do_send_to_back(self):
        self.back_job = None
        try:
            if self.root.winfo_exists():
                self._install_lock_hook()
                self._hide_from_taskbar()
                self._add_tray_icon()
                self.send_to_back()
        except Exception:
            pass

    def _hide_from_taskbar(self):
        """不占任务栏按钮（由右下角托盘图标代替）。"""
        try:
            hwnd = self._top_hwnd()
            ex = _user32.GetWindowLongW(hwnd, -20)
            want = (ex & ~0x00040000) | 0x00000080  # 去掉 WS_EX_APPWINDOW，加上 WS_EX_TOOLWINDOW
            if want == ex:
                return
            _user32.SetWindowLongW(hwnd, -20, want)
            if self.root.state() == "normal":
                # 隐藏再显示让任务栏移除按钮（不激活窗口）
                _user32.ShowWindow(hwnd, 0)
                _user32.ShowWindow(hwnd, 8)
                _user32.SetWindowLongW(hwnd, -20, want)
        except Exception:
            pass

    # ---------- 右下角托盘图标 ----------

    def _add_tray_icon(self):
        try:
            if self._tray_added:
                return
            hwnd = self._top_hwnd()
            if not hwnd:
                return
            if self._tray_icon is None:
                self._tray_icon = _user32.LoadIconW(None, 32512)  # 系统默认应用图标
            nid = _NOTIFYICONDATAW()
            nid.cbSize = ctypes.sizeof(_NOTIFYICONDATAW)
            nid.hWnd = hwnd
            nid.uID = 1
            nid.uFlags = 0x1 | 0x2 | 0x4  # NIF_MESSAGE | NIF_ICON | NIF_TIP
            nid.uCallbackMessage = TRAY_CALLBACK_MSG
            nid.hIcon = self._tray_icon
            nid.szTip = "工作备忘（左键显示，右键菜单）"
            ok = _shell32.Shell_NotifyIconW(0, ctypes.byref(nid))  # NIM_ADD
            if not ok:
                ok = _shell32.Shell_NotifyIconW(1, ctypes.byref(nid))  # 已存在则 NIM_MODIFY
            if ok:
                self._tray_nid = nid
                self._tray_added = True
        except Exception:
            pass

    def _remove_tray_icon(self):
        try:
            if self._tray_added and self._tray_nid is not None:
                _shell32.Shell_NotifyIconW(2, ctypes.byref(self._tray_nid))  # NIM_DELETE
        except Exception:
            pass
        self._tray_added = False

    def _poll_tray(self):
        self.tray_job = None
        if not self.root.winfo_exists():
            return
        try:
            if not self._tray_added:
                self._add_tray_icon()
            ev = self._tray_event
            self._tray_event = None
            if ev == "left":
                self.show_window()
            elif ev == "right":
                self._popup_tray_menu()
        except Exception:
            log_error(traceback.format_exc())
        finally:
            try:
                if self.root.winfo_exists():
                    self.tray_job = self.root.after(120, self._poll_tray)
            except Exception:
                pass

    def _popup_tray_menu(self):
        if self._tray_menu is None:
            menu = tk.Menu(self.root, tearoff=0)
            menu.add_command(label="显示便签", command=self.show_window)
            menu.add_command(label="隐藏便签", command=self.hide_window)
            menu.add_separator()
            menu.add_command(label="退出", command=self.on_close)
            self._tray_menu = menu
        pt = wintypes.POINT()
        _user32.GetCursorPos(ctypes.byref(pt))
        try:
            self._tray_menu.tk_popup(pt.x, pt.y)
        finally:
            try:
                self._tray_menu.grab_release()
            except Exception:
                pass

    def show_window(self):
        try:
            self.root.deiconify()
            self.root.update_idletasks()
            hwnd = self._top_hwnd()
            _user32.ShowWindow(hwnd, 5)  # SW_SHOW
            _user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0040)  # 置顶显示、不改位置大小
            _user32.SetForegroundWindow(hwnd)
            self._hide_from_taskbar()
            self.text.focus_set()
        except Exception:
            pass

    def hide_window(self):
        try:
            self._persist_ui_state()
            self.root.withdraw()
        except Exception:
            pass

    def send_to_back(self):
        try:
            hwnd = self._top_hwnd()
            _user32.SetWindowPos(hwnd, 1, 0, 0, 0, 0, 0x0001 | 0x0002 | 0x0010)  # HWND_BOTTOM, 不改位置大小、不抢焦点
        except Exception:
            try:
                self.root.lower()
            except Exception:
                pass

    def on_window_focus_out(self, event=None):
        if self.focus_job is None:
            self.focus_job = self.root.after(80, self._after_focus_check)

    def _after_focus_check(self):
        self.focus_job = None
        try:
            if not self.root.winfo_exists():
                return
            fg = _user32.GetForegroundWindow()
            if fg != self._top_hwnd():
                if self.save_job is not None:
                    self.root.after_cancel(self.save_job)
                    self.save_now()
                self.send_to_back()
        except Exception:
            pass

    # ---------- 底部操作 ----------

    def toggle_auto_bullet(self):
        self._persist_ui_state()

    def toggle_autostart(self):
        want = bool(self.autostart_var.get())
        try:
            set_autostart(want)
        except Exception as e:
            self.autostart_var.set(not want)
            self.set_status("自启动设置失败", ERR_COLOR)
            return
        self.set_status("已开启开机自启" if want else "已关闭开机自启", OK_COLOR)

    # ---------- 设置小弹框 ----------

    def open_settings(self):
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()
            self.settings_win.focus_force()
            return
        win = tk.Toplevel(self.root)
        self.settings_win = win
        win.title("设置")
        win.configure(bg=BG)
        win.resizable(False, False)
        try:
            win.attributes("-alpha", 0.97)
        except Exception:
            pass
        win.protocol("WM_DELETE_WINDOW", self._close_settings)
        w, h = 360, 462
        sw, sh = win.winfo_screenwidth(), win.winfo_screenheight()
        x = min(max(0, self.root.winfo_x() + 40), max(0, sw - w))
        y = min(max(0, self.root.winfo_y() + 60), max(0, sh - h))
        win.geometry(f"{w}x{h}+{x}+{y}")

        body = tk.Frame(win, bg=BG)
        body.pack(fill="both", expand=True, padx=18, pady=14)

        tk.Label(body, text="设置", font=self.title_font, bg=BG, fg=ACCENT).pack(anchor="w")
        tk.Frame(body, height=1, bg=BORDER).pack(fill="x", pady=(6, 8))

        row_font = ("Microsoft YaHei UI", 10)
        self._settings_check(body, "自动分点", self.auto_bullet_var, self.toggle_auto_bullet, "回车自动续点", row_font)
        self._settings_check(body, "隐藏标题栏", self.hide_titlebar_var, self.toggle_titlebar, "只留桌面便签", row_font)
        self._settings_check(body, "锁定窗口", self.lock_var, self.toggle_lock_window, "不可拖动/缩放", row_font)
        self._settings_check(body, "开机自启", self.autostart_var, self.toggle_autostart, "登录后自动运行", row_font)

        alpha_row = tk.Frame(body, bg=BG)
        alpha_row.pack(fill="x", pady=(8, 0))
        tk.Label(alpha_row, text="窗口透明度", font=row_font, bg=BG, fg=FG).pack(side="left")
        self.alpha_label = tk.Label(
            alpha_row,
            text=f"{int(round(self.alpha_var.get() * 100))}%",
            font=self.small_font,
            bg=BG,
            fg=ACCENT,
            width=4,
            anchor="e",
        )
        self.alpha_label.pack(side="right")
        self.alpha_scale = tk.Scale(
            alpha_row,
            from_=40,
            to=100,
            orient="horizontal",
            resolution=1,
            showvalue=0,
            command=self.on_alpha_change,
            length=140,
            bg=BG,
            troughcolor="#EADFC5",
            activebackground=ACCENT,
            highlightthickness=0,
            bd=0,
            sliderrelief="flat",
            width=8,
            sliderlength=18,
            cursor="hand2",
        )
        self.alpha_scale.set(round(self.alpha_var.get() * 100))
        self.alpha_scale.pack(side="right", padx=(0, 4))

        font_row = tk.Frame(body, bg=BG)
        font_row.pack(fill="x", pady=(2, 0))
        tk.Label(font_row, text="字体大小", font=row_font, bg=BG, fg=FG).pack(side="left")
        self.font_label = tk.Label(
            font_row,
            text=str(self.editor_font_size),
            font=self.small_font,
            bg=BG,
            fg=ACCENT,
            width=4,
            anchor="e",
        )
        self.font_label.pack(side="right")
        self.font_scale = tk.Scale(
            font_row,
            from_=MIN_FONT_SIZE,
            to=MAX_FONT_SIZE,
            orient="horizontal",
            resolution=1,
            showvalue=0,
            command=self.on_font_size_change,
            length=140,
            bg=BG,
            troughcolor="#EADFC5",
            activebackground=ACCENT,
            highlightthickness=0,
            bd=0,
            sliderrelief="flat",
            width=8,
            sliderlength=18,
            cursor="hand2",
        )
        self.font_scale.set(self.editor_font_size)
        self.font_scale.pack(side="right", padx=(0, 4))

        tk.Label(body, text="数据保存位置", font=("Microsoft YaHei UI", 10, "bold"), bg=BG, fg=FG).pack(anchor="w", pady=(10, 4))
        self.path_label = tk.Label(
            body,
            text=DATA_DIR,
            font=self.small_font,
            bg=PAPER,
            fg=FG,
            anchor="w",
            justify="left",
            wraplength=304,
            padx=8,
            pady=6,
            highlightthickness=1,
            highlightbackground=BORDER,
        )
        self.path_label.pack(fill="x")

        btn_row = tk.Frame(body, bg=BG)
        btn_row.pack(fill="x", pady=(8, 0))
        self._dialog_button(btn_row, "更改位置", self.choose_data_dir).pack(side="left")
        self._dialog_button(btn_row, "打开文件夹", self.open_data_dir).pack(side="left", padx=(8, 0))
        self._dialog_button(btn_row, "完成", self._close_settings).pack(side="right")

        self.settings_msg = tk.Label(body, text="", font=self.small_font, bg=BG, fg=MUTED, anchor="w")
        self.settings_msg.pack(fill="x", pady=(8, 0))

    def _settings_check(self, parent, text, var, command, hint, font):
        row = tk.Frame(parent, bg=BG)
        row.pack(fill="x", pady=2)
        tk.Checkbutton(
            row,
            text=text,
            variable=var,
            command=command,
            font=font,
            bg=BG,
            fg=FG,
            activebackground=BG,
            activeforeground=FG,
            selectcolor=PAPER,
            bd=0,
            highlightthickness=0,
            padx=0,
            pady=0,
            cursor="hand2",
        ).pack(side="left")
        tk.Label(row, text=hint, font=self.small_font, bg=BG, fg=MUTED).pack(side="right")

    def _dialog_button(self, parent, text, command):
        return tk.Button(
            parent,
            text=text,
            command=command,
            font=self.small_font,
            bg=BTN_BG,
            fg=FG,
            activebackground=BTN_ACTIVE,
            activeforeground=FG,
            relief="flat",
            bd=0,
            highlightthickness=0,
            padx=10,
            pady=3,
            cursor="hand2",
        )

    def _close_settings(self):
        if self.settings_win is not None:
            try:
                self.settings_win.destroy()
            except Exception:
                pass
        self.settings_win = None
        self.path_label = None
        self.settings_msg = None
        self.alpha_label = None
        self.font_label = None

    def on_font_size_change(self, value):
        try:
            size = clamp_font_size(float(value), self.editor_font_size)
        except (TypeError, ValueError):
            size = self.editor_font_size
        self.editor_font_size = size
        self.body_font = ("Microsoft YaHei UI", size)
        self.text.configure(font=self.body_font)
        self.text.tag_configure("time", foreground=ACCENT, font=("Microsoft YaHei UI", size, "bold"))
        if self.font_label is not None:
            try:
                self.font_label.configure(text=str(size))
            except Exception:
                pass
        self._persist_ui_state()

    def on_alpha_change(self, value):
        try:
            percent = float(value)
        except (TypeError, ValueError):
            percent = self.alpha_var.get() * 100
        alpha = clamp_alpha(percent / 100.0, self.alpha_var.get())
        self.alpha_var.set(alpha)
        try:
            self.root.attributes("-alpha", alpha)
        except Exception:
            pass
        if self.alpha_label is not None:
            try:
                self.alpha_label.configure(text=f"{int(round(alpha * 100))}%")
            except Exception:
                pass
        self._persist_ui_state()

    def _set_settings_msg(self, msg, color=MUTED):
        if self.settings_msg is not None:
            try:
                self.settings_msg.configure(text=msg, fg=color)
            except Exception:
                pass

    def choose_data_dir(self):
        init = DATA_DIR if os.path.isdir(DATA_DIR) else ""
        chosen = filedialog.askdirectory(parent=self.settings_win, initialdir=init, title="选择数据保存位置")
        if not chosen:
            return
        self.apply_new_data_dir(chosen)

    def apply_new_data_dir(self, new_dir):
        old_desc = DATA_DIR
        try:
            switch_data_dir(new_dir, self.text.get("1.0", "end-1c"))
        except Exception as e:
            self._set_settings_msg(f"更改失败：{e}", ERR_COLOR)
            return False
        if os.path.normcase(os.path.abspath(new_dir)) == os.path.normcase(os.path.abspath(old_desc)):
            self._set_settings_msg("位置未变化", MUTED)
        else:
            self._set_settings_msg("已保存到新位置，旧目录文件保留为副本", OK_COLOR)
        if self.path_label is not None:
            try:
                self.path_label.configure(text=DATA_DIR)
            except Exception:
                pass
        self.set_status("保存位置已更新", OK_COLOR)
        return True

    def open_data_dir(self):
        try:
            os.makedirs(DATA_DIR, exist_ok=True)
            os.startfile(DATA_DIR)
        except Exception as e:
            self._set_settings_msg(f"打开失败：{e}", ERR_COLOR)

    def _persist_ui_state(self):
        if self.root.state() == "normal":
            save_ui_state(
                self.root.winfo_x(),
                self.root.winfo_y(),
                self.root.winfo_width(),
                self.root.winfo_height(),
                self.auto_bullet_var.get(),
                self.hide_titlebar_var.get(),
                round(self.alpha_var.get(), 2),
                self.editor_font_size,
                self.lock_var.get(),
            )

    # ---------- 标题栏隐藏 / 显示、拖动与缩放 ----------

    def _update_frame_controls(self):
        if self.frameless:
            self.close_btn.pack(side="right")
        else:
            self.close_btn.pack_forget()
        locked = bool(self._locked)
        for widget in self.header_drag_widgets:
            widget.configure(cursor="arrow" if locked else "fleur")
        if locked:
            self.grip.configure(cursor="arrow")
            for item in self.grip.find_all():
                self.grip.itemconfigure(item, fill="#E0D5BC")
        else:
            self.grip.configure(cursor="size_nw_se")
            for item in self.grip.find_all():
                self.grip.itemconfigure(item, fill=MUTED)

    def toggle_lock_window(self):
        locked = bool(self.lock_var.get())
        self._locked = locked
        try:
            self.root.resizable(not locked, not locked)
        except Exception:
            pass
        self._drag_off = None
        self._resize_origin = None
        self._update_frame_controls()
        self._persist_ui_state()

    def toggle_titlebar(self):
        self._apply_frameless(bool(self.hide_titlebar_var.get()))
        self._persist_ui_state()
        if self.settings_win is not None and self.settings_win.winfo_exists():
            self.settings_win.lift()

    def _apply_frameless(self, hide):
        root = self.root
        x, y = root.winfo_x(), root.winfo_y()
        w, h = root.winfo_width(), root.winfo_height()
        self.frameless = hide
        root.withdraw()
        root.update_idletasks()
        root.overrideredirect(hide)
        root.deiconify()
        root.geometry(f"{w}x{h}+{x}+{y}")
        try:
            root.resizable(not self.lock_var.get(), not self.lock_var.get())
        except Exception:
            pass
        self._update_frame_controls()
        self.text.focus_set()
        self._schedule_back(40)

    def _start_drag(self, event):
        if self.lock_var.get():
            return
        self._drag_off = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def _on_drag(self, event):
        if self.lock_var.get() or not self._drag_off:
            return
        x = event.x_root - self._drag_off[0]
        y = event.y_root - self._drag_off[1]
        self.root.geometry(f"+{x}+{y}")

    def _end_drag(self, event):
        self._drag_off = None
        self._persist_ui_state()

    def _start_resize(self, event):
        if self.lock_var.get():
            return
        self._resize_origin = (event.x_root, event.y_root, self.root.winfo_width(), self.root.winfo_height())

    def _on_resize(self, event):
        if self.lock_var.get() or not self._resize_origin:
            return
        ox, oy, w0, h0 = self._resize_origin
        w = max(360, w0 + event.x_root - ox)
        h = max(240, h0 + event.y_root - oy)
        self.root.geometry(f"{w}x{h}")

    # ---------- 锁定窗口：拦截系统标题栏拖动/缩放 ----------

    def _install_lock_hook(self):
        try:
            user32 = ctypes.windll.user32
            hwnd = self._top_hwnd()
            if self._hook_hwnd == hwnd and self._old_proc:
                return
            WNDPROC = ctypes.WINFUNCTYPE(
                ctypes.c_ssize_t, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
            )
            if self._wndproc_cb is None:
                self._wndproc_cb = WNDPROC(self._wndproc)
            user32.CallWindowProcW.restype = ctypes.c_ssize_t
            user32.CallWindowProcW.argtypes = [
                ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t
            ]
            user32.DefWindowProcW.restype = ctypes.c_ssize_t
            user32.DefWindowProcW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_ssize_t]
            if ctypes.sizeof(ctypes.c_void_p) == 8:
                set_long = user32.SetWindowLongPtrW
            else:
                set_long = user32.SetWindowLongW
            set_long.restype = ctypes.c_void_p
            set_long.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p]
            old = set_long(hwnd, -4, ctypes.cast(self._wndproc_cb, ctypes.c_void_p))
            if old:
                self._old_proc = old
                self._hook_hwnd = hwnd
        except Exception:
            self._old_proc = None

    def _uninstall_lock_hook(self):
        try:
            if self._old_proc and self._hook_hwnd:
                user32 = ctypes.windll.user32
                if ctypes.sizeof(ctypes.c_void_p) == 8:
                    user32.SetWindowLongPtrW(self._hook_hwnd, -4, self._old_proc)
                else:
                    user32.SetWindowLongW(self._hook_hwnd, -4, self._old_proc)
        except Exception:
            pass
        self._old_proc = None
        self._hook_hwnd = None

    def _wndproc(self, hwnd, msg, wparam, lparam):
        # 注意：WndProc 里不调用任何 Tcl/Tk 接口，只用普通 Python 变量，避免重入
        if msg == TRAY_CALLBACK_MSG:
            lp = lparam & 0xFFFF
            if lp in (0x0202, 0x0203):  # 左键抬起/双击
                self._tray_event = "left"
            elif lp in (0x0205, 0x007B):  # 右键抬起/右键菜单
                self._tray_event = "right"
            return 0
        if self._taskbar_created_msg and msg == self._taskbar_created_msg:
            # 资源管理器重启后需要重新添加托盘图标
            self._tray_added = False
            return 0
        if self._locked:
            # 标题栏左键/双击/右键（移动、最大化、系统菜单）
            if msg in (0x00A1, 0x00A3, 0x00A4) and wparam == 2:
                return 0
            # Alt+空格系统菜单里的“移动/大小”
            if msg == 0x0112 and (wparam & 0xFFF0) in (0xF000, 0xF010):
                return 0
        try:
            if self._old_proc:
                return ctypes.windll.user32.CallWindowProcW(self._old_proc, hwnd, msg, wparam, lparam)
            return ctypes.windll.user32.DefWindowProcW(hwnd, msg, wparam, lparam)
        except Exception:
            return 0

    def _highlight_times(self):
        text = self.text
        text.tag_remove("time", "1.0", "end")
        text.tag_remove("locked", "1.0", "end")
        lines = int(text.index("end-1c").split(".")[0])
        for i in range(1, lines + 1):
            if TIME_LINE_RE.match(text.get(f"{i}.0", f"{i}.end")):
                text.tag_add("time", f"{i}.0", f"{i}.end")
                # 锁定整行（含换行符），禁止直接编辑
                prot_end = text.index(f"{i}.end + 1c")
                if text.compare(prot_end, ">", "end"):
                    prot_end = "end"
                text.tag_add("locked", f"{i}.0", prot_end)

    # ---------- 时间行防修改 ----------

    def _blocked_feedback(self):
        self.set_status("时间行不可修改", ERR_COLOR)

    def _delete_allowed(self, start, end):
        """删除范围碰到锁定行时，只有整行完整删除才允许。"""
        ranges = self.text.tag_ranges("locked")
        for j in range(0, len(ranges), 2):
            a, b = str(ranges[j]), str(ranges[j + 1])
            if self.text.compare(end, "<=", a) or self.text.compare(start, ">=", b):
                continue
            if self.text.compare(start, "<=", a) and self.text.compare(end, ">=", b):
                continue
            return False
        return True

    def _insert_allowed(self, pos, inserted, removing=None):
        """插入位置落在锁定行内时禁止；在时间行末尾另起一行（插入换行）允许。
        removing 为 (s, e) 时，表示该范围内的锁定行会随选区一起被整体删除，不再阻挡插入。"""
        ranges = self.text.tag_ranges("locked")
        for j in range(0, len(ranges), 2):
            a, b = str(ranges[j]), str(ranges[j + 1])
            if removing is not None:
                rs, re_ = removing
                if self.text.compare(rs, "<=", a) and self.text.compare(re_, ">=", b):
                    continue
            if self.text.compare(pos, ">=", a) and self.text.compare(pos, "<", b):
                if inserted.startswith("\n") and self.text.compare(pos, "==", self.text.index(f"{pos} lineend")):
                    continue
                return False
        return True

    def _check_selection_replace(self, inserted):
        """有选区时检查“删除选区 + 插入新内容”是否合法，返回 True 表示允许。"""
        text = self.text
        if not text.tag_ranges("sel"):
            return True
        s, e = text.index("sel.first"), text.index("sel.last")
        return self._delete_allowed(s, e) and self._insert_allowed(s, inserted, removing=(s, e))

    def _expand_delete_range(self, start, end):
        """删除范围碰到时间行时扩展到整行（时间不可改，但整行可以删除）。"""
        text = self.text
        ranges = text.tag_ranges("locked")
        for j in range(0, len(ranges), 2):
            a, b = str(ranges[j]), str(ranges[j + 1])
            if text.compare(end, "<=", a) or text.compare(start, ">=", b):
                continue
            if text.compare(start, ">", a):
                start = a
            if text.compare(end, "<", b):
                end = b
        return start, end

    def on_keypress(self, event):
        ch = event.char
        if not ch or (ord(ch[0]) < 32 and ch != "\t"):
            return None
        text = self.text
        if text.tag_ranges("sel"):
            ok = self._check_selection_replace(ch)
        else:
            ok = self._insert_allowed(text.index("insert"), ch)
        if not ok:
            self._blocked_feedback()
            return "break"
        return None

    def on_delete_key(self, event=None):
        text = self.text
        if text.tag_ranges("sel"):
            s, e = text.index("sel.first"), text.index("sel.last")
            es, ee = self._expand_delete_range(s, e)
            if (str(es), str(ee)) != (s, e):
                text.delete(es, ee)
                return "break"
            return None
        insert = text.index("insert")
        if text.compare(insert, ">=", "end-1c"):
            return "break"
        e = text.index(f"{insert} + 1c")
        es, ee = self._expand_delete_range(insert, e)
        if (str(es), str(ee)) != (insert, e):
            # 删到时间行时整行删除
            text.delete(es, ee)
            return "break"
        return None

    def on_cut(self, event=None):
        text = self.text
        if not text.tag_ranges("sel"):
            return None
        s, e = text.index("sel.first"), text.index("sel.last")
        es, ee = self._expand_delete_range(s, e)
        if (str(es), str(ee)) != (s, e):
            text.tag_remove("sel", "1.0", "end")
            text.tag_add("sel", es, ee)
        return None

    def on_clear(self, event=None):
        text = self.text
        if not text.tag_ranges("sel"):
            return None
        s, e = text.index("sel.first"), text.index("sel.last")
        es, ee = self._expand_delete_range(s, e)
        if (str(es), str(ee)) != (s, e):
            text.delete(es, ee)
            return "break"
        return None

    def on_paste(self, event=None):
        text = self.text
        if text.tag_ranges("sel"):
            s, e = text.index("sel.first"), text.index("sel.last")
            if not (self._delete_allowed(s, e) and self._insert_allowed(s, "x", removing=(s, e))):
                self._blocked_feedback()
                return "break"
        elif not self._insert_allowed(text.index("insert"), "x"):
            self._blocked_feedback()
            return "break"
        return None

    def insert_time(self):
        text = self.text
        if text.tag_ranges("sel"):
            text.delete("sel.first", "sel.last")
        # 光标前本行有内容时先换行，让时间独占一行
        if text.get("insert linestart", "insert").strip():
            text.insert("insert", "\n")
        stamp = format_time_line(datetime.now())
        text.insert("insert", stamp + "\n" + BULLET)
        self._highlight_times()
        text.see("insert")
        text.focus_set()

    # ---------- 退出 ----------

    def on_close(self):
        for name in ("save_job", "focus_job", "date_job", "back_job", "tray_job"):
            job = getattr(self, name)
            if job is not None:
                self.root.after_cancel(job)
                setattr(self, name, None)
        try:
            save_note(self.text.get("1.0", "end-1c"))
        except Exception:
            pass
        self._persist_ui_state()
        self._remove_tray_icon()
        self._uninstall_lock_hook()
        log_error("正常关闭")
        self.root.destroy()


def enable_dpi_awareness():
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass


def main():
    setup_error_logging()
    enable_dpi_awareness()
    if already_running():
        focus_existing_window()
        return
    init_data_dir()
    root = tk.Tk()
    NoteApp(root)
    log_error(f"启动 pid={os.getpid()}")
    try:
        root.mainloop()
    except Exception:
        log_error(traceback.format_exc())
        raise


if __name__ == "__main__":
    main()
