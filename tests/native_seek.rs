#![cfg(unix)]
use controller_music::{
    device::encode_rumble,
    engine::{build_score, normalize},
    player::Player,
};
use std::{
    fs,
    process::Command,
    time::{Duration, Instant},
};

#[test]
fn seek_forward_backward_into_notes_and_rests_without_reopening_device() {
    let folder = std::env::temp_dir().join(format!("controller-music-seek-{}", std::process::id()));
    fs::create_dir_all(&folder).unwrap();
    let library = folder.join(if cfg!(target_os = "macos") {
        "mock.dylib"
    } else {
        "mock.so"
    });
    let fixture =
        std::path::Path::new(env!("CARGO_MANIFEST_DIR")).join("tests/fixtures/mock_hidapi.c");
    let compiler = Command::new("cc")
        .args([
            if cfg!(target_os = "macos") {
                "-dynamiclib"
            } else {
                "-shared"
            },
            "-fPIC",
        ])
        .arg(fixture)
        .arg("-o")
        .arg(&library)
        .status()
        .expect("C compiler required for mock HID test");
    assert!(compiler.success());
    let log = folder.join("hid.log");
    // This integration test runs in its own process and only loads the mock library.
    std::env::set_var("CONTROLLER_MUSIC_HIDAPI", &library);
    std::env::set_var("CM_MOCK_LOG", &log);
    let song = normalize(
        serde_json::from_str(
            r#"{"bpm":60,"tracks":[{"device":"L1","sequence":"A4:10 R:10 C5:20"}]}"#,
        )
        .unwrap(),
        None,
    )
    .unwrap();
    let score = build_score(&song).unwrap();
    let packets: Vec<_> = score.timelines[0]
        .events
        .iter()
        .map(|e| {
            encode_rumble(e.hz, e.amp)
                .iter()
                .map(|b| format!("{b:02x}"))
                .collect::<String>()
        })
        .collect();
    let mut player = Player::default();
    player.start_at(score, 22.0).unwrap();
    let wait = |condition: &dyn Fn() -> bool| {
        let deadline = Instant::now() + Duration::from_secs(3);
        while !condition() {
            assert!(Instant::now() < deadline, "playback condition timed out");
            std::thread::sleep(Duration::from_millis(5));
        }
    };
    wait(&|| {
        fs::read_to_string(&log)
            .unwrap_or_default()
            .contains(&packets[1])
    });
    assert!(player.status().elapsed >= 22.0);
    player.seek_to(14.0).unwrap();
    wait(&|| {
        let s = player.status();
        s.elapsed >= 14.0 && s.elapsed < 16.0
    });
    assert!(fs::read_to_string(&log)
        .unwrap()
        .trim_end()
        .ends_with("STOP L"));
    player.seek_to(2.0).unwrap();
    wait(&|| {
        fs::read_to_string(&log)
            .unwrap_or_default()
            .contains(&packets[0])
    });
    assert!(player.status().elapsed < 5.0);
    assert!(player.seek_to(-1.0).is_err());
    assert!(player.seek_to(f64::NAN).is_err());
    assert!(player.seek_to(41.0).is_err());
    player.seek_to(40.0).unwrap();
    wait(&|| !player.busy());
    player.wait();
    assert_eq!(player.status().elapsed, 40.0);
    let text = fs::read_to_string(&log).unwrap();
    assert_eq!(text.matches("OPEN L").count(), 1);
    assert!(text.ends_with("STOP L\nCLOSE L\n"));
    assert!(player.seek_to(0.0).is_err());
    drop(player);
    fs::remove_dir_all(folder).unwrap();
}
