import ctypes
import json
import os
import socket
import subprocess
import sys
import threading
import time
import tkinter as tk
from tkinter import messagebox, simpledialog
import urllib.request

try:
    from PIL import Image, ImageDraw, ImageTk
    HAS_PIL = True
except ImportError:
    HAS_PIL = False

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
    return "v2.0.0.2"


APP_VERSION = get_app_version()

BG_ROOT = "#F5F7FB"
BG_CARD = "#FFFFFF"
BORDER_CARD = "#DCE3EC"
BG_PILL = "#EEF2F7"
BG_PILL_HOVER = "#E2E8F0"
ACCENT_BLUE = "#2563EB"
ACCENT_BLUE_HOVER = "#1D4ED8"
GREEN_BG = "#DCFCE7"
GREEN_FG = "#15803D"
RED_BG = "#FEE2E2"
RED_FG = "#B91C1C"
TEXT_PRIMARY = "#0F172A"
TEXT_MUTED = "#475569"

DEFAULT_CONFIG = {
    "server_name": "4K60_LowLatency_Hub",
    "auto_start_on_launch": True,
    "stream_key_enabled": False,
    "stream_key": "",
    "network_mode": "lan",
    "public_ip": "",
    "custom_host": "",
    "protocols": {
        "rtmp_enabled": True,
        "rtmp_port": 1935,
        "srt_enabled": True,
        "srt_port": 8890,
        "rtsp_enabled": True,
        "rtsp_port": 8554,
        "webrtc_enabled": True,
        "webrtc_port": 8891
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
    "active_stream_path": "live/stream1"
}


def get_local_ip():
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except Exception:
        return "127.0.0.1"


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


def make_aa_round_image(width, height, radius, fill_hex, parent_bg_hex, border_hex=None, border_width=1):
    scale = 3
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

    img = img.resize((w, h), Image.Resampling.BILINEAR)
    return ImageTk.PhotoImage(img)


def draw_shape(canvas, w, h, radius, fill, parent_bg, outline="", width=1, tag="bg"):
    w = max(8, int(w))
    h = max(8, int(h))
    canvas.delete(tag)
    if HAS_PIL:
        if not hasattr(canvas, "_img_cache"):
            canvas._img_cache = {}
        if len(canvas._img_cache) > 80:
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
        super().__init__(parent, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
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
        self.width_px = int(max(text_w + self.padx * 2, self.height_px + 8))
        self.config(width=self.width_px)

    def _redraw(self):
        self.delete("txt")
        fill = self.hover_color if self._hover else self.bg_color
        draw_shape(
            self, self.width_px, self.height_px, self.height_px // 2,
            fill=fill, parent_bg=self.parent_bg, outline=self.border_color,
            width=1 if self.border_color else 0, tag="bg"
        )
        self.create_text(
            self.width_px // 2, self.height_px // 2,
            text=self.text, fill=self.fg_color, font=self.font, tags="txt"
        )

    def _on_enter(self, _e):
        self._hover = True
        self._redraw()

    def _on_leave(self, _e):
        self._hover = False
        self._redraw()

    def _on_click(self, _e):
        if self.command:
            self.command()


class PillSelect(tk.Canvas):
    def __init__(self, parent, values, current_value, on_change=None, width=140, height=30, parent_bg=BG_CARD):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self.values = list(values)
        self.current = current_value if current_value in self.values else (self.values[0] if self.values else "")
        self.on_change = on_change
        self.width_px = width
        self.height_px = height
        self.parent_bg = parent_bg
        self._hover = False

        self.bind("<Enter>", lambda _e: self._set_hover(True))
        self.bind("<Leave>", lambda _e: self._set_hover(False))
        self.bind("<Button-1>", self._cycle)
        self._redraw()

    def _set_hover(self, val):
        self._hover = val
        self._redraw()

    def _cycle(self, _e):
        if not self.values:
            return
        idx = self.values.index(self.current) if self.current in self.values else -1
        self.current = self.values[(idx + 1) % len(self.values)]
        self._redraw()
        if self.on_change:
            self.on_change(self.current)

    def get(self):
        return self.current

    def _redraw(self):
        self.delete("txt")
        bg = BG_PILL_HOVER if self._hover else BG_PILL
        draw_shape(self, self.width_px, self.height_px, self.height_px // 2, fill=bg, parent_bg=self.parent_bg, outline=BORDER_CARD, width=1, tag="bg")
        self.create_text(12, self.height_px // 2, text=str(self.current), anchor="w", fill=TEXT_PRIMARY, font=("Microsoft YaHei", 9, "bold"), tags="txt")
        self.create_text(self.width_px - 10, self.height_px // 2, text="⟳", anchor="e", fill=ACCENT_BLUE, font=("Microsoft YaHei", 10, "bold"), tags="txt")


class PillToggle(tk.Canvas):
    def __init__(self, parent, variable: tk.BooleanVar, command=None, width=48, height=26, parent_bg=BG_CARD):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0, cursor="hand2")
        self.var = variable
        self.command = command
        self.w = width
        self.h = height
        self.parent_bg = parent_bg
        self.bind("<Button-1>", self._toggle)
        self.var.trace_add("write", lambda *_: self._redraw())
        self._redraw()

    def _toggle(self, _e):
        self.var.set(not self.var.get())
        if self.command:
            self.command()

    def _redraw(self):
        self.delete("knob")
        on = self.var.get()
        track = ACCENT_BLUE if on else "#CBD5E1"
        draw_shape(self, self.w, self.h, self.h // 2, fill=track, parent_bg=self.parent_bg, tag="bg")
        pad = 3
        d = self.h - pad * 2
        x0 = (self.w - pad - d) if on else pad
        if HAS_PIL:
            if not hasattr(self, "_knob_cache"):
                self._knob_cache = {}
            kkey = (d, track)
            if kkey not in self._knob_cache:
                self._knob_cache[kkey] = make_aa_round_image(d, d, d // 2, "#FFFFFF", track)
            self.create_image(x0, pad, image=self._knob_cache[kkey], anchor="nw", tags="knob")
        else:
            self.create_oval(x0, pad, x0 + d, pad + d, fill="#FFFFFF", outline="", tags="knob")


class PillEntry(tk.Canvas):
    def __init__(self, parent, width=120, height=30, readonly=False, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9)):
        super().__init__(parent, width=width, height=height, bg=parent_bg, highlightthickness=0, bd=0)
        self.width_px = width
        self.height_px = height
        self.bg_pill = bg_pill
        self.parent_bg = parent_bg
        self.readonly = readonly
        self._last_size = None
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
        self._draw_bg(width, height)

    def _draw_bg(self, w, h):
        w = max(24, int(w))
        h = max(16, int(h))
        draw_shape(self, w, h, h // 2, fill=self.bg_pill, parent_bg=self.parent_bg, outline=BORDER_CARD, width=1, tag="bg")
        self.delete("win")
        pad_x = min(12, max(6, h // 2))
        self.create_window(pad_x, h // 2, window=self.entry, anchor="w", width=max(w - pad_x * 2, 12), tags="win")

    def _on_resize(self, event):
        w = max(24, event.width)
        h = max(16, self.height_px)
        if (w, h) == self._last_size:
            return
        self._last_size = (w, h)
        if self._debounce_id:
            self.after_cancel(self._debounce_id)
        self._debounce_id = self.after(30, lambda cw=w, ch=h: self._draw_bg(cw, ch))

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
    def __init__(self, parent, radius=18, bg_card=BG_CARD, border=BORDER_CARD, parent_bg=BG_ROOT):
        super().__init__(parent, bg=parent_bg, highlightthickness=0, bd=0)
        self.radius = radius
        self.bg_card = bg_card
        self.border = border
        self.parent_bg = parent_bg
        self._last_size = None
        self._debounce_id = None

        self.inner = tk.Frame(self, bg=bg_card)
        self.win_id = self.create_window(12, 10, window=self.inner, anchor="nw")
        self.bind("<Configure>", self._on_resize)

    def _render_card(self, w, h):
        w = max(40, int(w))
        h = max(30, int(h))
        draw_shape(self, w, h, self.radius, fill=self.bg_card, parent_bg=self.parent_bg, outline=self.border, width=1, tag="card")
        self.tag_lower("card")
        self.itemconfigure(self.win_id, width=max(w - 24, 10), height=max(h - 20, 10))

    def _on_resize(self, event):
        size = (event.width, event.height)
        if size == self._last_size or event.width < 10 or event.height < 10:
            return
        self._last_size = size
        if self._debounce_id:
            self.after_cancel(self._debounce_id)
        self._debounce_id = self.after(35, lambda cw=event.width, ch=event.height: self._render_card(cw, ch))


class WhiteCapsuleStreamGUI:
    def __init__(self, root):
        self.root = root
        self.root.title(f"Czq-流媒体推流控制台 {APP_VERSION}")
        self.root.geometry("940x820")
        self.root.minsize(640, 520)
        self.root.configure(bg=BG_ROOT)
        self._apply_window_icon()

        self.process = None
        self.start_ts = None
        self.local_ip = get_local_ip()
        self.config = self.load_or_create_config()

        self._build_ui()
        self.root.protocol("WM_DELETE_WINDOW", self.on_closing)

        self.rebuild_stream_pills()
        self._on_key_toggle_changed(initial=True)
        self.refresh_urls(silent=True)
        self._tick_uptime()

        if self.var_auto_start.get():
            self.root.after(300, self.start_server)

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

    def load_or_create_config(self):
        if not os.path.exists(CONFIG_FILE):
            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(DEFAULT_CONFIG, f, indent=2, ensure_ascii=False)
            return DEFAULT_CONFIG.copy()
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            data = json.load(f)
        for k, v in DEFAULT_CONFIG.items():
            if k not in data:
                data[k] = v
        p = data.get("protocols", {})
        if p.get("webrtc_port") == 8000:
            p["webrtc_port"] = 8891
        return data

    def _get_target_host(self):
        mode = self.config.get("network_mode", "lan")
        if mode == "public_ip":
            pub = self.config.get("public_ip", "").strip()
            return pub if pub else self.local_ip
        if mode == "custom":
            custom = self.config.get("custom_host", "").strip()
            return custom if custom else self.local_ip
        return self.local_ip

    def save_config(self, silent=False):
        try:
            latency_ms = max(30, min(200, int(self.ent_latency.get().strip())))

            self.config["auto_start_on_launch"] = self.var_auto_start.get()
            self.config["stream_key_enabled"] = self.var_key_enabled.get()
            self.config["stream_key"] = self.ent_stream_key.get().strip()
            self.config["public_ip"] = self.ent_pub_ip.get().strip()
            self.config["custom_host"] = self.ent_custom_host.get().strip()

            self.config["protocols"]["rtmp_enabled"] = self.var_rtmp.get()
            self.config["protocols"]["rtmp_port"] = int(self.ent_rtmp_port.get().strip())
            self.config["protocols"]["srt_enabled"] = self.var_srt.get()
            self.config["protocols"]["srt_port"] = int(self.ent_srt_port.get().strip())
            self.config["protocols"]["rtsp_enabled"] = self.var_rtsp.get()
            self.config["protocols"]["rtsp_port"] = int(self.ent_rtsp_port.get().strip())
            self.config["protocols"]["webrtc_enabled"] = self.var_webrtc.get()
            self.config["protocols"]["webrtc_port"] = int(self.ent_webrtc_port.get().strip())

            self.config["video_audio_constraints"]["max_resolution"] = self.sel_res.get()
            self.config["video_audio_constraints"]["max_fps"] = int(self.sel_fps.get())
            self.config["low_latency_tuning"]["target_latency_ms"] = latency_ms
            self.config["low_latency_tuning"]["srt_latency_us"] = latency_ms * 500

            with open(CONFIG_FILE, "w", encoding="utf-8") as f:
                json.dump(self.config, f, indent=2, ensure_ascii=False)

            self.generate_engine_yaml()
            self.refresh_urls(silent=True)
            if not silent:
                self.log(f"[系统] 配置已保存至 {CONFIG_FILE}")
        except ValueError:
            messagebox.showerror("参数错误", "端口号和目标延迟必须为有效整数。")

    def generate_engine_yaml(self):
        p = self.config["protocols"]
        t = self.config["low_latency_tuning"]
        webrtc_port = int(p["webrtc_port"])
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

webrtc: {'yes' if p['webrtc_enabled'] else 'no'}
webrtcAddress: :{webrtc_port}
webrtcLocalUDPAddress: :{webrtc_port}
webrtcICEUDPMuxAddress: :{webrtc_port}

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
        root_wrap.pack(fill="both", expand=True, padx=12, pady=10)

        header = tk.Frame(root_wrap, bg=BG_ROOT)
        header.pack(fill="x", pady=(0, 8))

        tk.Label(
            header, text=f"Czq-流媒体推流控制台 · {APP_VERSION}",
            bg=BG_ROOT, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 14, "bold")
        ).pack(side="left")

        self.var_auto_start = tk.BooleanVar(value=self.config.get("auto_start_on_launch", True))
        auto_box = tk.Frame(header, bg=BG_ROOT)
        auto_box.pack(side="right", padx=(6, 0))
        tk.Label(auto_box, text="启动自动开启", bg=BG_ROOT, fg=TEXT_MUTED, font=("Microsoft YaHei", 9, "bold")).pack(side="left", padx=(0, 6))
        PillToggle(auto_box, self.var_auto_start, command=lambda: self.save_config(silent=True), width=46, height=24, parent_bg=BG_ROOT).pack(side="left")

        PillButton(
            header, text="保存配置", command=lambda: self.save_config(silent=False),
            bg_color=BG_CARD, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=30, padx=12, font=("Microsoft YaHei", 9, "bold"), parent_bg=BG_ROOT
        ).pack(side="right", padx=(0, 6))

        # 第一行：状态卡片 + 画质/延迟卡片
        row1 = tk.Frame(root_wrap, bg=BG_ROOT)
        row1.pack(fill="x", pady=(0, 8))

        hero_card = LightCard(row1, radius=18)
        hero_card.pack(side="left", fill="both", expand=True, padx=(0, 5))
        hero_card.config(height=156)

        hero_in = hero_card.inner
        hero_left = tk.Frame(hero_in, bg=BG_CARD)
        hero_left.pack(side="left", fill="both", expand=True)

        status_line = tk.Frame(hero_left, bg=BG_CARD)
        status_line.pack(anchor="w")
        tk.Label(status_line, text="状态", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9, "bold")).pack(side="left", padx=(0, 6))

        self.status_badge = tk.Canvas(status_line, width=78, height=24, bg=BG_CARD, highlightthickness=0, bd=0)
        self.status_badge.pack(side="left")
        self._draw_status_badge(False)

        self.lbl_host_big = tk.Label(hero_left, text=self.local_ip, bg=BG_CARD, fg=TEXT_PRIMARY, font=("Consolas", 17, "bold"))
        self.lbl_host_big.pack(anchor="w", pady=(6, 6))

        badges_row = tk.Frame(hero_left, bg=BG_CARD)
        badges_row.pack(anchor="w")
        for tag_text in ["4K 60fps", "H.265/H.264/AV1", "<200ms"]:
            lbl = tk.Label(
                badges_row, text=tag_text, bg=BG_PILL, fg=TEXT_MUTED,
                font=("Microsoft YaHei", 8, "bold"), padx=8, pady=2
            )
            lbl.pack(side="left", padx=(0, 4))

        meta_row = tk.Frame(hero_left, bg=BG_CARD)
        meta_row.pack(anchor="w", pady=(8, 0))
        self.lbl_uptime = tk.Label(meta_row, text="时长 00:00:00", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9))
        self.lbl_uptime.pack(side="left", padx=(0, 12))
        tk.Label(meta_row, text=f"内网: {self.local_ip}", bg=BG_CARD, fg=TEXT_MUTED, font=("Consolas", 9)).pack(side="left")

        self.power_btn = tk.Canvas(hero_in, width=68, height=68, bg=BG_CARD, highlightthickness=0, bd=0, cursor="hand2")
        self.power_btn.pack(side="right", padx=(6, 2), pady=24)
        self.power_btn.bind("<Button-1>", lambda _e: self.toggle_server())
        self._draw_power_button(False)

        spec_card = LightCard(row1, radius=18)
        spec_card.pack(side="right", fill="both", expand=True, padx=(5, 0))
        spec_card.config(height=156)

        spec_in = spec_card.inner
        tk.Label(spec_in, text="画质、延迟与地址", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", pady=(0, 5))

        v = self.config["video_audio_constraints"]
        t = self.config["low_latency_tuning"]

        r1 = tk.Frame(spec_in, bg=BG_CARD)
        r1.pack(fill="x", pady=2)
        tk.Label(r1, text="分辨率/帧率", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9)).pack(side="left")
        self.sel_fps = PillSelect(
            r1, ["60", "50", "30", "24"], str(v["max_fps"]),
            on_change=lambda _v: self.save_config(silent=True), width=62, height=28, parent_bg=BG_CARD
        )
        self.sel_fps.pack(side="right", padx=(4, 0))
        self.sel_res = PillSelect(
            r1, ["3840x2160 (4K)", "2560x1440 (2K)", "1920x1080 (1080p)"], v["max_resolution"],
            on_change=lambda _v: self.save_config(silent=True), width=128, height=28, parent_bg=BG_CARD
        )
        self.sel_res.pack(side="right")

        r2 = tk.Frame(spec_in, bg=BG_CARD)
        r2.pack(fill="x", pady=2)
        tk.Label(r2, text="延迟/公网IP", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9)).pack(side="left")
        PillButton(
            r2, text="获取IP", command=self.detect_public_ip,
            bg_color=BG_PILL, hover_color=BG_PILL_HOVER, fg_color=ACCENT_BLUE,
            height=28, padx=8, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
        ).pack(side="right", padx=(4, 0))
        self.ent_pub_ip = PillEntry(r2, width=96, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_pub_ip.set_text(self.config.get("public_ip", ""))
        self.ent_pub_ip.pack(side="right", padx=(4, 0))
        self.ent_latency = PillEntry(r2, width=48, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_latency.set_text(t["target_latency_ms"])
        self.ent_latency.pack(side="right")

        r3 = tk.Frame(spec_in, bg=BG_CARD)
        r3.pack(fill="x", pady=2)
        tk.Label(r3, text="模式/域名", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 9)).pack(side="left")
        self.ent_custom_host = PillEntry(r3, width=96, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_custom_host.set_text(self.config.get("custom_host", ""))
        self.ent_custom_host.pack(side="right", padx=(4, 0))
        self.mode_pills = {}
        for m_key, m_label in [("custom", "域名"), ("public_ip", "公网"), ("lan", "局域网")]:
            btn = PillButton(
                r3, text=m_label, command=lambda k=m_key: self.set_network_mode(k),
                height=28, padx=7, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
            )
            btn.pack(side="right", padx=(3, 0))
            self.mode_pills[m_key] = btn
        self._refresh_mode_pills()

        # 第二行：4 个弹性协议卡片（横向拉窄时同步收缩，端口不被挤出）
        proto_grid = tk.Frame(root_wrap, bg=BG_ROOT)
        proto_grid.pack(fill="x", pady=(0, 8))

        p = self.config["protocols"]
        self.var_rtmp = tk.BooleanVar(value=p["rtmp_enabled"])
        self.var_srt = tk.BooleanVar(value=p["srt_enabled"])
        self.var_rtsp = tk.BooleanVar(value=p["rtsp_enabled"])
        self.var_webrtc = tk.BooleanVar(value=p["webrtc_enabled"])

        proto_items = [
            ("RTMP", self.var_rtmp, p["rtmp_port"]),
            ("SRT", self.var_srt, p["srt_port"]),
            ("RTSP", self.var_rtsp, p["rtsp_port"]),
            ("WebRTC", self.var_webrtc, p["webrtc_port"]),
        ]
        self.port_widgets = {}
        for idx, (name, var, port) in enumerate(proto_items):
            card = LightCard(proto_grid, radius=16)
            card.pack(side="left", fill="both", expand=True, padx=(0 if idx == 0 else 4, 0 if idx == 3 else 4))
            card.config(height=80)

            cin = card.inner
            top_p = tk.Frame(cin, bg=BG_CARD)
            top_p.pack(fill="x")
            tk.Label(top_p, text=name, bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 9, "bold")).pack(side="left")
            sw = PillToggle(top_p, var, command=lambda: self.save_config(silent=True), width=42, height=22, parent_bg=BG_CARD)
            sw.pack(side="right")

            bot_p = tk.Frame(cin, bg=BG_CARD)
            bot_p.pack(fill="x", pady=(6, 0))
            tk.Label(bot_p, text="端口", bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 8)).pack(side="left")
            pe = PillEntry(bot_p, width=56, height=24, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
            pe.set_text(port)
            pe.pack(side="right", fill="x", expand=True, padx=(6, 0))
            self.port_widgets[name] = pe

        self.ent_rtmp_port = self.port_widgets["RTMP"]
        self.ent_srt_port = self.port_widgets["SRT"]
        self.ent_rtsp_port = self.port_widgets["RTSP"]
        self.ent_webrtc_port = self.port_widgets["WebRTC"]

        # 第三行：多路流 + 推流密钥开关/输入框 + 推/拉流地址
        stream_card = LightCard(root_wrap, radius=18)
        stream_card.pack(fill="x", pady=(0, 8))

        sin = stream_card.inner
        bar_top = tk.Frame(sin, bg=BG_CARD)
        bar_top.pack(fill="x", pady=(0, 6))

        tk.Label(bar_top, text="多路流", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 10, "bold")).pack(side="left", padx=(0, 8))
        self.pill_bar_holder = tk.Frame(bar_top, bg=BG_CARD)
        self.pill_bar_holder.pack(side="left", fill="x", expand=True)

        PillButton(
            bar_top, text="↻ 刷新", command=self.refresh_urls,
            bg_color=ACCENT_BLUE, hover_color=ACCENT_BLUE_HOVER, fg_color="#FFFFFF",
            height=28, padx=10, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
        ).pack(side="right")

        PillButton(
            bar_top, text="- 删除", command=self.remove_current_stream,
            bg_color=BG_PILL, hover_color=RED_BG, fg_color=TEXT_MUTED, border_color=BORDER_CARD,
            height=28, padx=9, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
        ).pack(side="right", padx=(0, 4))

        PillButton(
            bar_top, text="+ 新增流", command=self.add_stream_dialog,
            bg_color=BG_PILL, hover_color=BG_PILL_HOVER, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
            height=28, padx=9, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
        ).pack(side="right", padx=(0, 4))

        # 启用密钥推流开关行
        key_ctrl_row = tk.Frame(sin, bg=BG_CARD)
        key_ctrl_row.pack(fill="x", pady=(0, 4))
        self.var_key_enabled = tk.BooleanVar(value=self.config.get("stream_key_enabled", False))
        PillToggle(
            key_ctrl_row, self.var_key_enabled,
            command=lambda: self._on_key_toggle_changed(initial=False),
            width=44, height=24, parent_bg=BG_CARD
        ).pack(side="left")
        tk.Label(
            key_ctrl_row, text="启用密钥推流",
            bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 9, "bold")
        ).pack(side="left", padx=(8, 0))
        tk.Label(
            key_ctrl_row, text="（推流地址不变，拉流地址自动追加 /推流密钥）",
            bg=BG_CARD, fg=TEXT_MUTED, font=("Microsoft YaHei", 8)
        ).pack(side="left", padx=(6, 0))

        # 推流密钥输入框行（仅勾选“启用密钥推流”时显示）
        self.key_input_row = tk.Frame(sin, bg=BG_CARD)
        tk.Label(
            self.key_input_row, text="推流密钥",
            bg=BG_CARD, fg=ACCENT_BLUE, font=("Microsoft YaHei", 9, "bold"), width=14, anchor="w"
        ).pack(side="left")
        self.ent_stream_key = PillEntry(self.key_input_row, width=320, height=28, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
        self.ent_stream_key.set_text(self.config.get("stream_key", ""))
        self.ent_stream_key.pack(side="left", fill="x", expand=True, padx=(6, 6))
        self.ent_stream_key.entry.bind("<KeyRelease>", lambda _e: self._on_key_typing())
        PillButton(
            self.key_input_row, text="应用密钥", command=self.apply_stream_key,
            bg_color=ACCENT_BLUE, hover_color=ACCENT_BLUE_HOVER, fg_color="#FFFFFF",
            height=28, padx=12, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
        ).pack(side="right")

        url_defs = [
            ("push_rtmp", "推流 · RTMP", ACCENT_BLUE),
            ("push_srt", "推流 · SRT", ACCENT_BLUE),
            ("push_rtsp", "推流 · RTSP", ACCENT_BLUE),
            ("pull_srt", "拉流 · SRT", GREEN_FG),
            ("pull_rtsp", "拉流 · RTSP", GREEN_FG),
            ("pull_rtmp", "拉流 · RTMP", GREEN_FG),
        ]
        self.url_entries = {}
        for key, label_txt, dot_col in url_defs:
            row = tk.Frame(sin, bg=BG_CARD)
            row.pack(fill="x", pady=2)

            lbl_tag = tk.Label(
                row, text=f"● {label_txt}", bg=BG_PILL, fg=dot_col,
                font=("Microsoft YaHei", 8, "bold"), width=14, anchor="w", padx=6, pady=4
            )
            lbl_tag.pack(side="left")

            pe = PillEntry(row, width=260, height=28, readonly=True, bg_pill=BG_PILL, parent_bg=BG_CARD, font=("Consolas", 9))
            pe.pack(side="left", fill="x", expand=True, padx=(6, 6))
            self.url_entries[key] = pe

            PillButton(
                row, text="复制", command=lambda k=key: self.copy_url(k),
                bg_color=BG_PILL, hover_color=ACCENT_BLUE, fg_color=TEXT_PRIMARY, border_color=BORDER_CARD,
                height=28, padx=12, font=("Microsoft YaHei", 8, "bold"), parent_bg=BG_CARD
            ).pack(side="right")

        # 动态调整 stream_card 高度以容纳密钥行
        self.stream_card = stream_card
        self.stream_card.config(height=275)

        # 第四行：运行日志卡片（随窗口上下拉动自动伸缩）
        log_card = LightCard(root_wrap, radius=18)
        log_card.pack(fill="both", expand=True)

        lin = log_card.inner
        tk.Label(lin, text="实时引擎日志", bg=BG_CARD, fg=TEXT_PRIMARY, font=("Microsoft YaHei", 10, "bold")).pack(anchor="w", pady=(0, 4))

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

    def _on_key_toggle_changed(self, initial=False):
        enabled = self.var_key_enabled.get()
        if enabled:
            self.key_input_row.pack(fill="x", pady=(2, 4))
            self.stream_card.config(height=312)
        else:
            self.key_input_row.pack_forget()
            self.stream_card.config(height=275)
        if not initial:
            self.config["stream_key_enabled"] = enabled
            self.refresh_urls(silent=True)

    def _on_key_typing(self):
        self.config["stream_key"] = self.ent_stream_key.get().strip()
        self.refresh_urls(silent=True)

    def apply_stream_key(self):
        self.config["stream_key_enabled"] = self.var_key_enabled.get()
        self.config["stream_key"] = self.ent_stream_key.get().strip()
        self.refresh_urls(silent=False)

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
        self.save_config(silent=True)
        self.refresh_urls(silent=False)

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
            self.save_config(silent=True)
            self.refresh_urls(silent=False)
            self.log(f"[公网] 已获取公网 IP: {ip}")
        else:
            self.log("[公网] 未能自动获取公网 IP，可手动填写或使用域名/映射地址。")

    def _draw_status_badge(self, running: bool):
        self.status_badge.delete("txt")
        bg = GREEN_BG if running else RED_BG
        fg = GREEN_FG if running else RED_FG
        txt = "运行中" if running else "已停止"
        draw_shape(self.status_badge, 78, 24, 12, fill=bg, parent_bg=BG_CARD, tag="bg")
        self.status_badge.create_oval(10, 9, 16, 15, fill=fg, outline=fg, tags="txt")
        self.status_badge.create_text(47, 12, text=txt, fill=fg, font=("Microsoft YaHei", 8, "bold"), tags="txt")

    def _draw_power_button(self, running: bool):
        self.power_btn.delete("icon")
        bg = ACCENT_BLUE if running else "#E2E8F0"
        icon_col = "#FFFFFF" if running else TEXT_PRIMARY
        draw_shape(self.power_btn, 66, 66, 33, fill=bg, parent_bg=BG_CARD, tag="bg")
        if running:
            self.power_btn.create_rectangle(26, 23, 31, 43, fill=icon_col, outline="", tags="icon")
            self.power_btn.create_rectangle(35, 23, 40, 43, fill=icon_col, outline="", tags="icon")
        else:
            self.power_btn.create_polygon(28, 22, 28, 44, 46, 33, fill=icon_col, outline="", tags="icon")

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
                height=28,
                padx=10,
                font=("Consolas", 8, "bold"),
                parent_bg=BG_CARD
            ).pack(side="left", padx=(0, 4))

    def select_stream_path(self, path):
        self.config["active_stream_path"] = path
        self.rebuild_stream_pills()
        self.refresh_urls(silent=False)

    def add_stream_dialog(self):
        new_path = simpledialog.askstring("新增流通道", "请输入新的流路径（例如 live/cam4）：", parent=self.root)
        if not new_path:
            return
        clean = new_path.strip().lstrip("/")
        if not clean:
            return
        paths = self.config.get("stream_paths", [])
        if clean not in paths:
            paths.append(clean)
        self.config["stream_paths"] = paths
        self.config["active_stream_path"] = clean
        self.save_config(silent=True)
        self.rebuild_stream_pills()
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
        self.refresh_urls(silent=False)

    def refresh_urls(self, silent=False):
        active_path = self.config.get("active_stream_path", "live/stream1").lstrip("/")
        host = self._get_target_host()
        self.lbl_host_big.config(text=host)

        rtmp_p = self.ent_rtmp_port.get().strip()
        srt_p = self.ent_srt_port.get().strip()
        rtsp_p = self.ent_rtsp_port.get().strip()
        try:
            srt_lat = int(self.ent_latency.get().strip()) * 500
        except ValueError:
            srt_lat = 75000

        key_enabled = self.var_key_enabled.get() if hasattr(self, "var_key_enabled") else self.config.get("stream_key_enabled", False)
        stream_key = (self.ent_stream_key.get().strip() if hasattr(self, "ent_stream_key") else self.config.get("stream_key", "")).strip("/")
        key_suffix = f"/{stream_key}" if (key_enabled and stream_key) else ""

        urls = {
            "push_rtmp": f"rtmp://{host}:{rtmp_p}/{active_path}",
            "push_srt": f"srt://{host}:{srt_p}?streamid=publish:{active_path}&latency={srt_lat}",
            "push_rtsp": f"rtsp://{host}:{rtsp_p}/{active_path}",
            "pull_srt": f"srt://{host}:{srt_p}?streamid=read:{active_path}{key_suffix}&latency={srt_lat}",
            "pull_rtsp": f"rtsp://{host}:{rtsp_p}/{active_path}{key_suffix}",
            "pull_rtmp": f"rtmp://{host}:{rtmp_p}/{active_path}{key_suffix}",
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
            self.start_ts = time.time()
            self._draw_status_badge(True)
            self._draw_power_button(True)
            self.log(f"[启动] 流媒体引擎已就绪，本机监听 IP: {self.local_ip}")
            threading.Thread(target=self._read_output, daemon=True).start()
        except Exception as e:
            messagebox.showerror("启动失败", str(e))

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
        self._draw_power_button(False)
        self.log("[停止] 流媒体引擎已停止。")

    def stop_server(self):
        if self.process and self.process.poll() is None:
            self.process.terminate()
            self.process = None

    def on_closing(self):
        self.stop_server()
        self.root.destroy()


if __name__ == "__main__":
    root = tk.Tk()
    app = WhiteCapsuleStreamGUI(root)
    root.mainloop()