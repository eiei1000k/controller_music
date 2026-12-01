use crate::{
    device::{encode_rumble, HidApi, NEUTRAL},
    engine::Score,
    Result,
};
use serde::Serialize;
use std::{
    sync::{
        atomic::{AtomicBool, Ordering},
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
    error: Option<String>,
}
pub struct Player {
    shared: Arc<Mutex<Shared>>,
    cancel: Arc<AtomicBool>,
    worker: Option<JoinHandle<()>>,
}

impl Default for Player {
    fn default() -> Self {
        Self {
            shared: Arc::new(Mutex::new(Shared {
                state: "stopped",
                start: None,
                duration: 0.0,
                error: None,
            })),
            cancel: Arc::new(AtomicBool::new(false)),
            worker: None,
        }
    }
}
impl Player {
    pub fn status(&self) -> Status {
        let s = self.shared.lock().unwrap();
        Status {
            state: s.state.into(),
            elapsed: s
                .start
                .map_or(0.0, |x| x.elapsed().as_secs_f64().min(s.duration)),
            duration: s.duration,
            error: s.error.clone(),
        }
    }
    pub fn busy(&self) -> bool {
        self.worker.as_ref().is_some_and(|w| !w.is_finished())
    }
    pub fn start(&mut self, score: Score) -> Result<()> {
        if self.busy() {
            return Err("演奏中です。停止してから再生してください".into());
        }
        if let Some(worker) = self.worker.take() {
            let _ = worker.join();
        }
        self.cancel.store(false, Ordering::Relaxed);
        {
            let mut s = self.shared.lock().unwrap();
            s.state = "preparing";
            s.start = None;
            s.duration = score.duration;
            s.error = None;
        }
        let shared = self.shared.clone();
        let cancel = self.cancel.clone();
        self.worker = Some(thread::spawn(move || {
            let result = std::panic::catch_unwind(|| run(score, &cancel, &shared))
                .unwrap_or_else(|_| Err("演奏スレッドでエラーが発生しました".into()));
            let mut s = shared.lock().unwrap();
            s.state = if result.is_ok() { "stopped" } else { "error" };
            s.error = result.err();
            s.start = None;
        }));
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
fn run(score: Score, cancel: &AtomicBool, shared: &Mutex<Shared>) -> Result<()> {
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
    let start = Instant::now();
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
        let elapsed = now.duration_since(start).as_secs_f64();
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
