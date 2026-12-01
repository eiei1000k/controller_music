use crate::Result;
use serde::{Deserialize, Serialize};
use std::{collections::BTreeSet, fs, path::Path};

fn bpm() -> f64 {
    120.0
}
fn division() -> u32 {
    4
}
fn amp() -> f64 {
    0.18
}
fn yes() -> bool {
    true
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Note {
    pub note: String,
    pub length: f64,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub amp: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub amp_compensation: Option<bool>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Track {
    #[serde(default)]
    pub name: String,
    pub device: String,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub amp: Option<f64>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub amp_compensation: Option<bool>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub notes: Option<Vec<Note>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sequence: Option<String>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub sequence_file: Option<String>,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Tempo {
    pub at: f64,
    pub bpm: f64,
}

#[derive(Clone, Debug, Serialize, Deserialize)]
pub struct Song {
    #[serde(default)]
    pub title: String,
    #[serde(default = "bpm")]
    pub bpm: f64,
    #[serde(default = "division")]
    pub division: u32,
    #[serde(default = "amp")]
    pub default_amp: f64,
    #[serde(default = "yes")]
    pub amp_compensation: bool,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub tempo_map: Option<Vec<Tempo>>,
    #[serde(default, skip_serializing_if = "Option::is_none")]
    pub assignment: Option<serde_json::Value>,
    pub tracks: Vec<Track>,
}

#[derive(Clone, Debug, Serialize)]
pub struct Event {
    pub start: f64,
    pub end: f64,
    pub hz: f64,
    pub amp: f64,
}
#[derive(Clone, Debug, Serialize)]
pub struct Timeline {
    pub device: String,
    pub events: Vec<Event>,
}
#[derive(Clone, Debug, Serialize)]
pub struct Score {
    pub duration: f64,
    pub timelines: Vec<Timeline>,
}

fn positive(value: f64, label: &str, max: f64) -> Result<()> {
    if !value.is_finite() || value <= 0.0 || value > max {
        return Err(format!(
            "{label} は 0 より大きく {max} 以下で指定してください"
        ));
    }
    Ok(())
}
fn valid_amp(value: f64) -> Result<()> {
    if !value.is_finite() || !(0.0..=1.0).contains(&value) {
        return Err("amp は 0〜1 で指定してください".into());
    }
    Ok(())
}

pub fn parse_sequence(text: &str) -> Result<Vec<Note>> {
    let mut notes = Vec::new();
    for line in text.lines() {
        let line = line
            .split(';')
            .next()
            .unwrap_or("")
            .split("//")
            .next()
            .unwrap_or("");
        for token in line
            .split(|c: char| c.is_whitespace() || c == '|')
            .filter(|s| !s.is_empty())
        {
            let (note, length) = token
                .split_once(':')
                .ok_or_else(|| format!("不正な音符: {token}"))?;
            let length: f64 = length
                .parse()
                .map_err(|_| format!("不正な音符の長さ: {token}"))?;
            positive(length, "length", 1_000_000.0)?;
            if note.is_empty() {
                return Err("音名が空です".into());
            }
            notes.push(Note {
                note: note.into(),
                length,
                amp: None,
                amp_compensation: None,
            });
        }
    }
    if notes.is_empty() {
        return Err("楽譜が空です".into());
    }
    Ok(notes)
}

pub fn load_song(path: &Path) -> Result<Song> {
    let bytes = fs::read(path).map_err(|e| format!("{}: {e}", path.display()))?;
    if bytes.len() > 4 * 1024 * 1024 {
        return Err("曲ファイルは4MB以下にしてください".into());
    }
    let song = serde_json::from_slice(&bytes).map_err(|e| e.to_string())?;
    normalize(song, path.parent())
}

/// Resolves external sequences once, before playback. API requests cannot read arbitrary files.
pub fn normalize(mut song: Song, base: Option<&Path>) -> Result<Song> {
    if song.tracks.is_empty() || song.tracks.len() > 64 {
        return Err("トラック数は1〜64にしてください".into());
    }
    for track in &mut song.tracks {
        let count = track.notes.is_some() as u8
            + track.sequence.is_some() as u8
            + track.sequence_file.is_some() as u8;
        if count != 1 {
            return Err(format!(
                "{}: notes / sequence / sequence_file のいずれか1つが必要です",
                track.name
            ));
        }
        if let Some(sequence) = track.sequence.take() {
            track.notes = Some(parse_sequence(&sequence)?);
        }
        if let Some(file) = track.sequence_file.take() {
            let base = base.ok_or("外部楽譜は曲一覧から読み込むか、notes形式で保存してください")?;
            let root = base.canonicalize().map_err(|e| e.to_string())?;
            let path = root.join(file).canonicalize().map_err(|e| e.to_string())?;
            if !path.starts_with(&root) {
                return Err("楽譜は曲フォルダー内に配置してください".into());
            }
            let text = fs::read_to_string(path).map_err(|e| e.to_string())?;
            if text.len() > 4 * 1024 * 1024 {
                return Err("楽譜が大きすぎます".into());
            }
            track.notes = Some(parse_sequence(&text)?);
        }
        if let Some(alias) = song
            .assignment
            .as_ref()
            .and_then(|a| a.get(&track.device))
            .and_then(|v| v.as_str())
        {
            track.device = alias.to_owned();
        }
        if matches!(track.device.as_str(), "L" | "R" | "P" | "U") {
            track.device.push('1');
        }
        if track.name.is_empty() {
            track.name = track.device.clone();
        }
    }
    song.assignment = None;
    build_score(&song)?;
    Ok(song)
}

pub fn note_hz(note: &str) -> Result<Option<f64>> {
    let note = note.trim().to_uppercase();
    if matches!(note.as_str(), "R" | "REST") {
        return Ok(None);
    }
    let bytes = note.as_bytes();
    if bytes.len() < 2 || !bytes.is_ascii() {
        return Err(format!("不正な音名: {note}"));
    }
    let mut index: i32 = match bytes[0] {
        b'C' => 0,
        b'D' => 2,
        b'E' => 4,
        b'F' => 5,
        b'G' => 7,
        b'A' => 9,
        b'B' => 11,
        _ => return Err(format!("不正な音名: {note}")),
    };
    let octave_start = match bytes[1] {
        b'#' => {
            index += 1;
            2
        }
        b'B' => {
            index -= 1;
            2
        }
        _ => 1,
    };
    let octave: i32 = note[octave_start..]
        .parse()
        .map_err(|_| format!("不正な音名: {note}"))?;
    if !(-1..=9).contains(&octave) {
        return Err("オクターブは -1〜9 にしてください".into());
    }
    let midi = (octave + 1) * 12 + index;
    Ok(Some(440.0 * 2.0_f64.powf((midi as f64 - 69.0) / 12.0)))
}

fn compensated(hz: f64, amp: f64, enabled: bool) -> f64 {
    if !enabled {
        return amp;
    }
    let extra = if hz < 110.0 {
        0.05
    } else if hz < 180.0 {
        0.035
    } else if hz < 260.0 {
        0.02
    } else if hz < 420.0 {
        0.0
    } else if hz < 700.0 {
        0.01
    } else {
        0.02
    };
    (amp + extra).clamp(0.0, 0.35)
}

pub fn tempo_map(song: &Song) -> Result<Vec<Tempo>> {
    positive(song.bpm, "BPM", 1000.0)?;
    let mut map = song.tempo_map.clone().unwrap_or_default();
    for t in &map {
        positive(t.bpm, "BPM", 1000.0)?;
        if !t.at.is_finite() || t.at < 0.0 {
            return Err("テンポ位置は0以上にしてください".into());
        }
    }
    map.sort_by(|a, b| a.at.total_cmp(&b.at));
    if map.windows(2).any(|p| p[0].at == p[1].at) {
        return Err("同じ位置に複数のテンポがあります".into());
    }
    if map.first().is_none_or(|t| t.at > 0.0) {
        map.insert(
            0,
            Tempo {
                at: 0.0,
                bpm: song.bpm,
            },
        );
    }
    Ok(map)
}

pub fn span_seconds(start: f64, beats: f64, map: &[Tempo]) -> f64 {
    let end = start + beats;
    let mut seconds = 0.0;
    for (i, tempo) in map.iter().enumerate() {
        let a = start.max(tempo.at);
        let b = end.min(map.get(i + 1).map_or(end, |t| t.at));
        if b > a {
            seconds += (b - a) * 60.0 / tempo.bpm;
        }
        if b >= end {
            break;
        }
    }
    seconds
}

pub fn build_score(song: &Song) -> Result<Score> {
    if song.division == 0 || song.division > 1024 {
        return Err("division は1〜1024にしてください".into());
    }
    valid_amp(song.default_amp)?;
    let map = tempo_map(song)?;
    let mut names = BTreeSet::new();
    let mut score = Score {
        duration: 0.0,
        timelines: Vec::new(),
    };
    let mut note_count = 0;
    for track in &song.tracks {
        let name = &track.device;
        if name.len() < 2
            || !matches!(name.as_bytes()[0], b'L' | b'R' | b'P' | b'U')
            || name[1..].parse::<usize>().unwrap_or(0) == 0
        {
            return Err(format!(
                "不正なデバイス名: {name} (L1 / R1 / P1 などを指定)"
            ));
        }
        if !names.insert(name) {
            return Err(format!(
                "{name} に複数のトラックがあります。1台につき1パートを割り当ててください"
            ));
        }
        let track_amp = track.amp.unwrap_or(song.default_amp);
        valid_amp(track_amp)?;
        let notes = track
            .notes
            .as_ref()
            .ok_or("楽譜を正規化してから演奏してください")?;
        note_count += notes.len();
        if note_count > 100_000 {
            return Err("音符数は100,000個以下にしてください".into());
        }
        let mut beat = 0.0;
        let mut time = 0.0;
        let mut events = Vec::new();
        for note in notes {
            positive(note.length, "length", 1_000_000.0)?;
            let length = note.length * 4.0 / song.division as f64;
            let duration = span_seconds(beat, length, &map);
            if time + duration > 3600.0 {
                return Err("曲の長さは1時間以下にしてください".into());
            }
            let amp = note.amp.unwrap_or(track_amp);
            valid_amp(amp)?;
            let comp = note
                .amp_compensation
                .or(track.amp_compensation)
                .unwrap_or(song.amp_compensation);
            let symbol = note.note.trim().to_uppercase();
            let pattern: &[(f64, f64, f64, f64)] = match symbol.as_str() {
                "K" => &[
                    (0.0, 0.18, 240.0, 0.04),
                    (0.18, 0.42, 150.0, 0.02),
                    (0.42, 0.75, 85.0, 0.0),
                ],
                "S" => &[
                    (0.0, 0.16, 520.0, 0.04),
                    (0.16, 0.34, 360.0, 0.02),
                    (0.34, 0.75, 240.0, 0.0),
                ],
                "H" => &[(0.0, 0.20, 950.0, 0.03), (0.20, 0.45, 720.0, 0.0)],
                "T" => &[
                    (0.0, 0.22, 320.0, 0.03),
                    (0.22, 0.48, 220.0, 0.01),
                    (0.48, 0.75, 150.0, 0.0),
                ],
                _ => &[],
            };
            if pattern.is_empty() {
                if let Some(hz) = note_hz(&symbol)? {
                    events.push(Event {
                        start: time,
                        end: time + duration,
                        hz,
                        amp: compensated(hz, amp, comp),
                    });
                }
            } else {
                // Preserve the existing Python percussion envelopes for existing scores.
                let sound = duration * if symbol == "H" { 0.45 } else { 0.75 };
                for &(start, end, hz, extra) in pattern {
                    events.push(Event {
                        start: time + sound * start,
                        end: time + sound * end,
                        hz,
                        amp: compensated(hz, (amp + extra).clamp(0.0, 0.35), comp),
                    });
                }
            }
            beat += length;
            time += duration;
        }
        score.duration = score.duration.max(time);
        score.timelines.push(Timeline {
            device: name.clone(),
            events,
        });
    }
    Ok(score)
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn notation_and_accidentals() {
        assert_eq!(
            parse_sequence("C#4:1 | R:0.5 ; comment\nDb4:2 // hi")
                .unwrap()
                .len(),
            3
        );
        assert_eq!(note_hz("C#4").unwrap(), note_hz("Db4").unwrap());
        assert_eq!(note_hz("A4").unwrap(), Some(440.0));
        assert!(parse_sequence("C4:NaN").is_err());
        assert!(parse_sequence("C4:-1").is_err());
    }
    #[test]
    fn tempo_crossing() {
        let map = vec![
            Tempo {
                at: 0.0,
                bpm: 120.0,
            },
            Tempo { at: 2.0, bpm: 60.0 },
        ];
        assert_eq!(span_seconds(1.0, 3.0, &map), 2.5);
    }
    #[test]
    fn aliases_and_duplicates() {
        let raw = r#"{"bpm":120,"tracks":[{"device":"L","sequence":"A4:1"}]}"#;
        let mut song = normalize(serde_json::from_str(raw).unwrap(), None).unwrap();
        assert_eq!(song.tracks[0].device, "L1");
        assert_eq!(build_score(&song).unwrap().duration, 0.5);
        song.tracks.push(song.tracks[0].clone());
        assert!(build_score(&song).is_err());
    }
    #[test]
    fn rejects_external_files_in_requests() {
        let raw = r#"{"tracks":[{"device":"L1","sequence_file":"/etc/passwd"}]}"#;
        assert!(normalize(serde_json::from_str(raw).unwrap(), None).is_err());
    }
    #[test]
    fn all_bundled_songs_compile() {
        fn visit(dir: &Path, count: &mut usize) {
            for entry in fs::read_dir(dir).unwrap() {
                let path = entry.unwrap().path();
                if path.is_dir() {
                    visit(&path, count);
                } else if path.extension().is_some_and(|x| x == "json") {
                    let song =
                        load_song(&path).unwrap_or_else(|e| panic!("{}: {e}", path.display()));
                    assert!(build_score(&song).unwrap().duration > 0.0);
                    *count += 1;
                }
            }
        }
        let mut count = 0;
        visit(
            &Path::new(env!("CARGO_MANIFEST_DIR")).join("songs"),
            &mut count,
        );
        assert!(count >= 10);
    }
}
