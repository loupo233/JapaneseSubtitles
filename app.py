import datetime
import ctypes
import json
import logging
import os
import queue
import re
import sys
import threading
import time
import tkinter as tk
from tkinter import ttk, messagebox

def load_config():
    base = os.path.dirname(sys.executable if getattr(sys, "frozen", False) else os.path.abspath(__file__))
    defaults = {"windowTitle": "日中实时字幕", "windowWidth": 780, "windowHeight": 510,
                "fontSize": 10, "japaneseFontSize": 13, "translationFontSize": 17,
                "alwaysOnTop": True}
    try:
        with open(os.path.join(base, "config.json"), encoding="utf-8-sig") as f:
            data = json.load(f)
        for key, default in defaults.items():
            value = data.get(key, default)
            if type(value) is type(default):
                defaults[key] = value
    except (OSError, ValueError, AttributeError):
        logging.warning("Cannot read config.json; using defaults")
    return defaults

def enable_dpi():
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)
        except (AttributeError, OSError):
            pass

def configure_fonts(root, config):
    from tkinter import font
    dpi = 96
    if sys.platform == "win32":
        try:
            get_dpi = ctypes.windll.user32.GetDpiForWindow
            get_dpi.argtypes = [ctypes.c_void_p]
            dpi = get_dpi(root.winfo_id()) or 96
        except AttributeError:
            dpi = round(root.winfo_fpixels("1i"))
    root.tk.call("tk", "scaling", dpi / 72)
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        font.nametofont(name).configure(family="Microsoft YaHei UI", size=max(8, min(32, config["fontSize"])))
    style = ttk.Style(root)
    style.configure(".", font=("Microsoft YaHei UI", max(8, min(32, config["fontSize"]))))
    ja_size = max(8, min(48, config["japaneseFontSize"]))
    style.configure("Treeview", font=("Yu Gothic UI", ja_size), rowheight=round(max(30, ja_size * 2.1) * dpi / 96))
    style.configure("Treeview.Heading", font=("Microsoft YaHei UI", 10))
    return dpi / 96

os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")

# Windowed builds have no console streams. Keep diagnostics in a local file.
if getattr(sys, "frozen", False) and sys.stderr is None:
    log_dir = os.path.join(os.environ.get("LOCALAPPDATA", os.getcwd()), "JapaneseSubtitles", "logs")
    os.makedirs(log_dir, exist_ok=True)
    log_path = os.path.join(log_dir, "app.log")
    stream = open(log_path, "a", encoding="utf-8", buffering=1)
    sys.stdout = stream
    sys.stderr = stream
else:
    log_path = ""

logging.basicConfig(level=logging.WARNING, format="%(asctime)s %(levelname)s %(message)s")
logging.captureWarnings(True)

import numpy as np
import requests
import soundcard as sc
from scipy.signal import resample_poly
from faster_whisper import WhisperModel


def sentence_parts(segments, start_time):
    """Keep each recognized sentence; timestamps use the segment's start."""
    for segment in segments:
        stamp = datetime.datetime.fromtimestamp(start_time + segment.start)
        for part in re.findall(r"[^。！？!?\n]+[。！？!?]*|[。！？!?]+", segment.text):
            if part.strip():
                yield stamp.strftime("%H:%M:%S"), part.strip()


def translate(text, provider, proxy, key, region, tier):
    proxies = {"http": proxy, "https": proxy} if proxy else None
    options = {"proxies": proxies, "timeout": 15}
    if provider == "Google":
        response = requests.get(
            "https://translate.googleapis.com/translate_a/single",
            params={"client": "gtx", "sl": "ja", "tl": "zh-CN", "dt": "t", "q": text},
            **options,
        )
        response.raise_for_status()
        return "".join(item[0] or "" for item in response.json()[0] if item)
    if not key:
        raise ValueError("请在翻译设置中填写 API 密钥")
    if provider == "DeepL":
        host = "api-free.deepl.com" if tier == "Free" else "api.deepl.com"
        response = requests.post(
            f"https://{host}/v2/translate",
            headers={"Authorization": "DeepL-Auth-Key " + key},
            json={"text": [text], "source_lang": "JA", "target_lang": "ZH"},
            **options,
        )
        response.raise_for_status()
        return response.json()["translations"][0]["text"]
    headers = {"Ocp-Apim-Subscription-Key": key, "Content-Type": "application/json"}
    if region:
        headers["Ocp-Apim-Subscription-Region"] = region
    response = requests.post(
        "https://api.cognitive.microsofttranslator.com/translate",
        params={"api-version": "3.0", "from": "ja", "to": "zh-Hans"},
        headers=headers, json=[{"Text": text}], **options,
    )
    response.raise_for_status()
    return response.json()[0]["translations"][0]["text"]


