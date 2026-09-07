"""Dedicated Joy-Con playback interface for Controller Music."""

from __future__ import annotations

import threading
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

from music_engine import build_timeline, get_required_device_names, load_song, play_song


class JoyConPlayerApp:
    def __init__(self, root: tk.Tk, song_path: str | None = None):
        self.root = root
        self.root.title("Controller Music — Joy-Con Player")
        self.root.geometry("760x520")
        self.root.minsize(620, 440)
        self.song = None
        self.song_path: Path | None = None
        self.devices = {}
        self.stop_event = threading.Event()
        self.playing = False
        self._last_progress = -1.0
        self._build_ui()
        self.refresh_devices()
        if song_path:
            self.load_song_file(Path(song_path))

    def _build_ui(self):
        style = ttk.Style()
        style.configure("Hero.TLabel", font=("Segoe UI", 22, "bold"))
        style.configure("Play.TButton", font=("Segoe UI", 13, "bold"), padding=(22, 12))
        header = ttk.Frame(self.root, padding=18)
        header.pack(fill="x")
        ttk.Label(header, text="JOY-CON PLAYER", style="Hero.TLabel").pack(side="left")
        ttk.Button(header, text="曲を開く", command=self.open_song).pack(side="right")

        card = ttk.LabelFrame(self.root, text=" SONG ", padding=18)
        card.pack(fill="x", padx=18, pady=(0, 12))
        self.title_label = ttk.Label(card, text="曲を選択してください", font=("Segoe UI", 17, "bold"))
        self.title_label.pack(anchor="w")
        self.meta_label = ttk.Label(card, text="JSON / ZIPから展開した曲フォルダーに対応")
        self.meta_label.pack(anchor="w", pady=(6, 0))
        self.track_label = ttk.Label(card, text="", foreground="#666")
        self.track_label.pack(anchor="w", pady=(4, 0))

        device_card = ttk.LabelFrame(self.root, text=" CONTROLLERS ", padding=14)
        device_card.pack(fill="both", expand=True, padx=18, pady=(0, 12))
        top = ttk.Frame(device_card)
        top.pack(fill="x")
        ttk.Label(top, text="接続中のJoy-Con / Pro Controller").pack(side="left")
        ttk.Button(top, text="再スキャン", command=self.refresh_devices).pack(side="right")
        self.device_list = tk.Listbox(device_card, height=6, bg="#171a21", fg="#e8eaf0",
                                      selectbackground="#5d54c7", relief="flat", highlightthickness=0)
        self.device_list.pack(fill="both", expand=True, pady=(10, 0))

        transport = ttk.Frame(self.root, padding=(18, 0, 18, 18))
        transport.pack(fill="x")
        self.progress = ttk.Progressbar(transport, maximum=100)
        self.progress.pack(fill="x", pady=(0, 10))
        self.play_button = ttk.Button(transport, text="▶  Joy-Conで再生", style="Play.TButton", command=self.start_playback)
        self.play_button.pack(side="left")
        ttk.Button(transport, text="■  停止", style="Play.TButton", command=self.stop_playback).pack(side="left", padx=8)
        self.status_label = ttk.Label(transport, text="待機中")
        self.status_label.pack(side="right")

        self.root.protocol("WM_DELETE_WINDOW", self.close)

    def open_song(self):
        path = filedialog.askopenfilename(filetypes=[("Controller Music", "*.json"), ("All files", "*.*")])
        if path:
            self.load_song_file(Path(path))

    def load_song_file(self, path: Path):
        try:
            song = load_song(path)
            _timelines, duration = build_timeline(song)
            required = get_required_device_names(song)
            self.song, self.song_path = song, path
            self.title_label.config(text=song.get("title") or path.stem)
            self.meta_label.config(text=f"BPM {song.get('bpm', 'tempo map')}   •   {duration:.1f} 秒   •   {len(song['tracks'])} tracks")
            self.track_label.config(text="必要なコントローラー: " + ", ".join(required))
            self.status_label.config(text="再生準備完了")
            self.progress["value"] = 0
        except Exception as exc:
            messagebox.showerror("曲を開けません", str(exc), parent=self.root)

    def refresh_devices(self):
        self.device_list.delete(0, "end")
        try:
            from joycon_device import discover_devices
            found = discover_devices()
            if not found:
                self.device_list.insert("end", "Joy-Conが見つかりません")
            for item in found:
                info = item["info"]
                product = info.get("product_string") or "Nintendo Controller"
                self.device_list.insert("end", f"●  {item['logical_name']}   {product}")
            self.status_label.config(text=f"{len(found)}台を認識")
        except Exception as exc:
            self.device_list.insert("end", "デバイスを確認できません")
            self.status_label.config(text=str(exc))

    def start_playback(self):
        if self.playing or self.song is None:
            if self.song is None:
                messagebox.showinfo("曲を選択", "先に曲JSONを開いてください。", parent=self.root)
            return
        self.stop_event.clear()
        self._last_progress = -1.0
        self.playing = True
        self.play_button.state(["disabled"])
        self.status_label.config(text="接続中…")
        threading.Thread(target=self._play_worker, daemon=True).start()

    def _play_worker(self):
        devices = {}
        try:
            from joycon_device import open_devices
            required = get_required_device_names(self.song)
            devices = open_devices(required)
            self.devices = devices
            self.root.after(0, lambda: self.status_label.config(text="再生中"))
            play_song(self.song, devices, stop_event=self.stop_event, progress_callback=self._progress)
        except Exception as exc:
            self.root.after(0, lambda error=str(exc): messagebox.showerror("再生エラー", error, parent=self.root))
        finally:
            for device in devices.values():
                try: device.close()
                except Exception: pass
            self.devices = {}
            self.root.after(0, self._playback_finished)

    def _progress(self, current, total):
        if current and current < total and current - self._last_progress < 0.1:
            return
        self._last_progress = current
        percent = current / total * 100 if total else 0
        self.root.after(0, lambda: self.progress.configure(value=percent))

    def _playback_finished(self):
        self.playing = False
        self.play_button.state(["!disabled"])
        self.status_label.config(text="停止" if self.stop_event.is_set() else "再生完了")

    def stop_playback(self):
        self.stop_event.set()
        self.status_label.config(text="停止中…")

    def close(self):
        self.stop_playback()
        self.root.destroy()


def main(song_path=None):
    root = tk.Tk()
    JoyConPlayerApp(root, song_path)
    root.mainloop()


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Joy-Con playback interface")
    parser.add_argument("song", nargs="?")
    args = parser.parse_args()
    main(args.song)
