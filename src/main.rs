use controller_music::{
    device::HidApi,
    engine::{build_score, load_song},
    player::Player,
    server, Result,
};
use std::path::PathBuf;

fn run() -> Result<()> {
    let args: Vec<_> = std::env::args().skip(1).collect();
    match args.first().map(String::as_str).unwrap_or("studio") {
        "studio" => {
            let options: Vec<_> = args.iter().skip(1).filter(|arg| *arg != "--open").collect();
            if options.len() > 1 {
                return Err("studio [port] [--open] を指定してください".into());
            }
            let port = options
                .first()
                .map(|s| {
                    s.parse::<u16>()
                        .map_err(|_| "ポート番号が不正です".to_owned())
                })
                .transpose()?
                .unwrap_or(8765);
            server::serve_with_browser(port, args.iter().any(|arg| arg == "--open"))
        }
        "devices" => {
            println!(
                "{}",
                serde_json::to_string_pretty(&HidApi::new()?.discover()).unwrap()
            );
            Ok(())
        }
        "check" | "play" => {
            let path = PathBuf::from(args.get(1).ok_or("曲JSONのパスを指定してください")?);
            let song = load_song(&path)?;
            let score = build_score(&song)?;
            if args[0] == "check" {
                println!("{}", serde_json::to_string(&score).unwrap());
            } else {
                server::install_shutdown_handler();
                let mut player = Player::default();
                player.start(score)?;
                while player.busy() {
                    if server::shutting_down() {
                        player.stop();
                    }
                    std::thread::sleep(std::time::Duration::from_millis(50));
                }
                player.wait();
                if let Some(error) = player.status().error {
                    return Err(error);
                }
            }
            Ok(())
        }
        "help" | "--help" | "-h" => {
            println!("Controller Music\n  controller-music studio [port] [--open]  編集画面 (既定:8765)\n  controller-music devices        実機一覧\n  controller-music check song.json 楽譜検証\n  controller-music play song.json  実機演奏");
            Ok(())
        }
        _ => Err("不明なコマンドです。--help を参照してください".into()),
    }
}
fn main() {
    if let Err(error) = run() {
        eprintln!("エラー: {error}");
        std::process::exit(1);
    }
}
