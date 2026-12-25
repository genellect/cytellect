# クラウド GPU で Cellpose を動かす

研究室の PC に GPU がなくても、Cellpose（核小体・細胞の自動検出）を実用的な速さで使うための設定。Cellpose の推論だけを、使ったときだけ課金されるクラウドの GPU（[Modal](https://modal.com)）で行う。画像の登録、核の検出（Fiji）、測定、統計、図、保存は、これまでどおり PC で行う。

| 項目 | 内容 |
|---|---|
| 対象 | クラウド GPU を設定する研究室の管理者。研究者は作業画面でログインして使う（[ログインでの利用](#ログインでの利用)） |
| 対応する版 | Windows 版。Docker 版は対応しない（[手順 4](#4-cytellect-に設定する)） |
| 費用 | Modal の Starter プラン（月額 0 円）と無料枠の範囲。支出の上限を 0 ドルにする |
| 管理者が行うこと | コンテナイメージの公開、Modal の登録、デプロイ、接続先と接続キーの配布 |

## 仕組み

1. 研究者が Cellpose を使う検出を実行すると、Cytellect は次のものをクラウド GPU に送る。
   - 検出に使う 1 チャンネルの画像
   - 核小体の検出では、採用済みの核のマスク
   - 検出条件
2. クラウド GPU は、PC と同じ `runner.py`・同じモデル・同じ版のライブラリで推論し、候補のラベル画像だけを返す。
3. Cytellect は返ってきた結果の版（runner・モデル・ライブラリのハッシュ）を確かめる。一致しない場合は結果を使わない。
4. 核への割り当て、境界の補正、測定は、PC で今までと同じ処理を行う。

ファイル名、作業名、実験条件、ほかのチャンネルは送らない。

## ログインでの利用

研究者が作業画面でログインした PC は、追加の設定なしで GPU を使う（[Windows版の手順 5](install-windows.ja.md#5-クラウド機能を有効にするログイン)）。

- PC は、Cellpose の要求を `https://api.cytellect.app/v1/cellpose`（環境変数 `CYTELLECT_CLOUD_URL` で変更できる）に、ログインで得た端末用のトークンを付けて送る。経路と本文は Modal のサーバーと同じ（`/health`、`/v1/cellpose`）。
- 中継サーバーが利用者の許可と月の上限を確かめ、Modal の接続キーを付けて転送する。研究室の PC には Modal の接続キーを置かない。
- Cellpose を選ぶと、PC は `/health` を呼んで GPU の起動を始め、起動中の `503`（`gpu_starting` など）の間は 2 分まで呼び直す。自動の起動は作業画面を開くたびに 1 回だけで、2 分で終わらなければ「再試行」を表示する。中継サーバーは起動を待つ時間も GPU の利用時間に数えるため、画面の利用量の近くにもそう表示する。推論も同じく、起動中の `502`〜`504` と、同じ利用者の別の検出が GPU を使っている間の `503 gpu_busy`（画面は「GPU を準備中…」）は 15 分まで再試行する。上限（`429`）と取り消し（`401`・`403`）は再試行しない。
- 返ってきた結果の版の照合（[仕組み](#仕組み)の 3）と、記録の `runtime.gpu` は、接続キーで使う場合と同じ。
- PC に `CYTELLECT_CELLPOSE_REMOTE_URL`（接続先と接続キーの設定）がある場合は、そちらを優先する。0.1.0-local.20 以前の PC、CI、開発環境は、これまでどおり動く。
- ログイン中は、PC に Cellpose の CPU 実行環境（`settings/cellpose.json`）があっても、クラウドの GPU を使う（Windows の配布物には CPU 実行環境がない）。ログインやログアウトの前後で同じ研究の検出が CPU と GPU に分かれることがあるため、どちらで処理したかは、解析版の記録の `execution_backend` と `gpu` で確かめる。一つの比較に、CPU と GPU の結果を混ぜない（[結果の記録](#結果の記録)）。
- PC は端末用のトークンを、ほかのインストールの設定と同じ `settings/cloud-account.json` に置く。リダイレクトには従わず、トークンと画像をほかの URL に送らない。

以下の[管理者の準備](#管理者の準備最初の-1-回)の手順 4（接続先と接続キーを研究者に配る方法）は、ログインのない版のための旧来の方法として残す。

## 費用の目安

Modal の Starter プラン（月額 0 円）を使う。

| 項目 | 目安 |
| --- | --- |
| 無料枠 | カードを登録すると毎月 30 ドル分（登録前は 1 ドル分）。使い残しは翌月に繰り越さない |
| GPU（NVIDIA L4） | 1 秒あたり 0.000222 ドル（1 時間で約 0.8 ドル）。CPU とメモリは別に秒単位 |
| 予備の GPU（NVIDIA A10） | 1 秒あたり 0.000306 ドル（1 時間で約 1.1 ドル）。L4 より約 38% 高い |
| 使い終わった後 | アイドル状態が 20 秒続くと自動停止（`infra/modal_cellpose.py` の `SCALEDOWN_SECONDS`）。処理中の要求がある場合、終了時に最大 1,800 秒の猶予を設ける。止まっている間は 0 円 |
| 1 視野あたり | 実測後に記載 |

**支出の上限（Spend limit）は必ず 0 ドルにする。** 無料枠を超える処理は止まり、請求は出ない。上限に達すると、その月は Cellpose が使えなくなる。上限を変えるのは、オーナーが決めた時だけ（[実装計画](drafts/cloud-migration/plan.md)の手順 4-12）。

PC 版が使うこのサーバーで同時に動くのは、GPU 1 枚のコンテナ 1 台と要求 1 件まで。Web アプリの解析は、別のアプリ `cytellect-analysis` で動かす（[実装計画](drafts/cloud-migration/plan.md)。まだない）。GPU は `gpu=["L4", "A10"]` で指定し、Modal は起動のたびに L4、A10 の順に割り当てを試みる。2 台を同時に起動する設定ではなく、どちらにも空きがなければ待ち続ける（[GPU の候補の指定](https://modal.com/docs/examples/gpu_fallbacks)）。

`target_concurrency=1` で処理中の要求を需要として扱い、停止処理に入った場合も `exit_grace_period=1800` で、クライアントの要求期限まで完了を待てるようにする。この猶予は常時起動の設定ではないが、終了待ち中も稼働分は課金対象。1,800 秒をすべて使った場合、GPU 分は L4 で約 0.40 ドル、A10 で約 0.55 ドルで、CPU・メモリ分は別（[料金](https://modal.com/pricing)、[Modal Server の設定](https://modal.com/docs/sdk/py/latest/App#server)）。

## 管理者の準備（最初の 1 回）

### 1. コンテナイメージを公開する

GitHub の Actions で「Cellpose GPU image」を `main` から実行する（`main` にマージした版の公開は、マージの許可で承認済み。[チーム開発ルール §7](team-development.md#7-本番公開と配布)）。完了すると、実行結果の概要にイメージの場所（`ghcr.io/genellect/cytellect-cellpose-gpu@sha256:…`）が表示される。`infra/modal_cellpose.py` の `IMAGE` を、この値にする。

中身は、公開しているコード、公開ライブラリ、公式の重み（`cpsam_v2`、BSD-3-Clause）と、独自に追加学習した核小体の重み（R1 / 375・R1 / 750）。パッケージは公開（Public）にする。独自の重みは今後公開しない方針だが、すでに公開しているこのパッケージは、本番が動き続けることを優先して公開のままにする（2026-12-20、オーナーの判断）。Modal と CI のイメージ作成は、このパッケージを認証なしで取得する。

### 2. Modal のアカウントを作る

1. GitHub アカウントの 2 段階認証を有効にしてから、[Modal](https://modal.com) に GitHub アカウントで登録する。プランは Starter。ほかのメンバーは招待しない。
2. Settings の Usage / Billing で、Spend limit を 0 ドル、Workspace budget を 30 ドルにする。この 2 つは Modal の画面でだけ変えられ、デプロイでは変わらない。
3. Settings の API Tokens でデプロイ用のトークン（`ak-…` と `as-…`）を作る。
4. Settings の Proxy Auth Tokens で接続用のトークン（`wk-…` と `ws-…`）を作る。研究室の PC は、これで GPU を呼び出す。

### 3. GitHub に登録してデプロイする

1. デプロイ用のトークンを、`main` に限定した環境 `modal-deploy` のシークレットに登録する（オーナーが GitHub の設定で行う）。
   1. リポジトリの Settings → Environments → New environment で `modal-deploy` を作る。**最初のデプロイより前に作る。** workflow が存在しない環境を参照すると、保護のない環境が自動で作られる。
   2. Deployment branches and tags を Selected branches and tags にし、`main` だけを追加する。
   3. 同じ画面の Environment secrets に、`MODAL_TOKEN_ID` と `MODAL_TOKEN_SECRET`（手順 2 の 3）を登録する。
   4. Settings → Secrets and variables → Actions の Repository secrets に同じ名前の値がある場合は、削除する。リポジトリ全体のシークレットは、どのブランチの workflow からも読めるため。
   5. `python3 scripts/dev.py doctor --owner` で、環境にトークンがあり、リポジトリ全体に残っていないことを確かめる。
2. GitHub の Actions で「Cellpose Modal deploy」を `main` から実行する（`main` にマージした版のデプロイは、マージの許可で承認済み。デプロイ後の受入で GPU の費用が発生する）。サーバーの URL（`https://genellect--cytellect-cellpose-cellposeserver.us-east.modal.direct`）は、ログの `Created Server CellposeServer` の行に表示される。Server 型の URL は `*.modal.run` ではなく `*.modal.direct` で、ログに出ていれば実行結果の概要にも記録する。

デプロイは `main` から Actions で行い、作業ディレクトリから本番に出さない（[公開の流れ](deployment.md)）。そのため、このサーバーのデプロイ用のトークンは GitHub の `modal-deploy` 環境のシークレットにだけ置き、研究室の PC には置かない。Web アプリは、環境ごとに別のサービスユーザーの鍵を使う（[手順書の鍵の一覧](drafts/cloud-migration/runbooks.md#4-鍵の一覧と交換)）。workflow はこの環境を指定して動くので、`main` 以外のブランチの workflow はトークンを読めない。環境にトークンがない間は、デプロイは認証の確認（`modal token info`）で止まる。Claude Code のクラウドセッションでは、Modal の CLI が使う gRPC が環境のプロキシを通らないため、ネットワークを制限しない環境でも `modal deploy` は接続できない（2026-11-16 に確認）。セッションからは Actions を起動して結果を確かめる。

### 4. Cytellect に設定する（旧来の方法）

ログインできる版では不要（[ログインでの利用](#ログインでの利用)）。ログインのない版、または接続キーを直接使う PC だけが行う。

**Windows 版**：セットアップ画面の「Cellpose用クラウドGPUの接続先」に手順 3 の URL を入れる。「接続キー」には、手順 2 の 4 の接続用トークンの ID と Secret を、**ピリオド（`.`）でつないで**入れる。

```
wk-…….ws-……
```

Cytellect はこの値を `Authorization: Bearer` として送り、Modal はこの形を受け付ける（[Modal の説明](https://modal.com/docs/guide/webhook-proxy-auth)）。ID だけ、Secret だけ、または別の記号でつなぐと、すべての要求が拒否される。

**Docker 版**：現時点では使えない。Docker 版の worker は、研究画像を外へ出さないため、ネットワークから切り離している（`compose.yaml` の `network_mode: none`）。worker にクラウド GPU の接続を許す設定は、安全設計の見直しとあわせて別に用意する。

### 5. 動作を確かめる

公開画像で、時間と結果を確かめる。研究画像は使わない。

```sh
CYTELLECT_CELLPOSE_REMOTE_URL=https://genellect--cytellect-cellpose-cellposeserver.us-east.modal.direct \
CYTELLECT_CELLPOSE_REMOTE_TOKEN=wk-…….ws-…… \
uv run python scripts/cellpose_remote_check.py --image fixtures/public/bbbc013/A01-dapi.tif --crop 320 \
  --skip-local --receipt cellpose-remote-check.json
```

記録（`cellpose-remote-check.json`）には、検出数、所要時間、GPU の種類だけが残る。画素やパスは残らない。PC に Cellpose の CPU 環境がある場合は `--skip-local` を外すと、PC の結果との一致度も記録する。

### 開発環境から使う

開発環境（`python3 scripts/dev.py serve`、[CONTRIBUTING](../CONTRIBUTING.md#外部サービス)）も、同じサーバーを使う。手順 2 の 4 の接続用トークンを ID と Secret に分け、作業環境の環境変数として登録する。

| 環境変数 | 値 |
| --- | --- |
| `CYTELLECT_MODAL_PROXY_KEY` | 接続用トークンの ID（`wk-…`） |
| `CYTELLECT_MODAL_PROXY_SECRET` | 接続用トークンの Secret（`ws-…`） |

`scripts/dev.py` は 2 つをピリオドでつないで接続キーにし、上の URL を接続先にする。`python3 scripts/dev.py doctor --live` は、この接続キーで `/health` を呼び、200 が返るかを確かめる。GPU の空きを待つため、起動にかかる時間は一定ではない。起動中と使用後の 20 秒も課金される。試験には公開画像だけを使う。

### 起動待ちと受入確認

停止中のサーバーへの最初の要求は `503 no upstreams available` を返し、これをきっかけに起動が始まる。コンテナができるまで、要求は保留されない（[Modal Servers](https://modal.com/docs/guide/servers#zero-to-one-scaling)）。`503` だけでは、GPU の割り当て待ち、起動の失敗、予算の上限のどれなのかは分からない。

1. Modal の画面で Containers・Logs・Usage を確かめる。`waiting to be scheduled on a GPU_L4 worker` は L4 の空き待ち。Usage では、無料枠の残りと予算の両方を見る。
2. 公開画像と解析画面を先に用意し、待つ時間の上限を決める。`/health` を送った回数・時刻（UTC）・HTTP の状態を記録する。GPU の割り当てまで長くかかることがあるため、短い確認だけで起動できないと判断しない。
3. `/health` が 200 を返したら、すぐに推論を始める。要求がないとアイドル 20 秒で停止するため、前に得た 200 を当てにしない。
4. 推論は決めた回数だけ送り、失敗も回数に含める。上限の時刻までに 200 が返らなければ、推論は未実行として記録する。推論の自動の再送、予算の引き上げ、承認していない GPU への変更はしない。実際に使われた GPU は、結果の `runtime.gpu` で確かめる。

ログに `Responses 0`・`Done` と、待ち受け中の `KeyboardInterrupt`／`Drained` が並んでいる場合は、要求を受ける前に通常どおり停止したと考えられる。Traceback が出ているだけで起動の失敗と決めず、終了の状態・処理件数・時刻をあわせて見る。GPU の割り当て、推論の成功、画面での採用と測定は、それぞれ別に確かめる。

## 送ったデータの扱い（Modal）

- Modal の Server 型で動かす。Modal の説明では、Server 型の送受信の中身は保存されず、そのままコンテナに渡される。入出力を最大 7 日間保存する Web Function 型は使わない（`tests/test_cellpose_modal.py` で固定している）。Web アプリの解析は Function 型を使うが、渡すのは番号と票（期限と署名のついた許可）だけにし、画像、名前、条件、結果を渡さない。
- サーバーは画像をメモリ上でだけ扱い、ログには処理時間だけを出す。Modal のログは Starter では 1 日で消える。
- Volume（保存領域）と memory snapshot（メモリの保存）は使わない。
- 最も注意すべきなのは、Modal のアカウントやデプロイ用トークンの乗っ取り。乗っ取られると、画像を記録する偽のサーバーに置き換えられるおそれがある。2 段階認証、メンバーを増やさないこと、このサーバーのデプロイ用トークンを `main` に限定した GitHub の環境（`modal-deploy`）のシークレットにだけ置くことで防ぐ。

## 別の方法：Hugging Face Inference Endpoints

同じイメージは、Hugging Face Inference Endpoints でも動く（Custom container、ポート `8080`、ヘルスチェック `/health`、NVIDIA L4 × 1、最小 0・最大 1、Protected）。ただし、自動停止までに最短 15 分かかり、その間も課金される。使うたびに最低でも 0.3 ドルほどかかるため、PoC では Modal を使う。接続キーには、Inference Endpoints を呼び出す権限だけを付けた fine-grained トークンを使う。

## 結果の記録

解析版の記録（`runtime`）に、次の項目が残る。

- `device`（`cuda`）、`precision`（`float32`）、`gpu`（GPU の種類）
- `execution_backend`：クラウドで処理したこと、接続先のホスト名、検出条件で指定されていた処理装置
- `service`：クラウド側の runner・サーバー・ライブラリ・モデルのハッシュ

GPU では、TF32 を使わない float32 と、決定的なアルゴリズムを指定する。ただし `warn_only=True` のため、決定的にできない演算は警告を出して続行する。GPU の種類の間や CPU との間で、結果が完全に一致するとは限らない。

L4 と A10 の結果が同等かどうかは、まだ確かめていない（[ロードマップ](roadmap.md)）。公開画像 6 枚で確かめる道具と基準は用意した（[クラウド移行の M1-2](drafts/cloud-migration/units-analysis.md#m1-2-最初の測定の道具gpu)。まだ動かしていない）。確かめるまでは、一つの科学的な比較に、異なる GPU の結果を混ぜない。どの GPU を使ったかは、記録の `gpu` で分かる。

同等性を確かめるときは、登録済みの同じ公開画像・モデル・パラメーター・親核のラベルを固定し、同じ GPU での繰り返しの再現性と、GPU 間の差を分けて記録する。記録するのは、領域を対応づけたマスクの一致度、検出数、分割・結合、面積・輝度の測定値、所要時間。ラベル番号の違いだけを、領域の違いとみなさない。受入基準は結果を見る前に決め、結果に合わせて変えない。これは GPU 間の数値の同等性の確認であり、生物学的な検出精度の評価ではない。

## 困ったとき

研究者の画面に表示される文言と、管理者が行う対処。

| 表示 | 対処 |
| --- | --- |
| 「クラウドGPUの接続キーが無効です」 | 接続用トークンが無効。手順 2 の 4 で作り直し、手順 4 の設定を直す |
| 「クラウドGPUの起動が時間内に完了しませんでした」 | 停止していた GPU の起動に時間がかかっている。数分おいて、もう一度実行する。月の無料枠を使い切った場合も起動しない（Modal の Usage を確認する） |
| 「クラウドGPUの版がこのCytellectと一致しません」 | Cytellect を更新した後は、同じ版のイメージを手順 1 で公開し、`IMAGE` を差し替えて手順 3 でデプロイし直す |
| 「クラウドGPUに接続できませんでした。ネットワーク接続を確認して…」 | ネットワークの接続と、手順 4 の URL を確認する |
| 推論中に `502` が返り、Modal に `Server has been draining for too long` が記録される | 処理中のコンテナが停止している。デプロイ済み設定の `target_concurrency=1` と `exit_grace_period=1800` を確認する。修正の反映には手順 3 の再デプロイが必要。再実行前にログで終了原因を確認し、GPU の要求回数に失敗分も含める |
| `/health` が数分以上 `503 no upstreams available` を返す | コンテナが動いていない。[起動待ちと受入確認](#起動待ちと受入確認)の手順 1 で、GPU の割り当て待ち、起動の失敗、無料枠や予算の上限を見分ける。`/health` が 200 にならなかった試行は、推論の成否に数えない |
| サーバーが起動しない（イメージを取得できない） | 手順 1 のパッケージが公開（Public）になっているか確認する |

## 関連文書

- [Windows版のインストールと更新](install-windows.ja.md)：研究者のログインと、接続先と接続キーを入力する旧来の手順
- [データ保護と運用](security.md)（英語）：研究データを外部へ送る範囲の設計


## 核小体のモデルを選ぶ

モデル選択に対応したアプリでは、核小体の「検出条件」→「核小体の検出モデル」から
「Cytellect 核小体モデル R1 / 750」「R1 / 375」「Cellpose-SAM（標準）」を選べる。
選択は解析条件と一緒に保存される。既存の解析条件は変わらず、標準モデルにも戻せる。
GPU イメージには 3 つの重みをビルド時に入れ、固定 revision・サイズ・SHA-256 を照合する。標準モデルは公式の配布元から取得する。核小体の 2 つの重みは、配布元のリポジトリが非公開のため、`infra/Dockerfile.cellpose-gpu` で固定した公開済みのイメージから取り出す。照合に合わないファイルがあれば、ビルドは失敗する。重みを追加・変更するときは、先にその重みを含むイメージを用意する。
解析中のダウンロードは行わない。

旧版アプリからの標準モデルの要求には、従来の digest 固定イメージから取り出した
runner をそのまま使い、そのハッシュを返す。追加学習モデルには新しい runner を使う。
どちらも同じコンテナ内で 1 要求ずつ処理し、モデルを切り替えると前のネットワークを解放する。
モデルの追加で GPU 台数・利用上限・外部送信する情報は増やさない。

### 公開イメージの固定（2026-11-01）

モデル選択を追加した [PR #184](https://github.com/genellect/cytellect/pull/184) の
`0dccdf73975605f22509012ea81acc9f0f981438` から、
[GPU イメージの公開 run 41315810570](https://github.com/genellect/cytellect/actions/runs/41315810570) で
次のイメージを公開した。`infra/modal_cellpose.py` はこの digest を参照する。

```text
ghcr.io/genellect/cytellect-cellpose-gpu@sha256:beaf5218535e20e18fda78cad406bf2c0fc6273bf5afaf6ae401f006ced306c5
```

標準モデルと R1 / 375・R1 / 750 の重みを含む。Modal への反映と公開画像での実行確認は、
この固定をマージしてから行う。公開済みという記録だけで、GPU での実行成功とはしない。

配備後の確認は GitHub に登録済みの Modal API 認証を `modal curl` で使う。
旧版クライアントのコードは、0.1.0-local.21 の公開済みソースコミット
`3090c044fe642b989d51c1c6acca1f4778ae3ea8` に固定し、可変タグから実行しない。
旧版コードを読む子プロセスには Modal の認証環境変数を渡さず、認証を扱う処理は
現在のレビュー済みの中継プロセスだけで行う。

GitHub Actions の配備では、最初に `modal token info` で認証を確認する。
`modal deploy` の出力を保存する pipeline には `pipefail` を指定し、配備の失敗を
成功として扱わない。ログに URL の行がないことは配備の失敗として扱わない（配備した Server は
次のステップで公開画像を使って確かめる）。`Token has expired` の場合は GitHub の Modal 認証を更新してから
再実行する。workflow のステップ表示だけでなく、配備ログと公開画像の実行記録で確認する。
