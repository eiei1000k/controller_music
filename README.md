# Controller Music Studio

Joy-Con / Nintendo Switch ProコントローラーのHD振動で音楽を演奏する、専用ビジュアルシーケンサーです。

バックエンドは **Rust**、編集画面は **HTML / CSS / JavaScript + Canvas**。Rust版の実行にPythonやNode.jsは不要です。ブラウザーから操作し、音符の配置・パート割り当て・曲の保存・演奏をコード編集なしで行えます。

初版の編集画面とRustエンジンを実装しています。macOSでビルド・オフラインテスト済みです。実機演奏、Windowsでの実行、ブラウザー上での操作は未検証です。開発時の実行環境ではローカルポートの待ち受けが禁止されているため、HTTP統合テストはスキップされています。

## 起動

ビルドにはRustのstableツールチェーンとOSのCリンカーが必要です。初回ビルドでは依存パッケージ取得のためインターネット接続が必要です。

リポジトリのルートで実行します。

```sh
cargo run --release -- studio
```

ブラウザーで **http://127.0.0.1:8765** を開きます。終了は起動したターミナルで `Ctrl+C` です。

一度ビルドした後は、実行ファイルだけで起動できます。

```sh
# macOS / Linux
./target/release/controller-music studio
```

```powershell
# Windows
.\target\release\controller-music.exe studio
```

別のポートを使う場合は `studio 8766` のように指定してください。HTML・CSS・JavaScriptは実行ファイルに埋め込まれるため、画面を変更した後は再ビルドが必要です。

## 操作

画面はLogic Proを参考に、上部のトランスポート、左側のインスペクター、上段の全パート概要、下段のピアノロールで構成しています。Joy-Con Lはネオンブルー、Rはネオンレッドで表示します。概要のパートをクリックすると、下段でそのパートの音符を編集できます。概要は選択・確認用で、リージョンの移動や分割には対応していません。

「インスペクター」で左パネルの表示を切り替えられます。全パート概要とピアノロールは、それぞれ横方向のズームを調整できます。

パネルの境界にマウスを合わせるとリサイズカーソルに変わります。ドラッグでインスペクター幅、トラック一覧幅、トラック／ピアノロールの高さ比率、音符設定欄の幅を変更できます。ダブルクリックで該当の比率を初期値に戻せます。境界にTabキーでフォーカスした場合は矢印キーでも調整できます。ドラッグ中のEscは変更を取り消します。

上部の「PC試聴音量」は0〜100%で調整でき、0%でミュートになります。試聴中にも変更でき、Joy-Conの振動強度や保存する楽譜には影響しません。パネル比率と試聴音量は、このブラウザーの同じURLで次回も復元します。

| 操作 | 方法 |
|---|---|
| 音符を配置 | ピアノロールの空白をクリック |
| 音程・位置を変更 | 音符をドラッグ。またはピアノロール左の「ノート」で編集 |
| 音符の長さを変更 | 音符の右端をドラッグ。または長さを数値入力 |
| 音符を削除 | 右クリック、Delete、または削除ボタン |
| パートを増やす | 「パートを追加」 |
| 実機を割り当て | パート設定の「出力先」で L1 / R1 / P1 などを選択 |
| パーカッション | 表示モードを切り替え、K / S / H / T を配置 |
| テンポ変更 | BPM欄、またはTEMPO MAPの「テンポ変更」 |
| PCで音程確認 | 「PC試聴」。音色は実機の再現ではありません |
| 実機で演奏 | Bluetooth接続 → 「接続確認」 → 「Joy-Con演奏」 |
| 保存 | 「JSONを保存」。外部SEQ不要の自己完結した楽譜をダウンロード |
| 読み込み | 「開く」でJSONを選択、またはSONG LIBRARYから既存曲を選択 |
| 元に戻す | Ctrl/Cmd + Z。やり直しはCtrl/Cmd + Shift + Z |
| 試聴／停止 | Space |

- ブラウザーのローカルストレージにも自動保存します。ブラウザーデータ削除・異なるポートやブラウザーへの切り替えで引き継げなくなるため、保存用にはJSONを書き出してください。
- 演奏中の編集は停止後に行ってください。初版は曲の先頭からの再生・停止に対応します。
- ピアノロールの小節線は4/4表示です。音符の長さ・テンポ位置は四分音符を1拍とします。
- 1台につき1パート・同時1音です。和音は複数のコントローラーに分配してください。
- Proコントローラーの左右には同じ振動を送ります。左右独立パートには未対応です。
- 音域別の振幅補正をONにすると実際の振幅は最大0.35になります。
- MIDI入出力、オーディオ録音、VST、ミキサー、ループ／途中再生はまだ実装していません。

## 実機用のHIDAPI

