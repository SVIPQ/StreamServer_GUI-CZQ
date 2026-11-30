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
    from PIL import Image, ImageDraw, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

try:
    import pystray
    HAS_PYSTRAY = True
except ImportError:
    HAS_PYSTRAY = False

if os.name == "nt":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)
    except Exception:
        pass

if getattr(sys, "frozen", False):
    APP_DIR = os.path.dirname(sys.executable)
else:
    APP_DIR = os.path.dirname(os.path.abspath(__file__))

CONFIG_FILE = os.path.join(APP_DIR, "server_config.json")
ENGINE_YAML = os.path.join(APP_DIR, "mediamtx.yml")
ENGINE_BIN = os.path.join(APP_DIR, "mediamtx.exe" if os.name == "nt" else "mediamtx")
ICON_FILE = os.path.join(APP_DIR, "app.ico")
VERSION_FILE = os.path.join(APP_DIR, "VERSION")
RUN_REG_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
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

BG_ROOT = "#F5F7FB"
BG_CARD = "#FFFFFF"
BORDER_CARD = "#DCE3EC"
BG_PILL = "#EEF2F7"
BG_PILL_HOVER = "#E2E8F0"
ACCENT_BLUE = "#2563EB"
ACCENT_BLUE_HOVER = "#1D4ED8"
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
    scale = 4
    w, h = max(4, int(width)), max(4, int(height))
    sw, sh = w * scale, h * scale
    sr = min(int(radius * scale), sw // 2, sh // 2)

    img = Image.new("RGBA", (sw, sh), parent_bg_hex)
    draw = ImageDraw.Draw(img)

    if border_hex and border_width > 0:
        bw = border_width * scale
        draw.rounded_rectangle([0, 0, sw - 1, sh - 1], radius=sr, fill=border_hex)
        inner_r = max(0, sr - bw)
        draw.rounded_rectangle([bw, bw, sw - 1 - bw, sh - 1 - bw], radius=inner_r, fill=fill_hex)
    else:
        draw.rounded_rectangle([0, 0, sw - 1, sh - 1], radius=sr, fill=fill_hex)

    img = img.resize((w, h), Image.Resampling.LANCZOS)
    return ImageTk.PhotoImage(img)


def draw_shape(canvas, w, h, radius, fill, parent_bg, outline="", width=1, tag="bg"):
    w = max(4, int(w))
    h = max(4, int(h))
    canvas.delete(tag)
    if HAS_PIL:
        if not hasattr(canvas, "_img_cache"):
            canvas._img_cache = {}
        if len(canvas._img_cache) > 160:
            canvas._img_cache.clear()
        key = (w, h, radius, fill, parent_bg, outline, width)
        if key not in canvas._img_cache:
            canvas._img_cache[key] = make_aa_round_image(
                w, h, radius, fill, parent_bg, border_hex=outline or None, border_width=width
            )
        canvas.create_image(0, 0, image=canvas._img_cache[key], anchor="nw", tags=tag)
    else:
        r = min(radius, w // 2, h // 2)
        d = r * 2
        canvas.create_oval(1, 1, 1 + d, 1 + d, fill=fill, outline=outline or fill, tags=tag)
        canvas.create_oval(w - 1 - d, 1, w - 1, 1 + d, fill=fill, outline=outline or fill, tags=tag)
        canvas.create_oval(1, h - 1 - d, 1 + d, h - 1, fill=fill, outline=outline or fill, tags=tag)
        canvas.create_oval(w - 1 - d, h - 1 - d, w - 1, h - 1, fill=fill, outline=outline or fill, tags=tag)
        canvas.create_rectangle(1 + r, 1, w - 1 - r, h - 1, fill=fill, outline="", tags=tag)
        canvas.create_rectangle(1, 1 + r, w - 1, h - 1 - r, fill=fill, outline="", tags=tag)


class PillButton(tk.Canvas):
    def __init__(self, parent, text, command=None, bg_color=BG_PILL, hover_color=BG_PILL_HOVER,
                 fg_color=TEXT_PRIMARY, border_color="", height=32, padx=14,
                 font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD):
        self.text = text
        self.command = command
        self.bg_color = bg_color
        self.hover_color = hover_color
        self.fg_color = fg_color
        self.border_color = border_color
        self.parent_bg = parent_bg
        self.height_px = height
        self.padx = padx
        self.font = font
        self._hover = False
        self._anim_id = None
        self._scale = 1.0
        self._wave_progress = 0.0

        self._pad_margin = 3
        super().__init__(
            parent,
            width=80,
            height=height + self._pad_margin * 2,
            bg=parent_bg,
            highlightthickness=0,
            bd=0,
            cursor="hand2"
        )
        self._recalc_width()

        self.bind("<Enter>", self._on_enter)
        self.bind("<Leave>", self._on_leave)
        self.bind("<Button-1>", self._on_click)
        self._redraw()

    def _recalc_width(self):
        tmp_id = self.create_text(0, 0, text=self.text, font=self.font)
        bbox = self.bbox(tmp_id)
        self.delete(tmp_id)
        text_w = (bbox[2] - bbox[0]) if bbox else len(self.text) * 11
        self.inner_w = int(max(text_w + self.padx * 2, self.height_px + 8))
        self.inner_h = int(self.height_px)
        self.total_w = self.inner_w + self._pad_margin * 2
        self.total_h = self.inner_h + self._pad_margin * 2
        self.config(width=self.total_w, height=self.total_h)

    def _cancel_anim(self):
        if self._anim_id is not None:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None

    def _play_click_ripple(self):
        self._cancel_anim()
        total_steps = 16

        def step(idx=0):
            if idx > total_steps:
                self._scale = 1.0
                self._wave_progress = 0.0
                self._anim_id = None
                self._redraw()
                return
            t = idx / float(total_steps)
            eased = ease_out_cubic(t)
            self._scale = 1.0 - 0.045 * math.sin(t * math.pi) * (1.0 - t * 0.4)
            self._wave_progress = eased
            self._redraw()
            self._anim_id = self.after(18, lambda: step(idx + 1))

        step(0)

    def _draw_capsule_outline(self, cx, cy, w, h, color, width=1, tag="wave"):
        r = min(h / 2.0, w / 2.0)
        x0 = cx - w / 2.0
        y0 = cy - h / 2.0
        x1 = cx + w / 2.0
        y1 = cy + h / 2.0
        self.create_arc(x0, y0, x0 + r * 2, y1, start=90, extent=180, style="arc", outline=color, width=width, tags=tag)
        self.create_arc(x1 - r * 2, y0, x1, y1, start=270, extent=180, style="arc", outline=color, width=width, tags=tag)
        self.create_line(x0 + r, y0, x1 - r, y0, fill=color, width=width, tags=tag)
        self.create_line(x0 + r, y1, x1 - r, y1, fill=color, width=width, tags=tag)

    def _redraw(self):
        self.delete("all")
        fill = self.hover_color if self._hover else self.bg_color
        self.create_rectangle(0, 0, self.total_w, self.total_h, fill=self.parent_bg, outline="", tags="base")

        cx = self.total_w / 2.0
        cy = self.total_h / 2.0

        if 0.0 < self._wave_progress < 1.0:
            expand = self._wave_progress * (self._pad_margin * 2.0)
            ww = min(self.inner_w + expand, self.total_w - 1)
            wh = min(self.inner_h + expand, self.total_h - 1)
            wave_col = blend_hex("#93C5FD", self.parent_bg, self._wave_progress)
            self._draw_capsule_outline(cx, cy, ww, wh, wave_col, width=1, tag="wave")

        w = max(12, min(self.inner_w, int(round(self.inner_w * self._scale))))
        h = max(12, min(self.inner_h, int(round(self.inner_h * self._scale))))
        r = h // 2
        x0 = int(round(cx - w / 2.0))
        y0 = int(round(cy - h / 2.0))

        if HAS_PIL:
            if not hasattr(self, "_pill_anim_cache"):
                self._pill_anim_cache = {}
            if len(self._pill_anim_cache) > 140:
                self._pill_anim_cache.clear()
            key = (w, h, r, fill, self.parent_bg, self.border_color)
            if key not in self._pill_anim_cache:
                self._pill_anim_cache[key] = make_aa_round_image(
                    w, h, r, fill, self.parent_bg,
                    border_hex=self.border_color or None,
                    border_width=1 if self.border_color else 0
                )
            self.create_image(x0, y0, image=self._pill_anim_cache[key], anchor="nw", tags="pill_body")
        else:
            self.create_oval(x0, y0, x0 + h, y0 + h, fill=fill, outline=self.border_color or fill, tags="pill_body")
            self.create_oval(x0 + w - h, y0, x0 + w, y0 + h, fill=fill, outline=self.border_color or fill, tags="pill_body")
            self.create_rectangle(x0 + h // 2, y0, x0 + w - h // 2, y0 + h, fill=fill, outline="", tags="pill_body")

        self.create_text(
            cx, cy, text=self.text, fill=self.fg_color, font=self.font, tags="txt"
        )

    def _on_enter(self, _e):
        self._hover = True
        if self._anim_id is None:
            self._redraw()

    def _on_leave(self, _e):
        self._hover = False
        if self._anim_id is None:
            self._scale = 1.0
            self._wave_progress = 0.0
            self._redraw()

    def _on_click(self, _e):
        self._play_click_ripple()
        if self.command:
            self.command()


class PillSelect(tk.Canvas):
    def __init__(self, parent, values, current_value, on_change=None, width=156, height=30, parent_bg=BG_CARD):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self.values = list(values)
        self.current = current_value if current_value in self.values else (self.values[0] if self.values else "")
        self.on_change = on_change
        self.width_px = width
        self.height_px = height
        self.parent_bg = parent_bg
        self._hover = False
        self._pulse_scale = 1.0
        self._wave_t = 0.0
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
        total_steps = 15

        def step(i=0):
            if i > total_steps:
                self._pulse_scale = 1.0
                self._wave_t = 0.0
                self._anim_id = None
                self._redraw()
                return
            t = i / float(total_steps)
            self._pulse_scale = 1.0 - 0.03 * math.sin(t * math.pi)
            self._wave_t = ease_out_cubic(t)
            self._redraw()
            self._anim_id = self.after(18, lambda: step(i + 1))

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
        w = max(24, min(self.width_px, int(round(self.width_px * self._pulse_scale))))
        h = max(16, min(self.height_px, int(round(self.height_px * self._pulse_scale))))
        x0 = (self.width_px - w) // 2
        y0 = (self.height_px - h) // 2

        if HAS_PIL:
            if not hasattr(self, "_sel_cache"):
                self._sel_cache = {}
            skey = (w, h, bg, self.parent_bg)
            if skey not in self._sel_cache:
                self._sel_cache[skey] = make_aa_round_image(
                    w, h, h // 2, bg, self.parent_bg, border_hex=BORDER_CARD, border_width=1
                )
            self.create_image(x0, y0, image=self._sel_cache[skey], anchor="nw", tags="bg")
        else:
            draw_shape(self, self.width_px, self.height_px, self.height_px // 2, fill=bg, parent_bg=self.parent_bg, outline=BORDER_CARD, width=1, tag="bg")

        if 0.0 < self._wave_t < 1.0:
            icx = x0 + w - 16
            icy = self.height_px / 2.0
            wr = 4.0 + self._wave_t * 8.0
            wcol = blend_hex("#93C5FD", bg, self._wave_t)
            self.create_oval(icx - wr, icy - wr, icx + wr, icy + wr, outline=wcol, width=1, tags="wave")

        self.create_text(x0 + 13, self.height_px // 2, text=str(self.current), anchor="w", fill=TEXT_PRIMARY, font=("Microsoft YaHei", 9, "bold"), tags="txt")
        self.create_text(x0 + w - 11, self.height_px // 2, text="⟳", anchor="e", fill=ACCENT_BLUE, font=("Microsoft YaHei", 10, "bold"), tags="txt")


class PillToggle(tk.Canvas):
    """精致圆润的切换开关：柔和缓动滑动 + 饱满圆滑块 + 轻柔扩散光晕"""

    def __init__(self, parent, variable: tk.BooleanVar, command=None, width=48, height=24, parent_bg=BG_CARD):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self.var = variable
        self.command = command
        self.w = width
        self.h = height
        self.parent_bg = parent_bg
        self._pos = 1.0 if self.var.get() else 0.0
        self._knob_scale = 1.0
        self._halo_t = 0.0
        self._anim_id = None
        self.bind("<Button-1>", self._toggle)
        self.var.trace_add("write", self._on_var_changed)
        self._redraw()

    def _on_var_changed(self, *_):
        target = 1.0 if self.var.get() else 0.0
        if self._anim_id is None and abs(self._pos - target) > 0.01:
            self._animate_to(target, with_halo=False)

    def _animate_to(self, target: float, with_halo: bool = True):
        if self._anim_id is not None:
            try:
                self.after_cancel(self._anim_id)
            except Exception:
                pass
            self._anim_id = None

        start_pos = self._pos
        total_steps = 18

        def step(i=0):
            if i > total_steps:
                self._pos = target
                self._knob_scale = 1.0
                self._halo_t = 0.0
                self._anim_id = None
                self._redraw()
                return
            t = i / float(total_steps)
            eased_move = ease_in_out_cubic(t)
            eased_halo = ease_out_cubic(t)
            self._pos = start_pos + (target - start_pos) * eased_move
            self._knob_scale = 1.0 + 0.08 * math.sin(t * math.pi)
            self._halo_t = eased_halo if with_halo else 0.0
            self._redraw()
            self._anim_id = self.after(15, lambda: step(i + 1))

        step(0)

    def _toggle(self, _e):
        new_val = not self.var.get()
        self.var.set(new_val)
        self._animate_to(1.0 if new_val else 0.0, with_halo=True)
        if self.command:
            self.command()

    def _redraw(self):
        self.delete("all")
        self.create_rectangle(0, 0, self.w, self.h, fill=self.parent_bg, outline="", tags="base")

        track_off = "#E2E8F0"
        track_on = "#2563EB"
        track = blend_hex(track_off, track_on, self._pos)
        border_col = blend_hex("#CBD5E1", "#1D4ED8", self._pos)

        draw_shape(
            self, self.w, self.h, self.h // 2,
            fill=track, parent_bg=self.parent_bg, outline=border_col, width=1, tag="bg"
        )

        pad = 2
        base_d = max(10, self.h - pad * 2)
        x_min = pad
        x_max = self.w - pad - base_d
        x_center_min = x_min + base_d / 2.0
        x_center_max = x_max + base_d / 2.0
        cx = x_center_min + (x_center_max - x_center_min) * self._pos
        cy = self.h / 2.0

        if 0.0 < self._halo_t < 1.0:
            max_hr = self.h / 2.0 - 0.5
            hr = base_d / 2.0 + self._halo_t * (max_hr - base_d / 2.0)
            halo_tint = "#DBEAFE" if self._pos >= 0.5 else "#F1F5F9"
            hcol = blend_hex(halo_tint, track, self._halo_t)
            self.create_oval(cx - hr, cy - hr, cx + hr, cy + hr, outline=hcol, width=1, tags="halo")

        d = max(10, min(self.h - 2, int(round(base_d * self._knob_scale))))
        r = d / 2.0
        x0 = int(round(cx - r))
        y0 = int(round(cy - r))

        if HAS_PIL:
            if not hasattr(self, "_knob_cache"):
                self._knob_cache = {}
            if len(self._knob_cache) > 100:
                self._knob_cache.clear()
            kkey = (d, track)
            if kkey not in self._knob_cache:
                self._knob_cache[kkey] = make_aa_round_image(d, d, d // 2, "#FFFFFF", track)
            self.create_image(x0, y0, image=self._knob_cache[kkey], anchor="nw", tags="knob")
        else:
            self.create_oval(x0, y0, x0 + d, y0 + d, fill="#FFFFFF", outline="", tags="knob")


class PillEntry(tk.Canvas):
    def __init__(self, parent, width=120, height=30, readonly=False, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9)):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0)
        self.width_px = width
        self.height_px = height
        self.bg_pill = bg_pill
        self.parent_bg = parent_bg
        self.readonly = readonly
        self._last_w = None
        self._debounce_id = None

        self.entry = tk.Entry(
            self,
            bg=bg_pill,
            fg=TEXT_PRIMARY,
            insertbackground=TEXT_PRIMARY,
            readonlybackground=bg_pill,
            relief="flat",
            bd=0,
            font=font
        )
        if readonly:
            self.entry.config(state="readonly")

        self.bind("<Configure>", self._on_resize)
        self._draw_bg(width)

    def _draw_bg(self, w):
        w = max(24, int(w))
        h = self.height_px
        draw_shape(self, w, h, h // 2, fill=self.bg_pill, parent_bg=self.parent_bg, outline=BORDER_CARD, width=1, tag="bg")
        self.delete("win")
        pad_x = min(13, max(8, h // 2))
        self.create_window(pad_x, h // 2, window=self.entry, anchor="w", width=max(w - pad_x * 2, 16), tags="win")

    def _on_resize(self, event):
        w = max(24, event.width)
        if w == self._last_w:
            return
        self._last_w = w
        if self._debounce_id:
            self.after_cancel(self._debounce_id)
        self._debounce_id = self.after(30, lambda cw=w: self._draw_bg(cw))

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
    def __init__(self, parent, radius=20, bg_card=BG_CARD, border=BORDER_CARD, parent_bg=BG_ROOT, pad_x=14, pad_y=14):
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0)
        self.radius = radius
        self.bg_card = bg_card
        self.border = border
        self.parent_bg = parent_bg
        self.pad_x = pad_x
        self.pad_y = pad_y
        self._last_size = None
        self._debounce_id = None

        self.inner = tk.Frame(self, bg=bg_card)
        self.win_id = self.create_window(pad_x, pad_y, window=self.inner, anchor="nw")
        self.bind("<Configure>", self._on_resize)

    def _render_card(self, w, h):
        w = max(30, int(w))
        h = max(24, int(h))
        draw_shape(self, w, h, self.radius, fill=self.bg_card, parent_bg=self.parent_bg, outline=self.border, width=1, tag="card")
        self.tag_lower("card")
        self.itemconfigure(
            self.win_id,
            width=max(w - self.pad_x * 2, 10),
            height=max(h - self.pad_y * 2, 10)
        )

    def _on_resize(self, event):
        size = (event.width, event.height)
        if size == self._last_size or event.width < 10 or event.height < 10:
            return
        self._last_size = size
        if self._debounce_id:
            self.after_cancel(self._debounce_id)
        self._debounce_id = self.after(30, lambda cw=event.width, ch=event.height: self._render_card(cw, ch))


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

        w, h = 420, 184
        px = parent.winfo_rootx() + max(20, (parent.winfo_width() - w) // 2)
        py = parent.winfo_rooty() + max(20, (parent.winfo_height() - h) // 2)
        self.geometry(f"{w}x{h}+{px}+{py}")

        card = LightCard(self, radius=20, bg_card=BG_CARD, border=BORDER_CARD, parent_bg=BG_ROOT, pad_x=14, pad_y=14)
        card.pack(fill="both", expand=True, padx=12, pady=12)

        inner = card.inner
        tk.Label(inner, text=title, bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 11, "bold")).pack(anchor="w")
        tk.Label(inner, text="请输入 live/ 后面的通道名称（例如 cam4）：", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9)).pack(anchor="w", pady=(4, 8))

        input_row = tk.Frame(inner, bg=BG_CARD)
        input_row.pack(fill="x")

        prefix_pill = tk.Canvas(input_row, width=68, height=32, bg=BG_CARD, highlightthickness=0, bd=0)
        prefix_pill.pack(side="left", padx=(0, 8))
        draw_shape(prefix_pill, 68, 32, 16, fill=BG_PILL, parent_bg=BG_CARD, outline=BORDER_CARD, width=1, tag="bg")
        prefix_pill.create_text(34, 16, text="live/", fill=ACCENT_BLUE, font=("Consolas", 10, "bold"))

        self.ent_suffix = PillEntry(input_row, width=250, height=32, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 10))
        self.ent_suffix.set_text(initial_suffix)
        self.ent_suffix.pack(side="left", fill="x", expand=True)
        self.ent_suffix.entry.focus_set()
        self.ent_suffix.entry.bind("<Return>", lambda _e: self._on_ok())
        self.ent_suffix.entry.bind("<Escape>", lambda _e: self._on_cancel())

        btn_row = tk.Frame(inner, bg=BG_CARD)
        btn_row.pack(fill="x", pady=(14, 0))

        PillButton(
            btn_row, text="确定", command=self._on_ok,
            bg_color=ACCENT_BLUE, hover_color=ACCENT_BLUE_HOVER, fg_color="#FFFFFF",
            height=30, padx=18, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right")

        PillButton(
            btn_row, text="取消", command=self._on_cancel,
            bg_color=BG_PILL, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=30, padx=16, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right", padx=(0, 8))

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
        self.win_w = 940
        self.win_h = 920
        self.root.minsize(840, 820)
        self.root.configure(bg=BG_ROOT)
        self._apply_window_icon()
        self._ensure_desktop_shortcut()

        self.process = None
        self.start_ts = None
        self._intentional_stop = False
        self.tray_icon = None
        self._power_wave_id = None

        terminate_orphan_media_processes()

        self.local_ip = get_local_ip()
        self.gateway_ip = get_gateway_ip()
        self.config = self.load_or_create_config()
        self._normalize_all_stream_paths()
        self._ensure_stream_keys_dict()

        self._build_ui()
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

        if self.var_auto_start.get():
            self.root.after(300, self.start_server)

        if should_hide:
            self.root.after(450, self.hide_to_tray)

    def _center_window_on_screen(self):
        sw = self.root.winfo_screenwidth()
        sh = self.root.winfo_screenheight()
        work_left, work_top, work_right, work_bottom = 0, 0, sw, max(0, sh - 48)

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

        actual_w = self.win_w
        actual_h = self.win_h
        work_w = max(actual_w, work_right - work_left)
        work_h = max(actual_h, work_bottom - work_top)

        x = work_left + max(0, (work_w - actual_w) // 2)
        centered_y = work_top + max(0, (work_h - actual_h) // 2)
        y = max(work_top + 6, centered_y - 24)
        self.root.geometry(f"{actual_w}x{actual_h}+{x}+{y}")

    def _ensure_desktop_shortcut(self):
        if os.name != "nt" or not getattr(sys, "frozen", False):
            return
        marker_file = os.path.join(APP_DIR, ".desktop_shortcut_created")
        if os.path.exists(marker_file):
            return

        desktop_dir = os.path.join(os.path.expanduser("~"), "Desktop")
        if not os.path.exists(desktop_dir):
            return

        shortcut_name = f"Czq-流媒体推流控制台 {APP_VERSION}.lnk"
        shortcut_path = os.path.join(desktop_dir, shortcut_name)
        exe_path = sys.executable

        icon_candidates = [
            os.path.join(APP_DIR, "app.ico"),
            os.path.join(getattr(sys, "_MEIPASS", ""), "app.ico"),
            exe_path,
        ]
        icon_target = exe_path
        for cand in icon_candidates:
            if cand and os.path.exists(cand):
                icon_target = cand
                break

        ps_script = (
            "$ws = New-Object -ComObject WScript.Shell; "
            f"$sc = $ws.CreateShortcut('{shortcut_path.replace(chr(39), chr(39)*2)}'); "
            f"$sc.TargetPath = '{exe_path.replace(chr(39), chr(39)*2)}'; "
            f"$sc.WorkingDirectory = '{APP_DIR.replace(chr(39), chr(39)*2)}'; "
            f"$sc.IconLocation = '{icon_target.replace(chr(39), chr(39)*2)},0'; "
            "$sc.Save()"
        )
        try:
            creationflags = subprocess.CREATE_NO_WINDOW
            subprocess.run(
                ["powershell", "-NoProfile", "-ExecutionPolicy", "Bypass", "-Command", ps_script],
                check=True,
                creationflags=creationflags,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
            )
            with open(marker_file, "w", encoding="utf-8") as f:
                f.write(shortcut_path)
        except Exception:
            pass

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
        if not os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CONFIG, f, indent=2, ensure_ascii=False)
            return json.loads(json.dumps(DEFAULT_CONFIG))
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for k, v in DEFAULT_CONFIG.items():
            if k not in data:
                data[k] = json.loads(json.dumps(v))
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

    def _set_windows_autostart(self, enabled: bool):
        if os.name != "nt" or winreg is None:
            return
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_REG_KEY, 0, winreg.KEY_SET_VALUE) as key:
                if enabled:
                    winreg.SetValueEx(key, RUN_APP_NAME, 0, winreg.REG_SZ, self._get_launch_command_for_startup())
                else:
                    try:
                        winreg.DeleteValue(key, RUN_APP_NAME)
                    except FileNotFoundError:
                        pass
        except Exception as e:
            self.log(f"[自启设置] 注册表更新失败: {e}")

    def on_autostart_toggled(self):
        enabled = self.var_auto_launch.get()
        self.config["auto_launch_windows"] = enabled
        self._set_windows_autostart(enabled)
        self.save_config(silent=True)
        self.log(f"[系统] 开机自启动已{'开启' if enabled else '关闭'}")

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
        with open(ENGINE_YAML, "w", encoding="utf-8") as f:
            f.write(yaml_content)

    def _build_ui(self):
        root_wrap = tk.Frame(self.root, bg=BG_ROOT)
        root_wrap.pack(fill="both", expand=True, padx=16, pady=14)

        header = tk.Frame(root_wrap, bg=BG_ROOT)
        header.pack(fill="x", pady=(2, 10))

        tk.Label(
            header, text=f"Czq-流媒体推流控制台 · {APP_VERSION}",
            bg=BG_ROOT, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 15, "bold")
        ).pack(side="left")

        PillButton(
            header, text="保存配置", command=lambda: self.save_config(silent=False),
            bg_color=BG_CARD, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=32, padx=14, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_ROOT
        ).pack(side="right")

        PillButton(
            header, text="隐藏为小图标", command=self.hide_to_taskbar,
            bg_color=BG_CARD, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=32, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_ROOT
        ).pack(side="right", padx=(0, 6))

        PillButton(
            header, text="打开 vMix", command=self.launch_vmix,
            bg_color=BG_PILL, hover_color=BG_PILL_HOVER, fg_color=ACCENT_BLUE, border_color=BORDER_CARD,
            height=32, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_ROOT
        ).pack(side="right", padx=(0, 6))

        PillButton(
            header, text="打开 OBS", command=self.launch_obs,
            bg_color=BG_PILL, hover_color=BG_PILL_HOVER, fg_color=ACCENT_BLUE, border_color=BORDER_CARD,
            height=32, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_ROOT
        ).pack(side="right", padx=(0, 6))

        row1 = tk.Frame(root_wrap, bg=BG_ROOT)
        row1.pack(fill="x", pady=(0, 10))
        row1.columnconfigure(0, weight=1, uniform="top_row")
        row1.columnconfigure(1, weight=1, uniform="top_row")

        hero_card = LightCard(row1, radius=20, pad_x=14, pad_y=16)
        hero_card.grid(row=0, column=0, sticky="nsew", padx=(0, 6))
        hero_card.config(height=182)

        hero_in = hero_card.inner
        hero_left = tk.Frame(hero_in, bg=BG_CARD)
        hero_left.pack(side="left", fill="both", expand=True, pady=2)

        status_line = tk.Frame(hero_left, bg=BG_CARD)
        status_line.pack(anchor="w")
        tk.Label(status_line, text="状态", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9, "bold")).pack(side="left", padx=(0, 8))
        self.status_badge = tk.Canvas(status_line, width=84, height=26, bg=BG_CARD, highlightthickness=0, bd=0)
        self.status_badge.pack(side="left")
        self._draw_status_badge(False)

        self.lbl_host_big = tk.Label(hero_left, text=self.local_ip, bg=BG_CARD, fg=TEXT_PRIMARY, font=("Consolas", 20, "bold"))
        self.lbl_host_big.pack(anchor="w", pady=(7, 7))

        badges_row = tk.Frame(hero_left, bg=BG_CARD)
        badges_row.pack(anchor="w")

        v = self.config["video_audio_constraints"]
        t = self.config["low_latency_tuning"]
        res_init = f"{v['max_resolution'].split(' ')[0]} {v['max_fps']}fps"
        lat_init = f"<{t['target_latency_ms']}ms"

        c_res = tk.Canvas(badges_row, width=106, height=26, bg=BG_CARD, highlightthickness=0, bd=0)
        draw_shape(c_res, 106, 26, 13, fill=BG_PILL, parent_bg=BG_CARD, tag="bg")
        self.lbl_hero_res = tk.Label(c_res, text=res_init, bg=BG_PILL, fg=TEXT_MUTED, font=("Microsoft YaHei", 8, "bold"))
        c_res.create_window(53, 13, window=self.lbl_hero_res)
        c_res.pack(side="left", padx=(0, 6))

        c_enc = tk.Canvas(badges_row, width=124, height=26, bg=BG_CARD, highlightthickness=0, bd=0)
        draw_shape(c_enc, 124, 26, 13, fill=BG_PILL, parent_bg=BG_CARD, tag="bg")
        c_enc.create_text(62, 13, text="H.265 / H.264 / AV1", fill=TEXT_MUTED, font=("Microsoft YaHei", 8, "bold"))
        c_enc.pack(side="left", padx=(0, 6))

        c_lat = tk.Canvas(badges_row, width=74, height=26, bg=BG_CARD, highlightthickness=0, bd=0)
        draw_shape(c_lat, 74, 26, 13, fill=BG_PILL, parent_bg=BG_CARD, tag="bg")
        self.lbl_hero_lat = tk.Label(c_lat, text=lat_init, bg=BG_PILL, fg=TEXT_MUTED, font=("Microsoft YaHei", 8, "bold"))
        c_lat.create_window(37, 13, window=self.lbl_hero_lat)
        c_lat.pack(side="left")

        meta_row = tk.Frame(hero_left, bg=BG_CARD)
        meta_row.pack(anchor="w", pady=(9, 0))
        self.lbl_uptime = tk.Label(meta_row, text="时长 00:00:00", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9))
        self.lbl_uptime.pack(side="left", padx=(0, 14))
        tk.Label(meta_row, text=f"内网: {self.local_ip}", bg=BG_CARD, fg=TEXT_MUTED, font=("Consolas", 9)).pack(side="left")

        self.power_btn = tk.Canvas(hero_in, width=80, height=80, bg=BG_CARD, highlightthickness=0, bd=0, cursor="hand2")
        self.power_btn.pack(side="right", padx=(8, 4), pady=24)
        self.power_btn.bind("<Button-1>", lambda _e: self.toggle_server())
        self._draw_power_button(False, animate_start=False)

        spec_card = LightCard(row1, radius=20, pad_x=14, pad_y=16)
        spec_card.grid(row=0, column=1, sticky="nsew", padx=(6, 0))
        spec_card.config(height=182)

        spec_in = spec_card.inner

        top_spec = tk.Frame(spec_in, bg=BG_CARD)
        top_spec.pack(fill="x", pady=(1, 8))
        tk.Label(top_spec, text="画质、延迟与自启", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 10, "bold")).pack(side="left")

        self.var_auto_start = tk.BooleanVar(value=self.config.get("auto_start_on_launch", True))
        self.var_auto_launch = tk.BooleanVar(value=self.config.get("auto_launch_windows", False))
        self.var_hide_on_autostart = tk.BooleanVar(value=self.config.get("hide_on_auto_launch", False))

        g_hide = tk.Frame(top_spec, bg=BG_CARD)
        g_hide.pack(side="right")
        tk.Label(g_hide, text="自启隐藏", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 8, "bold")).pack(side="left", padx=(0, 4))
        PillToggle(g_hide, self.var_hide_on_autostart, command=self.on_hide_on_autostart_toggled, width=38, height=20, parent_bg=BG_CARD).pack(side="left")

        g_boot = tk.Frame(top_spec, bg=BG_CARD)
        g_boot.pack(side="right", padx=(0, 10))
        tk.Label(g_boot, text="开机自启", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 8, "bold")).pack(side="left", padx=(0, 4))
        PillToggle(g_boot, self.var_auto_launch, command=self.on_autostart_toggled, width=38, height=20, parent_bg=BG_CARD).pack(side="left")

        g_auto = tk.Frame(top_spec, bg=BG_CARD)
        g_auto.pack(side="right", padx=(0, 10))
        tk.Label(g_auto, text="自动推流", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 8, "bold")).pack(side="left", padx=(0, 4))
        PillToggle(g_auto, self.var_auto_start, command=lambda: self.save_config(silent=True), width=38, height=20, parent_bg=BG_CARD).pack(side="left")

        r1 = tk.Frame(spec_in, bg=BG_CARD)
        r1.pack(fill="x", pady=3)
        tk.Label(r1, text="分辨率 / 帧率", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9)).pack(side="left")
        self.sel_fps = PillSelect(
            r1, ["60", "50", "30", "24"], str(v["max_fps"]),
            on_change=lambda _v: self.sync_left_and_right(silent=True), width=74, height=28, parent_bg=BG_CARD
        )
        self.sel_fps.pack(side="right", padx=(6, 0))
        self.sel_res = PillSelect(
            r1, ["3840x2160 (4K)", "2560x1440 (2K)", "1920x1080 (1080p)"], v["max_resolution"],
            on_change=lambda _v: self.sync_left_and_right(silent=True), width=152, height=28, parent_bg=BG_CARD
        )
        self.sel_res.pack(side="right")

        r2 = tk.Frame(spec_in, bg=BG_CARD)
        r2.pack(fill="x", pady=3)
        tk.Label(r2, text="延迟(ms) / 公网IP", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9)).pack(side="left")
        self.btn_fetch_ip = PillButton(
            r2, text="获取IP", command=self.detect_public_ip,
            bg_color=BG_PILL, hover_color=BG_PILL_HOVER, fg_color=ACCENT_BLUE,
            height=28, padx=11, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
        )
        self.ent_pub_ip = PillEntry(r2, width=124, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_pub_ip.set_text(self.config.get("public_ip", ""))
        self.ent_pub_ip.entry.bind("<KeyRelease>", lambda _e: self.sync_left_and_right(silent=True))

        self.lan_info_holder = tk.Frame(r2, bg=BG_CARD)
        self.lbl_lan_ip = tk.Label(self.lan_info_holder, text=f"IP {self.local_ip}", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Consolas", 8, "bold"))
        self.lbl_lan_ip.pack(side="right", padx=(6, 0))
        self.lbl_lan_gw = tk.Label(self.lan_info_holder, text=f"网关 {self.gateway_ip}", bg=BG_CARD, fg=TEXT_MUTED, font=("Consolas", 8))
        self.lbl_lan_gw.pack(side="right")

        self.ent_latency = PillEntry(r2, width=56, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_latency.set_text(t["target_latency_ms"])
        self.ent_latency.entry.bind("<KeyRelease>", lambda _e: self.sync_left_and_right(silent=True))
        self.ent_latency.pack(side="right")

        r3 = tk.Frame(spec_in, bg=BG_CARD)
        r3.pack(fill="x", pady=3)
        tk.Label(r3, text="地址模式", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9)).pack(side="left")
        self.ent_custom_host = PillEntry(r3, width=124, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_custom_host.set_text(self.config.get("custom_host", ""))
        self.ent_custom_host.entry.bind("<KeyRelease>", lambda _e: self.sync_left_and_right(silent=True))
        self.ent_custom_host.pack(side="right", padx=(6, 0))
        self.mode_pills = {}
        for m_key, m_label in [("custom", "域名"), ("public_ip", "公网"), ("lan", "局域网")]:
            btn = PillButton(
                r3, text=m_label, command=lambda k=m_key: self.set_network_mode(k),
                height=28, padx=10, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
            )
            btn.pack(side="right", padx=(4, 0))
            self.mode_pills[m_key] = btn
        self._refresh_mode_pills()

        proto_grid = tk.Frame(root_wrap, bg=BG_ROOT)
        proto_grid.pack(fill="x", pady=(0, 10))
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
            pad_l = 0 if idx == 0 else 5
            pad_r = 0 if idx == 2 else 5
            card = LightCard(proto_grid, radius=18, pad_x=14, pad_y=12)
            card.grid(row=0, column=idx, sticky="nsew", padx=(pad_l, pad_r))
            card.config(height=86)

            cin = card.inner
            top_p = tk.Frame(cin, bg=BG_CARD)
            top_p.pack(fill="x", pady=(1, 0))
            tk.Label(top_p, text=name, bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 10, "bold")).pack(side="left")
            sw = PillToggle(top_p, var, command=lambda: self.save_config(silent=True), width=48, height=24, parent_bg=BG_CARD)
            sw.pack(side="right")

            bot_p = tk.Frame(cin, bg=BG_CARD)
            bot_p.pack(fill="x", pady=(8, 1))
            tk.Label(bot_p, text="端口", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9)).pack(side="left")
            pe = PillEntry(bot_p, width=96, height=26, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
            pe.set_text(port)
            pe.entry.bind("<KeyRelease>", lambda _e: self.sync_left_and_right(silent=True))
            pe.pack(side="right")
            self.port_widgets[name] = pe

        self.ent_rtmp_port = self.port_widgets["RTMP"]
        self.ent_srt_port = self.port_widgets["SRT"]
        self.ent_rtsp_port = self.port_widgets["RTSP"]

        stream_card = LightCard(root_wrap, radius=20, pad_x=14, pad_y=12)
        stream_card.pack(fill="x", pady=(0, 10))
        stream_card.config(height=340)

        sin = stream_card.inner
        bar_top = tk.Frame(sin, bg=BG_CARD)
        bar_top.pack(fill="x", pady=(1, 6))

        tk.Label(bar_top, text="多路流", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 11, "bold")).pack(side="left", padx=(0, 10))

        self.pill_bar_holder = tk.Frame(bar_top, bg=BG_CARD)
        self.pill_bar_holder.pack(side="left")

        PillButton(
            bar_top, text="↻ 刷新", command=self.sync_left_and_right,
            bg_color=ACCENT_BLUE, hover_color=ACCENT_BLUE_HOVER, fg_color="#FFFFFF",
            height=30, padx=14, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right")

        PillButton(
            bar_top, text="- 删除", command=self.remove_current_stream,
            bg_color=BG_PILL, hover_color=RED_BG, fg_color=TEXT_MUTED, border_color=BORDER_CARD,
            height=30, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right", padx=(0, 6))

        PillButton(
            bar_top, text="+ 新增流", command=self.add_stream_dialog,
            bg_color=BG_PILL, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=30, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
        ).pack(side="right", padx=(0, 6))

        key_row = tk.Frame(sin, bg=BG_CARD)
        key_row.pack(fill="x", pady=(0, 6))

        key_tag_c = tk.Canvas(key_row, width=172, height=28, bg=BG_CARD, highlightthickness=0, bd=0)
        key_tag_c.pack(side="left")
        draw_shape(key_tag_c, 168, 28, 14, fill=BG_PILL, parent_bg=BG_CARD, outline=BORDER_CARD, width=1, tag="bg")
        self.var_cur_key_enabled = tk.BooleanVar(value=False)
        sw_key = PillToggle(key_tag_c, self.var_cur_key_enabled, command=self._on_cur_stream_key_changed, width=38, height=20, parent_bg=BG_PILL)
        key_tag_c.create_window(27, 14, window=sw_key)
        self.lbl_cur_key_title = tk.Label(key_tag_c, text="拉流密钥", bg=BG_PILL, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 8, "bold"))
        key_tag_c.create_window(112, 14, window=self.lbl_cur_key_title)

        self.ent_cur_stream_key = PillEntry(key_row, width=320, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_cur_stream_key.entry.bind("<KeyRelease>", lambda _e: self._on_cur_stream_key_changed())
        self.ent_cur_stream_key.pack(side="left", fill="x", expand=True, padx=(8, 8))

        hint_pill = tk.Canvas(key_row, width=136, height=28, bg=BG_CARD, highlightthickness=0, bd=0)
        hint_pill.pack(side="right")
        draw_shape(hint_pill, 136, 28, 14, fill=BG_PILL, parent_bg=BG_CARD, outline=BORDER_CARD, width=1, tag="bg")
        hint_pill.create_text(68, 14, text="仅拉流追加 /密钥", fill=TEXT_MUTED, font=("Microsoft YaHei", 8, "bold"))

        url_defs = [
            ("push_rtmp", "推流 · RTMP", PUSH_PILL_BG, PUSH_DOT, "#93C5FD", "#1E3A8A"),
            ("pull_rtmp", "拉流 · RTMP", PULL_PILL_BG, PULL_DOT, "#FDBA74", "#7C2D12"),
            ("push_srt", "推流 · SRT", PUSH_PILL_BG, PUSH_DOT, "#93C5FD", "#1E3A8A"),
            ("pull_srt", "拉流 · SRT", PULL_PILL_BG, PULL_DOT, "#FDBA74", "#7C2D12"),
            ("push_rtsp", "推流 · RTSP", PUSH_PILL_BG, PUSH_DOT, "#93C5FD", "#1E3A8A"),
            ("pull_rtsp", "拉流 · RTSP", PULL_PILL_BG, PULL_DOT, "#FDBA74", "#7C2D12"),
        ]
        self.url_entries = {}
        for key, label_txt, pill_bg, dot_col, border_col, txt_col in url_defs:
            row = tk.Frame(sin, bg=BG_CARD)
            row.pack(fill="x", pady=1)

            tag_c = tk.Canvas(row, width=172, height=30, bg=BG_CARD, highlightthickness=0, bd=0)
            tag_c.pack(side="left")
            draw_shape(tag_c, 168, 30, 15, fill=pill_bg, parent_bg=BG_CARD, outline=border_col, width=1, tag="bg")
            tag_c.create_oval(11, 12, 18, 19, fill=dot_col, outline=dot_col)
            tag_c.create_text(25, 15, text=label_txt, anchor="w", fill=txt_col, font=("Microsoft YaHei", 9, "bold"))

            pe = PillEntry(row, width=480, height=30, readonly=True, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
            pe.pack(side="left", fill="x", expand=True, padx=(8, 8))
            self.url_entries[key] = pe

            PillButton(
                row, text="复制", command=lambda k=key: self.copy_url(k),
                bg_color=BG_PILL, hover_color=ACCENT_BLUE, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
                height=30, padx=16, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_CARD
            ).pack(side="right")

        log_card = LightCard(root_wrap, radius=20, pad_x=14, pad_y=12)
        log_card.pack(fill="both", expand=True)

        lin = log_card.inner
        tk.Label(lin, text="实时引擎日志", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 11, "bold")).pack(anchor="w", pady=(1, 5))

        self.txt_log = tk.Text(
            lin,
            height=6,
            bg="#F8FAFC",
            fg="#1E293B",
            insertbackground=TEXT_PRIMARY,
            relief="flat",
            bd=0,
            font=("Consolas", 9),
            padx=10,
            pady=6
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
            self.lan_info_holder.pack(side="right", padx=(6, 0))
        else:
            self.btn_fetch_ip.pack(side="right", padx=(6, 0))
            self.ent_pub_ip.pack(side="right", padx=(6, 0))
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
        bg = GREEN_BG if running else RED_BG
        fg = GREEN_FG if running else RED_FG
        txt = "运行中" if running else "已停止"
        draw_shape(self.status_badge, 84, 26, 13, fill=bg, parent_bg=BG_CARD, tag="bg")
        self.status_badge.create_oval(12, 10, 19, 17, fill=fg, outline=fg, tags="txt")
        self.status_badge.create_text(50, 13, text=txt, fill=fg, font=("Microsoft YaHei", 9, "bold"), tags="txt")

    def _play_start_wave(self):
        wave_id = getattr(self, "_power_wave_id", None)
        if wave_id is not None:
            try:
                self.root.after_cancel(wave_id)
            except Exception:
                pass
            self._power_wave_id = None

        total_steps = 22

        def frame(step=0):
            if step > total_steps:
                self._power_wave_id = None
                self._render_power_static(True, scale=1.0, wave_t=None)
                return
            t = step / float(total_steps)
            eased = ease_out_cubic(t)
            sc = 1.0 + 0.04 * math.sin(t * math.pi) * (1.0 - t * 0.5)
            self._render_power_static(True, scale=sc, wave_t=eased)
            self._power_wave_id = self.root.after(20, lambda: frame(step + 1))

        frame(0)

    def _render_power_static(self, running: bool, scale: float = 1.0, wave_t=None):
        self.power_btn.delete("all")
        cx, cy = 40, 40

        self.power_btn.create_rectangle(0, 0, 80, 80, fill=BG_CARD, outline="", tags="bg_base")

        if wave_t is not None and 0.0 < wave_t < 1.0:
            wr1 = 31.0 + wave_t * 8.0
            wc1 = blend_hex("#60A5FA", BG_CARD, wave_t)
            self.power_btn.create_oval(
                cx - wr1, cy - wr1, cx + wr1, cy + wr1,
                outline=wc1, width=2, tags="wave1"
            )
            if wave_t > 0.2:
                t2 = (wave_t - 0.2) / 0.8
                wr2 = 31.0 + t2 * 6.5
                wc2 = blend_hex("#93C5FD", BG_CARD, t2)
                self.power_btn.create_oval(
                    cx - wr2, cy - wr2, cx + wr2, cy + wr2,
                    outline=wc2, width=1, tags="wave2"
                )

        bg = ACCENT_BLUE if running else "#E2E8F0"
        icon_col = "#FFFFFF" if running else TEXT_PRIMARY
        r = max(16, min(32, int(round(30 * scale))))
        d = r * 2

        if HAS_PIL:
            if not hasattr(self.power_btn, "_btn_cache"):
                self.power_btn._btn_cache = {}
            bkey = (d, r, bg)
            if bkey not in self.power_btn._btn_cache:
                self.power_btn._btn_cache[bkey] = make_aa_round_image(d, d, r, bg, BG_CARD)
            self.power_btn.create_image(cx - r, cy - r, image=self.power_btn._btn_cache[bkey], anchor="nw", tags="bg")
        else:
            self.power_btn.create_oval(cx - r, cy - r, cx + r, cy + r, fill=bg, outline="", tags="bg")

        if running:
            w_bar = max(4, int(round(5 * scale)))
            h_bar = max(16, int(round(20 * scale)))
            gap = max(4, int(round(6 * scale)))
            self.power_btn.create_rectangle(cx - gap - w_bar, cy - h_bar // 2, cx - gap, cy + h_bar // 2, fill=icon_col, outline="", tags="icon")
            self.power_btn.create_rectangle(cx + gap, cy - h_bar // 2, cx + gap + w_bar, cy + h_bar // 2, fill=icon_col, outline="", tags="icon")
        else:
            p_h = max(18, int(round(22 * scale)))
            p_w = max(16, int(round(18 * scale)))
            x0 = cx - p_w // 2 + 2
            self.power_btn.create_polygon(
                x0, cy - p_h // 2,
                x0, cy + p_h // 2,
                x0 + p_w, cy,
                fill=icon_col, outline="", tags="icon"
            )

    def _draw_power_button(self, running: bool, animate_start: bool = False):
        if running and animate_start:
            self._play_start_wave()
        else:
            self._render_power_static(running, scale=1.0, wave_t=None)

    def rebuild_stream_pills(self):
        for child in self.pill_bar_holder.winfo_children():
            child.destroy()

        paths = self.config.get("stream_paths", ["live/stream1"])
        active = self.config.get("active_stream_path", paths[0])
        if active not in paths:
            active = paths[0]
            self.config["active_stream_path"] = active

        for p in paths:
            is_active = (p == active)
            PillButton(
                self.pill_bar_holder,
                text=p,
                command=lambda path=p: self.select_stream_path(path),
                bg_color=ACCENT_BLUE if is_active else BG_PILL,
                hover_color=ACCENT_BLUE_HOVER if is_active else BG_PILL_HOVER,
                fg_color="#FFFFFF" if is_active else TEXT_MUTED,
                border_color="" if is_active else BORDER_CARD,
                height=30,
                padx=14,
                font=("Consolas", 9, "bold"),
                parent_bg=BG_CARD
            ).pack(side="left", padx=(0, 6))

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
        self.txt_log.insert(tk.END, msg + "\n")
        self.txt_log.see(tk.END)

    def toggle_server(self):
        if self.process and self.process.poll() is None:
            self.stop_server()
        else:
            self.start_server()

    def start_server(self):
        if self.process and self.process.poll() is None:
            return
        if not os.path.exists(ENGINE_BIN):
            messagebox.showerror("缺少引擎文件", f"未找到 {ENGINE_BIN}，请将其放在程序同级目录下。")
            return
        self.start_ts = time.time()
        self._draw_status_badge(True)
        self._draw_power_button(True, animate_start=True)

        killed = terminate_orphan_media_processes()
        if killed:
            self.log(f"[进程清理] 检测到残留引擎进程已结束: {', '.join(killed)}")

        self._intentional_stop = False
        self.save_config(silent=True)
        try:
            creationflags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
            self.process = subprocess.Popen(
                [ENGINE_BIN, ENGINE_YAML],
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                encoding="utf-8",
                errors="replace",
                creationflags=creationflags
            )
            self.log(f"[启动] 流媒体引擎已就绪，本机监听 IP: {self.local_ip}")
            threading.Thread(target=self._read_output, daemon=True).start()
        except Exception as e:
            messagebox.showerror("启动失败", str(e))

    def _monitor_engine_health(self):
        if self.process is not None and self.process.poll() is not None and not self._intentional_stop:
            self.process = None
            killed = terminate_orphan_media_processes()
            self.log(f"[异常保护] 检测到引擎异常退出，已执行残留进程清理 ({killed or '无残留'})。")
            self._on_process_exit()
        self.root.after(1500, self._monitor_engine_health)

    def _tick_uptime(self):
        if self.process and self.process.poll() is None and self.start_ts:
            sec = int(time.time() - self.start_ts)
            h, rem = divmod(sec, 3600)
            m, s = divmod(rem, 60)
            self.lbl_uptime.config(text=f"时长 {h:02d}:{m:02d}:{s:02d}")
        else:
            self.lbl_uptime.config(text="时长 00:00:00")
        self.root.after(1000, self._tick_uptime)

    def _read_output(self):
        while self.process and self.process.poll() is None:
            line = self.process.stdout.readline()
            if line:
                self.root.after(0, self.log, line.strip())
        self.root.after(0, self._on_process_exit)

    def _on_process_exit(self):
        self.start_ts = None
        self._draw_status_badge(False)
        self._draw_power_button(False, animate_start=False)
        self.log("[停止] 流媒体引擎已停止。")

    def stop_server(self):
        self._intentional_stop = True
        if self.process and self.process.poll() is None:
            try:
                self.process.terminate()
                self.process.wait(timeout=2)
            except Exception:
                pass
            self.process = None
        terminate_orphan_media_processes()

    def on_closing(self):
        self.stop_server()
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
    app = WhiteCapsuleStreamGUI(root, start_hidden=start_hidden_flag)
    root.mainloop()