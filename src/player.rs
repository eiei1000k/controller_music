use crate::{
    device::{encode_rumble, HidApi, NEUTRAL},
    engine::Score,
    Result,
};
use serde::Serialize;
use std::{
    sync::{
        atomic::{AtomicBool, AtomicU64, Ordering},
        Arc, Mutex,
    },
    thread::{self, JoinHandle},
    time::{Duration, Instant},
};

#[derive(Clone, Serialize)]
pub struct Status {
    pub state: String,
    pub elapsed: f64,
    pub duration: f64,
    pub error: Option<String>,
}
struct Shared {
    state: &'static str,
    start: Option<Instant>,
    duration: f64,
    offset: f64,
    error: Option<String>,
}
pub struct Player {
    shared: Arc<Mutex<Shared>>,
    cancel: Arc<AtomicBool>,
    seek: Arc<AtomicU64>,
    worker: Option<JoinHandle<()>>,
}

impl Default for Player {
    fn default() -> Self {
        Self {
            shared: Arc::new(Mutex::new(Shared {
                state: "stopped",
                start: None,
                duration: 0.0,
                offset: 0.0,
                error: None,
            })),
            cancel: Arc::new(AtomicBool::new(false)),
            seek: Arc::new(AtomicU64::new(u64::MAX)),
            worker: None,
        }
    }
}
impl Player {
    pub fn status(&self) -> Status {
        let s = self.shared.lock().unwrap();
        Status {
            state: s.state.into(),
            elapsed: s.start.map_or(s.offset, |x| {
                (s.offset + x.elapsed().as_secs_f64()).min(s.duration)
            }),
            duration: s.duration,
            error: s.error.clone(),
        }
    }
    pub fn busy(&self) -> bool {
        self.worker.as_ref().is_some_and(|w| !w.is_finished())
    }
    pub fn start(&mut self, score: Score) -> Result<()> {
        self.start_at(score, 0.0)
    }
    pub fn start_at(&mut self, score: Score, offset: f64) -> Result<()> {
        validate_position(offset, score.duration)?;
        if self.busy() {
            return Err("演奏中です。停止してから再生してください".into());
        }
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
        self.cancel.store(false, Ordering::Relaxed);
        self.seek.store(u64::MAX, Ordering::Relaxed);
        {
            let mut s = self.shared.lock().unwrap();
            s.state = "preparing";
            s.start = None;
            s.duration = score.duration;
            s.offset = offset;
            s.error = None;
        }
        let shared = self.shared.clone();
        let cancel = self.cancel.clone();
        let seek = self.seek.clone();
        self.worker = Some(thread::spawn(move || {
            let result = std::panic::catch_unwind(|| run(score, offset, &cancel, &seek, &shared))
                .unwrap_or_else(|_| Err("演奏スレッドでエラーが発生しました".into()));
            let mut s = shared.lock().unwrap();
            s.state = if result.is_ok() { "stopped" } else { "error" };
            s.error = result.err();
            if let Some(start) = s.start {
                s.offset = (s.offset + start.elapsed().as_secs_f64()).min(s.duration);
            }
            s.start = None;
        }));
        Ok(())
    }
    pub fn seek_to(&self, seconds: f64) -> Result<()> {
        let shared = self.shared.lock().unwrap();
        validate_position(seconds, shared.duration)?;
        if !matches!(shared.state, "preparing" | "playing") {
            return Err("現在演奏していません".into());
        }
        self.seek.store(seconds.to_bits(), Ordering::Relaxed);
        Ok(())
    }
    pub fn stop(&self) {
        self.cancel.store(true, Ordering::Relaxed);
    }
    pub fn wait(&mut self) {
        if let Some(w) = self.worker.take() {
            let _ = w.join();
        }
    }
}
impl Drop for Player {
    fn drop(&mut self) {
        self.stop();
        self.wait();
    }
}

