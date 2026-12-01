import argparse
from pathlib import Path

from music_engine import get_required_device_names, load_song, play_song


def resolve_song_path(song_arg):
    path = Path(song_arg)
    project_dir = Path(__file__).resolve().parent
    songs_dir = project_dir / "songs"

    def resolve_from_candidate(candidate):
        if candidate.is_dir():
            json_files = sorted(candidate.glob("*.json"))
            if len(json_files) == 1:
                return json_files[0]
            if len(json_files) == 0:
                raise FileNotFoundError(f"フォルダ内に json が見つかりません: {candidate}")
            raise RuntimeError(f"フォルダ内に json が複数あります。対象を明示してください: {candidate}")

        if candidate.exists():
            return candidate

        return None

    candidates = []
    if path.is_absolute():
        candidates.append(path)
    else:
        candidates.extend([
            Path.cwd() / path,
            project_dir / path,
            songs_dir / path,
        ])

    seen = set()
    for candidate in candidates:
        normalized = str(candidate.resolve(strict=False))
        if normalized in seen:
            continue
        seen.add(normalized)

        resolved = resolve_from_candidate(candidate)
        if resolved is not None:
            return resolved

    raise FileNotFoundError(
        "曲データが見つかりません: "
        f"{song_arg} (探索先: {', '.join(str(c) for c in candidates)})"
    )


def print_devices():
    from joycon_device import discover_devices
    devices = discover_devices()
    if not devices:
        print("認識されたデバイスはありません")
        return

    for item in devices:
        info = item["info"]
        manufacturer = info.get("manufacturer_string") or "Unknown"
        product = info.get("product_string") or "Unknown"
        print(f"{item['logical_name']}: {manufacturer} / {product}")


def close_devices(devices):
    for device in devices.values():
        try:
            device.close()
        except Exception:
            pass


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("song", nargs="?", default="songs/mother/pollyanna.json")
    parser.add_argument("--tick", type=float, default=0.005)
    parser.add_argument("--retrigger-gap", type=float, default=0.003)
    parser.add_argument("--sustain-refresh-ticks", type=int, default=3)
    parser.add_argument("--list-devices", action="store_true")
    parser.add_argument("--editor", action="store_true", help="ピアノロールエディターを開く")
    parser.add_argument("--player", action="store_true", help="Joy-Con再生画面を開く")
    args = parser.parse_args()

    if args.editor:
        from piano_roll import PianoRollApp
        import tkinter as tk
        root = tk.Tk()
        song = None if args.song == "songs/notes_test.json" else args.song
        PianoRollApp(root, song)
        root.mainloop()
        return

    if args.player:
        from joycon_player import main as player_main
        song = None if args.song == "songs/mother/pollyanna.json" else args.song
        player_main(song)
        return

    if args.list_devices:
        print_devices()
        return

    song_path = resolve_song_path(args.song)
    song = load_song(song_path)
    required_names = get_required_device_names(song)
    from joycon_device import open_devices
    devices = open_devices(required_names)

    try:
        play_song(
            song,
            devices,
            tick=args.tick,
            retrigger_gap=args.retrigger_gap,
            sustain_refresh_ticks=args.sustain_refresh_ticks,
        )
    finally:
        close_devices(devices)


if __name__ == "__main__":
    main()
