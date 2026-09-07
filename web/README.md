# Controller Music Web Studio

曲の長さは初期16小節で、画面上の「曲の長さ」から最大40小節まで変更できます。
既存曲を開いた場合は、ノートとテンポ変更がすべて収まる長さへ自動的に拡張されます。

ブラウザのWeb Audio APIで鳴る、Controller Musicから独立したピアノロールDAWです。

`web/index.html` をブラウザで開くだけでも使えます。ローカルサーバーを使う場合は、
Pythonが利用できる環境でプロジェクトルートから次を実行します。

```powershell
python -m http.server 8080 -d web
```

その後 `http://localhost:8080` を開いてください。曲JSONの読み込み・保存、64分音符入力、
パーカッション、C0〜B6の音域、テンポオートメーション、Web Audioプレビューに対応しています。
