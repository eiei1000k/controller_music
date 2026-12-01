use crate::{
    device::HidApi,
    engine::{self, Song},
    player::Player,
    Result,
};
use serde_json::{json, Value};
use std::{
    fs,
    io::{BufRead, BufReader, Read, Write},
    net::{TcpListener, TcpStream},
    path::{Path, PathBuf},
    sync::atomic::{AtomicBool, Ordering},
    time::Duration,
};

static SHUTDOWN: AtomicBool = AtomicBool::new(false);
pub fn shutting_down() -> bool {
    SHUTDOWN.load(Ordering::Relaxed)
}
#[cfg(unix)]
extern "C" fn shutdown(_: libc::c_int) {
    SHUTDOWN.store(true, Ordering::Relaxed);
}
#[cfg(windows)]
unsafe extern "system" fn shutdown(_: u32) -> i32 {
    SHUTDOWN.store(true, Ordering::Relaxed);
    1
}
pub fn install_shutdown_handler() {
    #[cfg(unix)]
    unsafe {
        libc::signal(libc::SIGINT, shutdown as *const () as usize);
        libc::signal(libc::SIGTERM, shutdown as *const () as usize);
    }
    #[cfg(windows)]
    {
        #[link(name = "kernel32")]
        extern "system" {
            fn SetConsoleCtrlHandler(
                handler: Option<unsafe extern "system" fn(u32) -> i32>,
                add: i32,
            ) -> i32;
        }
        unsafe {
            SetConsoleCtrlHandler(Some(shutdown), 1);
        }
    }
}

const MAX_BODY: usize = 4 * 1024 * 1024;
struct Request {
    method: String,
    path: String,
    body: Vec<u8>,
}
fn read_request(reader: impl Read, port: u16) -> Result<Request> {
    let mut reader = BufReader::new(reader);
    let mut line = String::new();
    reader
        .by_ref()
        .take(8192)
        .read_line(&mut line)
        .map_err(|e| e.to_string())?;
    let parts: Vec<_> = line.split_whitespace().collect();
    if parts.len() != 3 || !matches!(parts[0], "GET" | "POST") || !parts[2].starts_with("HTTP/1.") {
        return Err("未対応のHTTPリクエストです".into());
    }
    let method = parts[0].to_owned();
    let path = parts[1].to_owned();
    let mut headers = std::collections::BTreeMap::new();
    let mut size = line.len();
    loop {
        line.clear();
        let count = reader
            .by_ref()
            .take(8192)
            .read_line(&mut line)
            .map_err(|e| e.to_string())?;
        size += count;
        if count == 0 || size > 16_384 || !line.ends_with('\n') {
            return Err("HTTPヘッダーが不正です".into());
        }
        if line == "\r\n" || line == "\n" {
            break;
        }
        let (key, value) = line.split_once(':').ok_or("HTTPヘッダーが不正です")?;
        if headers
            .insert(key.trim().to_ascii_lowercase(), value.trim().to_owned())
            .is_some()
        {
            return Err("重複HTTPヘッダーです".into());
        }
    }
    let hosts = [format!("127.0.0.1:{port}"), format!("localhost:{port}")];
    let host = headers.get("host").ok_or("Hostが必要です")?;
    if !hosts.contains(host) {
        return Err("ローカルホストから接続してください".into());
    }
    if let Some(origin) = headers.get("origin") {
        if origin != &format!("http://{host}") {
            return Err("異なるサイトからの操作は受け付けません".into());
        }
    }
    if headers.contains_key("transfer-encoding") {
        return Err("チャンク転送は未対応です".into());
    }
    let length = headers
        .get("content-length")
        .map(|s| s.parse::<usize>())
        .transpose()
        .map_err(|_| "Content-Lengthが不正です")?
        .unwrap_or(0);
    if length > MAX_BODY {
        return Err("リクエストは4MB以下にしてください".into());
    }
    if method == "POST"
        && !headers
            .get("content-type")
            .is_some_and(|s| s.split(';').next() == Some("application/json"))
    {
        return Err("application/json が必要です".into());
    }
    let mut body = vec![0; length];
    reader.read_exact(&mut body).map_err(|e| e.to_string())?;
    Ok(Request { method, path, body })
}

fn respond(stream: &mut TcpStream, status: u16, kind: &str, body: &[u8]) {
    let reason = match status {
        200 => "OK",
        404 => "Not Found",
        _ => "Bad Request",
    };
    let _=write!(stream,"HTTP/1.1 {status} {reason}\r\nContent-Type: {kind}\r\nContent-Length: {}\r\nConnection: close\r\nCache-Control: no-store\r\nX-Content-Type-Options: nosniff\r\nContent-Security-Policy: default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; connect-src 'self'; img-src 'self' data:; media-src 'self' blob:; frame-ancestors 'none'\r\n\r\n",body.len());
    let _ = stream.write_all(body);
}

