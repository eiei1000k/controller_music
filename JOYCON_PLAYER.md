# Joy-Con Player

Web DAWとは独立した、Joy-Con演奏専用インターフェースです。

## 起動

```powershell
python main.py --player
```

曲を指定して開く場合:

```powershell
python main.py songs/my_song/my_song.json --player
```

または次のコマンドでも起動できます。

```powershell
python joycon_player.py songs/my_song/my_song.json
```

## 機能

- 曲JSONの選択
- 曲名、BPM、長さ、トラック数、必要なコントローラーの表示
- Joy-Con / Pro Controllerの接続スキャン
- HD振動による再生
- 再生進捗表示
- 再生途中の停止と全デバイスの振動停止

Web DAWの「SEQをZIP保存」で作成したZIPを展開し、中の曲JSONを選択すると、
同じフォルダー内の個別 `.seq` を読み込んで再生できます。
