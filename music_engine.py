import json
import time
from pathlib import Path

NOTE_INDEX = {
    "C": 0,
    "C#": 1,
    "DB": 1,
    "D": 2,
    "D#": 3,
    "EB": 3,
    "E": 4,
    "F": 5,
    "F#": 6,
    "GB": 6,
    "G": 7,
    "G#": 8,
    "AB": 8,
    "A": 9,
    "A#": 10,
    "BB": 10,
    "B": 11,
}

PERCUSSION_SYMBOLS = {"K", "S", "H", "T"}


def load_song(path):
    song_path = Path(path)
    with open(song_path, "r", encoding="utf-8") as f:
        song = json.load(f)
    song["_base_dir"] = str(song_path.parent.resolve())
    return song


def validate_song(song):
    if "bpm" not in song and "tempo_map" not in song:
        raise ValueError("song に bpm または tempo_map が必要です")
    if "tracks" not in song or not isinstance(song["tracks"], list) or not song["tracks"]:
        raise ValueError("song に tracks がありません")


def normalize_note_name(note):
    return note.strip().upper()


def is_percussion_symbol(note):
    return normalize_note_name(note) in PERCUSSION_SYMBOLS


def note_to_midi(note):
    note = normalize_note_name(note)

    if note in {"REST", "R"}:
        return None

    if note in PERCUSSION_SYMBOLS:
        raise ValueError(f"パーカッション記号は note_to_midi では扱えません: {note}")

    if len(note) < 2:
        raise ValueError(f"無効な音名です: {note}")

    if len(note) >= 3 and note[1] in {"#", "B"} and note[2:].lstrip("-").isdigit():
        name = note[:2]
        octave = int(note[2:])
    else:
        name = note[:1]
        octave = int(note[1:])

    if name not in NOTE_INDEX:
        raise ValueError(f"未対応の音名です: {note}")

    return (octave + 1) * 12 + NOTE_INDEX[name]


def midi_to_hz(midi_note):
    return 440.0 * (2 ** ((midi_note - 69) / 12))


def note_to_hz(note):
    midi_note = note_to_midi(note)
    if midi_note is None:
        return None
    return midi_to_hz(midi_note)


def parse_sequence(sequence):
    if not isinstance(sequence, str):
        raise ValueError("sequence は文字列である必要があります")

    notes = []

    for raw_line in sequence.splitlines():
        line = raw_line.strip()
        if not line:
            continue

        if ";" in line:
            line = line.split(";", 1)[0].strip()
        if "//" in line:
            line = line.split("//", 1)[0].strip()

        if not line:
            continue

        line = line.replace("|", " ")
        tokens = line.split()

        for token in tokens:
            if ":" not in token:
                raise ValueError(f"無効なトークンです: {token}")

            note_part, length_part = token.split(":", 1)
            note = note_part.strip()
            length = float(length_part.strip())

            if not note:
                raise ValueError(f"音名が空です: {token}")
            if length <= 0:
                raise ValueError(f"長さは正の値である必要があります: {token}")

            notes.append({
                "note": note,
                "length": length,
            })

    return notes


def load_sequence_file(sequence_file, base_dir):
    if not base_dir:
        raise ValueError("sequence_file を読むには base_dir が必要です")

    path = Path(base_dir) / sequence_file
    if not path.exists():
        raise FileNotFoundError(f"sequence_file が見つかりません: {path}")

    with open(path, "r", encoding="utf-8") as f:
        return f.read()


def get_track_notes(track, base_dir=None):
    has_notes = "notes" in track
    has_sequence = "sequence" in track
    has_sequence_file = "sequence_file" in track

    count = int(has_notes) + int(has_sequence) + int(has_sequence_file)

    if count == 0:
        raise ValueError(f"track に notes / sequence / sequence_file のいずれかが必要です: {track.get('name', track)}")
    if count > 1:
        raise ValueError(f"track は notes / sequence / sequence_file を同時に複数持てません: {track.get('name', track)}")

    if has_notes:
        if not isinstance(track["notes"], list) or not track["notes"]:
            raise ValueError(f"track.notes が不正です: {track.get('name', track)}")
        return track["notes"]

    if has_sequence:
        parsed = parse_sequence(track["sequence"])
        if not parsed:
            raise ValueError(f"track.sequence が空です: {track.get('name', track)}")
        return parsed

    raw = load_sequence_file(track["sequence_file"], base_dir)
    parsed = parse_sequence(raw)
    if not parsed:
        raise ValueError(f"track.sequence_file が空です: {track.get('name', track)}")
    return parsed