fn song_paths(root: &Path) -> Vec<PathBuf> {
    fn visit(path: &Path, root: &Path, out: &mut Vec<PathBuf>) {
        if let Ok(entries) = fs::read_dir(path) {
            for entry in entries.flatten() {
                let path = entry.path();
                if entry.file_type().is_ok_and(|t| t.is_symlink()) {
                    continue;
                }
                if path.is_dir() {
                    visit(&path, root, out);
                } else if path.extension().is_some_and(|x| x == "json")
                    && path.canonicalize().is_ok_and(|p| p.starts_with(root))
                {
                    out.push(path);
                }
            }
        }
    }
    let mut result = Vec::new();
    if let Ok(root) = root.canonicalize() {
        visit(&root, &root, &mut result);
    }
    result.sort();
    result
}

fn api(request: &Request, player: &mut Player, paths: &[PathBuf]) -> Result<Value> {
    #[derive(serde::Deserialize)]
    struct SongRequest {
        #[serde(flatten)]
        song: Song,
        #[serde(default)]
        start_seconds: f64,
    }
    #[derive(serde::Deserialize)]
    struct SeekRequest {
        seconds: f64,
    }
    let route = request.path.split('?').next().unwrap_or("");
    match (request.method.as_str(),route){
        ("GET","/api/songs")=>Ok(json!(paths.iter().enumerate().map(|(id,p)|json!({"id":id,"name":p.file_stem().unwrap_or_default().to_string_lossy()})).collect::<Vec<_>>())),
        ("GET","/api/song")=>{
            let id=request.path.split_once("?id=").and_then(|(_,s)|s.parse::<usize>().ok()).ok_or("曲番号が不正です")?;
            let path=paths.get(id).ok_or("曲が見つかりません")?;
            Ok(serde_json::to_value(engine::load_song(path)?).unwrap())
        },
        ("GET","/api/devices")=>{
            if player.busy(){return Err("接続確認は演奏停止後に行ってください".into());}
            Ok(json!(HidApi::new()?.discover()))
        },
        ("GET","/api/status")=>Ok(json!(player.status())),
        ("POST","/api/stop")=>{player.stop();Ok(json!({"ok":true}))},
        ("POST","/api/seek")=>{
            let seek:SeekRequest=serde_json::from_slice(&request.body).map_err(|e|e.to_string())?;
            player.seek_to(seek.seconds)?;Ok(json!({"ok":true}))
        },
        ("POST","/api/normalize"|"/api/compile"|"/api/play")=>{
            let input:SongRequest=serde_json::from_slice(&request.body).map_err(|e|format!("曲JSONが不正です: {e}"))?;
            let song=engine::normalize(input.song,None)?;
            if route=="/api/normalize"{return Ok(json!(song));}
            let score=engine::build_score(&song)?;
            if route=="/api/compile"{return Ok(json!(score));}
            player.start_at(score,input.start_seconds)?;Ok(json!(player.status()))
        },
        _=>Err("APIが見つかりません".into()),
    }
}

pub fn serve(port: u16) -> Result<()> {
    serve_with_browser(port, false)
}

fn open_browser(port: u16) -> std::io::Result<()> {
    let url = format!("http://127.0.0.1:{port}");
    #[cfg(windows)]
    let mut command = {
        let mut command = std::process::Command::new("cmd.exe");
        command.args(["/d", "/c", "start", "", &url]);
        command
    };
    #[cfg(not(windows))]
    let mut command = {
        let mut command = std::process::Command::new(if cfg!(target_os = "macos") {
            "open"
        } else {
            "xdg-open"
        });
        command.arg(&url);
        command
    };
    // Reap the short-lived browser launcher without blocking the HTTP loop.
    let mut child = command.spawn()?;
    std::thread::spawn(move || {
        let _ = child.wait();
    });
    Ok(())
}

