"""A small piano-roll editor for Controller Music song files.

Run with ``python piano_roll.py`` or ``python main.py --editor``.
The model is intentionally independent from Tk so conversion can be tested.
"""

from __future__ import annotations

import json
import threading
import time
import tkinter as tk
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk

from music_engine import PERCUSSION_SYMBOLS, get_track_notes, note_to_hz


PITCHES = [f"{name}{octave}" for octave in range(0, 7)
           for name in ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")]
PITCHES.reverse()
PERCUSSION_LABELS = {
    "K": "K  Kick",
    "S": "S  Snare",
    "H": "H  Hi-hat",
    "T": "T  Tom",
}
ROLL_ROWS = list(PERCUSSION_LABELS) + PITCHES


def percussion_preview_pattern(symbol: str) -> list[tuple[int, float]]:
    """Return simple (frequency, duration ratio) steps for PC preview."""
    return {
        "K": [(180, 0.35), (90, 0.65)],
        "S": [(520, 0.25), (280, 0.25), (420, 0.50)],
        "H": [(1200, 0.25), (850, 0.25)],
        "T": [(330, 0.40), (180, 0.60)],
    }.get(symbol.upper(), [])


def tempo_map_to_steps(tempo_map: list[dict], default_bpm: float) -> list[dict]:
    """Convert engine beat positions to the editor's 64th-note grid."""
    changes = [{"step": max(0, int(round(float(item["at"]) * 16))),
                "bpm": max(1.0, float(item["bpm"]))} for item in tempo_map]
    if not any(item["step"] == 0 for item in changes):
        changes.append({"step": 0, "bpm": float(default_bpm)})
    return sorted(changes, key=lambda item: item["step"])


def tempo_steps_to_map(changes: list[dict]) -> list[dict]:
    """Convert editor tempo changes to music_engine tempo_map values."""
    unique = {max(0, int(item["step"])): max(1.0, float(item["bpm"])) for item in changes}
    return [{"at": step / 16, "bpm": bpm} for step, bpm in sorted(unique.items())]


@dataclass
class RollNote:
    pitch: str
    start: int
    length: int = 1


def notes_to_roll(notes: list[dict], scale: float = 1.0) -> list[RollNote]:
    """Convert the repository's monophonic note list to roll positions."""
    cursor = 0
    result = []
    for item in notes:
        length = max(1, int(round(float(item["length"]) * scale)))
        if str(item["note"]).upper() not in {"R", "REST"}:
            result.append(RollNote(str(item["note"]).upper(), cursor, length))
        cursor += length
    return result


def roll_to_notes(notes: list[RollNote], total_steps: int | None = None) -> list[dict]:
    """Convert a roll lane back to notes, inserting rests between notes."""
    ordered = sorted(notes, key=lambda n: (n.start, n.pitch))
    result: list[dict] = []
    cursor = 0
    for note in ordered:
        if note.start < cursor:  # Song format is monophonic per device.
            continue
        if note.start > cursor:
            result.append({"note": "R", "length": note.start - cursor})
        result.append({"note": note.pitch, "length": note.length})
        cursor = note.start + note.length
    if total_steps is not None and cursor < total_steps:
        result.append({"note": "R", "length": total_steps - cursor})
    return result


class PianoRollApp:
    # One horizontal cell is a 64th note. Four cells = 1/16 note.
    CELL_W, CELL_H, KEY_W = 12, 18, 64

    def __init__(self, root: tk.Tk, song_path: str | None = None):
        self.root = root
        self.root.title("Controller Music — Piano Roll")
        self.root.geometry("1180x760")
        self.root.minsize(780, 520)
        self.song_path: Path | None = None
        self.song = self.new_song()
        self.roll_tracks: list[list[RollNote]] = [[]]
        self.current_track = 0
        self.steps = 128
        self.note_length = tk.IntVar(value=4)
        self.snap = tk.IntVar(value=4)
        self.bpm_var = tk.IntVar(value=120)
        self.tempo_changes = [{"step": 0, "bpm": 120.0}]
        self.playing = False
        self.playhead = -1
        self._build_ui()
        if song_path:
            self.load(Path(song_path))
        else:
            self._refresh_all()

    @staticmethod
    def new_song():
        return {"title": "untitled", "bpm": 120, "division": 64,
                "default_amp": 0.18, "tracks": [
                    {"name": "Track 1", "device": "L1", "amp": 0.18, "notes": []}
                ]}

    def _build_ui(self):
        style = ttk.Style()
        style.configure("Transport.TButton", padding=(12, 7))
        top = ttk.Frame(self.root, padding=10)
        top.pack(fill="x")
        for text, command in (("新規", self.clear_song), ("開く", self.open_song), ("保存", self.save),
                              ("別名保存", self.save_as)):
            ttk.Button(top, text=text, command=command).pack(side="left", padx=2)
        ttk.Separator(top, orient="vertical").pack(side="left", fill="y", padx=10)
        self.play_btn = ttk.Button(top, text="▶ 再生", style="Transport.TButton", command=self.toggle_play)
        self.play_btn.pack(side="left", padx=2)
        ttk.Button(top, text="■ 停止", style="Transport.TButton", command=self.stop).pack(side="left")
        ttk.Label(top, text="  BPM").pack(side="left")
        ttk.Spinbox(top, from_=40, to=300, width=5, textvariable=self.bpm_var).pack(side="left", padx=4)
        ttk.Button(top, text="テンポ変更", command=self.edit_tempo_map).pack(side="left", padx=(2, 8))
        ttk.Label(top, text="長さ").pack(side="left", padx=(12, 2))
        for value, label in ((1, "1/64"), (2, "1/32"), (4, "1/16"), (8, "1/8"), (16, "1/4")):
            ttk.Radiobutton(top, text=label, value=value, variable=self.note_length).pack(side="left")
        ttk.Label(top, text="スナップ").pack(side="left", padx=(12, 2))
        snap_box = ttk.Combobox(top, width=5, state="readonly", values=("1/16", "1/32", "1/64"))
        snap_box.set("1/16")
        snap_box.pack(side="left")
        snap_box.bind("<<ComboboxSelected>>",
                      lambda _e: self.snap.set({"1/16": 4, "1/32": 2, "1/64": 1}[snap_box.get()]))

        body = ttk.Panedwindow(self.root, orient="horizontal")
        body.pack(fill="both", expand=True, padx=10, pady=(0, 10))
        side = ttk.Frame(body, padding=(0, 6, 8, 0), width=190)
        body.add(side, weight=0)
        ttk.Label(side, text="TRACKS", font=("Segoe UI", 10, "bold")).pack(anchor="w", pady=(0, 6))
        self.track_list = tk.Listbox(side, width=24, activestyle="none", exportselection=False,
                                     bg="#171a21", fg="#e7eaf0", selectbackground="#6c5ce7",
                                     relief="flat", highlightthickness=0)
        self.track_list.pack(fill="both", expand=True)
        self.track_list.bind("<<ListboxSelect>>", self.select_track)
        buttons = ttk.Frame(side)
        buttons.pack(fill="x", pady=6)
        ttk.Button(buttons, text="＋", width=4, command=self.add_track).pack(side="left")
        ttk.Button(buttons, text="名前", command=self.rename_track).pack(side="left", padx=3)
        ttk.Button(buttons, text="削除", command=self.delete_track).pack(side="left")
        ttk.Label(side, text="クリック: 配置 / 削除\n右クリック: 音符を削除",
                  foreground="#666").pack(anchor="w", pady=8)

        editor = ttk.Frame(body)
        body.add(editor, weight=1)
        self.canvas = tk.Canvas(editor, background="#101218", highlightthickness=0)
        xbar = ttk.Scrollbar(editor, orient="horizontal", command=self.canvas.xview)
        ybar = ttk.Scrollbar(editor, orient="vertical", command=self.canvas.yview)
        self.canvas.configure(xscrollcommand=xbar.set, yscrollcommand=ybar.set)
        self.canvas.grid(row=0, column=0, sticky="nsew")
        ybar.grid(row=0, column=1, sticky="ns")
        xbar.grid(row=1, column=0, sticky="ew")
        editor.rowconfigure(0, weight=1); editor.columnconfigure(0, weight=1)
        self.canvas.bind("<Button-1>", self.canvas_click)
        self.canvas.bind("<Button-3>", self.canvas_right_click)

        self.status = ttk.Label(self.root, text="", padding=(12, 4))
        self.status.pack(fill="x")

    def _refresh_all(self):
        self.bpm_var.set(int(self.song.get("bpm", 120)))
        self.track_list.delete(0, "end")
        for i, track in enumerate(self.song["tracks"]):
            self.track_list.insert("end", f"{i + 1:02}  {track.get('name', 'Track')}  ·  {track.get('device', '?')}")
        self.current_track = min(self.current_track, len(self.roll_tracks) - 1)
        self.track_list.selection_set(self.current_track)
        self.draw()
        self._set_status()

    def _set_status(self, extra=""):
        count = sum(len(t) for t in self.roll_tracks)
        path = self.song_path.name if self.song_path else "未保存"
        self.status.config(text=f"{path}   •   {len(self.roll_tracks)} tracks   •   {count} notes" + (f"   •   {extra}" if extra else ""))

    def draw(self):
        c = self.canvas; c.delete("all")
        width = self.KEY_W + self.steps * self.CELL_W
        height = len(ROLL_ROWS) * self.CELL_H
        black_names = {"C#", "D#", "F#", "G#", "A#"}
        for row, pitch in enumerate(ROLL_ROWS):
            y = row * self.CELL_H
            percussion = pitch in PERCUSSION_SYMBOLS
            black = not percussion and pitch[:-1] in black_names
            label = PERCUSSION_LABELS.get(pitch, pitch)
            c.create_rectangle(0, y, self.KEY_W, y + self.CELL_H,
                               fill="#453044" if percussion else ("#242832" if black else "#eceef2"),
                               outline="#343844")
            c.create_text(self.KEY_W - 6, y + self.CELL_H / 2, text=label, anchor="e",
                          fill="#ffd9e8" if percussion or black else "#222", font=("Segoe UI", 8))
            c.create_rectangle(self.KEY_W, y, width, y + self.CELL_H,
                               fill="#251b25" if percussion else ("#171a22" if black else "#1d2029"),
                               outline="#292d38")
        separator_y = len(PERCUSSION_LABELS) * self.CELL_H
        c.create_line(0, separator_y, width, separator_y, fill="#ff6b9d", width=2)
        for step in range(self.steps + 1):
            x = self.KEY_W + step * self.CELL_W
            if step % 16 == 0:
                color, line_width = "#6660d5", 2
            elif step % 4 == 0:
                color, line_width = "#444957", 1
            else:
                color, line_width = "#292d38", 1
            c.create_line(x, 0, x, height, fill=color, width=line_width)
            if step < self.steps and step % 16 == 0:
                c.create_text(x + 4, 7, text=str(step // 16 + 1), anchor="nw", fill="#aaa", font=("Segoe UI", 8))
        for change in self.tempo_changes:
            if change["step"] == 0:
                continue
            x = self.KEY_W + change["step"] * self.CELL_W
            c.create_polygon(x, 0, x + 8, 0, x, 8, fill="#ffb84d", outline="")
            c.create_line(x, 0, x, height, fill="#ffb84d", dash=(4, 3))
            c.create_text(x + 4, 10, text=f"{change['bpm']:g}", anchor="nw", fill="#ffcc7a",
                          font=("Segoe UI", 8, "bold"))
        if self.roll_tracks:
            for note in self.roll_tracks[self.current_track]:
                if note.pitch not in ROLL_ROWS: continue
                row = ROLL_ROWS.index(note.pitch)
                x1 = self.KEY_W + note.start * self.CELL_W + 2; y1 = row * self.CELL_H + 2
                x2 = self.KEY_W + (note.start + note.length) * self.CELL_W - 2; y2 = y1 + self.CELL_H - 4
                is_drum = note.pitch in PERCUSSION_SYMBOLS
                c.create_rectangle(x1, y1, x2, y2,
                                   fill="#ed4f83" if is_drum else "#7568ff",
                                   outline="#ffadc8" if is_drum else "#a9a1ff", width=1,
                                   tags=("note", f"n{note.start}:{note.pitch}"))
        if self.playhead >= 0:
            x = self.KEY_W + self.playhead * self.CELL_W
            c.create_line(x, 0, x, height, fill="#ff557a", width=2, tags="playhead")
        c.configure(scrollregion=(0, 0, width, height))

    def _cell(self, event):
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        return int((x - self.KEY_W) // self.CELL_W), int(y // self.CELL_H)

    def canvas_click(self, event):
        step, row = self._cell(event)
        if step < 0 or not 0 <= row < len(ROLL_ROWS): return
        step = (step // self.snap.get()) * self.snap.get()
        pitch = ROLL_ROWS[row]; lane = self.roll_tracks[self.current_track]
        hit = next((n for n in lane if n.pitch == pitch and n.start <= step < n.start + n.length), None)
        if hit: lane.remove(hit)
        else:
            length = min(self.note_length.get(), self.steps - step)
            lane[:] = [n for n in lane if n.start + n.length <= step or n.start >= step + length]
            lane.append(RollNote(pitch, step, length))
        self.draw(); self._set_status("変更あり")

    def canvas_right_click(self, event):
        step, row = self._cell(event)
        if not 0 <= row < len(ROLL_ROWS): return
        pitch = ROLL_ROWS[row]; lane = self.roll_tracks[self.current_track]
        lane[:] = [n for n in lane if not (n.pitch == pitch and n.start <= step < n.start + n.length)]
        self.draw(); self._set_status("変更あり")

    def select_track(self, _event=None):
        selection = self.track_list.curselection()
        if selection: self.current_track = selection[0]; self.draw()

    def add_track(self):
        i = len(self.song["tracks"]) + 1
        self.song["tracks"].append({"name": f"Track {i}", "device": f"L{i}", "amp": 0.18, "notes": []})
        self.roll_tracks.append([]); self.current_track = i - 1; self._refresh_all()

    def edit_tempo_map(self):
        window = tk.Toplevel(self.root)
        window.title("テンポ変更")
        window.transient(self.root); window.grab_set(); window.resizable(False, False)
        frame = ttk.Frame(window, padding=14); frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="曲中の好きな位置にBPM変更を追加できます。").grid(row=0, column=0, columnspan=4, sticky="w", pady=(0, 8))
        tree = ttk.Treeview(frame, columns=("position", "bpm"), show="headings", height=9)
        tree.heading("position", text="位置（小節 : 拍 : 64分）"); tree.heading("bpm", text="BPM")
        tree.column("position", width=180, anchor="center"); tree.column("bpm", width=90, anchor="center")
        tree.grid(row=1, column=0, columnspan=4, sticky="ew")
        bar_var, beat_var, tick_var, tempo_var = (tk.IntVar(value=1), tk.IntVar(value=1),
                                                  tk.IntVar(value=0), tk.DoubleVar(value=120))

        def position_text(step):
            bar, rest = divmod(int(step), 64)
            beat, tick = divmod(rest, 16)
            return f"{bar + 1} : {beat + 1} : {tick}"

        def refresh():
            tree.delete(*tree.get_children())
            for item in sorted(self.tempo_changes, key=lambda value: value["step"]):
                tree.insert("", "end", iid=str(item["step"]), values=(position_text(item["step"]), f"{item['bpm']:g}"))

        def add_change():
            bar = max(1, bar_var.get()); beat = max(1, min(4, beat_var.get())); tick = max(0, min(15, tick_var.get()))
            step = (bar - 1) * 64 + (beat - 1) * 16 + tick
            bpm = max(20.0, min(999.0, float(tempo_var.get())))
            self.tempo_changes[:] = [item for item in self.tempo_changes if item["step"] != step]
            self.tempo_changes.append({"step": step, "bpm": bpm})
            self.tempo_changes.sort(key=lambda item: item["step"])
            if step == 0: self.bpm_var.set(round(bpm))
            self.steps = max(self.steps, ((step + 63) // 64) * 64)
            refresh(); self.draw(); self._set_status("テンポ変更あり")

        def remove_change():
            selected = tree.selection()
            if not selected: return
            steps = {int(item) for item in selected if int(item) != 0}
            self.tempo_changes[:] = [item for item in self.tempo_changes if item["step"] not in steps]
            refresh(); self.draw(); self._set_status("テンポ変更あり")

        labels = (("小節", bar_var, 1, 999), ("拍", beat_var, 1, 4), ("64分", tick_var, 0, 15), ("BPM", tempo_var, 20, 999))
        for col, (label, variable, low, high) in enumerate(labels):
            ttk.Label(frame, text=label).grid(row=2, column=col, pady=(10, 2))
            ttk.Spinbox(frame, from_=low, to=high, width=8, textvariable=variable).grid(row=3, column=col, padx=3)
        ttk.Button(frame, text="追加 / 更新", command=add_change).grid(row=4, column=0, columnspan=2, sticky="ew", pady=10)
        ttk.Button(frame, text="選択を削除", command=remove_change).grid(row=4, column=2, sticky="ew", pady=10)
        ttk.Button(frame, text="閉じる", command=window.destroy).grid(row=4, column=3, sticky="ew", pady=10)
        refresh()

    def rename_track(self):
        track = self.song["tracks"][self.current_track]
        name = simpledialog.askstring("トラック名", "新しい名前", initialvalue=track["name"], parent=self.root)
        if name: track["name"] = name.strip(); self._refresh_all()

    def delete_track(self):
        if len(self.song["tracks"]) == 1: return
        del self.song["tracks"][self.current_track]; del self.roll_tracks[self.current_track]
        self.current_track = max(0, self.current_track - 1); self._refresh_all()

    def clear_song(self):
        self.stop(); self.song = self.new_song(); self.roll_tracks = [[]]; self.song_path = None
        self.tempo_changes = [{"step": 0, "bpm": 120.0}]; self.steps = 128; self._refresh_all()

    def open_song(self):
        path = filedialog.askopenfilename(filetypes=[("Controller Music", "*.json"), ("All files", "*.*")])
        if path: self.load(Path(path))

    def load(self, path: Path):
        try:
            with path.open(encoding="utf-8") as f: song = json.load(f)
            tracks = song.get("tracks", [])
            if not tracks: raise ValueError("tracks がありません")
            source_division = max(1, int(song.get("division", 4)))
            scale = 64 / source_division
            rolls = [notes_to_roll(get_track_notes(t, base_dir=str(path.parent)), scale) for t in tracks]
            self.song, self.roll_tracks, self.song_path = song, rolls, path
            self.tempo_changes = tempo_map_to_steps(song.get("tempo_map", []), song.get("bpm", 120))
            max_end = max((n.start + n.length for lane in rolls for n in lane), default=32)
            self.steps = max(128, ((max_end + 63) // 64) * 64)
            self.current_track = 0; self._refresh_all()
        except Exception as exc: messagebox.showerror("読み込みエラー", str(exc), parent=self.root)

    def _sync_song(self):
        self.song["bpm"] = max(40, min(300, int(self.bpm_var.get())))
        zero = next((item for item in self.tempo_changes if item["step"] == 0), None)
        if zero: zero["bpm"] = float(self.song["bpm"])
        else: self.tempo_changes.append({"step": 0, "bpm": float(self.song["bpm"])})
        self.song["tempo_map"] = tempo_steps_to_map(self.tempo_changes)
        self.song["division"] = 64
        for track, lane in zip(self.song["tracks"], self.roll_tracks):
            track.pop("sequence", None); track.pop("sequence_file", None)
            track["notes"] = roll_to_notes(lane)

    def save(self):
        if self.song_path is None: return self.save_as()
        self._sync_song()
        try:
            with self.song_path.open("w", encoding="utf-8") as f:
                json.dump(self.song, f, ensure_ascii=False, indent=2)
            self._set_status("保存しました")
        except Exception as exc: messagebox.showerror("保存エラー", str(exc), parent=self.root)

    def save_as(self):
        path = filedialog.asksaveasfilename(defaultextension=".json", filetypes=[("Controller Music", "*.json")])
        if path: self.song_path = Path(path); self.save()

    def toggle_play(self):
        if self.playing: self.stop(); return
        current_bpm = max(40, min(300, int(self.bpm_var.get())))
        zero = next((item for item in self.tempo_changes if item["step"] == 0), None)
        if zero: zero["bpm"] = float(current_bpm)
        else: self.tempo_changes.append({"step": 0, "bpm": float(current_bpm)})
        self.playing = True; self.play_btn.config(text="❚❚ 一時停止")
        threading.Thread(target=self._play_worker, daemon=True).start()

    def stop(self):
        self.playing = False; self.playhead = -1
        if hasattr(self, "play_btn"): self.play_btn.config(text="▶ 再生")
        if hasattr(self, "canvas"): self.draw()

    def _play_worker(self):
        end = max((n.start + n.length for lane in self.roll_tracks for n in lane), default=0)
        for step in range(end):
            if not self.playing: break
            active_tempo = max((item for item in self.tempo_changes if item["step"] <= step),
                               key=lambda item: item["step"], default={"bpm": self.bpm_var.get()})["bpm"]
            step_seconds = 60.0 / max(1.0, float(active_tempo)) / 16
            self.playhead = step; self.root.after(0, self.draw)
            starting = [n for lane in self.roll_tracks for n in lane if n.start == step]
            for note in starting:
                threading.Thread(target=self._beep, args=(note, step_seconds), daemon=True).start()
            time.sleep(step_seconds)
        self.root.after(0, self.stop)

    @staticmethod
    def _beep(note: RollNote, step_seconds: float):
        try:
            import winsound
            if note.pitch in PERCUSSION_SYMBOLS:
                total_ms = max(30, int(note.length * step_seconds * 1000 * 0.92))
                for frequency, ratio in percussion_preview_pattern(note.pitch):
                    winsound.Beep(frequency, max(10, int(total_ms * ratio)))
                return
            winsound.Beep(max(37, min(32767, int(note_to_hz(note.pitch)))),
                          max(30, int(note.length * step_seconds * 1000 * 0.92)))
        except (ImportError, RuntimeError, ValueError):
            pass


def main():
    import argparse
    parser = argparse.ArgumentParser(description="Controller Music piano-roll editor")
    parser.add_argument("song", nargs="?")
    args = parser.parse_args()
    root = tk.Tk()
    PianoRollApp(root, args.song)
    root.mainloop()


if __name__ == "__main__":
    main()
