import ctypes
import json
import math
import os
import re
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import filedialog, messagebox
import urllib.request

if os.name == "nt":
    try:
        import winreg
    except ImportError:
        winreg = None
else:
    winreg = None

try:
    from PIL import Image, ImageDraw, ImageTk, ImageChops
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import pystray
    HAS_PYSTRAY = True
except ImportError:
    HAS_PYSTRAY = False

# Windows 高 DPI 原生清晰渲染：启用 Per-Monitor DPI Aware v2，配合界面全局缩放系数，
# 避免 DPI Unaware 位图拉伸导致 4K 屏幕 175% / 200% 缩放下文字发虚。
DPI_COMPATIBILITY_MODE = "not-applicable"
if os.name == "nt":
    DPI_COMPATIBILITY_MODE = "windows-managed"
    try:
        set_dpi_context = ctypes.windll.user32.SetProcessDpiAwarenessContext
        set_dpi_context.argtypes = [ctypes.c_void_p]
        set_dpi_context.restype = ctypes.c_bool
        if set_dpi_context(ctypes.c_void_p(-4)):  # DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2
            DPI_COMPATIBILITY_MODE = "per-monitor-v2"
        else:
            raise OSError("SetProcessDpiAwarenessContext per-monitor-v2 rejected")
    except Exception:
        try:
            result = ctypes.windll.shcore.SetProcessDpiAwareness(2)  # PROCESS_PER_MONITOR_DPI_AWARE
            if result == 0:
                DPI_COMPATIBILITY_MODE = "per-monitor"
        except Exception:
            try:
                if ctypes.windll.user32.SetProcessDPIAware():
                    DPI_COMPATIBILITY_MODE = "system-aware"
            except Exception:
                DPI_COMPATIBILITY_MODE = "manifest-or-system-managed"

UI_SCALE = 1.0


def detect_ui_scale(root: tk.Tk) -> float:
    """检测当前屏幕 DPI 缩放倍率（100%->1.0, 175%->1.75, 200%->2.0）。"""
    scale = 1.0
    if os.name == "nt":
        try:
            get_dpi_win = ctypes.windll.user32.GetDpiForWindow
            get_dpi_win.argtypes = [ctypes.c_void_p]
            get_dpi_win.restype = ctypes.c_uint
            dpi = get_dpi_win(root.winfo_id())
            if dpi and dpi > 0:
                scale = float(dpi) / 96.0
        except Exception:
            try:
                get_dpi_sys = ctypes.windll.user32.GetDpiForSystem
                get_dpi_sys.restype = ctypes.c_uint
                dpi = get_dpi_sys()
                if dpi and dpi > 0:
                    scale = float(dpi) / 96.0
            except Exception:
                try:
                    scale = float(root.winfo_fpixels("1i")) / 96.0
                except Exception:
                    scale = 1.0
    else:
        try:
            scale = float(root.winfo_fpixels("1i")) / 96.0
        except Exception:
            scale = 1.0
    return max(1.0, min(3.0, round(scale, 4)))


def sp(val: float) -> int:
    """将 96 DPI 基准像素按当前屏幕缩放倍率转换为物理像素。"""
    if val == 0:
        return 0
    sign = -1 if val < 0 else 1
    return sign * max(1, int(round(abs(val) * UI_SCALE)))


def sf(font_tuple):
    """按当前 DPI 缩放倍率同步调整字体点号。"""
    if not isinstance(font_tuple, tuple) or len(font_tuple) < 2:
        return font_tuple
    family = font_tuple[0]
    base_size = font_tuple[1]
    rest = font_tuple[2:]
    if isinstance(base_size, (int, float)) and base_size > 0:
        scaled_size = max(8, int(round(base_size * UI_SCALE)))
        return (family, scaled_size, *rest)
    return font_tuple


if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))


def _resolve_writable_data_dir() -> str:
    """获取配置/运行数据目录：固定优先使用 %LOCALAPPDATA%/Czq-流媒体推流控制台（并自动迁移旧版同级配置），
    确保覆盖安装升级程序时保留原配置文件与历史参数，重新打开软件直接读取。"""
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    persistent_dir = os.path.join(base, "Czq-流媒体推流控制台")
    os.makedirs(persistent_dir, exist_ok=True)

    persistent_cfg = os.path.join(persistent_dir, "server_config.json")
    legacy_cfg = os.path.join(APP_DIR, "server_config.json")
    if not os.path.exists(persistent_cfg) and os.path.exists(legacy_cfg):
        try:
            with open(legacy_cfg, "rb") as src_f, open(persistent_cfg, "wb") as dst_f:
                dst_f.write(src_f.read())
        except OSError:
            pass

    probe = os.path.join(persistent_dir, ".write_probe.tmp")
    try:
        with open(probe, "w", encoding="utf-8") as f:
            f.write("ok")
        os.remove(probe)
        return persistent_dir
    except OSError:
        os.makedirs(APP_DIR, exist_ok=True)
        return APP_DIR


DATA_DIR = _resolve_writable_data_dir()
CONFIG_FILE = os.path.join(DATA_DIR, "server_config.json")
ENGINE_YAML = os.path.join(DATA_DIR, "mediamtx.yml")
ENGINE_BIN = os.path.join(APP_DIR, "mediamtx.exe" if os.name == "nt" else "mediamtx")
ICON_FILE = os.path.join(APP_DIR, "app.ico")
VERSION_FILE = os.path.join(APP_DIR, "VERSION")
RUN_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
RUN_APP_NAME = "CzqStreamServerConsole"


def get_app_version():
    candidates = [VERSION_FILE]
    if hasattr(sys, "_MEIPASS"):
        candidates.append(os.path.join(sys._MEIPASS, "VERSION"))
    for p in candidates:
        if os.path.exists(p):
            try:
                with open(p, "r", encoding="utf-8") as f:
                    ver = f.read().strip()
                    if ver:
                        return ver
            except Exception:
                pass
    return "v2.1.0.2"


APP_VERSION = get_app_version()

# FlClash 风格柔和分层浅色胶囊配色（高圆角、低噪点边框、清晰语义色）
BG_ROOT = "#F3F6FA"
BG_CARD = "#FFFFFF"
BG_SUBCARD = "#F8FAFC"
BORDER_CARD = "#E2E8F0"
BORDER_SUBTLE = "#EDF2F7"
BG_PILL = "#F1F5F9"
BG_PILL_HOVER = "#E2E8F0"
ACCENT_BLUE = "#2563EB"
ACCENT_BLUE_HOVER = "#1D4ED8"
ACCENT_SOFT_BG = "#EFF6FF"
ACCENT_SOFT_BORDER = "#BFDBFE"
PUSH_PILL_BG = "#DBEAFE"
PUSH_DOT = "#1D4ED8"
PULL_PILL_BG = "#FFEDD5"
PULL_DOT = "#EA580C"
GREEN_BG = "#DCFCE7"
GREEN_FG = "#15803D"
RED_BG = "#FEE2E2"
RED_FG = "#B91C1C"
TEXT_PRIMARY = "#0F172A"
TEXT_MUTED = "#475569"
TEXT_HINT = "#64748B"

DEFAULT_CONFIG = {
    "server_name": "Czq-流媒体推流控制台",
    "auto_start_on_launch": True,
    "auto_launch_windows": False,
    "hide_on_auto_launch": False,
    "network_mode": "lan",
    "public_ip": "",
    "custom_host": "",
    "obs_path": "",
    "vmix_path": "",
    "protocols": {
        "rtmp_enabled": True,
        "rtmp_port": 1935,
        "srt_enabled": True,
        "srt_port": 8890,
        "rtsp_enabled": True,
        "rtsp_port": 8554,
        "webrtc_enabled": False,
        "webrtc_port": 8889
    },
    "video_audio_constraints": {
        "max_resolution": "3840x2160 (4K)",
        "max_fps": 60,
        "supported_video_codecs": ["H.264", "H.265 (HEVC)", "AV1"],
        "supported_audio_codecs": ["AAC", "Opus", "MP3"],
        "passthrough_mode": True
    },
    "low_latency_tuning": {
        "target_latency_ms": 150,
        "srt_latency_us": 75000,
        "write_queue_size": 512,
        "udp_max_payload_size": 1472
    },
    "stream_paths": [
        "live/stream1",
        "live/stream2",
        "live/stream3"
    ],
    "active_stream_path": "live/stream1",
    "stream_keys": {
        "live/stream1": {"enabled": False, "key": ""},
        "live/stream2": {"enabled": False, "key": ""},
        "live/stream3": {"enabled": False, "key": ""}
    }
}


def blend_hex(c1: str, c2: str, t: float) -> str:
    """在两个十六进制颜色之间线性插值（t=0 为 c1，t=1 为 c2）"""
    t = max(0.0, min(1.0, float(t)))
    r1, g1, b1 = int(c1[1:3], 16), int(c1[3:5], 16), int(c1[5:7], 16)
    r2, g2, b2 = int(c2[1:3], 16), int(c2[3:5], 16), int(c2[5:7], 16)
    r = int(r1 + (r2 - r1) * t)
    g = int(g1 + (g2 - g1) * t)
    b = int(b1 + (b2 - b1) * t)
    return f"#{r:02X}{g:02X}{b:02X}"


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, float(t)))
    return 1.0 - (1.0 - t) ** 3


def ease_in_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, float(t)))
    if t < 0.5:
        return 4.0 * t * t * t
    return 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def normalize_live_path(raw_input: str) -> str:
    s = (raw_input or "").strip().strip("/")
    if s.lower().startswith("live/"):
        s = s[5:].strip("/")
    if not s:
        s = "stream1"
    return f"live/{s}"


def extract_ready_stream_paths(payload):
    """从 MediaMTX /v3/paths/list 响应中提取当前有源的流路径。"""
    if not isinstance(payload, dict):
        return set()
    items = payload.get("items", [])
    if not isinstance(items, list):
        return set()
    active = set()
    for item in items:
        if not isinstance(item, dict):
            continue
        is_online = (item.get("online") is True) or (item.get("ready") is True)
        if not is_online:
            continue
        name = item.get("name") or item.get("path")
        if name:
            active.add(normalize_live_path(str(name)))
    return active


def stream_path_is_online(configured_path, online_paths):
    """匹配通道本身及其后追加的拉流密钥路径段。"""
    base = normalize_live_path(configured_path).rstrip("/")
    for online in online_paths or ():
        candidate = normalize_live_path(str(online)).rstrip("/")
        if candidate == base or candidate.startswith(base + "/"):
            return True
    return False


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


def get_gateway_ip():
    if os.name == "nt":
        try:
            creationflags = subprocess.CREATE_NO_WINDOW
            out = subprocess.check_output(
                ["route", "print", "0.0.0.0"],
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags
            )
            for line in out.splitlines():
                parts = re.split(r"\s+", line.strip())
                if len(parts) >= 4 and parts[0] == "0.0.0.0" and parts[1] == "0.0.0.0":
                    gw = parts[2]
                    if re.match(r"^\d+\.\d+\.\d+\.\d+$", gw) and gw != "0.0.0.0":
                        return gw
        except Exception:
            pass
    local_ip = get_local_ip()
    if "." in local_ip:
        parts = local_ip.split(".")
        return f"{parts[0]}.{parts[1]}.{parts[2]}.1"
    return "192.168.1.1"


def fetch_public_ip():
    for url in ("https://api.ipify.org", "https://ifconfig.me/ip"):
        try:
            with urllib.request.urlopen(url, timeout=2.5) as resp:
                ip = resp.read().decode("utf-8").strip()
                if ip:
                    return ip
        except Exception:
            continue
    return ""


def terminate_orphan_media_processes():
    """清理残留的 mediamtx 引擎进程，避免异常退出后端口被占用"""
    killed = []
    if os.name == "nt":
        creationflags = subprocess.CREATE_NO_WINDOW
        for proc_name in ("mediamtx.exe",):
            try:
                res = subprocess.run(
                    ["taskkill", "/F", "/IM", proc_name],
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=creationflags
                )
                if res.returncode == 0:
                    killed.append(proc_name)
            except Exception:
                pass
    else:
        for proc_name in ("mediamtx",):
            try:
                res = subprocess.run(["pkill", "-f", proc_name], capture_output=True, text=True)
                if res.returncode == 0:
                    killed.append(proc_name)
            except Exception:
                pass
    return killed