struct Prepared {
    start: f64,
    end: f64,
    hz: f64,
    packet: [u8; 4],
}
struct Cursor {
    index: usize,
    last: Option<usize>,
    pending: Option<Instant>,
    refresh: Instant,
}
fn validate_position(seconds: f64, duration: f64) -> Result<()> {
    if !seconds.is_finite() || seconds < 0.0 || seconds > duration {
        return Err("再生位置は曲の範囲内の秒数で指定してください".into());
    }
    Ok(())
}
fn run(
    score: Score,
    mut offset: f64,
    cancel: &AtomicBool,
    seek: &AtomicU64,
    shared: &Mutex<Shared>,
) -> Result<()> {
    if offset >= score.duration {
        return Ok(());
    }
    let api = HidApi::new()?;
    let available = api.discover();
    let mut devices = Vec::new();
    let mut timelines = Vec::new();
    for timeline in score.timelines {
        if cancel.load(Ordering::Relaxed) {
            return Ok(());
        }
        let info = available
            .iter()
            .find(|d| d.name == timeline.device)
            .ok_or_else(|| format!("必要なデバイスがありません: {}", timeline.device))?;
        devices.push(api.open_device(info)?);
        timelines.push(
            timeline
                .events
                .into_iter()
                .map(|e| Prepared {
                    start: e.start,
                    end: e.end,
                    hz: e.hz,
                    packet: encode_rumble(e.hz, e.amp),
                })
                .collect::<Vec<_>>(),
        );
    }
    let mut start = Instant::now();
    let mut cursors: Vec<_> = devices
        .iter()
        .map(|_| Cursor {
            index: 0,
            last: None,
            pending: None,
            refresh: start,
        })
        .collect();
    {
        let mut s = shared.lock().unwrap();
        s.state = "playing";
        s.start = Some(start);
    }
    let tick = Duration::from_millis(5);
    let mut next = start;
    while !cancel.load(Ordering::Relaxed) {
        let now = Instant::now();
        let requested = seek.swap(u64::MAX, Ordering::Relaxed);
        if requested != u64::MAX {
            offset = f64::from_bits(requested);
            start = now;
            for ((device, events), cursor) in devices.iter_mut().zip(&timelines).zip(&mut cursors) {
                device.rumble(&NEUTRAL)?;
                cursor.index = events.partition_point(|e| e.end <= offset);
                cursor.last = None;
                cursor.pending = None;
                cursor.refresh = now;
            }
            let mut s = shared.lock().unwrap();
            s.offset = offset;
            s.start = Some(start);
        }
        let elapsed = offset + now.duration_since(start).as_secs_f64();
        if elapsed >= score.duration {
            break;
        }
        for ((device, events), cursor) in devices.iter_mut().zip(&timelines).zip(&mut cursors) {
            if cancel.load(Ordering::Relaxed) {
                break;
            }
            while cursor.index < events.len() && elapsed >= events[cursor.index].end {
                cursor.index += 1;
            }
            let current = events
                .get(cursor.index)
                .filter(|e| e.start <= elapsed)
                .map(|_| cursor.index);
            if current != cursor.last {
                let retrigger = current
                    .zip(cursor.last)
                    .is_some_and(|(a, b)| events[a].hz == events[b].hz);
                cursor.pending = None;
                if let Some(i) = current {
                    if retrigger {
                        device.rumble(&NEUTRAL)?;
                        cursor.pending = Some(now + Duration::from_millis(3));
                    } else {
                        device.rumble(&events[i].packet)?;
                    }
                } else {
                    device.rumble(&NEUTRAL)?;
                }
                cursor.last = current;
                cursor.refresh = now;
            } else if let Some(i) = current {
                let ready = cursor.pending.is_some_and(|due| now >= due);
                if ready
                    || (cursor.pending.is_none()
                        && now.duration_since(cursor.refresh) >= Duration::from_millis(15))
                {
                    device.rumble(&events[i].packet)?;
                    cursor.pending = None;
                    cursor.refresh = now;
                }
            }
        }
        next += tick;
        let now = Instant::now();
        if next <= now {
            next = now + tick;
        }
        thread::sleep(next.saturating_duration_since(now));
    }
    // RAII sends neutral packets and closes every handle, including on an early error.
    Ok(())
}