def compensate_amp(hz, amp, amp_compensation_enabled=True):
    if not amp_compensation_enabled or hz is None:
        return amp

    adjusted = float(amp)

    if hz < 110:
        adjusted += 0.05
    elif hz < 180:
        adjusted += 0.035
    elif hz < 260:
        adjusted += 0.02
    elif hz < 420:
        adjusted += 0.0
    elif hz < 700:
        adjusted += 0.01
    else:
        adjusted += 0.02

    return max(0.0, min(adjusted, 3.0))


def get_tempo_map(song):
    default_bpm = float(song.get("bpm", 120.0))
    raw = song.get("tempo_map", [{"at": 0.0, "bpm": default_bpm}])

    tempo_map = []
    for item in raw:
        tempo_map.append({
            "at": float(item["at"]),
            "bpm": float(item["bpm"]),
        })

    tempo_map.sort(key=lambda x: x["at"])

    if not tempo_map or tempo_map[0]["at"] > 0.0:
        tempo_map.insert(0, {"at": 0.0, "bpm": default_bpm})

    return tempo_map


def beat_length_from_length(length, division):
    return float(length) * (4.0 / float(division))


def beat_span_to_seconds(start_beat, beat_length, tempo_map):
    remaining = beat_length
    beat_cursor = start_beat
    total_seconds = 0.0

    while remaining > 0:
        current_bpm = tempo_map[0]["bpm"]
        next_change_beat = None

        for i, item in enumerate(tempo_map):
            if item["at"] <= beat_cursor:
                current_bpm = item["bpm"]
                next_change_beat = tempo_map[i + 1]["at"] if i + 1 < len(tempo_map) else None
            else:
                break

        if next_change_beat is None:
            segment_beats = remaining
        else:
            segment_beats = min(remaining, next_change_beat - beat_cursor)

        if segment_beats <= 0:
            break

        total_seconds += segment_beats * (60.0 / current_bpm)
        beat_cursor += segment_beats
        remaining -= segment_beats

    return total_seconds


def add_event(events, event_index, start, end, hz, amp):
    if end <= start:
        return event_index
    events.append({
        "index": event_index,
        "start": start,
        "end": end,
        "hz": hz,
        "amp": amp,
    })
    return event_index + 1


def build_percussion_events(symbol, start_time, total_duration, base_amp):
    symbol = normalize_note_name(symbol)
    events = []
    sound_ratio = 0.75

    if symbol == "K":
        pattern = [
            (0.00, 0.18, 240, base_amp + 0.04),
            (0.18, 0.42, 150, base_amp + 0.02),
            (0.42, 0.75, 85, base_amp),
        ]
    elif symbol == "S":
        pattern = [
            (0.00, 0.16, 520, base_amp + 0.04),
            (0.16, 0.34, 360, base_amp + 0.02),
            (0.34, 0.75, 240, base_amp),
        ]
    elif symbol == "H":
        sound_ratio = 0.45
        pattern = [
            (0.00, 0.20, 950, base_amp + 0.03),
            (0.20, 0.45, 720, base_amp),
        ]
    elif symbol == "T":
        pattern = [
            (0.00, 0.22, 320, base_amp + 0.03),
            (0.22, 0.48, 220, base_amp + 0.01),
            (0.48, 0.75, 150, base_amp),
        ]
    else:
        raise ValueError(f"未対応のパーカッションです: {symbol}")

    sounding_duration = total_duration * sound_ratio

    for start_ratio, end_ratio, hz, amp in pattern:
        seg_start = start_time + sounding_duration * start_ratio
        seg_end = start_time + sounding_duration * end_ratio
        events.append({
            "start": seg_start,
            "end": seg_end,
            "hz": hz,
            "amp": max(0.0, min(amp, 3.0)),
        })

    return events


def resolve_track_device(song, track):
    assignment = song.get("assignment", {})
    raw_device = track["device"]

    if isinstance(assignment, dict) and raw_device in assignment and isinstance(assignment[raw_device], str):
        return assignment[raw_device]

    return raw_device