def make_aa_round_image(width, height, radius, fill_hex, parent_bg_hex, border_hex=None, border_width=1):
    """生成真正透明背景的抗锯齿圆角图，避免矩形底色盖住下层动画。"""
    _ = parent_bg_hex
    scale = 4
    w, h = max(6, int(width)), max(6, int(height))
    sw, sh = w * scale, h * scale
    pad = 2 * scale
    x0, y0 = float(pad), float(pad)
    x1, y1 = float(sw - 1 - pad), float(sh - 1 - pad)
    max_r = max(1.0, min((x1 - x0) / 2.0, (y1 - y0) / 2.0))
    sr = max(1.0, min(float(radius) * scale, max_r))

    outer_mask_large = Image.new("L", (sw, sh), 0)
    ImageDraw.Draw(outer_mask_large).rounded_rectangle(
        [x0, y0, x1, y1], radius=sr, fill=255
    )

    result = Image.new("RGBA", (w, h), (0, 0, 0, 0))

    if border_hex and border_width and border_width > 0:
        bw = max(1.0, float(border_width) * scale)
        inset = bw / 2.0
        inner_mask_large = Image.new("L", (sw, sh), 0)
        ImageDraw.Draw(inner_mask_large).rounded_rectangle(
            [x0 + inset, y0 + inset, x1 - inset, y1 - inset],
            radius=max(1.0, sr - inset),
            fill=255,
        )

        border_mask_large = ImageChops.subtract(outer_mask_large, inner_mask_large)
        inner_alpha = inner_mask_large.resize((w, h), Image.Resampling.LANCZOS)
        border_alpha = border_mask_large.resize((w, h), Image.Resampling.LANCZOS)

        fill_layer = Image.new("RGBA", (w, h), fill_hex)
        fill_layer.putalpha(inner_alpha)
        border_layer = Image.new("RGBA", (w, h), border_hex)
        border_layer.putalpha(border_alpha)
        result = Image.alpha_composite(fill_layer, result)
        result = Image.alpha_composite(border_layer, result)
    else:
        alpha = outer_mask_large.resize((w, h), Image.Resampling.LANCZOS)
        fill_layer = Image.new("RGBA", (w, h), fill_hex)
        fill_layer.putalpha(alpha)
        result = Image.alpha_composite(fill_layer, result)

    return ImageTk.PhotoImage(result)