class SubtitleApp:
    def __init__(self, root):
        self.root = root
        icon = os.path.join(getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__))), "icon.ico")
        if os.path.isfile(icon):
            try:
                root.iconbitmap(default=icon)
            except tk.TclError:
                logging.warning("Unable to set window icon")
        config = load_config()
        root.title(config["windowTitle"])
        scale = configure_fonts(root, config)
        width = max(540, min(3000, config["windowWidth"]))
        height = max(360, min(2000, config["windowHeight"]))
        root.geometry(f"{round(width * scale)}x{round(height * scale)}")
        root.minsize(round(540 * scale), round(360 * scale))
        self.events = queue.Queue()
        self.jobs = queue.Queue(maxsize=1)
        self.stop_event = threading.Event()
        self.running = False
        self.follow = True
        self.request_id = 0
        self.latest = None
        self.sentences = {}
        self.settings = {"provider": "Google", "proxy": "", "key": "", "region": "", "tier": "Free"}
        self.topmost = tk.BooleanVar(value=config["alwaysOnTop"])
        self.online = tk.BooleanVar(value=False)
        self.device = tk.StringVar(value="CPU")
        self.model = tk.StringVar(value="small")
        self.status = tk.StringVar(value="准备就绪")
        self.mode = tk.StringVar(value="跟随最新一句")
        root.attributes("-topmost", self.topmost.get())
        controls = ttk.Frame(root, padding=8)
        controls.pack(fill="x")
        ttk.Label(controls, text="运算").pack(side="left")
        ttk.Combobox(controls, textvariable=self.device, values=["CPU", "NVIDIA CUDA"], state="readonly", width=14).pack(side="left", padx=4)
        ttk.Label(controls, text="模型").pack(side="left")
        ttk.Combobox(controls, textvariable=self.model, values=["base", "small", "medium", "large-v3"], state="readonly", width=10).pack(side="left", padx=4)
        self.start_button = ttk.Button(controls, text="开始", command=self.toggle)
        self.start_button.pack(side="left", padx=6)
        ttk.Checkbutton(controls, text="置顶", variable=self.topmost, command=lambda: root.attributes("-topmost", self.topmost.get())).pack(side="left")
        bar = ttk.Frame(root, padding=(8, 0))
        bar.pack(fill="x")
        ttk.Checkbutton(bar, text="允许联网翻译", variable=self.online, command=self.online_changed).pack(side="left")
        ttk.Button(bar, text="翻译设置", command=self.settings_dialog).pack(side="left", padx=6)
        if log_path:
            ttk.Button(bar, text="查看日志", command=self.open_log).pack(side="left")
        ttk.Button(bar, text="跟随最新", command=self.follow_latest).pack(side="right")
        ttk.Label(bar, textvariable=self.mode).pack(side="right", padx=8)
        ttk.Label(root, text="日语 · 点击句子翻译", padding=(10, 8)).pack(anchor="w")
        frame = ttk.Frame(root)
        frame.pack(fill="both", expand=True, padx=10)
        self.tree = ttk.Treeview(frame, columns=("sentence", "time"), show="headings", selectmode="browse")
        self.tree.heading("sentence", text="日语")
        self.tree.heading("time", text="时间")
        self.tree.column("sentence", width=600, minwidth=140, stretch=True)
        self.tree.column("time", width=82, minwidth=82, stretch=False, anchor="center")
        scroll = ttk.Scrollbar(frame, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.tree.pack(fill="both", expand=True)
        self.tree.bind("<ButtonRelease-1>", self.clicked)
        self.tree.bind("<KeyRelease>", self.key_selected)
        ttk.Label(root, text="中文", padding=(10, 8)).pack(anchor="w")
        self.zh = tk.Text(root, height=3, wrap="word", font=("Microsoft YaHei UI", max(8, min(48, config["translationFontSize"]))), bg="#20242c", fg="#b6e3ff", padx=10, pady=8)
        self.zh.pack(fill="x", padx=10)
        ttk.Label(root, textvariable=self.status, wraplength=720, padding=8).pack(fill="x")
        root.protocol("WM_DELETE_WINDOW", self.close)
        threading.Thread(target=self.translation_worker, daemon=True).start()
        root.after(100, self.poll)

    def set_zh(self, text):
        self.zh.delete("1.0", "end")
        self.zh.insert("end", text)

    def open_log(self):
        try:
            os.startfile(log_path)
        except OSError as exc:
            messagebox.showerror("日志", str(exc), parent=self.root)

    def settings_dialog(self):
        win = tk.Toplevel(self.root)
        win.title("翻译设置")
        win.transient(self.root)
        win.attributes("-topmost", True)
        win.grab_set()
        frame = ttk.Frame(win, padding=14)
        frame.pack(fill="both", expand=True)
        values = {k: tk.StringVar(value=v) for k, v in self.settings.items()}
        fields = [
            ("服务", "provider", ["Google", "DeepL", "Microsoft Azure"]),
            ("代理地址（可留空）", "proxy", None),
            ("API 密钥（Google 无需）", "key", None),
            ("Azure 区域（按需填写）", "region", None),
            ("DeepL 套餐", "tier", ["Free", "Pro"]),
        ]
        for row, (label, name, choices) in enumerate(fields):
            ttk.Label(frame, text=label).grid(row=row, column=0, sticky="w", pady=5)
            widget = (ttk.Combobox(frame, textvariable=values[name], values=choices, state="readonly", width=27)
                      if choices else ttk.Entry(frame, textvariable=values[name], width=30, show="*" if name == "key" else ""))
            widget.grid(row=row, column=1, sticky="ew", padx=8)
        ttk.Label(frame, text="代理示例 http://127.0.0.1:7890\n密钥仅在本次运行中保留。").grid(row=5, columnspan=2, sticky="w", pady=8)
        def save():
            proxy = values["proxy"].get().strip()
            if proxy and not proxy.startswith(("http://", "https://")):
                messagebox.showerror("代理地址", "请填写 HTTP 代理地址，例如 http://127.0.0.1:7890", parent=win)
                return
            self.settings = {k: v.get().strip() for k, v in values.items()}
            self.request_id += 1
            self.set_zh("设置已更新，请选择一句或跟随最新。")
            win.destroy()
            if self.latest:
                self.request_translation(self.latest if self.follow else self.tree.selection()[0] if self.tree.selection() else self.latest)
        ttk.Button(frame, text="保存", command=save).grid(row=6, columnspan=2, sticky="e")

    def online_changed(self):
        self.request_id += 1
        if self.online.get():
            selected = self.tree.selection()
            if self.follow and self.latest:
                self.request_translation(self.latest)
            elif selected:
                self.request_translation(selected[0])
        else:
            self.set_zh("联网翻译已关闭")

    def clicked(self, event):
        item = self.tree.identify_row(event.y)
        if item:
            self.select_sentence(item)

    def key_selected(self, event):
        if event.keysym in ("Up", "Down", "Home", "End", "Return", "space"):
            selected = self.tree.selection()
            if selected:
                self.select_sentence(selected[0])

    def select_sentence(self, item):
        self.follow = False
        self.mode.set("查看历史句子")
        self.tree.selection_set(item)
        self.request_translation(item)

    def follow_latest(self):
        self.follow = True
        self.mode.set("跟随最新一句")
        if self.latest:
            self.tree.selection_set(self.latest)
            self.tree.see(self.latest)
            self.request_translation(self.latest)

    def add_sentence(self, stamp, text):
        item = self.tree.insert("", "end", values=(text, stamp))
        self.sentences[item] = text
        self.latest = item
        if self.follow:
            self.tree.selection_set(item)
            self.tree.see(item)
            self.request_translation(item)

    def request_translation(self, item):
        self.request_id += 1
        if item not in self.sentences:
            return
        if not self.online.get():
            self.set_zh("请勾选允许联网翻译")
            return
        self.set_zh("翻译中…")
        job = (self.request_id, self.sentences[item], self.settings.copy())
        try:
            self.jobs.put_nowait(job)
        except queue.Full:
            try:
                self.jobs.get_nowait()
            except queue.Empty:
                pass
            try:
                self.jobs.put_nowait(job)
            except queue.Full:
                pass

    def translation_worker(self):
        while True:
            ident, text, settings = self.jobs.get()
            try:
                result = translate(text, **settings)
            except Exception as exc:
                result = "翻译失败，请检查网络、代理或 API 设置。\n" + str(exc)
            self.events.put(("translation", (ident, result)))

    def toggle(self):
        if self.running:
            self.stop_event.set()
            self.start_button.configure(state="disabled")
            self.status.set("正在停止…")
            return
        self.stop_event.clear()
        self.running = True
        self.start_button.configure(text="停止")
        threading.Thread(target=self.run, args=(self.device.get(), self.model.get()), daemon=True).start()

    def capture(self, chunks, stop):
        try:
            speaker = sc.default_speaker()
            mic = sc.get_microphone(id=speaker.id, include_loopback=True)
            self.events.put(("status", "正在捕获：" + speaker.name))
            with mic.recorder(samplerate=48000, blocksize=1024) as recorder:
                while not stop.is_set():
                    audio = recorder.record(numframes=48000 * 4)
                    start = time.time() - len(audio) / 48000
                    mono = np.asarray(audio, dtype=np.float32).mean(axis=1)
                    mono = resample_poly(mono, 1, 3).astype(np.float32)
                    if np.max(np.abs(mono)) < 0.004:
                        continue
                    try:
                        chunks.put_nowait((start, mono))
                    except queue.Full:
                        try:
                            chunks.get_nowait()
                        except queue.Empty:
                            pass
                        chunks.put_nowait((start, mono))
        except Exception as exc:
            logging.exception("Audio capture failed")
            self.events.put(("status", "音频捕获失败：" + str(exc)))
            stop.set()

    def run(self, device, model):
        stop = self.stop_event
        try:
            self.events.put(("status", "正在加载模型，首次使用需下载…"))
            gpu = device == "NVIDIA CUDA"
            recognizer = WhisperModel(model, device="cuda" if gpu else "cpu", compute_type="float16" if gpu else "int8")
            chunks = queue.Queue(maxsize=3)
            capture = threading.Thread(target=self.capture, args=(chunks, stop), daemon=True)
            if stop.is_set():
                return
            capture.start()
            try:
                while not stop.is_set():
                    try:
                        start, audio = chunks.get(timeout=0.3)
                    except queue.Empty:
                        continue
                    segments, _ = recognizer.transcribe(audio, language="ja", task="transcribe", vad_filter=True, beam_size=3, condition_on_previous_text=False)
                    for stamp, sentence in sentence_parts(segments, start):
                        if not stop.is_set():
                            self.events.put(("sentence", (stamp, sentence)))
            finally:
                stop.set()
                capture.join(timeout=6)
        except Exception as exc:
            logging.exception("Recognition failed")
            self.events.put(("status", "运行失败：" + str(exc) + "。CUDA 出错时可切换 CPU。"))
        finally:
            self.events.put(("done", "已停止"))

    def poll(self):
        try:
            while True:
                kind, value = self.events.get_nowait()
                if kind == "status":
                    self.status.set(value)
                elif kind == "sentence":
                    self.add_sentence(*value)
                elif kind == "translation":
                    ident, result = value
                    if ident == self.request_id and self.online.get():
                        self.set_zh(result)
                elif kind == "done":
                    self.running = False
                    self.start_button.configure(text="开始", state="normal")
                    if not self.status.get().startswith(("运行失败", "音频捕获失败")):
                        self.status.set(value)
        except queue.Empty:
            pass
        self.root.after(100, self.poll)

    def close(self):
        self.stop_event.set()
        self.root.destroy()


if __name__ == "__main__":
    enable_dpi()
    root = tk.Tk()
    SubtitleApp(root)
    root.mainloop()