Rustエンジンは[HIDAPI](https://github.com/libusb/hidapi)の共有ライブラリを直接呼び出します。Pythonの`hidapi`パッケージはRust版では使用しません。共有ライブラリがない場合でも編集とPC試聴は使用できます。

### macOS

Homebrewを使用する場合:

```sh
brew install hidapi
```

標準の探索先は `/opt/homebrew/lib/libhidapi.dylib`、`/usr/local/lib/libhidapi.dylib`、実行ファイルと同じフォルダーです。

### Windows

[HIDAPI公式リリース](https://github.com/libusb/hidapi/releases)から実行ファイルのアーキテクチャに合う `hidapi.dll` を入手し、`controller-music.exe` と同じフォルダーに配置します。`hid.dll` は別のライブラリです。

### Linux / 独自の配置

Linuxでは `libhidapi-hidraw.so.0` または `libhidapi-libusb.so.0` をシステムに導入し、必要なHIDデバイスアクセス権を設定してください。Linuxでの実機動作は未検証です。

共通して環境変数 `CONTROLLER_MUSIC_HIDAPI` に共有ライブラリのフルパスを指定できます。

Nintendo VID `0x057E` の初代Joy-Con L (`0x2006`) / R (`0x2007`) / Proコントローラー (`0x2009`) を検出します。Joy-Con 2は対応対象に含めていません。デバイス名はパス順に付くため、再接続後に割り当てを確認してください。

## 曲データの互換性

従来の `notes` / `sequence` / `sequence_file` に対応しています。既存曲は `songs/` から読み込みます。別フォルダーを使う場合は `CONTROLLER_MUSIC_SONGS` を指定してください。

```json
{
  "title": "Example",
  "bpm": 120,
  "division": 16,
  "default_amp": 0.18,
  "amp_compensation": true,
  "tracks": [
    {
      "name": "Melody",
      "device": "L1",
      "notes": [
        {"note": "C4", "length": 4},
        {"note": "R", "length": 2},
        {"note": "G4", "length": 2}
      ]
    }
  ]
}
```

- `division` は全音符の分割数です。`division: 16` なら `length: 4` が四分音符1拍になります。
- 音名は `C4` / `C#4` / `Db4`、休符は `R` / `REST`、打楽器は `K` / `S` / `H` / `T` です。
- sequenceの例: `C4:4 R:2 G4:2 |`。`;` と `//` 以降はコメントです。
- `sequence_file` は曲JSONのフォルダーを基準に解決します。安全上、そのフォルダー外のファイルは読めません。
- ブラウザーの「開く」で選択するJSONは `notes` またはインライン`sequence`を使用してください。外部SEQを参照する曲は `songs/` に配置してSONG LIBRARYから開きます。
- 旧名 `L` / `R` / `P` は `L1` / `R1` / `P1` に正規化します。
- `assignment` の文字列エイリアスは読み込み時に解決します。従来の `pair_1: [...]` は割り当て処理には使用しません。
- `tempo_map: [{"at": 0, "bpm": 120}, {"at": 16, "bpm": 90}]` で途中のテンポ変更を指定できます。`at` の単位は四分音符の拍です。
- `amp` と `amp_compensation` は曲・パート・音符単位で指定できます。
- 同一デバイスへのトラック重複、無効なBPMや長さなどはエラーにします。最大64パート・100,000音符・1時間です。

## 構成と負荷の抑制

| ファイル | 責務 |
|---|---|
| `src/engine.rs` | 読み込み、正規化、楽譜検証、発音イベント生成 |
| `src/device.rs` | HIDAPI共有ライブラリ、振動パケット、デバイスの解放 |
| `src/player.rs` | 専用スレッドでの演奏、停止、持続音の更新 |
| `src/server.rs` | ループバック専用HTTPと画面/APIの提供 |
| `src/main.rs` | Studio / devices / check / play のCLI |
| `studio/` | 依存パッケージ不要の編集画面と曲編集モデル |
| `tests/` | 編集モデル、Python互換性、模擬HIDの異常系テスト |

演奏前に音名解析・タイムライン生成・振動パケット生成を済ませます。演奏スレッドでは準備したイベントを参照して送信し、画面処理やJSON解析を行いません。同音の再発音待ちをデバイスごとに管理し、他デバイスの送信を一律に待たせません。

送信判定は5ms周期、持続音の更新は15ms周期です。OSやBluetoothの遅延を保証する値ではありません。遅れた場合は過去のtickを大量に追いかけず、次回の判定へ進みます。画面は表示範囲をCanvasで描画し、停止中は連続アニメーションしません。

UIは既存ブラウザーで表示します。Rust実行ファイルの容量はブラウザーのメモリー消費を含みません。実機でのCPU・メモリー・タイミング測定は今後必要です。

通常終了、停止要求、デバイスオープン失敗、送信失敗で、開いたデバイスにニュートラル振動を送って閉じます。切断されたデバイスへの停止信号の到達や、プロセス強制終了時の後処理は保証できません。

## CLI / 検証

```sh
cargo run --release -- devices
cargo run --release -- check songs/notes_test.json
cargo run --release -- play songs/notes_test.json

cargo test
cargo clippy --all-targets -- -D warnings
node --test tests/*.test.js
cargo build
python3 -m unittest discover -s tests -p 'test_*.py' -v
```

Node.jsとPythonは上記の開発用テストでのみ使用します。Python互換性テストは全既存曲の発音イベントを比較します。macOS/LinuxのCコンパイラーがある環境では、テスト専用の模擬HIDライブラリで自然終了・停止・接続途中の失敗・送信失敗時の解放も確認します。HTTP統合テストはローカル待ち受けが許可された環境で実行してください。

## 従来のPython版

`main.py` / `music_engine.py` / `joycon_device.py` は互換性確認と移行用に残しています。従来どおり使う場合のみ `hidapi` Pythonパッケージを導入してください。

```sh
python -m pip install hidapi
python main.py --list-devices
python main.py songs/notes_test.json
```

従来CLIの既定曲は7台構成の`bubble`です。旧曲の`L` / `R`自動変換はRust版で実装しており、旧Python版には反映していません。