pub fn serve_with_browser(port: u16, browser: bool) -> Result<()> {
    let listener = TcpListener::bind(("127.0.0.1", port))
        .map_err(|e| format!("ポート{port}を開けません: {e}"))?;
    let port = listener.local_addr().map_err(|e| e.to_string())?.port();
    listener.set_nonblocking(true).map_err(|e| e.to_string())?;
    install_shutdown_handler();
    let root = std::env::var_os("CONTROLLER_MUSIC_SONGS")
        .map(PathBuf::from)
        .unwrap_or_else(|| {
            let local = PathBuf::from("songs");
            if local.is_dir() {
                local
            } else if let Some(bundled) = std::env::current_exe()
                .ok()
                .and_then(|exe| exe.parent().map(|dir| dir.join("songs")))
                .filter(|dir| dir.is_dir())
            {
                bundled
            } else {
                PathBuf::from(env!("CARGO_MANIFEST_DIR")).join("songs")
            }
        });
    let paths = song_paths(&root);
    let mut player = Player::default();
    println!("Controller Music Studio: http://127.0.0.1:{port}\nCtrl+C で停止します。");
    if browser {
        if let Err(error) = open_browser(port) {
            eprintln!("ブラウザーを開けません: {error}。上記URLを手動で開いてください。");
        }
    }
    while !shutting_down() {
        let (mut stream, _) = match listener.accept() {
            Ok(s) => s,
            Err(e) if e.kind() == std::io::ErrorKind::WouldBlock => {
                std::thread::sleep(Duration::from_millis(20));
                continue;
            }
            Err(e) => return Err(e.to_string()),
        };
        let _ = stream.set_read_timeout(Some(Duration::from_secs(2)));
        let _ = stream.set_write_timeout(Some(Duration::from_secs(2)));
        let request = match read_request(&mut stream, port) {
            Ok(r) => r,
            Err(e) => {
                respond(
                    &mut stream,
                    400,
                    "application/json",
                    json!({"error":e}).to_string().as_bytes(),
                );
                continue;
            }
        };
        let asset = if request.method == "GET" {
            match request.path.as_str() {
                "/" => Some((
                    "text/html; charset=utf-8",
                    include_str!("../studio/index.html"),
                )),
                "/app.js" => Some((
                    "text/javascript; charset=utf-8",
                    include_str!("../studio/app.js"),
                )),
                "/model.js" => Some((
                    "text/javascript; charset=utf-8",
                    include_str!("../studio/model.js"),
                )),
                "/controls.js" => Some((
                    "text/javascript; charset=utf-8",
                    include_str!("../studio/controls.js"),
                )),
                "/style.css" => Some((
                    "text/css; charset=utf-8",
                    include_str!("../studio/style.css"),
                )),
                _ => None,
            }
        } else {
            None
        };
        if let Some((kind, body)) = asset {
            respond(&mut stream, 200, kind, body.as_bytes());
            continue;
        }
        if !request.path.starts_with("/api/") {
            respond(&mut stream, 404, "text/plain", b"Not found");
            continue;
        }
        match api(&request, &mut player, &paths) {
            Ok(value) => respond(
                &mut stream,
                200,
                "application/json",
                value.to_string().as_bytes(),
            ),
            Err(error) => respond(
                &mut stream,
                400,
                "application/json",
                json!({"error":error}).to_string().as_bytes(),
            ),
        }
    }
    player.stop();
    player.wait();
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    #[test]
    fn api_normalizes_legacy_names_and_compiles_without_hardware() {
        let request = Request {
            method: "POST".into(),
            path: "/api/normalize".into(),
            body: br#"{"bpm":120,"tracks":[{"device":"L","sequence":"A4:1"}]}"#.to_vec(),
        };
        let mut player = Player::default();
        let song = api(&request, &mut player, &[]).unwrap();
        assert_eq!(song["tracks"][0]["device"], "L1");
        let request = Request {
            method: "POST".into(),
            path: "/api/compile".into(),
            body: serde_json::to_vec(&song).unwrap(),
        };
        let score = api(&request, &mut player, &[]).unwrap();
        assert_eq!(score["duration"], 0.5);
        assert_eq!(score["timelines"][0]["events"][0]["hz"], 440.0);
        assert!(!player.busy());
    }
    #[test]
    fn invalid_song_requests_return_errors() {
        let mut player = Player::default();
        for body in [
            r#"{"bpm":0,"tracks":[{"device":"L1","sequence":"C4:1"}]}"#,
            r#"{"tracks":[{"device":"L1","sequence_file":"/etc/passwd"}]}"#,
            r#"{"division":0,"tracks":[{"device":"L1","sequence":"C4:1"}]}"#,
            r#"{"tempo_map":[{"at":0,"bpm":120},{"at":0,"bpm":80}],"tracks":[{"device":"L1","sequence":"C4:1"}]}"#,
        ] {
            let request = Request {
                method: "POST".into(),
                path: "/api/compile".into(),
                body: body.as_bytes().to_vec(),
            };
            assert!(api(&request, &mut player, &[]).is_err());
        }
    }
    #[test]
    fn validates_local_requests() {
        assert!(read_request(
            b"GET / HTTP/1.1\r\nHost: 127.0.0.1:8765\r\n\r\n".as_slice(),
            8765
        )
        .is_ok());
        assert!(read_request(
            b"POST /api/play HTTP/1.1\r\nHost: evil.test\r\nContent-Type: application/json\r\n\r\n"
                .as_slice(),
            8765
        )
        .is_err());
        assert!(read_request(
            b"POST /api/stop HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nContent-Type: text/plain\r\n\r\n"
                .as_slice(),
            8765
        )
        .is_err());
        assert!(read_request(b"POST /api/stop HTTP/1.1\r\nHost: 127.0.0.1:8765\r\nOrigin: https://evil.test\r\nContent-Type: application/json\r\n\r\n".as_slice(),8765).is_err());
    }
}
