# pshare

PowerPointの発表に同期して、現在のスライドの1つ前までを聴衆の手元で見返せるようにする。閲覧にはパスワードが必要。

- 公開していないページは、画像もリンクも配信しない。
- タイトルスライドは、発表を始める前から（パスワード入力後に）見られる。
- スライドを飛ばすと、飛ばした分も含めて現在の前まで公開する。前に戻っても公開範囲は縮まない。
- 最後のスライドは、終了画面へ進むか、最後のスライドでショーを終えたときに公開する。

## 初回の準備

### サーバー（Ubuntu）

`uv` と `tmux` が必要。

1. サブドメインのDNSを登録する。
2. このフォルダをサーバーに置き、`.env.example` を `.env` にコピーして、`PSHARE_TOKEN` と `PSHARE_DOMAIN` を書く。`.env` がなければ、次の手順でトークンだけが自動生成される。
3. `./deploy/start.sh` を実行する。`.env` の内容に合わせたCaddyの設定が表示されるので、Caddyfileに貼り付けて、Caddyを再読み込みする。

サーバーは `127.0.0.1:8765` で待ち受ける。設定は `.env` で変えられる（記入例は `.env.example`）。

| 変数 | 既定値 | 内容 |
|---|---|---|
| `PSHARE_TOKEN` | 必須 | 発表者用トークン（16文字以上） |
| `PSHARE_DOMAIN` | なし | 聴衆がアクセスするサブドメイン。Caddyの設定の表示に使う |
| `PSHARE_HOST` / `PSHARE_PORT` | `127.0.0.1` / `8765` | 待ち受け先。ポートを変えたらCaddyfileも合わせる |
| `PSHARE_DATA` | `data` | スライド画像と公開状態の保存先 |
| `FORWARDED_ALLOW_IPS` | `127.0.0.1` | CaddyをDockerなどで動かす場合の、Caddy側のIPアドレス |

### 発表用Mac

1. このフォルダで `uv tool install .` を実行する。
2. `~/.config/pshare/config.toml` を作り、`chmod 600` しておく。

   ```toml
   url = "https://slides.example.com"
   token = "サーバーの .env にある PSHARE_TOKEN の値"
   ```

3. PowerPointでファイルを開き、`pshare check スライド.pdf` を実行する。初回は「PowerPointを制御しようとしています」と出るので許可する。**発表当日より前に済ませること。** 許可はターミナルアプリごとに必要。

## 発表の手順

1. PowerPointの「ファイル > エクスポート」でPDFを書き出す。リンクを残すため「電子配布とアクセシビリティに最適」を選ぶ（この設定ではMicrosoftのオンラインサービスが使われる）。
2. 発表するファイルをPowerPointで開いたまま、確認する。

   ```sh
   pshare check スライド.pdf
   ```

   PDF内のリンク一覧が出る。足りないリンクがあれば、書き出し設定を見直す。PDFとPowerPointの枚数が合わない場合はエラーになる。
3. 公開を始める。表示されたURLとパスワードを聴衆に伝える。

   ```sh
   pshare start スライド.pdf                    # パスワードは自動生成
   pshare start スライド.pdf --password 合言葉   # 自分で決める
   ```

4. 普段どおりスライドショーを始める。ターミナルは開いたままにする。
5. 見せ終わったら `pshare stop`。サーバー上のスライドも削除される。止めるまでは公開が続く。

リハーサルで進めた公開範囲は元に戻せない。本番の前に `pshare start` をやり直す（パスワードとログイン状態も新しくなる）。

### 困ったとき

| 状況 | 対処 |
|---|---|
| 監視を止めた、ターミナルを閉じた | `pshare resume` |
| 自動で同期しない | `pshare goto 12`（12ページ目を表示中とみなし、11ページ目まで公開） |
| 全ページを公開したい | `pshare goto end` |
| ネットワークが切れた | そのままでよい。復旧後に最新の位置を送る |

## 開発

```sh
uv run pytest
PSHARE_TOKEN=0123456789abcdef PSHARE_INSECURE_COOKIE=1 uv run pshare-server
```

`PSHARE_INSECURE_COOKIE=1` は、HTTPSなしで手元から確認するときだけ使う。