def draw_shape(canvas, w, h, radius, fill, parent_bg, outline="", width=1, tag="bg"):
    """统一绘制顺滑无毛刺的圆角矩形或胶囊（自动按 DPI 缩放描边宽度）"""
    w = max(4, int(w))
    h = max(4, int(h))
    canvas.delete(tag)
    r = min(int(radius), w // 2, h // 2)
    scaled_w = max(1, int(round(width * UI_SCALE))) if outline else 0
    if HAS_PIL:
        if not hasattr(canvas, "_img_cache"):
            canvas._img_cache = {}
        if len(canvas._img_cache) > 240:
            canvas._img_cache.clear()
        key = ("aa_v5", w + 4, h + 4, r, fill, parent_bg, outline or "", scaled_w)
        if key not in canvas._img_cache:
            canvas._img_cache[key] = make_aa_round_image(
                w + 4, h + 4, r, fill, parent_bg,
                border_hex=outline if outline else None,
                border_width=scaled_w,
            )
        canvas.create_image(-2, -2, image=canvas._img_cache[key], anchor="nw", tags=tag)
    else:
        d = r * 2
        canvas.create_oval(1, 1, 1 + d, 1 + d, fill=fill, outline=outline or fill, tags=tag)
        canvas.create_oval(w - 1 - d, 1, w - 1, 1 + d, fill=fill, outline=outline or fill, tags=tag)
        canvas.create_oval(1, h - 1 - d, 1 + d, h - 1, fill=fill, outline=outline or fill, tags=tag)
        canvas.create_oval(w - 1 - d, h - 1 - d, w - 1, h - 1, fill=fill, outline=outline or fill, tags=tag)
        canvas.create_rectangle(1 + r, 1, w - 1 - r, h - 1, fill=fill, outline="", tags=tag)
        canvas.create_rectangle(1, 1 + r, w - 1, h - 1 - r, fill=fill, outline="", tags=tag)


class PillButton(tk.Canvas):
    """FlClash 风格现代胶囊按钮：平滑圆角 + 高 DPI 自适应尺寸与字号"""

    def __init__(
        self,
        parent,
        text,
        command=None,
        bg_color=BG_PILL,
        hover_color=BG_PILL_HOVER,
        fg_color=TEXT_PRIMARY,
        border_color="",
        height=32,
        padx=15,
        font=("Microsoft YaHei", 9, "bold"),
        parent_bg=BG_CARD,
    ):
        self.text = text
        self.command = command
        self.bg_color = bg_color
        self.hover_color = hover_color
        self.fg_color = fg_color
        self.border_color = border_color
        self.parent_bg = parent_bg
        self.height_px = sp(height)
        self.padx = sp(padx)
        self.font = sf(font)
        self._hover = False
        self._pressed = False
        self._anim_id = None
        self._scale = 1.0

        super().__init__(
            parent,
            width=sp(84),
            height=self.height_px,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2",
        )
        self._recalc_width()

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<ButtonPress-1>", self._on_press)
        self.bind("<ButtonRelease-1>", self._on_release)
        self._redraw()

    def _recalc_width(self):
        tmp_id = self.create_text(0, 0, text=self.text, font=self.font)
        bbox = self.bbox(tmp_id)
        self.delete(tmp_id)
        text_w = (bbox[2] - bbox[0]) if bbox else len(self.text) * sp(10)
        self.inner_w = int(max(text_w + self.padx * 2, self.height_px + sp(10)))
        self.inner_h = int(self.height_px)
        self.config(width=self.inner_w, height=self.inner_h)

    def _cancel_anim(self):
        if self._anim_id is not None:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None

    def _animate_scale(self, target_scale: float):
        self._cancel_anim()
        start_scale = self._scale
        steps = 8

        def step(i=1):
            if i > steps:
                self._scale = target_scale
                self._anim_id = None
                self._redraw()
                return
            t = ease_out_cubic(i / float(steps))
            self._scale = start_scale + (target_scale - start_scale) * t
            self._redraw()
            self._anim_id = self.after(14, lambda: step(i + 1))

        step(1)

    def _redraw(self):
        self.delete("all")
        self.create_rectangle(0, 0, self.inner_w, self.inner_h, fill=self.parent_bg, outline="", tags="base")

        fill = self.hover_color if self._hover else self.bg_color
        min_dim = sp(16)
        w = max(min_dim, min(self.inner_w, int(round(self.inner_w * self._scale))))
        h = max(min_dim, min(self.inner_h, int(round(self.inner_h * self._scale))))
        x0 = (self.inner_w - w) // 2
        y0 = (self.inner_h - h) // 2
        radius = h // 2
        bw = max(1, int(round(UI_SCALE))) if self.border_color else 0

        if HAS_PIL:
            if not hasattr(self, "_pill_cache"):
                self._pill_cache = {}
            if len(self._pill_cache) > 160:
                self._pill_cache.clear()
            key = ("pill_v5", w + 4, h + 4, radius, fill, self.parent_bg, self.border_color or "", bw)
            if key not in self._pill_cache:
                self._pill_cache[key] = make_aa_round_image(
                    w + 4, h + 4, radius, fill, self.parent_bg,
                    border_hex=self.border_color if self.border_color else None,
                    border_width=bw,
                )
            self.create_image(x0 - 2, y0 - 2, image=self._pill_cache[key], anchor="nw", tags="pill")
        else:
            r = min(radius, w // 2, h // 2)
            self.create_oval(x0, y0, x0 + r * 2, y0 + h, fill=fill, outline=self.border_color or fill, tags="pill")
            self.create_oval(x0 + w - r * 2, y0, x0 + w, y0 + h, fill=fill, outline=self.border_color or fill, tags="pill")
            self.create_rectangle(x0 + r, y0, x0 + w - r, y0 + h, fill=fill, outline="", tags="pill")

        self.create_text(
            self.inner_w / 2.0,
            self.inner_h / 2.0,
            text=self.text,
            fill=self.fg_color,
            font=self.font,
            tags="txt",
        )

    def _on_enter(self, _e):
        self._hover = True
        if not self._pressed:
            self._redraw()

    def _on_leave(self, _e):
        self._hover = False
        self._pressed = False
        self._animate_scale(1.0)

    def _on_press(self, _e):
        self._pressed = True
        self._animate_scale(0.965)

    def _on_release(self, e):
        inside = 0 <= e.x <= self.inner_w and 0 <= e.y <= self.inner_h
        was_pressed = self._pressed
        self._pressed = False
        self._animate_scale(1.0)
        if was_pressed and inside and self.command:
            self.command()


class PillSelect(tk.Canvas):
    """胶囊式循环选择器"""

    def __init__(self, parent, values, current_value, on_change=None, width=156, height=30, parent_bg=BG_CARD):
        self.width_px = sp(width)
        self.height_px = sp(height)
        super().__init__(parent, width=self.width_px, height=self.height_px, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self.values = list(values)
        self.current = current_value if current_value in self.values else (self.values[0] if self.values else "")
        self.on_change = on_change
        self.parent_bg = parent_bg
        self._hover = False
        self._scale = 1.0
        self._anim_id = None

        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", self._cycle)
        self._redraw()

    def _set_hover(self, val):
        self._hover = val
        self._redraw()

    def _play_pulse(self):
        if self._anim_id is not None:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None
        steps = 10

        def step(i=0):
            if i > steps:
                self._scale = 1.0
                self._anim_id = None
                self._redraw()
                return
            t = i / float(steps)
            self._scale = 1.0 - 0.025 * math.sin(t * math.pi)
            self._redraw()
            self._anim_id = self.after(15, lambda: step(i + 1))

        step(0)

    def _cycle(self, _e):
        if not self.values:
            return
        idx = self.values.index(self.current) if self.current in self.values else -1
        self.current = self.values[(idx + 1) % len(self.values)]
        self._play_pulse()
        if self.on_change:
            self.on_change(self.current)

    def get(self):
        return self.current

    def _redraw(self):
        self.delete("all")
        self.create_rectangle(0, 0, self.width_px, self.height_px, fill=self.parent_bg, outline="", tags="base")
        bg = BG_PILL_HOVER if self._hover else BG_PILL
        w = max(sp(24), min(self.width_px, int(round(self.width_px * self._scale))))
        h = max(sp(16), min(self.height_px, int(round(self.height_px * self._scale))))
        x0 = (self.width_px - w) // 2
        y0 = (self.height_px - h) // 2
        r = h // 2
        bw = max(1, int(round(UI_SCALE)))

        if HAS_PIL:
            if not hasattr(self, "_sel_cache"):
                self._sel_cache = {}
            skey = ("sel_v5", w + 4, h + 4, r, bg, self.parent_bg, BORDER_CARD, bw)
            if skey not in self._sel_cache:
                self._sel_cache[skey] = make_aa_round_image(
                    w + 4, h + 4, r, bg, self.parent_bg, border_hex=BORDER_CARD, border_width=bw
                )
            self.create_image(x0 - 2, y0 - 2, image=self._sel_cache[skey], anchor="nw", tags="bg")
        else:
            draw_shape(self, w, h, r, fill=bg, parent_bg=self.parent_bg, outline=BORDER_CARD, width=1, tag="bg")

        self.create_text(
            x0 + sp(13), self.height_px / 2.0,
            text=str(self.current), anchor="w", fill=TEXT_PRIMARY,
            font=sf(("Microsoft YaHei", 9, "bold")), tags="txt"
        )
        self.create_text(
            x0 + w - sp(11), self.height_px / 2.0,
            text="⟳", anchor="e", fill=ACCENT_BLUE,
            font=sf(("Microsoft YaHei", 10, "bold")), tags="txt"
        )


class PillToggle(tk.Canvas):
    """顺滑无毛刺的胶囊开关"""

    def __init__(self, parent, variable: tk.BooleanVar, command=None, width=48, height=24, parent_bg=BG_CARD):
        self.w = sp(width)
        self.h = sp(height)
        super().__init__(parent, width=self.w, height=self.h, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self.var = variable
        self.command = command
        self.parent_bg = parent_bg
        self._pos = 1.0 if self.var.get() else 0.0
        self._knob_scale = 1.0
        self._anim_id = None
        self.bind("<Button-1>", self._toggle)
        self.var.trace_add("write", self._on_var_changed)
        self._redraw()

    def _on_var_changed(self, *_):
        target = 1.0 if self.var.get() else 0.0
        if self._anim_id is None and abs(self._pos - target) > 0.01:
            self._animate_to(target)

    def _animate_to(self, target: float):
        if self._anim_id is not None:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None

        start_pos = self._pos
        total_steps = 14

        def step(i=0):
            if i > total_steps:
                self._pos = target
                self._knob_scale = 1.0
                self._anim_id = None
                self._redraw()
                return
            t = i / float(total_steps)
            self._pos = start_pos + (target - start_pos) * ease_in_out_cubic(t)
            self._knob_scale = 1.0 + 0.06 * math.sin(t * math.pi)
            self._redraw()
            self._anim_id = self.after(14, lambda: step(i + 1))

        step(0)

    def _toggle(self, _e):
        new_val = not self.var.get()
        self.var.set(new_val)
        self._animate_to(1.0 if new_val else 0.0)
        if self.command:
            self.command()

    def _redraw(self):
        self.delete("all")
        self.create_rectangle(0, 0, self.w, self.h, fill=self.parent_bg, outline="", tags="base")

        track = blend_hex("#DCE3EC", ACCENT_BLUE, self._pos)
        border_col = blend_hex("#CBD5E1", ACCENT_BLUE_HOVER, self._pos)
        draw_shape(
            self, self.w, self.h, self.h // 2,
            fill=track, parent_bg=self.parent_bg, outline=border_col, width=1, tag="bg"
        )

        pad = max(2, sp(2))
        base_d = max(sp(10), self.h - pad * 2)
        x_center_min = pad + base_d / 2.0
        x_center_max = self.w - pad - base_d / 2.0
        cx = x_center_min + (x_center_max - x_center_min) * self._pos
        cy = self.h / 2.0

        d = max(sp(10), min(self.h - pad * 2, int(round(base_d * self._knob_scale))))
        r = d // 2
        x0 = int(round(cx - r))
        y0 = int(round(cy - r))

        if HAS_PIL:
            if not hasattr(self, "_knob_cache"):
                self._knob_cache = {}
            if len(self._knob_cache) > 100:
                self._knob_cache.clear()
            kkey = ("knob_v5", d + 4, r, track)
            if kkey not in self._knob_cache:
                self._knob_cache[kkey] = make_aa_round_image(d + 4, d + 4, r, "#FFFFFF", track)
            self.create_image(x0 - 2, y0 - 2, image=self._knob_cache[kkey], anchor="nw", tags="knob")
        else:
            self.create_oval(x0, y0, x0 + d, y0 + d, fill="#FFFFFF", outline="", tags="knob")


class PillEntry(tk.Canvas):
    """圆润胶囊输入框"""

    def __init__(self, parent, width=120, height=30, readonly=False, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9)):
        self.width_px = sp(width)
        self.height_px = sp(height)
        super().__init__(parent, width=self.width_px, height=self.height_px, bg=parent_bg, highlightthickness=0, bd=0)
        self.bg_pill = bg_pill
        self.parent_bg = parent_bg
        self.readonly = readonly
        self._last_w = None
        self._debounce_id = None

        self.entry = tk.Entry(
            self,
            bg=bg_pill,
            fg=TEXT_PRIMARY,
            insertbackground=ACCENT_BLUE,
            readonlybackground=bg_pill,
            relief="flat",
            bd=0,
            font=sf(font),
        )
        if readonly:
            self.entry.config(state="readonly")

        self.bind("<Configure>", self._on_resize)
        self._draw_bg(self.width_px)

    def _draw_bg(self, w):
        w = max(sp(24), int(w))
        h = self.height_px
        draw_shape(self, w, h, h // 2, fill=self.bg_pill, parent_bg=self.parent_bg, outline=BORDER_CARD, width=1, tag="bg")
        self.delete("win")
        pad_x = min(sp(14), max(sp(10), h // 2))
        self.create_window(pad_x, h // 2, window=self.entry, anchor="w", width=max(w - pad_x * 2, sp(16)), tags="win")

    def _on_resize(self, event):
        w = max(sp(24), event.width)
        if w == self._last_w:
            return
        self._last_w = w
        if self._debounce_id:
            self.after_cancel(self._debounce_id)
        self._debounce_id = self.after(25, lambda cw=w: self._draw_bg(cw))

    def get(self):
        return self.entry.get()

    def set_text(self, text):
        if self.readonly:
            self.entry.config(state="normal")
        self.entry.delete(0, tk.END)
        self.entry.insert(0, str(text))
        if self.readonly:
            self.entry.config(state="readonly")


class LightCard(tk.Canvas):
    """FlClash 风格连续圆角卡片容器"""

    def __init__(self, parent, radius=22, bg_card=BG_CARD, border=BORDER_CARD, parent_bg=BG_ROOT, pad_x=15, pad_y=14):
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0)
        self.radius = sp(radius)
        self.bg_card = bg_card
        self.border = border
        self.parent_bg = parent_bg
        self.pad_x = sp(pad_x)
        self.pad_y = sp(pad_y)
        self._last_size = None
        self._debounce_id = None

        self.inner = tk.Frame(self, bg=bg_card)
        self.win_id = self.create_window(self.pad_x, self.pad_y, window=self.inner, anchor="nw")
        self.bind("<Configure>", self._on_resize)

    def _render_card(self, w, h):
        w = max(sp(30), int(w))
        h = max(sp(24), int(h))
        draw_shape(self, w, h, self.radius, fill=self.bg_card, parent_bg=self.parent_bg, outline=self.border, width=1, tag="card")
        self.tag_lower("card")
        self.itemconfigure(
            self.win_id,
            width=max(w - self.pad_x * 2, sp(10)),
            height=max(h - self.pad_y * 2, sp(10)),
        )

    def _on_resize(self, event):
        size = (event.width, event.height)
        if size == self._last_size or event.width < 10 or event.height < 10:
            return
        self._last_size = size
        if self._debounce_id:
            self.after_cancel(self._debounce_id)
        self._debounce_id = self.after(25, lambda cw=event.width, ch=event.height: self._render_card(cw, ch))


class StreamNameDialog(tk.Toplevel):
    def __init__(self, parent, title="新增流通道", initial_suffix=""):
        super().__init__(parent)
        self.result = None
        self.title(title)
        self.configure(bg=BG_ROOT)
        self.resizable(False, False)
        self.transient(parent)

        if os.path.exists(ICON_FILE):
            try:
                self.iconbitmap(ICON_FILE)
            except Exception:
                pass

        w, h = sp(480), sp(214)
        px = parent.winfo_rootx() + max(sp(20), (parent.winfo_width() - w) // 2)
        py = parent.winfo_rooty() + max(sp(20), (parent.winfo_height() - h) // 2)
        self.geometry(f"{w}x{h}+{px}+{py}")
        self.minsize(sp(460), sp(204))

        card = LightCard(self, radius=22, bg_card=BG_CARD, border=BORDER_CARD, parent_bg=BG_ROOT, pad_x=16, pad_y=16)
        card.pack(fill="both", expand=True, padx=sp(12), pady=sp(12))

        inner = card.inner
        tk.Label(inner, text=title, bg=BG_CARD, fg=TEXT_PRIMARY, font=sf(("Microsoft YaHei", 11, "bold"))).pack(anchor="w")
        tk.Label(inner, text="请输入 live/ 后面的通道名称（例如 cam4）：", bg=BG_CARD, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 9))).pack(anchor="w", pady=(sp(4), sp(10)))

        input_row = tk.Frame(inner, bg=BG_CARD)
        input_row.pack(fill="x")

        pw, ph = sp(68), sp(34)
        prefix_pill = tk.Canvas(input_row, width=pw, height=ph, bg=BG_CARD, highlightthickness=0, bd=0)
        prefix_pill.pack(side="left", padx=(0, sp(8)))
        draw_shape(prefix_pill, pw, ph, ph // 2, fill=ACCENT_SOFT_BG, parent_bg=BG_CARD, outline=ACCENT_SOFT_BORDER, width=1, tag="bg")
        prefix_pill.create_text(pw / 2.0, ph / 2.0, text="live/", fill=ACCENT_BLUE, font=sf(("Consolas", 10, "bold")))

        self.ent_suffix = PillEntry(input_row, width=290, height=34, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 10))
        self.ent_suffix.set_text(initial_suffix)
        self.ent_suffix.pack(side="left", fill="x", expand=True)
        self.ent_suffix.entry.focus_set()
        self.ent_suffix.entry.bind("<Return>", lambda _e: self._on_ok())
        self.ent_suffix.entry.bind("<Escape>", lambda _e: self._on_cancel())

        btn_row = tk.Frame(inner, bg=BG_CARD)
        btn_row.pack(fill="x", pady=(sp(18), sp(4)))

        PillButton(
            btn_row, text="确定", command=self._on_ok,
            bg_color=ACCENT_BLUE, hover_color=ACCENT_BLUE_HOVER, fg_color="#FFFFFF",
            height=32, padx=18, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right")

        PillButton(
            btn_row, text="取消", command=self._on_cancel,
            bg_color=BG_PILL, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=32, padx=16, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right", padx=(0, sp(8)))

        self.grab_set()
        self.wait_window()

    def _on_ok(self):
        raw = self.ent_suffix.get().strip()
        if not raw:
            messagebox.showwarning("提示", "请输入 live/ 后面的通道名称。", parent=self)
            return
        self.result = normalize_live_path(raw)
        self.destroy()

    def _on_cancel(self):
        self.result = None
        self.destroy()


class WhiteCapsuleStreamGUI:
    def __init__(self, root, start_hidden=False):
        self.root = root
        self.root.withdraw()
        self.root.title(f"Czq-流媒体推流控制台 {APP_VERSION}")
        self.win_w = sp(940)
        self.win_h = sp(975)
        self.root.minsize(sp(840), sp(860))
        self.root.configure(bg=BG_ROOT)
        self._apply_window_icon()

        self.process = None
        self.start_ts = None
        self._intentional_stop = False
        self._starting = False
        self._stopping = False
        self._stop_requested = False
        self._closing = False
        self.tray_icon = None
        self._power_wave_id = None
        self._stream_poll_after_id = None
        self._stream_blink_after_id = None
        self._stream_poll_inflight = False
        self._stream_api_failures = 0
        self._stream_api_error_logged = False
        self._active_stream_paths = set()
        self.stream_pill_status_labels = {}
        self._stream_blink_phase = 0.0

        self.local_ip = get_local_ip()
        self.gateway_ip = get_gateway_ip()
        self.config = self.load_or_create_config()
        self._normalize_all_stream_paths()
        self._ensure_stream_keys_dict()

        self._build_ui()
        self._sync_autostart_state()
        self.rebuild_stream_pills()
        self._load_active_stream_key_ui()
        self._apply_network_mode_ui()
        self.sync_left_and_right(silent=True)

        self.root.update_idletasks()
        self._center_window_on_screen()

        should_hide = bool(
            start_hidden or (self.config.get("auto_launch_windows") and self.config.get("hide_on_auto_launch"))
        )
        if not should_hide:
            self.root.deiconify()

        self._setup_tray_icon()
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

        self._tick_uptime()
        self._monitor_engine_health()
        self._stream_poll_after_id = self.root.after(900, self._poll_stream_status)

        if self.var_auto_start.get():
            self.root.after(300, self.start_server)

        if should_hide:
            self.root.after(450, self.hide_to_tray)

    def _center_window_on_screen(self):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        work_left, work_top, work_right, work_bottom = 0, 0, sw, max(0, sh - sp(48))

        if os.name == "nt":
            try:
                class RECT(ctypes.Structure):
                    _fields_ = [
                        ("left", ctypes.c_long),
                        ("top", ctypes.c_long),
                        ("right", ctypes.c_long),
                        ("bottom", ctypes.c_long),
                    ]

                rect = RECT()
                SPI_GETWORKAREA = 0x0030
                if ctypes.windll.user32.SystemParametersInfoW(SPI_GETWORKAREA, 0, ctypes.byref(rect), 0):
                    work_left = rect.left
                    work_top = rect.top
                    work_right = rect.right
                    work_bottom = rect.bottom
            except Exception:
                pass

        work_w = max(sp(640), work_right - work_left)
        work_h = max(sp(560), work_bottom - work_top)

        # 若当前屏幕有效工作区小于默认窗口（如 4K 200% 缩放下 1080p 逻辑工作区），
        # 自动收紧窗口尺寸以完整落入单屏工作区内，无需手动拖拽调整。
        actual_w = min(self.win_w, max(sp(780), work_w - sp(24)))
        actual_h = min(self.win_h, max(sp(720), work_h - sp(16)))
        self.root.minsize(min(sp(840), actual_w), min(sp(860), actual_h))

        x = work_left + max(0, (work_w - actual_w) // 2)
        centered_y = work_top + max(0, (work_h - actual_h) // 2)
        y = max(work_top + sp(4), centered_y - sp(12))
        self.root.geometry(f"{actual_w}x{actual_h}+{x}+{y}")

    def _apply_window_icon(self):
        candidates = [ICON_FILE]
        if hasattr(sys, "_MEIPASS"):
            candidates.append(os.path.join(sys._MEIPASS, "app.ico"))
        for path in candidates:
            if os.path.exists(path):
                try:
                    self.root.iconbitmap(path)
                    break
                except Exception:
                    pass

    def _load_tray_image(self):
        candidates = [ICON_FILE]
        if hasattr(sys, "_MEIPASS"):
            candidates.append(os.path.join(sys._MEIPASS, "app.ico"))
        if HAS_PIL:
            for p in candidates:
                if os.path.exists(p):
                    try:
                        return Image.open(p).resize((64, 64), Image.Resampling.LANCZOS)
                    except Exception:
                        pass
            img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
            d = ImageDraw.Draw(img)
            d.ellipse([4, 4, 60, 60], fill=ACCENT_BLUE)
            d.polygon([24, 18, 24, 46, 46, 32], fill="#FFFFFF")
            return img
        return None

    def _setup_tray_icon(self):
        if not HAS_PYSTRAY:
            return
        img = self._load_tray_image()
        if img is None:
            return

        def is_running(_item):
            return bool(self.process and self.process.poll() is None)

        def is_autostart(_item):
            return bool(self.var_auto_launch.get())

        def is_autohide(_item):
            return bool(self.var_hide_on_autostart.get())

        def menu_toggle_window(_icon, _item):
            self.root.after(0, self.toggle_window_visibility)

        def menu_toggle_autostart(_icon, _item):
            def _do():
                self.var_auto_launch.set(not self.var_auto_launch.get())
                self.on_autostart_toggled()
            self.root.after(0, _do)

        def menu_toggle_engine(_icon, _item):
            self.root.after(0, self.toggle_server)

        def menu_toggle_autohide(_icon, _item):
            def _do():
                self.var_hide_on_autostart.set(not self.var_hide_on_autostart.get())
                self.on_hide_on_autostart_toggled()
            self.root.after(0, _do)

        def menu_exit(_icon, _item):
            self.root.after(0, self.exit_from_tray)

        menu = pystray.Menu(
            pystray.MenuItem("显示/隐藏主界面", menu_toggle_window, default=True),
            pystray.MenuItem("开启自启", menu_toggle_autostart, checked=is_autostart),
            pystray.MenuItem("是否运行", menu_toggle_engine, checked=is_running),
            pystray.MenuItem("是否开启自动隐藏", menu_toggle_autohide, checked=is_autohide),
            pystray.Menu.SEPARATOR,
            pystray.MenuItem("退出", menu_exit),
        )
        self.tray_icon = pystray.Icon(RUN_APP_NAME, img, f"Czq-流媒体推流控制台 {APP_VERSION}", menu)
        threading.Thread(target=self.tray_icon.run, daemon=True).start()

    def toggle_window_visibility(self):
        if self.root.state() == "withdrawn" or self.root.state() == "iconic":
            self.show_from_tray()
        else:
            self.hide_to_tray()

    def show_from_tray(self):
        try:
            self.root.deiconify()
            self.root.lift()
            self.root.focus_force()
        except Exception:
            pass

    def hide_to_tray(self):
        try:
            if HAS_PYSTRAY and self.tray_icon is not None:
                self.root.withdraw()
            else:
                self.root.iconify()
        except Exception:
            pass

    def exit_from_tray(self):
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None
        self.stop_server()
        self.root.destroy()

    def load_or_create_config(self):
        os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
        if not os.path.exists(CONFIG_FILE):
            default_copy = json.loads(json.dumps(DEFAULT_CONFIG))
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(default_copy, f, indent=2, ensure_ascii=False)
            return default_copy
        try:
            with open(CONFIG_FILE, "r", encoding="utf-8") as f:
                data = json.load(f)
            if not isinstance(data, dict):
                raise ValueError("配置文件根节点非 JSON 对象")
        except Exception:
            default_copy = json.loads(json.dumps(DEFAULT_CONFIG))
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(default_copy, f, indent=2, ensure_ascii=False)
            return default_copy

        for k, v in DEFAULT_CONFIG.items():
            if k not in data:
                data[k] = json.loads(json.dumps(v))
            elif isinstance(v, dict) and isinstance(data[k], dict):
                for sub_k, sub_v in v.items():
                    if sub_k not in data[k]:
                        data[k][sub_k] = json.loads(json.dumps(sub_v))
        return data

    def _normalize_all_stream_paths(self):
        raw_paths = self.config.get("stream_paths") or ["live/stream1"]
        norm_paths = []
        for p in raw_paths:
            np = normalize_live_path(str(p))
            if np not in norm_paths:
                norm_paths.append(np)
        self.config["stream_paths"] = norm_paths
        self.config["active_stream_path"] = normalize_live_path(str(self.config.get("active_stream_path", norm_paths[0])))
        if self.config["active_stream_path"] not in norm_paths:
            self.config["active_stream_path"] = norm_paths[0]

    def _ensure_stream_keys_dict(self):
        old_sk = self.config.get("stream_keys", {})
        new_sk = {}
        for k, v in old_sk.items():
            nk = normalize_live_path(str(k))
            if isinstance(v, dict):
                new_sk[nk] = {"enabled": bool(v.get("enabled", False)), "key": str(v.get("key", "")).strip().strip("/")}
        for path in self.config.get("stream_paths", ["live/stream1"]):
            if path not in new_sk:
                new_sk[path] = {"enabled": False, "key": ""}
        self.config["stream_keys"] = new_sk

    def _get_launch_command_for_startup(self):
        if getattr(sys, "frozen", False):
            return f'"{sys.executable}" --minimized'
        return f'"{sys.executable}" "{os.path.abspath(__file__)}" --minimized'

    def _purge_all_autostart_entries(self):
        """彻底清除注册表 Run、StartupApproved 及启动文件夹中与本程序或调试期 python.exe 相关的自启项"""
        if os.name != "nt" or winreg is None:
            return

        script_path = os.path.abspath(__file__).lower()
        exe_name = os.path.basename(sys.executable).lower()
        markers = {
            RUN_APP_NAME.lower(),
            "czq-流媒体推流控制台",
            "czqstreamserverconsole",
            script_path,
        }
        if getattr(sys, "frozen", False) and exe_name != "python.exe":
            markers.add(exe_name)

        def _clean_hive(hive, subkey, delete_approved=False):
            to_delete = []
            try:
                with winreg.OpenKey(hive, subkey, 0, winreg.KEY_READ | winreg.KEY_SET_VALUE) as key:
                    idx = 0
                    while True:
                        try:
                            val_name, val_data, _ = winreg.EnumValue(key, idx)
                            idx += 1
                        except OSError:
                            break
                        name_l = str(val_name).lower()
                        data_l = str(val_data).lower()
                        is_match = (
                            name_l == RUN_APP_NAME.lower()
                            or any(m in name_l or m in data_l for m in markers)
                            or ("python" in data_l and "main.py" in data_l and "czq" in data_l)
                        )
                        if is_match:
                            to_delete.append(val_name)

                    for vname in to_delete:
                        try:
                            winreg.DeleteValue(key, vname)
                        except OSError:
                            pass
            except OSError:
                pass

            if delete_approved and to_delete:
                try:
                    with winreg.OpenKey(hive, STARTUP_APPROVED_KEY, 0, winreg.KEY_SET_VALUE) as akey:
                        for vname in to_delete:
                            try:
                                winreg.DeleteValue(akey, vname)
                            except OSError:
                                pass
                except OSError:
                    pass

        _clean_hive(winreg.HKEY_CURRENT_USER, RUN_REG_KEY, delete_approved=True)
        _clean_hive(winreg.HKEY_LOCAL_MACHINE, RUN_REG_KEY, delete_approved=False)

        startup_dir = os.path.join(
            os.environ.get("APPDATA", ""),
            r"Microsoft\Windows\Start Menu\Programs\Startup"
        )
        if os.path.isdir(startup_dir):
            for fname in os.listdir(startup_dir):
                fl = fname.lower()
                if "czq" in fl or "流媒体推流控制台" in fl:
                    try:
                        os.remove(os.path.join(startup_dir, fname))
                    except OSError:
                        pass

    def _set_windows_autostart(self, enabled: bool):
        if os.name != "nt" or winreg is None:
            return
        try:
            self._purge_all_autostart_entries()
            if enabled:
                if not getattr(sys, "frozen", False):
                    self.log("[自启提示] 当前为 Python 源码调试模式，已跳过将 python.exe 写入系统启动项。")
                    return
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_KEY, 0, winreg.KEY_SET_VALUE) as key:
                    winreg.SetValueEx(key, RUN_APP_NAME, 0, winreg.REG_SZ, self._get_launch_command_for_startup())
        except Exception as e:
            self.log(f"[自启设置] 注册表更新失败: {e}")

    def _sync_autostart_state(self):
        """启动时以配置文件为准强制校准系统自启项，消除历史残留"""
        self._set_windows_autostart(bool(self.var_auto_launch.get()))

    def on_autostart_toggled(self):
        enabled = self.var_auto_launch.get()
        self.config["auto_launch_windows"] = enabled
        self._set_windows_autostart(enabled)
        self.save_config(silent=True)
        self.log(f"[系统] 开机自启动已{'开启' if enabled else '关闭'}（已同步清理系统启动项）")

    def on_hide_on_autostart_toggled(self):
        enabled = self.var_hide_on_autostart.get()
        self.config["hide_on_auto_launch"] = enabled
        if self.var_auto_launch.get():
            self._set_windows_autostart(True)
        self.save_config(silent=True)
        self.log(f"[系统] 开机自启自动隐藏已{'开启' if enabled else '关闭'}")

    def hide_to_taskbar(self):
        self.hide_to_tray()
        if not HAS_PYSTRAY:
            self.log("[提示] 未安装 pystray，已隐藏到任务栏；安装 pystray 可启用右下角托盘图标。")

    def _find_external_app(self, candidates):
        for p in candidates:
            if p and os.path.exists(p):
                return p
        return ""

    def launch_obs(self):
        saved_obs = (self.config.get("obs_path") or "").strip()
        candidates = [
            saved_obs,
            r"C:\Program Files\obs-studio\bin\64bit\obs64.exe",
            r"C:\Program Files (x86)\obs-studio\bin\64bit\obs64.exe",
            os.path.join(os.environ.get("ProgramFiles", ""), "obs-studio", "bin", "64bit", "obs64.exe"),
        ]
        exe = self._find_external_app(candidates)
        if not exe:
            picked = filedialog.askopenfilename(
                parent=self.root,
                title="定位 OBS 可执行文件 (obs64.exe)",
                filetypes=[("OBS 可执行程序", "*.exe"), ("所有文件", "*.*")]
            )
            if not picked:
                return
            self.config["obs_path"] = picked
            self.save_config(silent=True)
            self.log(f"[路径已保存] OBS 路径设置为: {picked}")
            return
        try:
            subprocess.Popen([exe], cwd=os.path.dirname(exe))
            self.log(f"[快捷启动] 已启动 OBS: {exe}")
        except Exception as e:
            messagebox.showerror("启动失败", f"无法打开 OBS：{e}")

    def launch_vmix(self):
        saved_vmix = (self.config.get("vmix_path") or "").strip()
        candidates = [
            saved_vmix,
            r"C:\Program Files (x86)\vMix\vMix64.exe",
            r"C:\Program Files\vMix\vMix64.exe",
            r"C:\Program Files (x86)\vMix\vMix.exe",
            r"C:\Program Files\vMix\vMix.exe",
        ]
        exe = self._find_external_app(candidates)
        if not exe:
            picked = filedialog.askopenfilename(
                parent=self.root,
                title="定位 vMix 可执行文件",
                filetypes=[("vMix 可执行程序", "*.exe"), ("所有文件", "*.*")]
            )
            if not picked:
                return
            self.config["vmix_path"] = picked
            self.save_config(silent=True)
            self.log(f"[路径已保存] vMix 路径设置为: {picked}")
            return
        try:
            subprocess.Popen([exe], cwd=os.path.dirname(exe))
            self.log(f"[快捷启动] 已启动 vMix: {exe}")
        except Exception as e:
            messagebox.showerror("启动失败", f"无法打开 vMix：{e}")

    def _get_target_host(self):
        mode = self.config.get("network_mode", "lan")
        if mode == "public_ip":
            pub = self.ent_pub_ip.get().strip() if hasattr(self, "ent_pub_ip") else self.config.get("public_ip", "").strip()
            return pub if pub else self.local_ip
        if mode == "custom":
            custom = self.ent_custom_host.get().strip() if hasattr(self, "ent_custom_host") else self.config.get("custom_host", "").strip()
            return custom if custom else self.local_ip
        return self.local_ip

    def _read_right_spec_values(self):
        res = self.sel_res.get() if hasattr(self, "sel_res") else self.config["video_audio_constraints"]["max_resolution"]
        fps_str = self.sel_fps.get() if hasattr(self, "sel_fps") else str(self.config["video_audio_constraints"]["max_fps"])
        try:
            fps = int(fps_str)
        except ValueError:
            fps = 60

        lat_raw = self.ent_latency.get().strip() if hasattr(self, "ent_latency") else str(self.config["low_latency_tuning"]["target_latency_ms"])
        try:
            latency_ms = max(30, min(200, int(lat_raw)))
        except ValueError:
            latency_ms = int(self.config["low_latency_tuning"].get("target_latency_ms", 150))

        pub_ip = self.ent_pub_ip.get().strip() if hasattr(self, "ent_pub_ip") else self.config.get("public_ip", "")
        custom_host = self.ent_custom_host.get().strip() if hasattr(self, "ent_custom_host") else self.config.get("custom_host", "")
        return res, fps, latency_ms, pub_ip, custom_host

    def sync_left_and_right(self, silent=False):
        res, fps, latency_ms, pub_ip, custom_host = self._read_right_spec_values()
        self.config["video_audio_constraints"]["max_resolution"] = res
        self.config["video_audio_constraints"]["max_fps"] = fps
        self.config["low_latency_tuning"]["target_latency_ms"] = latency_ms
        self.config["low_latency_tuning"]["srt_latency_us"] = latency_ms * 500
        self.config["public_ip"] = pub_ip
        self.config["custom_host"] = custom_host

        if hasattr(self, "lbl_hero_res"):
            res_short = res.split(" ")[0]
            self.lbl_hero_res.config(text=f"{res_short} {fps}fps")
        if hasattr(self, "lbl_hero_lat"):
            self.lbl_hero_lat.config(text=f"<{latency_ms}ms")

        self.refresh_urls(silent=silent)

    def save_config(self, silent=False):
        try:
            res, fps, latency_ms, pub_ip, custom_host = self._read_right_spec_values()
            self._save_current_stream_key_to_config()

            self.config["auto_start_on_launch"] = self.var_auto_start.get()
            self.config["auto_launch_windows"] = self.var_auto_launch.get()
            self.config["hide_on_auto_launch"] = self.var_hide_on_autostart.get()
            self.config["public_ip"] = pub_ip
            self.config["custom_host"] = custom_host

            self.config["protocols"]["rtmp_enabled"] = self.var_rtmp.get()
            self.config["protocols"]["rtmp_port"] = int(self.ent_rtmp_port.get().strip())
            self.config["protocols"]["srt_enabled"] = self.var_srt.get()
            self.config["protocols"]["srt_port"] = int(self.ent_srt_port.get().strip())
            self.config["protocols"]["rtsp_enabled"] = self.var_rtsp.get()
            self.config["protocols"]["rtsp_port"] = int(self.ent_rtsp_port.get().strip())

            self.config["video_audio_constraints"]["max_resolution"] = res
            self.config["video_audio_constraints"]["max_fps"] = fps
            self.config["low_latency_tuning"]["target_latency_ms"] = latency_ms
            self.config["low_latency_tuning"]["srt_latency_us"] = latency_ms * 500

            os.makedirs(os.path.dirname(CONFIG_FILE), exist_ok=True)
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=2, ensure_ascii=False)

            self.generate_engine_yaml()
            self.sync_left_and_right(silent=True)
            if not silent:
                self.log(f"[系统] 配置已保存至 {CONFIG_FILE}")
        except ValueError:
            messagebox.showerror("参数错误", "端口号和目标延迟必须为有效整数。")

    def generate_engine_yaml(self):
        p = self.config["protocols"]
        t = self.config["low_latency_tuning"]
        yaml_content = f"""logLevel: info
logDestinations: [stdout]

# 仅监听本机回环地址，供控制台读取实时推流状态
api: yes
apiAddress: 127.0.0.1:9997

writeQueueSize: {t['write_queue_size']}
udpMaxPayloadSize: {t['udp_max_payload_size']}

rtmp: {'yes' if p['rtmp_enabled'] else 'no'}
rtmpAddress: :{p['rtmp_port']}
rtmpEncryption: "no"

srt: {'yes' if p['srt_enabled'] else 'no'}
srtAddress: :{p['srt_port']}

rtsp: {'yes' if p['rtsp_enabled'] else 'no'}
rtspAddress: :{p['rtsp_port']}
rtspTransports: [udp, multicast, tcp]

webrtc: no
hls: no

paths:
  all_others:
    source: publisher
    overridePublisher: yes
"""
        os.makedirs(os.path.dirname(ENGINE_YAML), exist_ok=True)
        with open(ENGINE_YAML, "w", encoding="utf-8") as f:
            f.write(yaml_content)

    def _build_ui(self):
        root_wrap = tk.Frame(self.root, bg=BG_ROOT)
        root_wrap.pack(fill="both", expand=True, padx=sp(16), pady=sp(14))

        # FlClash 风格顶栏：左侧标题 + 右侧轻量胶囊操作组
        header = tk.Frame(root_wrap, bg=BG_ROOT)
        header.pack(fill="x", pady=(sp(2), sp(10)))

        title_wrap = tk.Frame(header, bg=BG_ROOT)
        title_wrap.pack(side="left")
        tk.Label(
            title_wrap, text="Czq-流媒体推流控制台",
            bg=BG_ROOT, fg=TEXT_PRIMARY, font=sf(("Microsoft YaHei", 15, "bold"))
        ).pack(side="left")

        vw, vh = sp(78), sp(24)
        ver_badge = tk.Canvas(title_wrap, width=vw, height=vh, bg=BG_ROOT, highlightthickness=0, bd=0)
        ver_badge.pack(side="left", padx=(sp(8), 0), pady=(sp(2), 0))
        draw_shape(ver_badge, vw - sp(2), vh, vh // 2, fill=ACCENT_SOFT_BG, parent_bg=BG_ROOT, outline=ACCENT_SOFT_BORDER, width=1, tag="bg")
        ver_badge.create_text((vw - sp(2)) / 2.0, vh / 2.0, text=APP_VERSION, fill=ACCENT_BLUE, font=sf(("Consolas", 8, "bold")))

        PillButton(
            header, text="保存配置", command=lambda: self.save_config(silent=False),
            bg_color=ACCENT_SOFT_BG, hover_color=PUSH_PILL_BG, fg_color=ACCENT_BLUE, border_color=ACCENT_SOFT_BORDER,
            height=32, padx=14, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_ROOT
        ).pack(side="right")

        PillButton(
            header, text="隐藏为小图标", command=self.hide_to_taskbar,
            bg_color=BG_CARD, hover_color=BG_PILL_HOVER, fg_color=TEXT_MUTED, border_color=BORDER_CARD,
            height=32, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_ROOT
        ).pack(side="right", padx=(0, sp(6)))

        PillButton(
            header, text="打开 vMix", command=self.launch_vmix,
            bg_color=BG_CARD, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=32, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_ROOT
        ).pack(side="right", padx=(0, sp(6)))

        PillButton(
            header, text="打开 OBS", command=self.launch_obs,
            bg_color=BG_CARD, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=32, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_ROOT
        ).pack(side="right", padx=(0, sp(6)))

        row1 = tk.Frame(root_wrap, bg=BG_ROOT)
        row1.pack(fill="x", pady=(0, sp(10)))
        row1.columnconfigure(0, weight=1, uniform="top_row")
        row1.columnconfigure(1, weight=1, uniform="top_row")

        hero_card = LightCard(row1, radius=22, pad_x=15, pad_y=16)
        hero_card.grid(row=0, column=0, sticky="nsew", padx=(0, sp(6)))
        hero_card.config(height=sp(184))

        hero_in = hero_card.inner
        hero_left = tk.Frame(hero_in, bg=BG_CARD)
        hero_left.pack(side="left", fill="both", expand=True, pady=sp(2))

        status_line = tk.Frame(hero_left, bg=BG_CARD)
        status_line.pack(anchor="w")
        tk.Label(status_line, text="引擎状态", bg=BG_CARD, fg=TEXT_HINT, font=sf(("Microsoft YaHei", 9, "bold"))).pack(side="left", padx=(0, sp(8)))
        self.status_badge = tk.Canvas(status_line, width=sp(84), height=sp(26), bg=BG_CARD, highlightthickness=0, bd=0)
        self.status_badge.pack(side="left")
        self._draw_status_badge(False)

        self.lbl_host_big = tk.Label(hero_left, text=self.local_ip, bg=BG_CARD, fg=TEXT_PRIMARY, font=sf(("Consolas", 20, "bold")))
        self.lbl_host_big.pack(anchor="w", pady=(sp(7), sp(7)))

        badges_row = tk.Frame(hero_left, bg=BG_CARD)
        badges_row.pack(anchor="w")

        v = self.config["video_audio_constraints"]
        t = self.config["low_latency_tuning"]
        res_init = f"{v['max_resolution'].split(' ')[0]} {v['max_fps']}fps"
        lat_init = f"<{t['target_latency_ms']}ms"

        bw1, bh1 = sp(108), sp(26)
        c_res = tk.Canvas(badges_row, width=bw1, height=bh1, bg=BG_CARD, highlightthickness=0, bd=0)
        draw_shape(c_res, bw1, bh1, bh1 // 2, fill=BG_PILL, parent_bg=BG_CARD, outline=BORDER_SUBTLE, width=1, tag="bg")
        self.lbl_hero_res = tk.Label(c_res, text=res_init, bg=BG_PILL, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 8, "bold")))
        c_res.create_window(bw1 / 2.0, bh1 / 2.0, window=self.lbl_hero_res)
        c_res.pack(side="left", padx=(0, sp(6)))

        bw2, bh2 = sp(126), sp(26)
        c_enc = tk.Canvas(badges_row, width=bw2, height=bh2, bg=BG_CARD, highlightthickness=0, bd=0)
        draw_shape(c_enc, bw2, bh2, bh2 // 2, fill=BG_PILL, parent_bg=BG_CARD, outline=BORDER_SUBTLE, width=1, tag="bg")
        c_enc.create_text(bw2 / 2.0, bh2 / 2.0, text="H.265 / H.264 / AV1", fill=TEXT_MUTED, font=sf(("Microsoft YaHei", 8, "bold")))
        c_enc.pack(side="left", padx=(0, sp(6)))

        bw3, bh3 = sp(74), sp(26)
        c_lat = tk.Canvas(badges_row, width=bw3, height=bh3, bg=BG_CARD, highlightthickness=0, bd=0)
        draw_shape(c_lat, bw3, bh3, bh3 // 2, fill=BG_PILL, parent_bg=BG_CARD, outline=BORDER_SUBTLE, width=1, tag="bg")
        self.lbl_hero_lat = tk.Label(c_lat, text=lat_init, bg=BG_PILL, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 8, "bold")))
        c_lat.create_window(bw3 / 2.0, bh3 / 2.0, window=self.lbl_hero_lat)
        c_lat.pack(side="left")

        meta_row = tk.Frame(hero_left, bg=BG_CARD)
        meta_row.pack(anchor="w", pady=(sp(9), 0))
        self.lbl_uptime = tk.Label(meta_row, text="时长 00:00:00", bg=BG_CARD, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 9)))
        self.lbl_uptime.pack(side="left", padx=(0, sp(14)))
        tk.Label(meta_row, text=f"内网: {self.local_ip}", bg=BG_CARD, fg=TEXT_HINT, font=sf(("Consolas", 9))).pack(side="left")

        pb_size = sp(84)
        self.power_btn = tk.Canvas(hero_in, width=pb_size, height=pb_size, bg=BG_CARD, highlightthickness=0, bd=0, cursor="hand2")
        self.power_btn.pack(side="right", padx=(sp(8), sp(4)), pady=sp(22))
        self.power_btn.bind("<Button-1>", lambda _e: self.toggle_server())
        self._draw_power_button(False, animate_start=False)

        spec_card = LightCard(row1, radius=22, pad_x=15, pad_y=16)
        spec_card.grid(row=0, column=1, sticky="nsew", padx=(sp(6), 0))
        spec_card.config(height=sp(184))

        spec_in = spec_card.inner

        top_spec = tk.Frame(spec_in, bg=BG_CARD)
        top_spec.pack(fill="x", pady=(sp(1), sp(8)))
        tk.Label(top_spec, text="画质、延迟与自启", bg=BG_CARD, fg=TEXT_PRIMARY, font=sf(("Microsoft YaHei", 10, "bold"))).pack(side="left")

        self.var_auto_start = tk.BooleanVar(value=self.config.get("auto_start_on_launch", True))
        self.var_auto_launch = tk.BooleanVar(value=self.config.get("auto_launch_windows", False))
        self.var_hide_on_autostart = tk.BooleanVar(value=self.config.get("hide_on_auto_launch", False))

        g_hide = tk.Frame(top_spec, bg=BG_CARD)
        g_hide.pack(side="right")
        tk.Label(g_hide, text="自启隐藏", bg=BG_CARD, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 8, "bold"))).pack(side="left", padx=(0, sp(4)))
        PillToggle(g_hide, self.var_hide_on_autostart, command=self.on_hide_on_autostart_toggled, width=38, height=20, parent_bg=BG_CARD).pack(side="left")

        g_boot = tk.Frame(top_spec, bg=BG_CARD)
        g_boot.pack(side="right", padx=(0, sp(10)))
        tk.Label(g_boot, text="开机自启", bg=BG_CARD, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 8, "bold"))).pack(side="left", padx=(0, sp(4)))
        PillToggle(g_boot, self.var_auto_launch, command=self.on_autostart_toggled, width=38, height=20, parent_bg=BG_CARD).pack(side="left")

        g_auto = tk.Frame(top_spec, bg=BG_CARD)
        g_auto.pack(side="right", padx=(0, sp(10)))
        tk.Label(g_auto, text="自动推流", bg=BG_CARD, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 8, "bold"))).pack(side="left", padx=(0, sp(4)))
        PillToggle(g_auto, self.var_auto_start, command=lambda: self.save_config(silent=True), width=38, height=20, parent_bg=BG_CARD).pack(side="left")

        r1 = tk.Frame(spec_in, bg=BG_CARD)
        r1.pack(fill="x", pady=sp(3))
        tk.Label(r1, text="分辨率 / 帧率", bg=BG_CARD, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 9))).pack(side="left")
        self.sel_fps = PillSelect(
            r1, ["60", "50", "30", "24"], str(v["max_fps"]),
            on_change=lambda _v: self.sync_left_and_right(silent=True), width=74, height=28, parent_bg=BG_CARD
        )
        self.sel_fps.pack(side="right", padx=(sp(6), 0))
        self.sel_res = PillSelect(
            r1, ["3840x2160 (4K)", "2560x1440 (2K)", "1920x1080 (1080p)"], v["max_resolution"],
            on_change=lambda _v: self.sync_left_and_right(silent=True), width=152, height=28, parent_bg=BG_CARD
        )
        self.sel_res.pack(side="right")

        r2 = tk.Frame(spec_in, bg=BG_CARD)
        r2.pack(fill="x", pady=sp(3))
        tk.Label(r2, text="延迟(ms) / 公网IP", bg=BG_CARD, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 9))).pack(side="left")
        self.btn_fetch_ip = PillButton(
            r2, text="获取IP", command=self.detect_public_ip,
            bg_color=ACCENT_SOFT_BG, hover_color=PUSH_PILL_BG, fg_color=ACCENT_BLUE, border_color=ACCENT_SOFT_BORDER,
            height=28, padx=11, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
        )
        self.ent_pub_ip = PillEntry(r2, width=124, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_pub_ip.set_text(self.config.get("public_ip", ""))
        self.ent_pub_ip.entry.bind("<KeyRelease>", lambda _e: self.sync_left_and_right(silent=True))

        self.lan_info_holder = tk.Frame(r2, bg=BG_CARD)
        self.lbl_lan_ip = tk.Label(self.lan_info_holder, text=f"IP {self.local_ip}", bg=BG_CARD, fg=TEXT_PRIMARY, font=sf(("Consolas", 8, "bold")))
        self.lbl_lan_ip.pack(side="right", padx=(sp(6), 0))
        self.lbl_lan_gw = tk.Label(self.lan_info_holder, text=f"网关 {self.gateway_ip}", bg=BG_CARD, fg=TEXT_HINT, font=sf(("Consolas", 8)))
        self.lbl_lan_gw.pack(side="right")

        self.ent_latency = PillEntry(r2, width=56, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_latency.set_text(t["target_latency_ms"])
        self.ent_latency.entry.bind("<KeyRelease>", lambda _e: self.sync_left_and_right(silent=True))
        self.ent_latency.pack(side="right")

        r3 = tk.Frame(spec_in, bg=BG_CARD)
        r3.pack(fill="x", pady=sp(3))
        tk.Label(r3, text="地址模式", bg=BG_CARD, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 9))).pack(side="left")
        self.ent_custom_host = PillEntry(r3, width=124, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_custom_host.set_text(self.config.get("custom_host", ""))
        self.ent_custom_host.entry.bind("<KeyRelease>", lambda _e: self.sync_left_and_right(silent=True))
        self.ent_custom_host.pack(side="right", padx=(sp(6), 0))
        self.mode_pills = {}
        for m_key, m_label in [("custom", "域名"), ("public_ip", "公网"), ("lan", "局域网")]:
            btn = PillButton(
                r3, text=m_label, command=lambda k=m_key: self.set_network_mode(k),
                height=28, padx=10, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
            )
            btn.pack(side="right", padx=(sp(4), 0))
            self.mode_pills[m_key] = btn
        self._refresh_mode_pills()

        proto_grid = tk.Frame(root_wrap, bg=BG_ROOT)
        proto_grid.pack(fill="x", pady=(0, sp(10)))
        for col_i in range(3):
            proto_grid.columnconfigure(col_i, weight=1, uniform="proto")

        p = self.config["protocols"]
        self.var_rtmp = tk.BooleanVar(value=p["rtmp_enabled"])
        self.var_srt = tk.BooleanVar(value=p["srt_enabled"])
        self.var_rtsp = tk.BooleanVar(value=p["rtsp_enabled"])

        proto_items = [
            ("RTMP", self.var_rtmp, p["rtmp_port"]),
            ("SRT", self.var_srt, p["srt_port"]),
            ("RTSP", self.var_rtsp, p["rtsp_port"]),
        ]
        self.port_widgets = {}
        for idx, (name, var, port) in enumerate(proto_items):
            pad_l = 0 if idx == 0 else sp(5)
            pad_r = 0 if idx == 2 else sp(5)
            card = LightCard(proto_grid, radius=20, pad_x=15, pad_y=12)
            card.grid(row=0, column=idx, sticky="nsew", padx=(pad_l, pad_r))
            card.config(height=sp(88))

            cin = card.inner
            top_p = tk.Frame(cin, bg=BG_CARD)
            top_p.pack(fill="x", pady=(sp(1), 0))
            tk.Label(top_p, text=name, bg=BG_CARD, fg=TEXT_PRIMARY, font=sf(("Microsoft YaHei", 10, "bold"))).pack(side="left")
            sw = PillToggle(top_p, var, command=lambda: self.save_config(silent=True), width=48, height=24, parent_bg=BG_CARD)
            sw.pack(side="right")

            bot_p = tk.Frame(cin, bg=BG_CARD)
            bot_p.pack(fill="x", pady=(sp(8), sp(1)))
            tk.Label(bot_p, text="监听端口", bg=BG_CARD, fg=TEXT_MUTED, font=sf(("Microsoft YaHei", 9))).pack(side="left")
            pe = PillEntry(bot_p, width=96, height=26, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
            pe.set_text(port)
            pe.entry.bind("<KeyRelease>", lambda _e: self.sync_left_and_right(silent=True))
            pe.pack(side="right")
            self.port_widgets[name] = pe

        self.ent_rtmp_port = self.port_widgets["RTMP"]
        self.ent_srt_port = self.port_widgets["SRT"]
        self.ent_rtsp_port = self.port_widgets["RTSP"]

        stream_card = LightCard(root_wrap, radius=22, pad_x=15, pad_y=14)
        stream_card.pack(fill="x", pady=(0, sp(10)))
        self.stream_card = stream_card
        stream_card.config(height=sp(382))

        sin = stream_card.inner
        bar_top = tk.Frame(sin, bg=BG_CARD)
        bar_top.pack(fill="x", pady=(sp(2), sp(10)))

        tk.Label(bar_top, text="多路流与地址", bg=BG_CARD, fg=TEXT_PRIMARY, font=sf(("Microsoft YaHei", 11, "bold"))).pack(side="left", padx=(0, sp(12)))

        self.pill_bar_holder = tk.Frame(sin, bg=BG_CARD)
        self.pill_bar_holder.pack(fill="x", pady=(0, sp(7)))
        self.stream_pill_dot_widgets = {}

        PillButton(
            bar_top, text="↻ 刷新", command=self.sync_left_and_right,
            bg_color=ACCENT_BLUE, hover_color=ACCENT_BLUE_HOVER, fg_color="#FFFFFF",
            height=30, padx=14, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right")

        PillButton(
            bar_top, text="- 删除", command=self.remove_current_stream,
            bg_color=BG_PILL, hover_color=RED_BG, fg_color=TEXT_MUTED, border_color=BORDER_CARD,
            height=30, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right", padx=(0, sp(6)))

        PillButton(
            bar_top, text="+ 新增流", command=self.add_stream_dialog,
            bg_color=BG_PILL, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=30, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right", padx=(0, sp(6)))

        key_controls = tk.Frame(bar_top, bg=BG_CARD)
        key_controls.pack(side="right", padx=(sp(4), sp(7)))

        kw, kh = sp(132), sp(28)
        key_tag_c = tk.Canvas(key_controls, width=kw, height=kh, bg=BG_CARD, highlightthickness=0, bd=0)
        key_tag_c.pack(side="left")
        draw_shape(key_tag_c, kw - sp(4), kh, kh // 2, fill=BG_PILL, parent_bg=BG_CARD, outline=BORDER_CARD, width=1, tag="bg")
        self.var_cur_key_enabled = tk.BooleanVar(value=False)
        sw_key = PillToggle(key_tag_c, self.var_cur_key_enabled, command=self._on_cur_stream_key_changed, width=36, height=20, parent_bg=BG_PILL)
        key_tag_c.create_window(sp(23), kh / 2.0, window=sw_key)
        self.lbl_cur_key_title = tk.Label(key_tag_c, text="拉流密钥", bg=BG_PILL, fg=TEXT_PRIMARY, font=sf(("Microsoft YaHei", 8, "bold")))
        key_tag_c.create_window(sp(85), kh / 2.0, window=self.lbl_cur_key_title)

        self.ent_cur_stream_key = PillEntry(key_controls, width=174, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_cur_stream_key.entry.bind("<KeyRelease>", lambda _e: self._on_cur_stream_key_changed())
        self.ent_cur_stream_key.pack(side="left", padx=(sp(5), 0))

        url_defs = [
            ("push_rtmp", "推流 · RTMP", PUSH_PILL_BG, PUSH_DOT, "#93C5FD", "#1E3A8A"),
            ("pull_rtmp", "拉流 · RTMP", PULL_PILL_BG, PULL_DOT, "#FDBA74", "#7C2D12"),
            ("push_srt", "推流 · SRT", PUSH_PILL_BG, PUSH_DOT, "#93C5FD", "#1E3A8A"),
            ("pull_srt", "拉流 · SRT", PULL_PILL_BG, PULL_DOT, "#FDBA74", "#7C2D12"),
            ("push_rtsp", "推流 · RTSP", PUSH_PILL_BG, PUSH_DOT, "#93C5FD", "#1E3A8A"),
            ("pull_rtsp", "拉流 · RTSP", PULL_PILL_BG, PULL_DOT, "#FDBA74", "#7C2D12"),
        ]
        self.url_entries = {}
        tw, th = sp(194), sp(30)
        for key, label_txt, pill_bg, dot_col, border_col, txt_col in url_defs:
            row = tk.Frame(sin, bg=BG_CARD)
            row.pack(fill="x", pady=sp(4))

            tag_c = tk.Canvas(row, width=tw, height=th, bg=BG_CARD, highlightthickness=0, bd=0)
            tag_c.pack(side="left")
            draw_shape(tag_c, tw - sp(4), th, th // 2, fill=pill_bg, parent_bg=BG_CARD, outline=border_col, width=1, tag="bg")
            tag_c.create_oval(sp(13), sp(12), sp(20), sp(19), fill=dot_col, outline=dot_col)
            tag_c.create_text(sp(29), th / 2.0, text=label_txt, anchor="w", fill=txt_col, font=sf(("Microsoft YaHei", 9, "bold")))

            pe = PillEntry(row, width=480, height=30, readonly=True, bg_pill=BG_SUBCARD, parent_bg=BG_CARD, font=("Consolas", 9))
            pe.pack(side="left", fill="x", expand=True, padx=(sp(10), sp(10)))
            self.url_entries[key] = pe

            PillButton(
                row, text="复制", command=lambda k=key: self.copy_url(k),
                bg_color=BG_PILL, hover_color=ACCENT_SOFT_BG, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
                height=30, padx=16, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
            ).pack(side="right")

        log_card = LightCard(root_wrap, radius=22, pad_x=15, pad_y=12)
        log_card.pack(fill="both", expand=True)

        lin = log_card.inner
        tk.Label(lin, text="实时引擎日志", bg=BG_CARD, fg=TEXT_PRIMARY, font=sf(("Microsoft YaHei", 11, "bold"))).pack(anchor="w", pady=(sp(1), sp(5)))

        self.txt_log = tk.Text(
            lin,
            height=5,
            bg=BG_SUBCARD,
            fg="#1E293B",
            insertbackground=ACCENT_BLUE,
            relief="flat",
            bd=0,
            font=sf(("Consolas", 9)),
            padx=sp(10),
            pady=sp(6)
        )
        self.txt_log.pack(fill="both", expand=True)

    def _apply_network_mode_ui(self):
        mode = self.config.get("network_mode", "lan")
        self.local_ip = get_local_ip()
        self.gateway_ip = get_gateway_ip()
        self.lbl_lan_ip.config(text=f"IP {self.local_ip}")
        self.lbl_lan_gw.config(text=f"网关 {self.gateway_ip}")

        self.btn_fetch_ip.pack_forget()
        self.ent_pub_ip.pack_forget()
        self.lan_info_holder.pack_forget()

        if mode == "lan":
            self.lan_info_holder.pack(side="right", padx=(sp(6), 0))
        else:
            self.btn_fetch_ip.pack(side="right", padx=(sp(6), 0))
            self.ent_pub_ip.pack(side="right", padx=(sp(6), 0))
            if mode == "public_ip" and not self.ent_pub_ip.get().strip():
                self.detect_public_ip()

    def _load_active_stream_key_ui(self):
        self._ensure_stream_keys_dict()
        active = self.config.get("active_stream_path", "live/stream1")
        item = self.config["stream_keys"].get(active, {"enabled": False, "key": ""})
        suffix = active.split("/", 1)[1] if "/" in active else active
        self.lbl_cur_key_title.config(text=f"{suffix}密钥")
        self.var_cur_key_enabled.set(bool(item.get("enabled", False)))
        self.ent_cur_stream_key.set_text(item.get("key", ""))
        self._update_stream_activity_ui()

    def _save_current_stream_key_to_config(self):
        self._ensure_stream_keys_dict()
        active = self.config.get("active_stream_path", "live/stream1")
        self.config["stream_keys"][active] = {
            "enabled": bool(self.var_cur_key_enabled.get()),
            "key": self.ent_cur_stream_key.get().strip().strip("/")
        }

    def _on_cur_stream_key_changed(self):
        self._save_current_stream_key_to_config()
        self.refresh_urls(silent=True)

    def _refresh_mode_pills(self):
        cur = self.config.get("network_mode", "lan")
        for k, btn in self.mode_pills.items():
            active = (k == cur)
            btn.bg_color = ACCENT_BLUE if active else BG_PILL
            btn.hover_color = ACCENT_BLUE_HOVER if active else BG_PILL_HOVER
            btn.fg_color = "#FFFFFF" if active else TEXT_MUTED
            btn.border_color = "" if active else BORDER_CARD
            btn._redraw()

    def set_network_mode(self, mode):
        self.config["network_mode"] = mode
        self._refresh_mode_pills()
        self._apply_network_mode_ui()
        self.save_config(silent=True)
        self.sync_left_and_right(silent=False)

    def detect_public_ip(self):
        self.log("[公网] 正在查询本机公网 IP...")
        def worker():
            ip = fetch_public_ip()
            self.root.after(0, self._on_public_ip_fetched, ip)
        threading.Thread(target=worker, daemon=True).start()

    def _on_public_ip_fetched(self, ip):
        if ip:
            self.ent_pub_ip.set_text(ip)
            self.config["public_ip"] = ip
            self.config["network_mode"] = "public_ip"
            self._refresh_mode_pills()
            self._apply_network_mode_ui()
            self.save_config(silent=True)
            self.sync_left_and_right(silent=False)
            self.log(f"[公网] 已获取公网 IP: {ip}")
        else:
            self.log("[公网] 未能自动获取公网 IP，可手动填写或使用域名/映射地址。")

    def _draw_status_badge(self, running: bool):
        self.status_badge.delete("txt")
        bw, bh = sp(84), sp(26)
        bg = GREEN_BG if running else RED_BG
        fg = GREEN_FG if running else RED_FG
        txt = "运行中" if running else "已停止"
        draw_shape(self.status_badge, bw, bh, bh // 2, fill=bg, parent_bg=BG_CARD, tag="bg")
        self.status_badge.create_oval(sp(12), sp(10), sp(19), sp(17), fill=fg, outline=fg, tags="txt")
        self.status_badge.create_text(sp(50), bh / 2.0, text=txt, fill=fg, font=sf(("Microsoft YaHei", 9, "bold")), tags="txt")

    def _play_power_wave(self, running: bool):
        """启动/停止时播放柔和的光环扫过与粒子环绕动画。"""
        wave_id = getattr(self, "_power_wave_id", None)
        if wave_id is not None:
            try:
                self.root.after_cancel(wave_id)
            except Exception:
                pass
            self._power_wave_id = None

        total_steps = 24

        def frame(step=0):
            if step > total_steps:
                self._power_wave_id = None
                self._render_power_static(running, scale=1.0, ripples=None, orbit_phase=None)
                return

            t = step / float(total_steps)
            pop_in = ease_out_cubic(min(1.0, t / 0.48))
            settle = ease_out_cubic(max(0.0, (t - 0.48) / 0.52))
            scale = 0.93 + 0.12 * pop_in - 0.05 * settle

            self._render_power_static(
                running,
                scale=scale,
                ripples=None,
                orbit_phase=t,
            )
            self._power_wave_id = self.root.after(16, lambda: frame(step + 1))

        frame(0)

    def _render_power_static(self, running: bool, scale: float = 1.0, ripples=None, orbit_phase=None):
        self.power_btn.delete("all")
        cx, cy = sp(42), sp(42)
        stroke_w = max(1, int(round(UI_SCALE)))

        if ripples:
            for r_wave, w_col, w_px in ripples:
                self.power_btn.create_oval(
                    cx - r_wave, cy - r_wave, cx + r_wave, cy + r_wave,
                    outline=w_col, width=max(1, int(round(w_px * UI_SCALE))), tags="ripple"
                )

        if orbit_phase is not None:
            phase = float(orbit_phase)
            accent = ACCENT_BLUE if running else "#64748B"
            glow_strength = 0.35 + 0.45 * math.sin(math.pi * phase)
            halo_col = blend_hex(BG_CARD, accent, 0.16 + 0.16 * glow_strength)
            r39 = sp(39)
            self.power_btn.create_oval(
                cx - r39, cy - r39, cx + r39, cy + r39,
                outline=halo_col, width=max(2, int(round(2 * UI_SCALE))), tags="orbit"
            )

            for idx, base_rad in enumerate((35, 40)):
                radius = sp(base_rad)
                angle = (phase * 430.0 * (1 if idx == 0 else -0.72) + idx * 138.0) % 360.0
                extent = 66 if idx == 0 else 48
                mix = 0.42 + 0.40 * math.sin(math.pi * phase + idx * 0.8)
                arc_col = blend_hex(BG_CARD, accent, max(0.18, min(0.82, mix)))
                self.power_btn.create_arc(
                    cx - radius, cy - radius, cx + radius, cy + radius,
                    start=angle, extent=extent, style=tk.ARC,
                    outline=arc_col, width=max(2, int(round(2 * UI_SCALE))) if idx == 0 else stroke_w, tags="orbit"
                )

            for idx, base_rad in enumerate((36.5, 39.0, 36.5)):
                radius = base_rad * UI_SCALE
                angle = math.radians((phase * 520.0 + idx * 120.0) % 360.0)
                px = cx + math.cos(angle) * radius
                py = cy + math.sin(angle) * radius
                dot_r = (1.3 + 0.7 * (0.5 + 0.5 * math.sin(math.pi * phase + idx))) * UI_SCALE
                dot_col = blend_hex(BG_CARD, accent, 0.62 + 0.25 * (0.5 + 0.5 * math.sin(math.pi * phase + idx)))
                self.power_btn.create_oval(
                    px - dot_r, py - dot_r, px + dot_r, py + dot_r,
                    fill=dot_col, outline="", tags="orbit"
                )

        bg = ACCENT_BLUE if running else "#E2E8F0"
        icon_col = "#FFFFFF" if running else TEXT_PRIMARY
        r = max(sp(18), min(sp(31), int(round(sp(29) * scale))))
        img_r = r + 2
        d = img_r * 2

        if HAS_PIL:
            if not hasattr(self.power_btn, "_btn_cache"):
                self.power_btn._btn_cache = {}
            bkey = ("power_v5", d, r, bg)
            if bkey not in self.power_btn._btn_cache:
                self.power_btn._btn_cache[bkey] = make_aa_round_image(d, d, r, bg, BG_CARD)
            self.power_btn.create_image(cx - img_r, cy - img_r, image=self.power_btn._btn_cache[bkey], anchor="nw", tags="bg")
        else:
            self.power_btn.create_oval(cx - r, cy - r, cx + r, cy + r, fill=bg, outline="", tags="bg")

        if running:
            bar_w = max(sp(5), int(round(5.5 * UI_SCALE * scale)))
            bar_h = max(sp(16), int(round(19 * UI_SCALE * scale)))
            gap = max(sp(4), int(round(5.5 * UI_SCALE * scale)))
            for sx in (cx - gap - bar_w, cx + gap):
                sy0 = cy - bar_h // 2
                if HAS_PIL:
                    pkey = ("pause_bar_v5", bar_w + 4, bar_h + 4, max(2, bar_w // 2), icon_col, bg)
                    if not hasattr(self.power_btn, "_icon_cache"):
                        self.power_btn._icon_cache = {}
                    if pkey not in self.power_btn._icon_cache:
                        self.power_btn._icon_cache[pkey] = make_aa_round_image(
                            bar_w + 4, bar_h + 4, max(2, bar_w // 2), icon_col, bg
                        )
                    self.power_btn.create_image(sx - 2, sy0 - 2, image=self.power_btn._icon_cache[pkey], anchor="nw", tags="icon")
                else:
                    self.power_btn.create_rectangle(sx, sy0, sx + bar_w, sy0 + bar_h, fill=icon_col, outline="", tags="icon")
        else:
            p_h = max(sp(18), int(round(20 * UI_SCALE * scale)))
            p_w = max(sp(15), int(round(17 * UI_SCALE * scale)))
            x0 = cx - p_w // 2 + sp(2)
            self.power_btn.create_polygon(
                x0, cy - p_h // 2,
                x0, cy + p_h // 2,
                x0 + p_w, cy,
                fill=icon_col, outline=icon_col, joinstyle="round", tags="icon"
            )

    def _draw_power_button(self, running: bool, animate_start: bool = False):
        if animate_start:
            self._play_power_wave(running)
        else:
            self._render_power_static(running, scale=1.0, ripples=None)

    def _poll_stream_status(self):
        """每秒触发一次本机 MediaMTX API 查询，网络读取放在后台线程。"""
        self._stream_poll_after_id = None
        engine_running = bool(self.process and self.process.poll() is None)
        if not engine_running:
            self._active_stream_paths = set()
            self._stream_api_failures = 0
            self._stream_api_error_logged = False
            self._update_stream_activity_ui()
        elif not self._stream_poll_inflight:
            self._stream_poll_inflight = True
            threading.Thread(target=self._fetch_stream_status_worker, daemon=True).start()

        try:
            self._stream_poll_after_id = self.root.after(1000, self._poll_stream_status)
        except tk.TclError:
            self._stream_poll_after_id = None

    def _fetch_stream_status_worker(self):
        active_paths = set()
        success = False
        error_text = ""
        try:
            request = urllib.request.Request(
                "http://127.0.0.1:9997/v3/paths/list",
                headers={"Accept": "application/json", "User-Agent": "CzqStreamServerConsole"},
            )
            with urllib.request.urlopen(request, timeout=1.2) as response:
                payload = json.loads(response.read().decode("utf-8", errors="replace"))
            active_paths = extract_ready_stream_paths(payload)
            success = True
        except Exception as exc:
            error_text = str(exc)

        try:
            self.root.after(0, self._on_stream_status_result, active_paths, success, error_text)
        except tk.TclError:
            pass

    def _on_stream_status_result(self, active_paths, success, error_text=""):
        self._stream_poll_inflight = False
        if success:
            self._stream_api_failures = 0
            self._stream_api_error_logged = False
            self._active_stream_paths = set(active_paths or ())
        else:
            self._stream_api_failures += 1
            if self._stream_api_failures >= 3:
                self._active_stream_paths = set()
            if not self._stream_api_error_logged and self.process and self.process.poll() is None:
                self.log("[流监测] 本机状态接口暂不可用，实时推流状态可能无法显示。")
                self._stream_api_error_logged = True

        self._update_stream_activity_ui()

    def _update_stream_activity_ui(self):
        """逐路更新多路流状态；只显示各自通道状态。"""
        engine_running = bool(self.process and self.process.poll() is None)
        d0, d1 = sp(5), sp(11)

        for stream_path, status_label in list(self.stream_pill_status_labels.items()):
            try:
                dot = self.stream_pill_dot_widgets.get(stream_path)
                if not engine_running:
                    status_label.config(text="未启动", fg=TEXT_MUTED)
                    if dot:
                        dot.delete("all")
                        dot.create_oval(d0, d0, d1, d1, fill="#CBD5E1", outline="")
                elif self._stream_api_failures >= 3:
                    status_label.config(text="检测异常", fg=RED_FG)
                    if dot:
                        dot.delete("all")
                        dot.create_oval(d0, d0, d1, d1, fill=RED_FG, outline="")
                elif stream_path_is_online(stream_path, self._active_stream_paths):
                    status_label.config(text="推流中", fg=GREEN_FG)
                else:
                    status_label.config(text="未推流", fg=TEXT_MUTED)
                    if dot:
                        dot.delete("all")
                        dot.create_oval(d0, d0, d1, d1, fill="#CBD5E1", outline="")
            except tk.TclError:
                pass

        any_online = engine_running and self._stream_api_failures < 3 and any(
            stream_path_is_online(path, self._active_stream_paths)
            for path in self.stream_pill_status_labels
        )
        if any_online and self._stream_blink_after_id is None:
            self._animate_stream_activity_dot()
        elif not any_online and self._stream_blink_after_id is not None:
            try:
                self.root.after_cancel(self._stream_blink_after_id)
            except Exception:
                pass
            self._stream_blink_after_id = None

    def _animate_stream_activity_dot(self):
        """同时呼吸显示所有正在推流通道的绿色状态点。"""
        self._stream_blink_after_id = None
        engine_running = bool(self.process and self.process.poll() is None)
        phase = self._stream_blink_phase
        pulse = 0.5 + 0.5 * math.sin(phase)
        any_online = False
        center = sp(8)
        d0, d1 = sp(5), sp(11)

        for stream_path, dot in list(self.stream_pill_dot_widgets.items()):
            try:
                dot.delete("all")
                is_online = (
                    engine_running
                    and self._stream_api_failures < 3
                    and stream_path_is_online(stream_path, self._active_stream_paths)
                )
                if is_online:
                    any_online = True
                    outer_r = (3.3 + 1.5 * pulse) * UI_SCALE
                    inner_r = (1.8 + 0.8 * pulse) * UI_SCALE
                    halo = blend_hex(BG_CARD, "#86EFAC", 0.30 + 0.38 * pulse)
                    core = blend_hex("#4ADE80", GREEN_FG, 0.45 + 0.45 * pulse)
                    dot.create_oval(center - outer_r, center - outer_r, center + outer_r, center + outer_r,
                                    fill=halo, outline="")
                    dot.create_oval(center - inner_r, center - inner_r, center + inner_r, center + inner_r,
                                    fill=core, outline="")
                elif self._stream_api_failures >= 3 and engine_running:
                    dot.create_oval(d0, d0, d1, d1, fill=RED_FG, outline="")
                else:
                    dot.create_oval(d0, d0, d1, d1, fill="#CBD5E1", outline="")
            except tk.TclError:
                pass

        self._stream_blink_phase = (phase + 0.24) % (2 * math.pi)
        if any_online:
            try:
                self._stream_blink_after_id = self.root.after(65, self._animate_stream_activity_dot)
            except tk.TclError:
                self._stream_blink_after_id = None

    def rebuild_stream_pills(self):
        for child in self.pill_bar_holder.winfo_children():
            child.destroy()
        self.stream_pill_status_labels = {}
        self.stream_pill_dot_widgets = {}

        paths = self.config.get("stream_paths", ["live/stream1"])
        if not paths:
            paths = ["live/stream1"]
            self.config["stream_paths"] = paths
        active = self.config.get("active_stream_path", paths[0])
        if active not in paths:
            active = paths[0]
            self.config["active_stream_path"] = active

        dot_sz = sp(16)
        d0, d1 = sp(5), sp(11)
        row_count = max(1, (len(paths) + 2) // 3)
        for row_index in range(row_count):
            row_frame = tk.Frame(self.pill_bar_holder, bg=BG_CARD)
            row_frame.pack(fill="x", pady=(0, sp(5)) if row_index < row_count - 1 else (0, 0))

            row_paths = paths[row_index * 3:(row_index + 1) * 3]
            for col_index, p in enumerate(row_paths):
                is_active = (p == active)
                item = tk.Frame(row_frame, bg=BG_CARD)
                item.grid(row=0, column=col_index, sticky="w", padx=(0, sp(18)))

                PillButton(
                    item,
                    text=p,
                    command=lambda path=p: self.select_stream_path(path),
                    bg_color=ACCENT_BLUE if is_active else BG_PILL,
                    hover_color=ACCENT_BLUE_HOVER if is_active else BG_PILL_HOVER,
                    fg_color="#FFFFFF" if is_active else TEXT_MUTED,
                    border_color="" if is_active else BORDER_CARD,
                    height=30,
                    padx=12,
                    font=("Consolas", 9, "bold"),
                    parent_bg=BG_CARD
                ).pack(side="left")

                dot = tk.Canvas(item, width=dot_sz, height=dot_sz, bg=BG_CARD,
                                highlightthickness=0, bd=0)
                dot.pack(side="left", padx=(sp(6), sp(1)))
                dot.create_oval(d0, d0, d1, d1, fill="#CBD5E1", outline="")
                self.stream_pill_dot_widgets[p] = dot

                status = tk.Label(
                    item, text="未推流", bg=BG_CARD, fg=TEXT_MUTED,
                    font=sf(("Microsoft YaHei", 8, "bold"))
                )
                status.pack(side="left")
                self.stream_pill_status_labels[p] = status

        if hasattr(self, "stream_card"):
            self.stream_card.config(height=sp(382) + max(0, row_count - 1) * sp(36))
        self._update_stream_activity_ui()

    def select_stream_path(self, path):
        self._save_current_stream_key_to_config()
        self.config["active_stream_path"] = path
        self.rebuild_stream_pills()
        self._load_active_stream_key_ui()
        self.refresh_urls(silent=False)

    def add_stream_dialog(self):
        dlg = StreamNameDialog(self.root, title="新增流通道", initial_suffix="")
        full_path = dlg.result
        if not full_path:
            return
        self._save_current_stream_key_to_config()
        paths = self.config.get("stream_paths", [])
        if full_path not in paths:
            paths.append(full_path)
        self._ensure_stream_keys_dict()
        self.config["stream_paths"] = paths
        self.config["active_stream_path"] = full_path
        self.save_config(silent=True)
        self.rebuild_stream_pills()
        self._load_active_stream_key_ui()
        self.refresh_urls(silent=False)

    def remove_current_stream(self):
        paths = self.config.get("stream_paths", [])
        if len(paths) <= 1:
            messagebox.showinfo("提示", "至少保留一路流通道。")
            return
        active = self.config.get("active_stream_path")
        if active in paths:
            paths.remove(active)
        self.config["stream_paths"] = paths
        self.config["active_stream_path"] = paths[0]
        self.save_config(silent=True)
        self.rebuild_stream_pills()
        self._load_active_stream_key_ui()
        self.refresh_urls(silent=False)

    def refresh_urls(self, silent=False):
        active_path = normalize_live_path(self.config.get("active_stream_path", "live/stream1"))
        host = self._get_target_host()
        self.lbl_host_big.config(text=host)

        rtmp_p = self.ent_rtmp_port.get().strip()
        srt_p = self.ent_srt_port.get().strip()
        rtsp_p = self.ent_rtsp_port.get().strip()
        try:
            srt_lat = int(self.ent_latency.get().strip()) * 500
        except ValueError:
            srt_lat = 75000

        self._ensure_stream_keys_dict()
        key_cfg = self.config["stream_keys"].get(active_path, {"enabled": False, "key": ""})
        key_enabled = bool(key_cfg.get("enabled", False))
        stream_key = str(key_cfg.get("key", "")).strip().strip("/")
        key_suffix = f"/{stream_key}" if (key_enabled and stream_key) else ""

        urls = {
            "push_rtmp": f"rtmp://{host}:{rtmp_p}/{active_path}",
            "pull_rtmp": f"rtmp://{host}:{rtmp_p}/{active_path}{key_suffix}",
            "push_srt": f"srt://{host}:{srt_p}?streamid=publish:{active_path}&latency={srt_lat}",
            "pull_srt": f"srt://{host}:{srt_p}?streamid=read:{active_path}{key_suffix}&latency={srt_lat}",
            "push_rtsp": f"rtsp://{host}:{rtsp_p}/{active_path}",
            "pull_rtsp": f"rtsp://{host}:{rtsp_p}/{active_path}{key_suffix}",
        }
        for k, val in urls.items():
            self.url_entries[k].set_text(val)

        if not silent:
            key_info = f" | 密钥: {stream_key}" if key_suffix else ""
            self.log(f"[地址刷新] 主机: {host} | 通道: {active_path}{key_info}")

    def copy_url(self, key):
        val = self.url_entries[key].get()
        self.root.clipboard_clear()
        self.root.clipboard_append(val)
        self.log(f"[已复制] {val}")

    def log(self, msg):
        """追加日志并限制最大行数，避免长期运行导致 Text 控件无限增长。"""
        if not hasattr(self, "txt_log"):
            return
        try:
            self.txt_log.insert(tk.END, str(msg) + "\n")
            line_count = int(self.txt_log.index("end-1c").split(".")[0])
            max_lines = 2000
            if line_count > max_lines:
                self.txt_log.delete("1.0", f"{line_count - max_lines + 1}.0")
            self.txt_log.see(tk.END)
        except tk.TclError:
            pass

    def toggle_server(self):
        """总状态按钮：只发起异步任务，不在 Tk 主线程等待系统进程。"""
        if self._starting or self._stopping:
            return
        if self.process and self.process.poll() is None:
            self.stop_server()
        else:
            self.start_server()

    def start_server(self):
        if self._starting or self._stopping:
            return
        if self.process and self.process.poll() is None:
            return
        if not os.path.exists(ENGINE_BIN):
            messagebox.showerror("缺少引擎文件", f"未找到 {ENGINE_BIN}，请将其放在程序同级目录下。")
            return

        self.save_config(silent=True)
        self._starting = True
        self._stop_requested = False
        self._intentional_stop = False
        self.log("[启动] 正在启动流媒体引擎…")

        def worker():
            proc = None
            killed = []
            error = ""
            try:
                killed = terminate_orphan_media_processes()
                creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
                proc = subprocess.Popen(
                    [ENGINE_BIN, ENGINE_YAML],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    creationflags=creationflags,
                    bufsize=1
                )
            except Exception as exc:
                error = str(exc)

            try:
                self.root.after(0, self._on_start_result, proc, error, killed)
            except tk.TclError:
                if proc is not None:
                    try:
                        proc.terminate()
                    except Exception:
                        pass

        threading.Thread(target=worker, name="MediaMTX-Start", daemon=True).start()

    def _on_start_result(self, proc, error: str, killed):
        """后台启动任务的主线程回调。"""
        self._starting = False
        if self._closing:
            if proc is not None:
                try:
                    proc.terminate()
                except Exception:
                    pass
            return

        if error or proc is None:
            self.process = None
            self.start_ts = None
            self._draw_status_badge(False)
            self._draw_power_button(False, animate_start=False)
            messagebox.showerror("启动失败", error or "无法创建流媒体引擎进程。")
            return

        self.process = proc
        self.start_ts = time.time()
        self._active_stream_paths = set()
        self._stream_api_failures = 0
        self._stream_api_error_logged = False
        self._update_stream_activity_ui()
        self._draw_status_badge(True)
        self._draw_power_button(True, animate_start=True)

        if killed:
            self.log(f"[进程清理] 已清理旧版残留引擎进程：{', '.join(killed)}")
        self.log(f"[启动] 流媒体引擎已启动，本机监听 IP: {self.local_ip}")
        threading.Thread(
            target=self._read_output,
            args=(proc,),
            name="MediaMTX-Output",
            daemon=True
        ).start()

        if self._stop_requested:
            self._stop_requested = False
            self.stop_server()

    def _monitor_engine_health(self):
        proc = self.process
        if proc is not None and proc.poll() is not None and not self._intentional_stop:
            self._intentional_stop = True
            threading.Thread(
                target=self._cleanup_after_unexpected_exit,
                args=(proc,),
                name="MediaMTX-Cleanup",
                daemon=True
            ).start()
        try:
            self.root.after(1500, self._monitor_engine_health)
        except tk.TclError:
            pass

    def _cleanup_after_unexpected_exit(self, proc):
        killed = terminate_orphan_media_processes()
        try:
            self.root.after(0, self._on_unexpected_exit, proc, killed)
        except tk.TclError:
            pass

    def _on_unexpected_exit(self, proc, killed):
        if self._closing or self.process is not proc:
            return
        self.log(f"[异常保护] 引擎异常退出，残留进程清理结果：{killed or '无残留'}")
        self._on_process_exit(proc)

    def _tick_uptime(self):
        if self.process and self.process.poll() is None and self.start_ts:
            sec = int(time.time() - self.start_ts)
            h, rem = divmod(sec, 3600)
            m, s = divmod(rem, 60)
            self.lbl_uptime.config(text=f"时长 {h:02d}:{m:02d}:{s:02d}")
        else:
            self.lbl_uptime.config(text="时长 00:00:00")
        try:
            self.root.after(1000, self._tick_uptime)
        except tk.TclError:
            pass

    def _read_output(self, proc):
        """只读取传入的进程，避免 self.process 被替换后读错进程管道。"""
        try:
            if proc.stdout is not None:
                for line in iter(proc.stdout.readline, ""):
                    line = line.strip()
                    if line:
                        try:
                            self.root.after(0, self.log, line)
                        except tk.TclError:
                            break
        finally:
            try:
                if proc.stdout is not None:
                    proc.stdout.close()
            except Exception:
                pass
            try:
                self.root.after(0, self._on_process_exit, proc)
            except tk.TclError:
                pass

    def _on_process_exit(self, proc=None):
        """进程退出的统一收尾；忽略旧进程的迟到回调，避免覆盖新进程状态。"""
        if proc is not None and self.process is not proc:
            return
        if self._closing:
            return

        self.process = None
        self.start_ts = None
        self._stopping = False
        self._active_stream_paths = set()
        self._update_stream_activity_ui()
        self._draw_status_badge(False)
        self._draw_power_button(False, animate_start=True)
        self.log("[停止] 流媒体引擎已停止。")

    def stop_server(self):
        """异步停止引擎，点击后立即返回，避免界面等待 wait()/taskkill。"""
        if self._starting:
            self._stop_requested = True
            self.log("[停止] 已收到停止请求，等待启动任务结束…")
            return
        proc = self.process
        if proc is None or proc.poll() is not None:
            self._on_process_exit(proc)
            return
        if self._stopping:
            return

        self._stopping = True
        self._intentional_stop = True
        self.log("[停止] 正在停止流媒体引擎…")

        def worker():
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=1.5)
                except subprocess.TimeoutExpired:
                    proc.kill()
                    proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass
            try:
                self.root.after(0, self._on_process_exit, proc)
            except tk.TclError:
                pass

        threading.Thread(target=worker, name="MediaMTX-Stop", daemon=True).start()

    def on_closing(self):
        if self._closing:
            return
        self._closing = True
        proc = self.process
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
                try:
                    proc.wait(timeout=1.0)
                except subprocess.TimeoutExpired:
                    proc.kill()
            except Exception:
                pass
        if self.tray_icon is not None:
            try:
                self.tray_icon.stop()
            except Exception:
                pass
            self.tray_icon = None
        self.root.destroy()


if __name__ == "__main__":
    start_hidden_flag = "--minimized" in sys.argv
    root = tk.Tk()
    UI_SCALE = detect_ui_scale(root)
    app = WhiteCapsuleStreamGUI(root, start_hidden=start_hidden_flag)
    root.mainloop()