def build_timeline(song):
    validate_song(song)

    division = int(song.get("division", 4))
    default_amp = float(song.get("default_amp", 0.18))
    default_amp_compensation = bool(song.get("amp_compensation", True))
    base_dir = song.get("_base_dir")
    tempo_map = get_tempo_map(song)

    timelines = {}
    total_duration = 0.0

    for track in song["tracks"]:
        if "device" not in track:
            raise ValueError(f"track に device がありません: {track}")

        device = resolve_track_device(song, track)
        current_time = 0.0
        current_beat = 0.0
        track_amp = float(track.get("amp", default_amp))
        track_amp_compensation = bool(track.get("amp_compensation", default_amp_compensation))
        notes = get_track_notes(track, base_dir=base_dir)
        events = []
        event_index = 0

        for item in notes:
            if "note" not in item or "length" not in item:
                raise ValueError(f"各ノートには note と length が必要です: {item}")

            note = item["note"]
            normalized_note = normalize_note_name(note)
            length = float(item["length"])
            beat_length = beat_length_from_length(length, division)
            duration = beat_span_to_seconds(current_beat, beat_length, tempo_map)
            base_amp = float(item.get("amp", track_amp))
            amp_compensation_enabled = bool(item.get("amp_compensation", track_amp_compensation))

            if normalized_note in {"REST", "R"}:
                current_time += duration
                current_beat += beat_length
                continue

            if is_percussion_symbol(normalized_note):
                perc_events = build_percussion_events(normalized_note, current_time, duration, base_amp)
                for perc_event in perc_events:
                    adjusted_amp = compensate_amp(
                        perc_event["hz"],
                        perc_event["amp"],
                        amp_compensation_enabled,
                    )
                    event_index = add_event(
                        events,
                        event_index,
                        perc_event["start"],
                        perc_event["end"],
                        perc_event["hz"],
                        adjusted_amp,
                    )
                current_time += duration
                current_beat += beat_length
                continue

            hz = note_to_hz(note)
            amp = compensate_amp(hz, base_amp, amp_compensation_enabled)
            event_index = add_event(
                events,
                event_index,
                current_time,
                current_time + duration,
                hz,
                amp,
            )
            current_time += duration
            current_beat += beat_length

        timelines[device] = events
        total_duration = max(total_duration, current_time)

    return timelines, total_duration


def get_event_at(events, now, current_index):
    if current_index < len(events):
        event = events[current_index]

        if event["start"] <= now < event["end"]:
            return current_index, event

        if now >= event["end"]:
            while current_index < len(events) and now >= events[current_index]["end"]:
                current_index += 1

            if current_index < len(events):
                event = events[current_index]
                if event["start"] <= now < event["end"]:
                    return current_index, event

            return current_index, None

        return current_index, None

    return current_index, None


def get_required_device_names(song):
    validate_song(song)
    names = []
    for track in song["tracks"]:
        if "device" not in track:
            raise ValueError(f"track に device がありません: {track}")
        names.append(resolve_track_device(song, track))
    return sorted(set(names))


def play_song(
    song,
    devices,
    tick=0.005,
    retrigger_gap=0.003,
    sustain_refresh_ticks=3,
    stop_event=None,
    progress_callback=None,
):
    timelines, total_duration = build_timeline(song)
    device_names = list(devices.keys())

    last_state = {name: None for name in device_names}
    current_indexes = {name: 0 for name in device_names}
    sustain_counters = {name: 0 for name in device_names}

    start_time = time.perf_counter()
    next_tick = start_time

    while True:
        now = time.perf_counter() - start_time
        if stop_event is not None and stop_event.is_set():
            break
        if now >= total_duration:
            break

        if progress_callback is not None:
            progress_callback(now, total_duration)

        for name in device_names:
            device = devices[name]
            events = timelines.get(name, [])
            current_indexes[name], event = get_event_at(events, now, current_indexes[name])

            if event is None or event["hz"] is None:
                state = None
            else:
                state = (event["index"], round(event["hz"], 4), round(event["amp"], 4))

            if state != last_state[name]:
                if state is None:
                    device.stop()
                else:
                    prev_state = last_state[name]
                    if prev_state is not None and prev_state[1] == state[1]:
                        device.stop()
                        if retrigger_gap > 0:
                            time.sleep(retrigger_gap)
                    packet = device.make_packet(event["hz"], event["amp"])
                    device.rumble(packet)

                last_state[name] = state
                sustain_counters[name] = 0
            elif state is not None:
                sustain_counters[name] += 1
                if sustain_counters[name] >= sustain_refresh_ticks:
                    packet = device.make_packet(event["hz"], event["amp"])
                    device.rumble(packet)
                    sustain_counters[name] = 0

        next_tick += tick
        sleep_time = next_tick - time.perf_counter()
        if sleep_time > 0:
            time.sleep(sleep_time)

    for device in devices.values():
        device.stop()

    if progress_callback is not None:
        progress_callback(total_duration if not (stop_event and stop_event.is_set()) else 0.0, total_duration)
