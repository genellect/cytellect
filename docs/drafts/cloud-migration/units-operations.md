# クラウド移行：作業の仕様（公開、監視、試験、文書）

[実装計画](plan.md)の作業のうち、環境への反映、記録、監視と停止、通しの試験、速さの測定、PC 版への反映、利用者向けの説明の仕様。1 つの節が 1 つの PR になる。進め方の決まりは[計画 §4](plan.md#4-進め方の決まり)、名前・値・形は[契約](contracts.md)、試験の番号は[試験](tests.md)、環境の操作は[手順書](runbooks.md)にある。

行番号は `757d2f60`。ずれていたら、書いてある関数か文で探す。

### N1 規則と文書の計画部分を直す

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 0 | 0-5 | 小 | 0-1 の決定。一部の文は 0-3 の決定（表に書いた） | なし（文書だけ） |

**目的** クラウドの提供先、費用の枠、保存期間の方針について、計画と矛盾する規則と文書を残さない。

**分け方** 直す時期で 3 つに分け、混ぜない。
- 計画と規則の文は、この作業で直す（下の表 1）。
- いまの動きを説明する文は、動きを変える PR で直す（下の表 2）。先に直すと、文書が事実と違ってしまう。
- 利用者向けの説明は、事実になる日に直す（W25-1、W25-2）。

**変えるもの：表 1（この作業で直す文）** 行番号は、この計画を足した時のもの。「…」は、金額とモデルの名前を省いた所。英語の文書には英語で書く。

| 場所 | いまの文 | 新しい文 | 先に要る判断 |
|---|---|---|---|
| `AGENTS.md:21`、`docs/development-principles.md:21` | 解析基盤のクラウド（AWS、Hugging Face、Modal）への移行と、完全な Web アプリ化 | 解析基盤のクラウドへの移行と、完全な Web アプリ化（画面と画像は Cloudflare、操作は東京の Google Cloud、解析は Modal。`docs/drafts/cloud-migration/plan.md` へのリンクを付ける） | 0-1 |
| `docs/development-principles.md:64` | 有料サービスや外部の基盤（AWS、Hugging Face、Modal など）の採用・移行は、オーナーの判断を経て別の変更として進める。 | 有料サービスや外部の基盤の採用・移行は、オーナーの判断を経て別の変更として進める。クラウドの構成は、実装計画で承認したものだけを使う。 | 0-1 |
| `AGENTS.md:48`、`docs/team-development.md:81-83` と英語の `:170-172`、`docs/deployment.md:3` | 自動の経路は「公開サイト、EXE の自動配布、Microsoft Store への提出」。手順が残る経路は「AI の中継 Worker、Cellpose の GPU サーバー、公開デモの作り直し、Docker 版など」 | 自動の経路に「Web アプリのテスト環境」、手順が残る経路に「Web アプリの本番環境」を足す | 0-1 |
| `AGENTS.md:49`、`docs/development-principles.md:102`、`docs/team-development.md:84` と英語の `:173` | ロールバックには、いつも個別の指示が要る | 「ロールバック」の後に「（Web アプリの公開で自動の確認に落ちた時に、直前の版へ戻す場合と、テスト環境の場合を除く）」を足す | 0-3（自動の切り戻し）。決まるまで変えない |
| `docs/team-development.md:65` と英語の `:154` | 非公開データの保管場所は「研究室が管理するストレージ（checkout の外）」だけ | 文末に「その研究室が使う Web アプリにも置く」を足す（始めの版にあった、了承を条件にする文は、N2 で消した） | 0-1 |
| `docs/hosting-costs.ja.md:9` | Cloudflare（中継サービス）は、無料プランの範囲に収める。 | Cloudflare（中継サービスと、Web アプリの入口）は、手順 4-8 で入口を有料プランにするまで、無料プランの範囲に収める。画像の保管（R2）は、段階 2 まで無料の範囲（10 GB）に収め、段階 3 からは、超えた月に、超えた量の分を払う。 | 0-1 |
| `docs/hosting-costs.ja.md:11` | GPU（Cellpose）は、Modal の無料枠の内に収める。 | Modal（PC 版の GPU と、Web アプリの解析）は、いまの上限の内に収める。PC 版、検証、本番の枠は、アプリの側で分けて数える。 | 0-1 |
| `docs/hosting-costs.ja.md:16-24` の表 | Google Cloud、R2、Supabase、PlanetScale、Sentry の行がない | 5 行を足す。「何に払うか」だけを書き、上限の列は「値は別紙」にする | 0-1 |
| `docs/hosting-costs.ja.md:45-118` | 2026-10-03 の構成の比較。いまの計画と違う結論を含む | `docs/archive/hosting-comparison-2026-10-03.md`（新規）へ移し、`docs/archive/README.md` に 1 行足す | なし |
| `docs/cloud-gpu.ja.md:50` | 支出の上限（Spend limit）は必ず…にする。 | 文末に「上限を変えるのは、オーナーが決めた時だけ（実装計画の 4-12）」を足す | 0-1 |
| `docs/cloud-gpu.ja.md:52` | 同時に動くのは、GPU 1 枚のコンテナ 1 台と要求 1 件まで。 | 「PC 版が使うこのサーバーで」を文頭に足し、「Web アプリの解析は、別のアプリ `cytellect-analysis` で動く」を続ける | 0-1 |
| `docs/cloud-gpu.ja.md:81`、`:137` | デプロイ用のトークンは GitHub の `modal-deploy` 環境のシークレットにだけ置き | 「このサーバーの」を足し、「Web アプリは、環境ごとに別のサービスユーザーの鍵を使う（手順書の鍵の一覧）」を続ける | 0-1 |
| `docs/cloud-gpu.ja.md:134` | 入出力を最大 7 日間保存する Web Function 型は使わない | 「Web アプリの解析は Function 型を使うが、渡すのは番号と票だけにし、画像、名前、条件、結果を渡さない」を続ける | 0-1 |
| `docs/architecture.md:13-16` の右の列 | 後で替える候補。DB は「PostgreSQL adapter/migrations」など | 実装計画の作業の番号に替える（利用者 W05・W06、DB K2、ファイル K4・K5、ジョブ K6・K12）。左の列は、いまの実装なので残す | 0-1 |
| `docs/deployment.md:13-46` | 常時動かすサーバー 1 台を選び、SQLite と Docker Compose で公開する手順 | 上の archive の文書へ移す。代わりに「Web アプリは実装計画に従う。`compose.yaml` は、研究室が自分のサーバーで動かす時に使う」と書く | 0-1 |
| `docs/requirements.md:8`（P02）、`:79`（T01）、`:80`（T02）、`:83`（T05）、`:84`（T06）、`:86`（T08）、`:87`（T09） | 招待制、SQLite、サーバー 1 台、同時 1 件、招待コード、24 時間の保存 | 各行に「PC 版と自分のサーバーで動かす版」の範囲を足し、新しい節「Web service」（下の WS-01 から WS-07）を足す | 0-1。T09 は 0-3（保存の期間）も |
| `docs/requirements.md:98`（D07）、`:126`（T11）、`:133`（L04） | 将来は Supabase の利用者と保管を使う。公開は Vercel だけ | D07 は「実装計画に替えた」と書く。T11 に、検証と本番への反映を足す。L04 に、夜間の処理で消すことを足す | 0-1 |
| `docs/security.md:84-90` | 公開サーバーの設定。画面は Vercel、API は同じドメイン | 節の最初に「自分のサーバーで動かす研究室のための設定。Web アプリは実装計画に従う」と足す | なし |
| `docs/roadmap.md:48`、`:231`、`:235`、`:254` | 移行先の候補、ホスト型の条件、今後の機能、既定は 24 時間 | `:48` は `AGENTS.md:21` と同じ文にする。`:231` は、実装計画の段階 2 の合格の基準へのリンクにする。`:235` は、段階の番号（アカウントは 1、チームは 4、決済は 5）を書く。`:254` に「自分のサーバーで動かす版の」を足す | 0-1 |
| `docs/drafts/llm-assistant/plan.md:49`、`:58`、`:67` | クラウドに研究データを保存しない。対話の進行は PC 側に置く | 「PC 版では」を足し、「Web アプリでは、東京の API が同じ実装で対話を進め、研究データは本番環境に置く」を続ける | 0-1 |
| `docs/local.md:266` | 将来のホスト型の条件。費用の比較へのリンク | リンクを実装計画に替える | なし |

**仕様：`docs/requirements.md` に足す節**（英語で書く。ここでは中身だけを示す）
- WS-01 画面と API は 1 つの住所。画面は静的なファイル、API は東京で動く。
- WS-02 測定、検出、統計、作図は PC 版と同じ実装。クラウドだけの計算を作らない。
- WS-03 ログインは Google と Cookie。最後に使ってから 90 日で切れる。データは研究室ごとに分け、別の研究室には「見つからない」と返す。
- WS-04 画像はブラウザーから非公開の保管先へ直接送り、SHA-256 を確かめてから登録する。一時的な住所は 15 分で切れる。
- WS-05 応答を共用のキャッシュに置かない（T08 と同じ）。解析の台には、鍵を渡さない。
- WS-06 解析は消すまで残す。消した後の期間は 0-3 の決定に従う（おすすめは、戻せるのが 14 日、完全に消えるのが 30 日以内）。
- WS-07 受け付ける画像を一覧で制限しない。研究室の画像をいつ使い始めるかは、その研究室が決める（始めの版は「段階 2 の判定と 3-3 の了承の後だけ」。N2 で直した）。

**表 2（動きを変える PR で直す文）**

| 場所 | 中身 | 直す作業 |
|---|---|---|
| `docs/requirements.md:141-142`、`docs/security.md:94`、`:153`、`:161-164`、`docs/web.md:205` | loopback でない住所では、消すまで残す設定を断る（`api/config.py:126-128`） | `config.py` を変える作業（K7） |
| `docs/security.md:13`、`docs/web.md:199-204` | 画像はブラウザーから API へ直接送る | W13、W14 |
| `docs/security.md:43` | 推論サーバーの作り | K12（Web アプリの台の節を足す） |
| `docs/proposal-service.md:3`、`docs/ci.md:25-40`、`docs/security.md:72`、`SECURITY.md:157` と `SECURITY.en.md:157` | 中継サービスは CI から反映しない。Cloudflare の鍵は管理者の環境だけに置く | W20-2 |
| `docs/web.md:407` | Web の作り方は 2 つ | W02 |
| `docs/web.md:311-339`、`docs/deployment.md:5` | 公開サイトは Vercel | W27 |

**手順**
1. 0-1 の決定が記録されたことを確かめる。0-3 が決まっていなければ、表 1 の「0-3」の行を除いて進め、残した行を PR の「残る課題」に書く。
2. 表 1 を直す。行番号がずれていたら、「いまの文」で探す。
3. `grep -rnE "AWS、Hugging Face、Modal" AGENTS.md docs --include=*.md` が、`docs/archive` と計画の文書のほかに何も出さないことを確かめる。
4. `python3 scripts/dev.py check --related` を動かす（文書のリンクと公開ツリーの検査を含む）。

**完了の条件** 表 1 のうち判断が済んだ行がすべて直り、表 2 と W25 の行のほかに、計画と矛盾する文が残らない。

**戻し方** PR を元に戻す。動きは変わらない。

**注意**
- 文書どうしの、もとからある食い違いは、オーナーの資料に一覧がある。この作業では直さない。オーナーの判断を受けて、W25-1 より前に、別の PR で直す。
- `CLAUDE.md`、[docs/oss.md](../../oss.md#saas-で採用する手順) の SaaS の手順とモデルの記録、`docs/segmentation-models.ja.md:83-91` は、計画と矛盾しない。直さない。

### N2 画像の受け付け方と、確かめ方を見直す

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 0 | 0-5 | 小 | N1。オーナーの判断（2026-12-25、済み） | なし（文書だけ） |

**目的** 「登録済みの公開画像だけ」という前提と、研究室の画像を使う時の条件（了承、4 つの確認、置けないデータの一覧）を、計画、規則、文書からなくす。テスト環境を本番と同じに動かし、幅広い実画像で作り、確かめる決まりに替える。学習に使う画像にも、同じ決まりを当てはめる。

**直した理由** 計画の前の版では、どの環境でも、一覧にある少しの公開画像しか受け付けず、研究者の画像が初めて入るのは段階 3 だった。この形では、製品が少ない画像に合わせて作られ、研究者の画像で何が起きるかが、最後まで分からない。「防御的な制限を、製品の機能の設計に持ち込まない」という前からの原則（[開発の原則](../../development-principles.md#研究データと検証)）にも反していた。

**変えたもの** この計画の全部の文書、[幅広い実画像と、受け付けられる画像](units-images.md)（新規）、`AGENTS.md`、`docs/development-principles.md`、`docs/team-development.md`（日本語と英語）、`docs/requirements.md`（WS-07、WS-08）、`docs/roadmap.md`、`docs/segmentation-models.ja.md`、`README.md`。

**完了の条件** `grep -rnE "公開画像だけ|公開画像の一覧|uploads\.json" docs AGENTS.md README.md --include=*.md` に、CI と PR の記録、前の版の説明、公開デモ、N3 が直すもののほかが残らない。

**戻し方** PR を元に戻す。動きは変わらない。

### N3 一覧にない画像を断るしくみを消す

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 0 | 0-5 | 小（ほとんどが削除） | N2、K4-1 | なし（配布したものは、このしくみを使っていない） |

**目的** 画像を一覧で断るコードを、製品から消す。設定 1 つで、研究者の画像を断る環境ができないようにする。

**いまの動き** `CYTELLECT_UPLOAD_ALLOWLIST` に一覧を渡すと、画像と表を受け取る 5 つの所（`api/app.py` の 2 つ、`intake.py`、`regions.py`、`region_ome.py`）が、一覧にないファイルを 403 `unregistered_upload` で断る。共有の開発環境のために作った。

**変えるもの**
- 消す：`api/public_uploads.py`、`tests/test_public_uploads.py`、`api/config.py` の `upload_allowlist`、画面の 3 か所（`web/lib/api.ts`、`intake-record.ts`、`use-workspace-runtime.ts`）のコード `unregistered_upload`。
- 残す：CI と `dev.py public-inputs` が、用意した画像が記録と同じかを確かめること。名前を、受け付けの制限と読めないものに変える（`fixtures/public/uploads.json` は `workspace-inputs.json`、`scripts/check_public_uploads.py` は `check_workspace_inputs.py`）。
- 文書：`docs/security.md` の「Shared development environments」、`docs/generic-regions.md`、`docs/roadmap.md`、`docs/drafts/cloud-development/`（`plan.md` の R6 と WP5、`verification.md`）。

**試験** 一覧に入っていなかった公開の実画像を、確認と登録の 5 つの所すべてが受け付ける。`git grep -n "upload_allowlist\|unregistered_upload"` が、記録の文書のほかに何も出さない。

**完了の条件** 製品のどの設定でも、対応する形式の画像を、一覧を理由に断らない。

**戻し方** RB-1。

### N4 作り物の画像で試す機能を消す

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 0 | 0-5 | 中 | N3 | 前の画面（`/legacy`）の「合成データで試す」がなくなる |

**目的** 細胞を模した作り物の画像を、製品と試験からなくす。[開発の原則](../../development-principles.md#研究データと検証)は、細胞や核を模した画像を認めていない。

**いまの動き** `analysis/synthetic.py` が、楕円を並べた 3 色の画像を作る。`POST /v1/workspaces/{wid}/synthetic` が 6 視野を登録し、前の画面のボタン「合成データで試す」が呼ぶ。`CYTELLECT_DEMO` を付けると、この画像だけを受け付ける。試験と `scripts/container_smoke.py` の 12 個のファイルが、この画像を使っている。

**変えるもの**
- 消す：上の窓口、ボタン、`analysis/synthetic.py`、`CYTELLECT_DEMO`（`config.py`、`upload_guard.py`、`imports.py`、`local.py`、`compose.yaml`、答えの `demo`、コード `demo_accepts_synthetic_only` と `demo_uploads_disabled`）。計算機が作り物の画像の正解の輪郭（`synthetic-truth.npz`）を読む所と、そのためだけの核小体の検出（`masks.py` の `detect_nucleoli`）。
- 残す：DB の列 `fields.synthetic` と、前の画面の「合成」の表示。前に作った解析を読むため。前に作った画像をもう一度解析すると、ほかの画像と同じく Fiji が輪郭を引く。
- 試験は、公開の実画像か、計算の照合に使う最小の数値の配列に替える。替えられない試験は、何を確かめていたかを PR に書いて消す。前の形式の解析に渡す画像と輪郭は `tests/first_release.py` と `apps/web/tests/well-corners.ts` に置く。リポジトリに置ける NCL の実画像がないので、2 つ目の染色が要る所だけ、等しい間隔の四角の数値を使う。

**試験** `git grep -n synthetic_field` が何も出さない。替えた試験が、守っていた処理を外すと落ちる（替える前と同じ数だけ確かめる）。

**完了の条件** 製品に、細胞を模した画像を作る所がない。

**戻し方** RB-1。

### W20-1 API のイメージと、テスト環境の土台

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-9 | 中 | K2-2、K7、W03-1、W05-1 | なし。`local` は `api/cloud/` を読み込まない |

**目的** テスト環境と本番環境が同じ形で動くように、API のイメージ、コマンド、Cloud Run の設定をリポジトリのファイルにする。環境を作る操作は[手順書](runbooks.md#1-テスト環境を用意する)にある。

**いまの動き**
- `infra/Dockerfile.python` には、共通の段 `base`、PC と自分のサーバー向けの `api`、`worker` がある。`base` は利用者 10001 で動き、`/data` を作業場所にする（10〜14 行）。
- `cytellect` コマンドは `api/cli.py:10-57`。`local` だけを、引数の解析より前に別のモジュールへ渡す（11〜14 行）。`serve` は、記録を残さない設定で uvicorn を動かす（55〜57 行）。

**変えるもの**
- `infra/Dockerfile.python`：新しい段 `cloud-api` と、それに試験が使う部品と `tests/`、`fixtures/public/`、`scripts/cloud_measure.py` を足した段 `cloud-check`（本物の DB での試験と、東京からの測定に使う。K2-3、M1-1）。
- `scripts/image_notices.py`、`scripts/image_licenses/`（新規）：イメージの中身の版、ライセンス、ソースの場所を、組み立ての中で書き出す。ライセンスの読み方は `scripts/corresponding_source.py` と共有する。フォルダーには、配布元が付けていないライセンスの本文を置く。
- `api/cli.py`：`CYTELLECT_RUNTIME` が `cloud` の時だけ、ほかの何よりも先に `api/cloud/start.py` の `prepare()` を呼ぶ。`serve` に、`cloud` の時だけの引数を足す。
- `api/cloud/start.py`（新規）：秘密の値の読み込み。W22 が、ここに記録の設定を足す。
- `api/cloud/cli.py`（K2-2 が作る）：`check` を足す。
- `infra/cloud/run/api.json`、`migrate.json`、`nightly.json`（新規）：Cloud Run のサービス 1 つとジョブ 2 つの設定。
- `scripts/cloud_release.py`（新規）：`render`（設定のファイルに値を入れる）と `front`（入口の設定を、環境ごとの名前で書き出す）。ほかは W20-2 で足す。
- `scripts/cloud_check.py`（新規）：`page` と `closed`。標準ライブラリだけを使う。
- `services/proposal-worker/wrangler.staging.json`（新規）：検証用の中継サービスの設定。値を入れて作る `wrangler.generated.json` は、Git が無視する。
- `scripts/scan_secrets.py`：`--directory`（履歴の代わりに 1 つのフォルダーを調べる）と `--image`（`docker save` のファイルの中のイメージを調べる）。[手順書の鍵の表](runbooks.md#4-鍵の一覧と交換)の鍵と、アカウントの名前が入った住所を見つける規則も足す。
- `.github/workflows/ci.yml`：イメージを試すジョブ `cloud-image` と、画面のフォルダーの走査（`web`）。
- `tests/test_cloud_cli.py`、`tests/test_cloud_release.py`、`tests/test_cloud_check.py`、`tests/test_cloud_image.py`、`tests/test_image_notices.py`（新規）。`tests/test_scan_secrets.py`、`tests/test_cloud_boundary.py`、`tests/test_release_workflow.py`、`services/proposal-worker/scripts/deployment.test.mjs`、`services/app-worker/src/index.test.ts` に足す。

**仕様**

イメージの段。PC 版の Docker の段（`base`、`api`、`worker`）は変えず、そこからも始めない。`base` には、組み立ての道具と、API が使わない図の書体があるため。任意の依存 `cloud` は K2-2 が作った。

| 段 | 中身 |
|---|---|
| `cloud-python` | 公式の Python のイメージ。digest で固定する（新しい版への替え方は [CONTRIBUTING](../../../CONTRIBUTING.md#web-サービスのイメージ)） |
| `cloud-packages` | `uv sync --frozen --no-dev --no-editable --extra cloud` で `/opt/venv` を作り、モジュールを先にコンパイルする。`uv` とソースは、この段にだけある |
| `cloud-api` | `/opt/venv` と、`/app` に `LICENSE`、`NOTICE`、`THIRD_PARTY_NOTICES.txt`、`runtime-entrypoint.py`。利用者 10001。設定は `CYTELLECT_RUNTIME=cloud`、`CYTELLECT_DATA_DIR=/tmp/cytellect`（`TMPDIR` と `MPLCONFIGDIR` もその中）、`CYTELLECT_CODE_REVISION`。版は `--build-arg CYTELLECT_CODE_REVISION=<40 桁>` で渡し、なければ組み立てが止まる。`cytellect serve --host 0.0.0.0 --port 8080` で動く |
| `cloud-check` | `cloud-api` に、試験が読み込む pytest と httpx（版は `uv.lock`）、`tests/`、`fixtures/public/`、`scripts/cloud_measure.py` |

- 大きさは、中身が約 0.8 GB、送る時に 248 MB（`cloud-check` は 256 MB）。CPU 1、1 GiB で、起動に使う計算は約 1.6 秒（2026-12-31 に減らした。Cloud Run での起動は[下](#w20-1-api-のイメージとテスト環境の土台)の「起動を軽く保つ」）、メモリーは約 0.2 GB、停止は 1 秒以内（2026-12-25、開発の計算機）。`base` から始めると、`uv` のキャッシュまで残って約 1.4 GB、コンパイルしないと約 6.5 秒になる。
- 同じコミットからは、いつ組み立てても同じファイルになる。ファイルの時刻もそろえると、digest まで同じになる（組み立て方は [W20-2](#w20-2-テスト環境への自動の反映)）。時刻を書き残す所（`uv` の導入の記録、コンパイルしたファイル、利用者の行）は、書かないか、時刻によらない形にしてある。
- 動かすファイルは、どれも利用者 10001 には書き換えられない。書くのは `/tmp` だけ。
- 本番の DB の住所は、イメージの `/etc/ssl/certs/ca-certificates.crt` を指す（K7）。土台のイメージに入っている。
- 公開するイメージなので、中身のそれぞれに、版、ライセンス、その版のソースの場所を `THIRD_PARTY_NOTICES.txt` に書く（[docs/oss.md](../../oss.md)）。Python のパッケージが中に持つ C のライブラリと、`cytellect_analysis` の中にある書体と公開画像も書く。`psycopg` は LGPL。ライセンスの本文がない部品と、ソースの提供が要るのに場所が分からない部品があれば、組み立てが止まる。

コマンド。`cloud` の時は、どのコマンドも最初に `prepare()` を通る。順番は、記録の設定（W22 の後）、秘密の値の読み込み、K7 の必須の値の確認（`config.check_cloud_settings()`）。`cli.py` の `main()` の中で呼ぶ。`main()` は、足りない設定の名前だけを 1 行で出し、終了コード 2 で終わる（K7）。

| コマンド | 作る作業 | すること |
|---|---|---|
| `cytellect serve --host 0.0.0.0 --port 8080` | いまのコマンド、K7 | API を動かす。`cloud` の時だけ、`log_config=None`、`server_header=False`、`timeout_graceful_shutdown=8`（Cloud Run は停止の合図から 10 秒で切る）を足す。8 秒で打ち切れるのは、非同期の依頼だけ。同期の依頼は、終わるか、Cloud Run が切るまで続く |
| `cytellect cloud migrate` | K2-2、K7 | 移行を 1 回当て、保存の決まりを記録する。最新なら何もしない |
| `cytellect cloud check` | この作業 | 新しいイメージが、その環境の設定で動くかを確かめる。ジョブで動かすので、API の値のほかに `CYTELLECT_DATABASE_DIRECT_URL` も要る。順番は、必須の値、API の起動（`serve` と同じ `create_app` を 1 回呼ぶ。起動の時に確かめることは、後から増えても、ここで見つかる）、API の住所の DB（版、保存の決まり、すべての表を読んで変えられる役割か、書き込み。取引の中で 1 行足して取り消す）、ジョブの住所の DB（同じ確認と、API と同じ DB につながるか）、保管先（`incoming/` に 1 つ書き、読み、消す）、解析の台の関数があるか。解析は動かさない。すべて通れば `{"settings": "ok", "database": "ok", "direct_database": "ok"}` の形で出す。落ちたら、そこで止め、`cloud_check_failed: database: schema_outdated` のように所と理由だけを出し、終了コード 1 で終わる。ほかの書き込みが順番待ちの鍵を長く持っている時（`busy_try_again`）は、3 回まで試す。保管先は K5-1、台（名前は `workers`）は K12-3 が、`CHECKS` に 1 つずつ足す。`--skip-workers` は、台の確認だけを飛ばす（台は API より後に置くので、初めて置く時と、関数を足す版では、まだないため） |
| `nightly`、`flag`、`ledger`、`limits`、`replay-deletions`、`restore-…`、`verify` | K16-2、K20-1、K6-2、W07-1、K16-1、K19-2 | [手順書](runbooks.md#0-読み方)の表 |

秘密の値は、1 つの環境変数 `CYTELLECT_SECRETS` に JSON で入れて渡す（`{"CYTELLECT_DATABASE_URL": "…"}`）。ジョブだけが使う値は `CYTELLECT_JOB_SECRETS`。`prepare()` が、中の名前を環境変数へ移し、元の 2 つを消す。別に設定した値があれば、そちらを使う。JSON として読めないもの、名前が `CYTELLECT_` か `MODAL_` で始まらないもの、文字列でない値は、`cloud_secrets_invalid: CYTELLECT_SECRETS` で起動を止める（終了コード 2）。中の名前も値も出さない。同じ名前が 2 回あれば（1 つの中でも、2 つにまたがっても）、どちらの値か決められないので、`cloud_secrets_name_twice: <名前>` で止める。値は出さない。1 つにまとめる理由は 2 つある。鍵の番号と鍵のように、組で替える値が食い違わない。保管する版の数が、無料の範囲（6 版）に収まる。

必須の設定を足す作業は、K7 の一覧 `CLOUD_REQUIRED` と同じ PR で、値の置き場所も足す。公開してよい値は `infra/cloud/run/*.json`、秘密の値は `cloud_release.py` の一覧 `SECRETS` と、[手順書の鍵の表](runbooks.md#4-鍵の一覧と交換)。どちらにもない名前、2 か所にある名前、コードが使わない名前があれば、試験（`tests/test_cloud_release.py`）が落ちる。W06-1 が必須にする `CYTELLECT_IDENTITY_KEYS` は、ここで先に `cytellect-api` に置いてある。

Cloud Run の設定。JSON で書く（`gcloud` は YAML として読む。JSON なら、試験のために依存を足さなくてよい）。`${名前}` には、`render` が環境変数 `CLOUD_名前` の値を入れる。足りない時は `cloud_release_value_missing: 名前` で止める。

| 項目 | `cytellect-api` | `cytellect-migrate` | `cytellect-nightly` |
|---|---|---|---|
| CPU、メモリ | 1、2 GiB | 1、1 GiB | 1、1 GiB |
| 同時の数、最小、最大 | 40、0、3（サービスと版の両方に書く） | `taskCount` は 1。`parallelism` は書かない | 同左 |
| 時間切れ | 900 秒 | 600 秒 | 3,600 秒 |
| やり直し | — | 0 回 | 1 回 |
| そのほか | 起動時の CPU の増強。`ingress: all`。起動の確認は `/v1/health` を 1 秒ごとに 120 回まで（1 秒は、[指定できる最小](https://docs.cloud.google.com/run/docs/configuring/healthchecks)） | 引数を替えて、上の表の `cloud` のコマンドにも使う | — |
| 秘密 | `cytellect-api` | `cytellect-api` と `cytellect-jobs` | 同左 |

- **起動を軽く保つ**（2026-12-31。目標は [PF-10](tests.md#速さ)）。Cloud Run では、手元で 3 秒の起動に 12〜18 秒かかっていた。イメージのファイルは、読む時に初めて運ばれ、システムコールも手元より遅い。効くのはイメージの大きさではなく（[説明](https://docs.cloud.google.com/run/docs/tips/general)）、起動が開くファイルの数なので、最初の答えに要らないものは、使う関数の中で読み込む：matplotlib、scipy、scikit-image、pandas、保管先の道具（boto3）。エラーの知らせ先の道具（sentry_sdk）は、住所がある時だけ、これまでどおり起動の時に読み込む（手元で約 0.07 秒。先送りすると、読み込みの途中のエラーと停止の扱いが複雑になるため）。`tests/test_cloud_app.py` が、設定をそろえた起動で、どれも読み込まないことを確かめる。

  | 手元で、イメージと同じ形に入れて測った値（中央値） | 前 | 後 |
  |---|---|---|
  | 起動から `/v1/health` まで。ファイルがメモリーにある時 | 2.9 秒 | 1.5〜2.0 秒 |
  | 同じ。ファイルをディスクから読む時 | 3.9〜4.5 秒 | 1.8〜2.2 秒 |
  | 起動に使う計算 | 3.0 秒 | 1.5〜1.8 秒 |
  | 開くファイル、ファイルのシステムコール、ディスクから読む量 | 2,653、約 31,000 回、135 MB | 1,193、約 9,700 回、59 MB |
  | 起動の直後の `/v1/workspaces`（DB まで往復 5 ms、TLS）。0.5 秒後 | 156 ms、156 ms | 118 ms、55 ms |

  先送りした分は、台ごとに 1 回、初めて使う依頼が払う（手元で、画像の横の比較 1.23 秒、図の描き直し 0.73 秒、輪郭 0.17 秒、保管先の最初のファイル約 0.5 秒。Cloud Run では、その数倍かもしれない）。研究者に待たせないため、台が受けた最初の定期処理が、仕事の後にまとめて読み込む（[K23](units-database.md#k23-定期処理の窓口)）。人が起こした台では、次の定期処理が来るまで（最長 10 分）、初めて使う人が待つ。起動の直後に別のスレッドで読み込む形は、最初の名前を遅らせ、依頼がない間は計算の時間をもらえないので、採らなかった。最初のエラーの知らせも別のスレッドで行い、依頼を待たせない。DB への最初の接続は、起動の終わりに、待たずに開いておく。DB が答えなくても、起動は止まらない。Cloud Run での値は、置いた後に測る。
- 起動の確認に `/v1/ready` を使わない。DB が一時的に止まった時に、台が起動できなくなるため。
- `cytellect-migrate` と `cytellect-nightly` にも、API と同じ必須の値（`CLOUD_REQUIRED` と、テスト環境の `CYTELLECT_RETENTION_SECONDS`）を渡す。`cytellect cloud migrate` は `CYTELLECT_WORKSPACE_RETENTION_MODE` を DB に記録する。記録と違う値の API は、DB に書けない（K7）。環境で違う値（保存の決まり、日数）は、`render` が環境の名前から入れる。
- 秘密は `latest` の版を指す。前の版の API へ戻した時も、いまの鍵で動く。
- `traffic` は `render` が書く。いま通信を受けている版の名前を `CLOUD_SERVING` で渡し、すべての通信をその版に残す。最初の 1 回だけ `none` を渡し、新しい版に向ける。空なら止める（渡し忘れて、試していない版に向けないため）。
- 統計と図を東京へ移す時（K22）に、メモリ 2 GiB、同時の数 10、`/work` の一時ディスク、`cytellect-tick` の時間切れ 600 秒に替える。

検証用の中継サービス `cytellect-proposal-staging`。中身は `services/proposal-worker/scripts/prepare-disabled.mjs` の設定と同じ（AI と GPU の上限はすべて 0）で、違うのは、名前、Cloudflare の D1 の DB `cytellect-proposal-staging`、`workers_dev: false`、W05-1 から W05-3 が足す設定（`WEB_ENVIRONMENT`、`WEB_APP_ORIGIN` など）と、`OWNER_EMAIL` と `MAIL_FROM`（GitHub のシークレット `RELAY_OWNER_EMAIL`、`RELAY_MAIL_FROM` から入れる。空だと、ログインが 503 になる）だけ。管理のページは使えないので、テスト環境の研究室とメンバーは、`scripts/cloud_setup.py person` が SQL（`services/proposal-worker/scripts/join-lab.sql`、`leave-lab.sql`）で足し、外す（[手順書](runbooks.md#1-テスト環境を用意する)の 20 の後）。確認用の研究室「確認用 A」は、同じ道具の `check-person` で足す（[W23](#w23-2-つの研究室での通しの試験)）。AI を試すのは、オーナーの許可を得て上限を入れた時だけにし、API から届く住所も、その時だけ付ける。

入口の設定。リポジトリにあるのは、テスト環境の名前が入った `services/app-worker/wrangler.toml.example`（W03-1）だけ。`cloud_release.py front --environment <環境>` が、本番では 2 つの名前（入口と、つなぐ先の中継サービス）から `-staging` を外し、`wrangler.toml` に書く。名前が見つからない時と、本番の設定にほかの `staging` の名前が残る時は、`cloud_release_front_example_changed` で止める。画面の住所はどのファイルにも書かず、最初の 1 回だけ `--domain` で渡す。

`cloud_check.py` が確かめること。`page --origin <住所> [--commit <40 桁>] [--worker-version <入口の版>] [--tries 3] [--closed]`：最初の画面（`/`。ログインの印があれば画面、なければ `/login/` への移動。移動は、それより前の版に戻した時のために、画面でもよい）、その中のスクリプト 1 つ、`/version.json`、`/v1/ready`。`--commit` がある時だけ `/version.json` と比べる。API の版とは比べない（公開と切り戻しの間は、違うのが正しい）。`--worker-version` は `--commit` と一緒に使う。Cloudflare は、公開の中にない版の番号を無視して、ほかの版で答えるため。`--closed` は、入口を閉じている間に使い、`/v1/ready` と `/v1/internal` がどちらも 503 `busy_try_again` であることを確かめる。`/v1/ready` だけでは、開いた入口の API が答えない時と区別できない。`/v1/internal` は、開いた入口なら 404 になる。`closed --api <住所>`（TN-12）：API の住所を、トークンなし、でたらめなトークン、でたらめな身元の書類、定期処理の道、でたらめな票での台の窓口の 5 通りで直接呼び、どれも Cloud Run が断ることを確かめる。

「閉じている」と数えるのは、閉じた扉の答えだけにする。

| 扉 | 閉じている時の答え | 数えない答え |
|---|---|---|
| Cloud Run（`closed`） | トークンがなければ 403、正しくないトークンなら 401（[Google の説明](https://docs.cloud.google.com/run/docs/troubleshooting)） | 404（住所の間違い）。401 か 403 でも、`X-Cytellect-Version` が付いた答え（API が自分で断った。依頼は中まで届いている） |
| 入口（`page --closed`） | ログインのほかの `/v1` は、どの道も 503 `busy_try_again` | `/v1/internal` の 404 `not_found`（入口は開いている） |

20 秒あけて、`--tries` の回数（既定 3）まで試す。`page` は、1 回通れば終わる（起動に時間がかかる台を待つため）。閉じていることを確かめる 2 つは、すべての回でたずね、1 回でも扉を通れば、そこで失敗にする。答えのない回は、どちらにも数えない。出すのは 1 行の JSON（`ok`、`code`、`seconds`）で、住所は出さない。`User-Agent` は `Cytellect-check/1` にする（Python の既定の名前は、Cloudflare が 403 を返す）。`closed` は、Google のアカウントを持つ人を通す設定かどうかを区別しない。それは、呼んでよい相手の一覧で見る（[手順書](runbooks.md#1-テスト環境を用意する)の「確かめ方」）。

**手順**
1. `start.py`、`check` と `tests/test_cloud_cli.py` を作り、`serve` を手元で動かす。
2. 設定の 3 ファイルと `render` を作る。
3. イメージの段を足し、手元か CI で組み立てて動かす。
4. `cloud_check.py` を作る。
5. [手順書](runbooks.md#1-テスト環境を用意する)で環境を作り、手で 1 回置く（担当はオーナー）。

**試験**（データは使わない）
- `tests/test_cloud_cli.py`：壊れた JSON と、2 回ある名前で止まり、値を出さない。`cloud` の `serve` が応え、応答に `Server` のヘッダーがなく、本文の届かない依頼があっても、停止の合図で終わる。`check` が、API の起動が断る設定、2 つの DB の住所、足りない権限を見つけ、落ちた所の名前だけを出し、DB に何も残さない（住所と権限の試験は、PostgreSQL だけ）。`local` の時に `cytellect_api.cloud` を読み込まないことは、`tests/test_cloud_boundary.py` が確かめる。
- `tests/test_cloud_release.py`：コードが求める設定のそれぞれに、置き場所が 1 つだけあり、ほかの設定は渡さない。3 ファイルの値とイメージの設定で、K7 の確認が通る（両方の環境）。入口の設定は、環境で 2 つの名前だけが違う。足りない値は名前だけを出す。3 ファイルの説明の全体を、決めた形と比べる。上の表の数字も、決めていない行（誰が API を呼べるか、CPU の払い方など）が増えていないことも、これで守る。ファイルに、プロジェクト、メール、`run.app` の住所、32 桁の番号がない。鍵は、手順書の表にある。
- `tests/test_cloud_check.py`：手元の小さなサーバーで、版の違い、どれか 1 つの道か、どれか 1 回だけ開いた API、開いた入口を見つける。
- `tests/test_cloud_image.py`（Docker がある時だけ）：組み立てたイメージを、`api.json` の設定と大きさで、通信なし、読み取り専用で動かす。`/v1/health` が返り、停止の合図で終わる。解析のエンジン、開発の道具、書き換えられるファイルがない。一覧に、入っている部品がすべてある。CI の `cloud-image` が、PR と手動の実行で動かし、必須チェックの `python` がその結果を待つ。`main` への push では動かさない。PC 版は、`main` の `Verify` に失敗が 1 つもない時だけ配布されるので、PC 版にないイメージの失敗で止めないため。
- CO-07 の検査：書き出した画面のフォルダー（CI の `web`。`scan_secrets.py --directory`）と、2 つのイメージ（`tests/test_cloud_image.py`。`--image`）で 0 件。イメージは、土台のイメージに組み立てで足した層のすべて（後の段で消したファイルも、層には残る）、設定、組み立ての手順を調べる。土台のファイルと、ほかの配布元のパッケージのファイル（`RECORD` の SHA-256 で確かめる）は、もう公開されているので、数だけを数える。イメージの環境変数に、[契約 §2](contracts.md#2-設定環境変数)の鍵の名前がない。
- 公開するものは、名前と形によらず、すべて調べる：ファイルの中の文字を取り出し、名前を `file` に替えてから、走査の道具に渡す（道具は、名前と先頭の形も見るため）。圧縮したファイルと書庫は開く。鍵の表のそれぞれの鍵を見つけることは、`tests/test_scan_secrets.py` が、作り物の値で確かめる。表に鍵を足す時は、その形も、この試験に足す。
- TN-12：テスト環境で `python3 scripts/cloud_check.py closed --api <API の住所>`。
- RS-03（段階 2）：[手順書](runbooks.md)だけで、空のアカウントから作り直す。
- コマンド：`uv run pytest tests/test_cloud_cli.py tests/test_cloud_release.py tests/test_cloud_check.py tests/test_image_notices.py`。イメージの試験は [CONTRIBUTING](../../../CONTRIBUTING.md#web-サービスのイメージ)。

**完了の条件** テスト環境で `page` と `closed` が通る。リポジトリ、イメージ、画面のファイルに、鍵とアカウントの名前がない。

**戻し方** RB-5。PR を元に戻しても、PC 版と公開サイトは変わらない。

**注意**
- Cloud Run の一時的な場所はメモリの上にあり、API の 2 GiB に含まれる。`CYTELLECT_FILE_CACHE_BYTES`（256 MiB）を増やさない。
- メモリの内訳：起動した時に約 235 MiB、手元の控えのファイル 256 MiB、同時に使うメモリ 256 MiB（K5-1 が、この 2 つの上限を守る）。測った値（手元の計算機、公開の画像、保管先は別のプロセス）：

  | 画像 | 開き方 | API のプロセスと控えの合計の最大 |
  |---|---|---|
  | 2,560 × 2,160 画素、16 ビット、3 色（1 色 1 ファイル）と 4 色（1 つのファイル）を、4 枚と 8 枚 | 全部の色と、1 枚につき 3 つの結果の輪郭を、40 件ずつ同時に求める | 753 MiB |
  | 登録できるいちばん大きい画像 1 枚（4,096 × 4,096 画素、16 ビット、4 色が 1 つのファイル） | 同上 | 983 MiB |
  | A18（5,638 × 6,563 画素、1 色、核 7,709 個） | 輪郭を 1 つ直す | 761〜856 MiB |
  | 同上 | 直す間に、2 人目が同じ画像を開き続ける | 1,171 MiB |
  | A16（7,577 × 5,734 画素、3 色、核 36,521 個） | 結果を開く | 570 MiB |
  | 同上 | 輪郭を 1 つ直す。2 回目からが大きい | 1,444 MiB |
  | 同上 | 直す間に、2 人目が同じ画像を開き続ける | 1,725 MiB |

  A18 と A16 の行（2027-01-01）は、起動した時が 135 MiB の道具で測ったので、実際は約 100 MiB 多いと見る。

  2,560 × 2,160 画素の画像は、何枚あっても 1 GiB で開ける（入らない依頼は待つ）。大きいつなぎ合わせの画像を直すには足りないので、**テスト環境の API を 2 GiB にした（2027-01-01、オーナーの判断）**。台の数（0 から 3）と、上の 2 つの上限は変えない。A16 を直す間に 2 人目が同じ画像を開いても収まるが、余りは約 200 MiB しかない。同じファイルを本番でも使うので、本番の大きさは、本番を用意する時に決める。開ける画像の大きさは、小さくしない。
- 名前が似ているが、`cytellect cloud check`（その環境の設定の確認）、`scripts/cloud_check.py`（外からの確認）、イメージの段 `cloud-check`（K2-3 の試験）は、別のもの。

### W20-2 テスト環境への自動の反映

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-9 | 大 | W20-1、W02、W03-2、K5-1、K7。テスト環境（[手順書](runbooks.md#1-テスト環境を用意する)） | なし。配布の workflow は変えない |

**目的** `main` に入った変更を、人の手を介さずにテスト環境へ置く。本番は、ここで組み立てた同じイメージと同じ画面のファイルを使う。

**いまの動き**
- `main` の CI（`Verify`）は、どのコミットにも完全な結果を残す。`local-release.yml:1-75` は、`Verify` の終わりを受けて動き、`main` の push の実行だけを選ぶ。
- コンテナを組み立てて GHCR に置く形は `cellpose-gpu-image.yml`、Modal へ置く形は `cellpose-modal-deploy.yml` にある。
- `scripts/ci_changes.py:37-86` の規則では、`scripts/*` は `python`、`fiji`、`windows`、`infra/*` は `python`、`fiji`。

**変えるもの**
- `.github/workflows/cloud-staging.yml`（新規）：選ぶ、組み立てる、置く、失敗したら戻す。
- `.github/workflows/cloud-place.yml`（新規。ほかの workflow から呼ぶ）：1 つの環境に 1 つの版を置く手順。向き（`back`）を受け取り、戻す時も同じ手順を使う。手動の実行の入力 `live`（空か `none`）は、`CLOUD_LIVE` として `front` に渡す。
- `scripts/cloud_place.sh`（新規）：手順の中身。GitHub が使えない時に、手でも動かせる。部分は次だけ：`fetch`（成果物と、そのコミットのファイルを取り、イメージの名前と digest の形、画面の版を確かめる。取ってあれば取りに行かない）、`database`、`api`、`containers`、`relay`、`front-settings`（入口の設定のファイルを書くだけ）、`front`、`check`、`api-kept`、`back`（`front`、`containers`、`api-kept`、ジョブの設定）。API の版にはラベル `commit` を付ける。`api-kept` は、`commit` が同じで、名前に `-off-` を含まない、最も新しい版を選ぶ（鍵の交換と、全部を止める操作は、同じコミットの版を増やすため）。
- `scripts/cloud_release.py`：`decide`、`unchanged`（`decide` が見た版が、まだ動いているか）、`checks`（4 つの検査が通ったか）、`artifact`、`fetched`、`serving`（いま通信を受けている API の版）、`kept`（残してある API の版）、`entry-live`、`entry-new`、`entry-commit`（入口の版の番号と、そのコミット）を足す。各社の道具の出力は、標準入力で受け、要る値 1 つだけを出す。
- `scripts/cloud_check.py page` に `--screens`（画面だけを確かめ、`/v1/ready` はたずねない）を足す。
- `infra/cloud/run/*.json`：`CYTELLECT_DISPATCH_MODE`、`CYTELLECT_CPU_CONTAINERS`、`CYTELLECT_GPU_CONTAINERS`、`MODAL_ENVIRONMENT`（環境の名前）と、API の版の名前 `${REVISION}`。
- `scripts/ci_changes.py`：`scripts/cloud_*` を `python`（`scripts/*` より前。`cloud_stack.py` は、いまのまま `web` も選ぶ）、`infra/cloud/*` を `python`（`infra/*` より前）にする。`services/app-worker/*` は W03-1 が足す。
- `.github/workflows/windows-msix.yml:13` の `services/**` の後に `'!services/app-worker/**'` を足す。
- `tests/test_cloud_place.py`（新規）、`tests/test_ci_changes.py`、`docs/ci.md`、`docs/proposal-service.md:3`、`SECURITY.md:157`、`SECURITY.en.md:157`（鍵の置き場所に、`main` に限定した環境を足す）。

**仕様**

起動の条件。`workflow_run`（`Verify`、`main`、`completed`）と手動。次をすべて満たす時だけ動く：`github.ref` が `refs/heads/main`、変数 `CLOUD_STAGING_ENABLED` が `true`、`Verify` の実行が push で、`head_branch` が `main`、`head_repository.id` がこのリポジトリ。置くコミットは `workflow_run.head_sha`（手動では入力、空なら先頭）。`Verify` 全体の合否は見ず、そのコミットの、`main` への push の `Verify` で、`python`、`web`、`fiji-browser`、`browser-e2e` の 4 つが成功していることを API で確かめる。Windows だけの失敗で、Web アプリの検証を止めないため。4 つがそろわなければ置かず、Summary に書く（手動の実行は失敗にする）。何も置かない実行は `cloud-staging` の列に入れない。列は `queue: max`（[GitHub の説明](https://docs.github.com/en/actions/how-tos/write-workflows/choose-when-workflows-run/control-workflow-concurrency)）で、待っている実行を捨てずに順に動かす。既定では、後から来た実行が、待っている実行と入れ替わる。CI の終わる順番はマージの順番と違うことがあり、古いコミットの実行が、新しいコミットの実行を押し出しうる。`cancel-in-progress` は `false`。

古い版で上書きしない。`cloud_release.py decide` が、いま置いてある版と比べて決める。版は、応答のヘッダー `X-Cytellect-Version` から読む（API が答えた 503 にも付く）。20 秒あけて 3 回たずね、読めない時（初めて置く時、API が壊れている時）は `release` とし、Summary に「前の版：不明」と書く。この時と、同じコミットを置き直した時は、失敗しても自動では戻さない（戻す先がない）。画面の版（`/version.json`）が API の版と違う時（公開の途中で取り消した後など）は、その版からの違いも見るので、文書だけのマージでも置き直す。画面の版を読めない時も置く。置く仕事は、始めに、動いている版が `decide` の見た版のままかを `unchanged` で確かめ、違えば止まる（古い実行の「失敗した仕事だけをやり直す」で、後から置いた版を上書きしないため）。DB の移行より前のコミットは、`database` で止まるので置けない。手動でコミットを入れた時は、`older` でも `nothing` でも置く。`main` にないコミットは、手動でも `cloud_release_commit_not_on_main` で止める。

| 答え | 条件 | すること |
|---|---|---|
| `release` | 新しいコミットで、`ci_changes.areas_for` が 1 つでも区分を選ぶファイルが変わった | 置く |
| `same` | 同じコミット | 置き直す（鍵を替えた後に使う） |
| `nothing` | 文書だけが変わった | 置かない |
| `older` | いま置いてある版のほうが新しい | 置かない。CI の終わる順番は、マージの順番と違うことがある |

組み立て。1 つのコミットで 1 回だけ。段 `cloud-api`、`cloud-check`（W20-1）、`cloud-worker`（K12-3）を、`ghcr.io/<所有者>/cytellect-cloud-api`、`-worker`、`-check` に、コミットの番号のタグで置く。どの段にも `--build-arg CYTELLECT_CODE_REVISION=<コミット>` を渡す。同じコミットから同じ digest になるように、`--build-arg SOURCE_DATE_EPOCH=<コミットの時刻>`、`--provenance=false`、出力の `rewrite-timestamp=true` も付ける（W20-1 が、`docker build … --output type=oci,…` の 2 回の組み立てで確かめた。GHCR へ直接送る形では、まだ試していない）。GitHub の実行環境の Docker の版によらず同じに動くように、digest で固定した BuildKit を使う。タグがあれば作り直さない。以後は digest だけを使う。画面は、`CYTELLECT_BUILD_ID=<コミット>` で `apps/web/scripts/build-cloud.mjs`（W02）を動かして書き出す。成果物 `cloud-<コミット>-api`、`-worker`、`-check`、`-screen` を残す（90 日）。イメージの 3 つは、名前と digest を 1 行書いたファイル（`api.txt` など）。置き終わった時の成果物 `cloud-<コミット>-<環境>` は、`placed.json`（`{"commit", "before", "images", "at"}`。`before` は 1 つ前の版）。`cloud-worker` には、Fiji の確かめた写しを `ci.yml` の `fiji-browser` と同じキャッシュから渡す。
- 4 つを並べて作る。前の実行が残した成果物があれば、その部品は作らない。GHCR に同じタグのイメージがあっても、使わずに作り直す（書き込める人なら、だれでも置けるため）。
- 成果物は、名前だけで選ばない。PR の実行も、同じ名前の成果物を残せるため。`cloud_release.py artifact` が、このリポジトリの `main` で動いた実行（`workflow_run` の `head_branch` が `main` で、`head_repository_id` と `repository_id` が同じ。`head_sha` が `main` 自身の履歴にあり、実行した workflow が `cloud-staging.yml` で、始めた出来事が `workflow_run` か `workflow_dispatch`）の、期限の内で最も新しいものだけを選ぶ。イメージの名前と digest の形も確かめる。
- 3 つのパッケージは公開（2026-12-30、オーナーの判断）。公開のリポジトリのワークフローが初めて置いた時から公開になり、設定は要らない。Cloud Run は、公開の GHCR のイメージを直接読める。
- ソースの提供を求めるライセンスの部品のソースは、イメージより先に、同じパッケージに置く（タグ `sources-…`。[docs/oss.md](../../oss.md#イメージの横に公開するソース)）。毎回取り直して確かめ、1 つでも取れなければ、イメージも置かない。
- パッケージやその版を消した時は、成果物 `cloud-<コミット>-…` が、消えたイメージを指したまま残る。新しいコミットなら、作り直される。同じコミットを置き直すなら、先にその成果物を Actions の画面で消す。
- 追加学習した重みは、どのイメージにも入れない。Modal には、その実行だけで使える `GITHUB_TOKEN`（`packages: read`）を渡し、長く使う鍵を増やさない。

置く順番。`cloud-place.yml` が `cloud_place.sh` の部分を順に呼ぶ。

| 順 | 部分 | すること | 落ちた時に残るもの |
|---|---|---|---|
| 1 | `database` | `cytellect-migrate` の設定を新しいイメージに替え、`cloud migrate`、続けて `cloud check --skip-workers`。通ったら `cytellect-nightly` の設定も替える | 前の版が動いたまま。2 つのジョブの設定は、替える前のものに戻す（解析を止める操作が、`cytellect-migrate` を使うため）。足した列は残る |
| 2 | `api` | 新しい版を、名前を付けて通信なしで置き、動いたら、その名前に全部の通信を向ける。いま通信を受けている版を読めなければ、置かずに止まる | 戻す |
| 3 | `containers` | `modal deploy --env <環境> --tag <コミット> infra/modal_analysis.py`。イメージの digest（`CYTELLECT_WORKER_IMAGE`）と、台の数の上限（`CYTELLECT_CPU_CONTAINERS`、`CYTELLECT_GPU_CONTAINERS`）、仕事の渡し方（`CYTELLECT_DISPATCH_MODE`）を渡す。台の数と渡し方は、API と同じ値。続けて `cloud check`（台の関数があるかまで） | 戻す |
| 4 | `relay` | テスト環境だけ。ログインの記録の移行を先に当て、中継サービスを置く | 前の版の入口でも動くので、そのまま残す |
| 5 | `front` | `front` で設定を書き出し、W03-2 の `assets` で画面のファイルをそろえる。通信 0% で置き、版を指定するヘッダー（`Cloudflare-Workers-Version-Overrides`。Worker の名前と版の番号）で `cloud_check.py page` を通し、100% にする。置いたことが Cloudflare の各地に届くまでは、番号を指定しても前の版が答えるので、20 秒おきに 12 回まで待つ。版を指定しなくても新しい版が答えるまで、同じだけ待つ（次の確認と、次の公開の `assets` が、前の版を見ないため）。`CLOUD_LIVE=none` があれば、前の版の部品を引き継がない（`--live none`） | 通信は前の版のまま |
| 6 | 確認 | `cloud_check.py closed` と、変数 `CHECK_LEVEL` の確認 | 戻す |

- 置く版のファイル（設定、入口、台）は、そのコミットから取り出したものを使う。動かす手順（`cloud_place.sh` など）は、`main` の先頭のもの。戻す時も、直した手順で動く。
- まだない部品は飛ばす。解析の台（`infra/modal_analysis.py`、段 `cloud-worker`）は、K12-3 が入った時から組み立てて置く。
- API の切り替えを台より前にする。Modal には、版ごとに通信を分けるしくみがない。新しい台が古い API に話しかける組み合わせを作らないため。1 つ前の台と画面が新しい API で動くことは、[契約 §10](contracts.md#10-版と互換)が決めている。
- 戻す時は、`front`、`containers`、`api-kept`（残してある API の版へ通信を向ける）の順にする。理由は同じ。続けて、`cytellect-nightly` と `cytellect-migrate` の設定も、前のコミットのイメージに替える（毎晩の処理を、取り下げた版で動かさないため）。どのジョブも動かさず、DB は戻さない（RB-4）。
- 戻す時の `front` は、画面だけを確かめる（`--screens`）。壊れているのが API のことがあり、API はこの後に戻るため。入口がまだ前の版のまま（公開が `front` より前で止まった）なら、置き直さない。入口の公開には、毎回、使われる版のコミットを書き添え、`wrangler deployments status` の答えで見分ける（1 回の依頼では、まだ古い画面を返す場所に当たることがあるため）。公開が届かなかった `containers` と `front` は、たずねも置き直しもしない（置く仕事の出力 `containers-reached`、`front-reached`）。`containers` の後の `cloud check` も動かさない。すべて戻した後に、確認（表の 6）を動かす。
- 入口は、前の版の番号へ戻すのではなく、前のコミットのファイルから新しい版を作る。Workers の版は秘密の値も含むので、番号で戻すと、交換する前の鍵に戻ってしまう。
- 戻す途中で 1 つが落ちても、残りを続け、最後に失敗で終わり、できなかった部分を出す。直し方は、`back` をもう一度動かすこと。部分を 1 つずつ動かさない（`front` だけを動かすと API も確かめるので、API が壊れていると止まる）。台が落ちても API は戻す（新しい台と古い API は、短い間だけ許す。[手順書](runbooks.md#6-切り戻す)の 4）。画面が落ちた時は、API を戻さない。新しい画面が古い API で動くことは、[契約 §10](contracts.md#10-版と互換)が決めていないため。`back` をもう一度動かすか、オーナーの判断で API だけを急いで戻す。
- テスト環境は、落ちたら自動で戻す。戻す仕事 `back` は別の実行環境で動くので、置く仕事が途中で消えても戻る。`database` までで止まった時は、何も替わっていないので、戻さない。人が実行を取り消した時も戻さない（その人が決める）。

`CHECK_LEVEL` は、作業が進むごとに上げる：W20-2 では `page`。W06、W13、K12 が入ったら `cpu`（公開画像 1 枚を送って解析し、消す。W23 が作る。それまでは、`page` のほかの値では、何も置かずに止まる）。

GitHub の環境 `cloud-staging`（`main` だけ。承認者は置かない）に置く値。アカウント、プロジェクト、保管先の名前は、記録に出た時に伏せられるように、変数ではなくシークレットにする。

| 種類 | 名前 |
|---|---|
| シークレット | `GOOGLE_PROJECT`、`GOOGLE_PROVIDER`、`DEPLOY_ACCOUNT`、`API_ACCOUNT`、`JOBS_ACCOUNT`、`API_ORIGIN`、`OBJECT_ORIGIN`、`CLOUDFLARE_ACCOUNT_ID`、`CLOUDFLARE_API_TOKEN`、`RELAY_DATABASE_ID`、`MODAL_TOKEN_ID`、`MODAL_TOKEN_SECRET`、`CHECK_SESSION`、`APP_ORIGIN`、`RELAY_OWNER_EMAIL`、`RELAY_MAIL_FROM` |
| 変数 | `DISPATCH_MODE`、`CPU_CONTAINERS`、`GPU_CONTAINERS`、`CHECK_LEVEL` |

- Google には、鍵を置かずに入る。GitHub が実行ごとに出す証明を、Google が短い時間の権限に替える。新しい action は `google-github-actions/auth@7c6bc770dae815cd3e89ee6cdf493a5fab2cc093 # v3.0.0` の 1 つだけ。`gcloud` は GitHub の実行環境に入っているもの、`wrangler` は lockfile の版、`modal` は `infra/modal-requirements.txt` の版を使う。
- 秘密の値は、使う段の `env` だけに渡す。各社の道具の出力は捨てる（`wrangler deployments status` は、置いた人のメールアドレスを出す）。画面に出すのは、止まった部分と、決めたコードだけ。
- 組み立てる仕事は環境に入らないので、シークレットを読めない。イメージを書く権限は、この仕事だけが持つ。`CHECK_SESSION` は、W23 まで使わない。

**手順**
1. `ci_changes.py` の規則と試験を足す。
2. `cloud_place.sh` と `test_cloud_place.py` を作る。各社の道具の代わりに、呼ばれ方だけを書き残す偽物を使う。
3. 2 つの workflow を作り、`actionlint` と `shellcheck` を手元で通す（`actionlint` 1.7.12 は `queue` をまだ知らず、その 1 行だけを指摘する）。
4. マージの後、変数を `true` にして手動で 1 回動かす。次のマージで、自動で動くことを確かめる。

**試験**
- `tests/test_cloud_release.py`：`decide` の 4 つの答え（小さな Git のリポジトリを作って試す）。`artifact` が、フォークの `main` という名前のブランチと、`main` という名前のタグからの実行、ほかの workflow も断る。2 つの workflow の部分の順番、`back` の条件、`queue: max`。
- `tests/test_cloud_place.py`：新しい API は、切り替えまで通信を受けない。`cloud check` が落ちたら API に触らない。PR やフォークの実行が残した成果物、別の名前のイメージを使わない。入口は 0% で確かめ、落ちたら 100% にしない。戻す時は、API の後にジョブの設定だけを前のイメージに替え、どのジョブも動かさず、DB に触らない。どの部分も、標準出力に何も出さない。
- `tests/test_ci_changes.py`：足した 2 つの規則と、`api/cloud/` がすべての区分を選ぶこと。
- `tests/test_cellpose_modal.py` の既存の 2 つの試験が、新しい workflow にも通る（action はコミットで固定、checkout はトークンを残さない）。
- コマンド：`uv run pytest tests/test_cloud_place.py tests/test_cloud_release.py tests/test_ci_changes.py tests/test_cellpose_modal.py`

**完了の条件** `main` へのマージから、人の手を介さずにテスト環境へ反映される。どの画像も、PC 版と同じ答えで受け付けるか断る（IM-05）。わざと落とした確認の後に、前の版で `page` が通る。

**戻し方** 変数 `CLOUD_STAGING_ENABLED` を消すと、自動の反映が止まる。前の版へは、W21 の `cloud-return.yml` か、手元の `scripts/cloud_place.sh back <コミット>`（RB-5、RB-6）。

**注意**
- 前の版の番号は、最初の仕事 `decide` が出すので、置く仕事が失敗しても、戻す仕事に渡る。失敗した仕事の出力 `untouched`（`database` までで止まった）が渡ることは、最初の練習で確かめる。渡らない時は、替わっていないものを戻すだけで、害はない。
- 前の版の成果物が 90 日で消えていると、自動では戻せない。長く置かなかった時は、いまの版を手動で置き直してから、次を置く。
- W21 の `cloud-return.yml` は、`cancel-in-progress: true` で同じ列に入る。`queue: max` と `cancel-in-progress: true` は、1 つの workflow の中では一緒に書けない。待っている実行がどうなるかを、W21 で確かめる。
- 段階 2 からは、検証用の DB を使う時だけ動かす。DB がない間は、変数を消しておく。

### W22 記録とエラーの規則

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-9 | 小 | W20-1 | なし。`local` では、いままでどおり何も記録しない |

**目的** 記録に残してよい項目を 1 か所で決め、ファイル名、条件、測定値、画像、メールアドレスが、記録、通知、エラーの連絡のどこにも出ないようにする。

**いまの動き**
- `app.py:148-150` は、例外を捨てて 500 `internal_error` を返す。何も残さないので、原因を調べられない。
- `cli.py:55-57` は依頼の記録を切っている。ライブラリの警告は、この作業で、記録した部品の名前だけに替える。
- 解析の子プロセスの出力は、すでに捨てている（`supervision.py:153-154`、`:299-300`）。
- 入口の Worker はまだ記録しない。中継サービスは、決めたコードだけを 2 か所で出す（`relay/index.ts:312`、`relay/cloud.ts:562`）。

**変えるもの**
- `api/cloud/logs.py`（新規）：下の 5 つの関数。`worker/cloud/` も、これを使う。
- `app.py:148`：`except Exception as error:` にし、`api.state.failed` があれば渡す。`create_app` の最後で、`cloud` の時だけ `logs.attach(api)` を呼ぶ（呼ぶのは `cloud/app.py` の `install`。依頼の番号を付ける層より内側に入れる）。`attach` は、W06-1 が用意した `api.state.refused` を、`cross_lab_refused` を記録する関数に、K2-2 が用意した `api.state.store.on_lock_wait` を、100 ミリ秒以上の時だけ `db_lock_wait` を記録する関数に替える。
- `services/app-worker/src/log.ts`（新規）と `wrangler.toml` の `[observability]`。
- `pyproject.toml` の任意の依存 `cloud` に `sentry-sdk>=3.1,<4`。
- `tests/test_cloud_logs.py`、`services/app-worker/src/log.test.ts`（新規）。

**仕様**

```python
def log(event: str, severity: str = "INFO", **fields) -> None: ...   # 1 行の JSON を標準出力へ
def described(error: BaseException) -> dict[str, str]: ...            # {"error": 型の名前, "where": 自分のコードの場所}
def install() -> None: ...                                            # ライブラリの記録、警告、捕まえていない例外を log に通す
def connect() -> None: ...                                            # CYTELLECT_ERROR_DSN があれば、エラーの連絡を始める。read_secrets() の後
def attach(api: FastAPI) -> None: ...                                 # 依頼 1 件に 1 行。番号は K7 の ContextVar から読む
```

- 残してよい項目、値の形、一覧にない項目の扱いは、[契約 §9](contracts.md#9-記録w22)のとおり。値も確かめるのは、名前が正しくても、中身が研究データのことがあるため（試作では、存在しない解析の番号として URL に書いた目印が、そのまま記録に出た）。
- `described` が受け取る例外は、`app.py` と `cloud/app.py` の、例外を答えに変える所が `api.state.failed` に渡す。422 に変わる `ValueError` も渡す（自分たちのコードの誤りも、この答えになるため）。`request` の行に、型と場所が付く。
- 番号（`request_id`、`job_id`、`attempt`、`workspace_id`、`lab_id`）のほかの、文字の項目には、自分たちのコードの決まった語だけを渡す。値の形だけでは、ファイル名と区別できない。
- `route` は、番号を入れる前の型（`/v1/workspaces/{wid}/fields`）。`scope["route"].path` から取る。合う道がなければ `unmatched`。問い合わせ文字列は読まない。
- `where` は、通った行のうち、`services/` か `packages/` の中の最後の 1 行（例：`cytellect_api/regions.py:212`）。例外の文は、どこにも書かない。
- `install()` は、すべてのライブラリの記録を `event="library"`、`code=<記録した部品の名前>` に替え、文を捨てる。`warnings`、`sys.excepthook`、`threading.excepthook` も同じ。
- 依頼の番号（`X-Request-Id`。入口が作る UUID）と版のヘッダーは、K7 が付ける。`version` は `CYTELLECT_CODE_REVISION`。
- `nightly_step` の `code` は段の名前（`database_dump`、`stored_bytes` など）。失敗した段だけ、`severity` を `ERROR` にする。

出来事の名前は、[契約 §9](contracts.md#9-記録w22)の表が正本。足す作業は、その表も同じ PR で直す。

エラーの連絡（Sentry）。環境変数 `CYTELLECT_ERROR_DSN` がある時だけ、API とジョブから送る。解析の台と入口からは送らない（台の失敗は、コードと仕事の番号で API の記録に残る）。設定は `default_integrations=False`、`auto_enabling_integrations=False`、`max_breadcrumbs=0`、`server_name=""`、`data_collection={"user_info": False, "stack_frame_variables": False, "frame_context_lines": 0}`、`send_client_reports=False`、`auto_session_tracking=False`。宛先は `CYTELLECT_SECRETS` の中で届くので、`prepare()` は、`install()`、`read_secrets()`、`connect()`（宛先があれば送り始める）の順に呼ぶ。送るのは別のスレッドなので、サーバーとプロセスの終わりに、送り終わるのを最長 1.5 秒待つ（`flush`）。

`before_send` は、受け取った内容を消していくのではなく、新しい内容を組み立てて返す。残すのは、番号、時刻、版、環境、例外の型、自分のコードの場所だけ。例外のない連絡は `None` を返して捨てる。試作（`sentry-sdk` 3.1.0、送信なし）では、目印のファイル名が、既定の設定で 8 か所、変数を送らない設定だけで 4 か所、組み立て直す形で 0 か所に出た。

Cloud Run と Workers が自動で残す記録。
- Cloud Run の依頼の記録は、問い合わせ文字列を含む住所を残す。`run.googleapis.com/requests` を、記録の設定で除く（[手順書](runbooks.md#1-テスト環境を用意する)）。同じ内容は、自分の `request` の行で足りる。
- Workers は `logs.invocation_logs = false`、`redact_query_string = true`、`logs.head_sampling_rate = 1`。`log.ts` が出すのは、5xx と、断った依頼だけ。

**手順**
1. `logs.py` と試験を作る。
2. `app.py` の例外の所をつなぎ、`prepare()`（W20-1）の最初で `install()` を呼ぶ。`cytellect cloud ledger` などが標準出力に書く答えは、そのまま出す。
3. `log.ts` を作る。項目の一覧は Python のものを正本にし、試験で一致を確かめる。
4. Sentry の送り方を作る。値がない時は、部品を読み込まない。
5. テスト環境で TN-08 を行う。

**試験**
- `tests/test_cloud_logs.py`：目印 `zz-marker-HeLa-siNPM1` を、警告、ライブラリの記録、例外の文、捕まえていない例外、別のスレッドの例外、知らない項目、正しい項目の値、URL の番号の 8 通りで流し、標準出力と標準エラーのどこにも出ない。`log.ts` の一覧と同じ。`local` では、知らない項目が例外になる。
- 同じ試験の中で、Sentry の送り先を手元の入れ物に替え、送る中身に目印がない。
- TN-08（テスト環境）：目印を、解析の名前、染色、条件、目的、ファイル名に入れて 1 件を最後まで動かす。続けて、登録されていない画像を送る失敗と、解析の失敗を起こす。1 時間後に、次のどれにも目印がない。`gcloud logging read '"zz-marker-HeLa-siNPM1"' --freshness=2h`、`modal app logs cytellect-analysis --env staging --since 2h --search zz-marker`、Workers の記録の画面、Sentry の検索、届いた通知。
- コマンド：`uv run pytest tests/test_cloud_logs.py`、`pnpm --dir services/app-worker test`

**完了の条件** 目印のファイル名が、記録、通知、エラーの連絡のどこにも残らない。5xx の依頼 1 件から、例外の型と場所にたどれる。

**戻し方** RB-5。Sentry だけを止める時は `CYTELLECT_ERROR_DSN` を消す。

### W21 本番への反映、DB の変更、切り戻し

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-5、2-6 | 中 | W20-2、W16-2、W23、本番環境（[手順書](runbooks.md#2-本番環境を用意する)）。自動の切り戻しは 0-3 の決定 | なし |

**目的** テスト環境で動いた版だけを、同じイメージ、同じ画面のファイル、同じ手順で本番に置く。問題があれば 10 分以内に前の版へ戻す。

**いまの動き** 本番への反映は、公開サイトが Vercel の自動、中継サービスと GPU のサーバーが文書の手順による手動（`docs/proposal-deployment.md`、`docs/cloud-gpu.ja.md`）。DB の列を足す移行は、起動の時に走る（`db.py:352-360`）。

**変えるもの**
- `.github/workflows/cloud-production.yml`（新規）：版を選び、`cloud-place.yml` を `production` で呼ぶ。最後に、W23 の仕事 `labs` を動かす。
- `.github/workflows/cloud-return.yml`（新規、手動だけ）：環境とコミット、入力 `live`（W20-2）を受け取り、`cloud-place.yml` を `back: true` で呼ぶ。その環境の公開と同じ `concurrency` の列に入り、`cancel-in-progress: true` にする。動いている公開を止めてから戻すため。
- `scripts/cloud_release.py`：`failures`（失敗の割合）と `migrations`（列を消す移行の確認）を足す。
- `scripts/cloud_place.sh`：`database` の前に `migrations` を、最後の確認（`closed`、`cpu`）の後に `failures` を呼ぶ。
- `tests/previous_version.py`（新規）と、それを動かす CI の段（K2-2 のジョブ `postgres-tests` の、1 つ目の分割の中）。
- `docs/deployment.md`、`docs/ci.md`。

**仕様**

選び方。`cloud-<コミット>-staging` の成果物（テスト環境で確認まで通った時だけ残る記録）があるコミットだけを受け付ける。`main` の実行が残した成果物であることを、W20-2 の `artifact` で確かめる。空の入力では、最も新しいもの。組み立て直さない。

| 変数 | 既定 | 意味 |
|---|---|---|
| `CLOUD_PRODUCTION_ENABLED` | なし | `true` の時だけ動く |
| `CLOUD_PRODUCTION_AUTO` | `false` | `true` なら、テスト環境の成功に続けて本番へ置く。段階 2 の間は手で動かす。変えるのは段階 2 の判定の後 |
| `CLOUD_PRODUCTION_RETURN` | `false` | `true` なら、確認に落ちた時に自動で前の版へ戻す。0-3 で許可された時だけ `true` にする |

- マージの許可は、本番への反映の許可を兼ねる（チーム開発ルール §7）。手動の実行にも、版ごとの承認は求めない。切り戻しは、`CLOUD_PRODUCTION_RETURN` の場合を除いて、オーナーの指示が要る。
- 本番の中継サービスは、この workflow では置かない。設定のファイルが公開できないため、`docs/proposal-deployment.md` の手順のまま。順番は、中継サービスが先、入口が後。

確認。切り替えの後、`cloud_check.py closed` と `cpu`、続けて 5 分間の `request` の記録（新しい版だけ）を数える。5xx が 2% を超え、かつ 3 件以上なら失敗とする。3 件の下限は、依頼が少ない時に 1 件の失敗で戻さないため。記録を読むために、反映用のサービスアカウントに `roles/logging.viewer` を付ける。

DB の変更。
1. 列、表、索引を足す変更だけなら、いつ出してもよい。
2. 列や表を消す、名前を変える、値の意味を変える移行には、ファイルの中に `REMOVES_SINCE = "<その列を使わなくなったコミット>"` を書く。`cloud_release.py migrations` は、いまの本番の版がそのコミットを含まなければ、公開を止める。こうして、使わなくなった版が本番に出た次の公開でだけ、列を消せる。
3. 1 つ前の版は、自分の知らない番号の DB を「新しい」とみなして動く。古い DB だけを断る（K7 の `/v1/ready`）。
4. 大きい表の索引は `CREATE INDEX CONCURRENTLY` で足し、その移行だけ取引の外で動かす。書き込みを止めないため。行が 10 万を超えない間は、ふつうに足してよい。

DB-07 の試験。変更が移行のファイルを含む時だけ動く。1 つ前の版（PR では `main` との分岐点、`main` では 1 つ前のコミット）を別のフォルダーに取り出し、空の PostgreSQL に新しい移行を当て、前の版のコードで基本の操作を通す。操作は、解析を作る、公開画像 1 枚（`fixtures/public/bbbc013/A01-*.tif`）を登録する、染色と条件を保存する、解析を頼む、`claim` で受け取って取り消す、一覧を出す、消す。利用者は、試験用の鍵で署名した身元の書類で表す。

前の版へ戻す。`cloud-return.yml` に環境とコミットを渡す。画面と入口、台、API の順に戻り、DB はそのまま残る（RB-4）。それぞれを単独で戻す時は、`scripts/cloud_place.sh` の `front`、`containers`、`api-kept` を使う。成果物は 90 日で消えるので、それより古い版へは、そのコミットをテスト環境に置き直してから戻す。

**手順**
1. `failures` と `migrations` を、試験とともに足す。
2. `previous_version.py` を足し、いまの `main` に移行を 1 つ足した試しの変更で、通ることと、列を消すと落ちることを確かめる。
3. 2 つの workflow を足す。
4. テスト環境で切り戻しを 2 回練習する（RL-01）。1 回は全部、1 回は 1 つずつ。
5. 本番に初めて置く。

**試験**
- `tests/test_cloud_release.py`：100 件中 3 件の 5xx で止まり、12 件中 2 件では止まらない。`REMOVES_SINCE` が、本番の版に含まれるかどうかで答えが変わる。
- DB-07：`uv run python tests/previous_version.py --previous <フォルダー> --database <住所>`。すべての操作が 2xx で終わる。
- JB-07（テスト環境）：18 視野の解析を始めた直後に、次のコミットを置く。全部が `succeeded` になる。途中でやり直した仕事には、使った台の版が残る。Modal は、既定の置き方では、動いている入力を前の版の台で最後まで終わらせる。
- RL-01（手）：画面、操作、解析、GPU を前の版へ戻し、指示から `page` と `cpu` が通るまでの時間を記録する。それぞれ 10 分以内。解析と GPU は同じ Modal のアプリなので、一緒に戻る。
- RL-02（テスト環境）：1 つの画面を開いて輪郭を描きかけたまま、次の版を置く。保存できるか、読み直しを促す。描いた輪郭が残る。

**完了の条件** 前の版が、新しい DB でも動く。切り戻しを 2 回練習し、どれも 10 分以内。

**戻し方** RB-5（画面と API）、RB-4（DB の構造。足した列は残す）、RB-6（台のコンテナ）。

**注意**
- Modal の切り戻しの機能は、上の契約プランでしか使えない。前のイメージを置き直す（RB-6）。
- 入口を前の版へ戻しても、開いたままの新しい画面が使うファイルは残す（W03 の 14 日の保管）。

### W23 2 つの研究室での通しの試験

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-7 | 中 | W20-2、W05-2、W06-2、W09-1、W14-3、K12-4、E1-1 | なし |

**目的** 動いている環境に、利用者と同じ道から入り、画像から図までを通す。別の研究室からは、何も見えないことを毎回確かめる。

**いまの動き** 画面の試験は `apps/web/playwright.config.ts`（`./tests` をすべて動かす）で、手元の API と作業プロセスに向けている。ログインは、試験の中で招待コードを使う。

**変えるもの**
- `apps/web/cloud-tests/two-labs.spec.ts`、`session.ts`（新規）。設定 `playwright.cloud.config.ts` と `test:cloud` は W09-1 が作る。`CYTELLECT_WEB_URL` が手元の住所でない時は、`workers: 1`、`retries: 0` にし、記録の画像と動画を切る。`CHECK_SESSION_A` と `CHECK_SESSION_B` がない時、手元では飛ばし、仕事 `labs` では失敗にする。
- テスト環境の「確認用 A」のログイン状態は、`scripts/cloud_setup.py check-person` が作る（済み。[手順書](runbooks.md#1-テスト環境を用意する)の 21 の後）。
- `services/proposal-worker/scripts/create-web-session.mjs`（新規）：残りの、「確認用 B」と本番の試験用のログイン状態を作る SQL を書き出す。
- `cloud-staging.yml`：置いた後に、この試験を動かす仕事 `labs` を足す。
- `scripts/cloud_check.py`：`cpu` を足す（呼ぶ順番は K20-3 の節）。ここからは、`CHECK_LEVEL` を `cpu` にする。
- `scripts/cloud_routes.py`（新規）：W06 の窓口の表（TN-01）を、動いている環境に向けて流す。

**仕様**

Google を通らないログイン。製品のコードに抜け道を作らない。W05 のログイン状態の表 `web_sessions` に、行を 1 つ直接足す。

```sh
python3 scripts/cloud_setup.py check-person                      # テスト環境の「確認用 A」。値は、端末に 1 回だけ表示する
node scripts/create-web-session.mjs --label check-b --sql /dev/shm/check-b.sql | gh secret set CHECK_SESSION_B --env cloud-staging
pnpm cf d1 execute DB --remote --config wrangler.generated.json --file /dev/shm/check-b.sql
```

- どちらも 32 バイトの乱数を作り、SQL へは SHA-256 だけを書く。`create-web-session.mjs` は、標準出力へ値だけを出す。利用者（`check-a@cytellect.invalid`、`check-b@cytellect.invalid`）、研究室（「確認用 A」、「確認用 B」）、代表の役割の行も、なければ足す。`.invalid` は、使われないことが決まっている名前なので、メールは誰にも届かない。
- 期限は 90 日。使うたびに延びるので、試験が動いている間は切れない。止める時は、`--revoke` で `revoked_at` を書く。
- 「確認用 A」の生きている値は 1 つだけで、開発用の Claude も使う。仕事 `labs` を足す時は、`check-person` で作り直した値を、Claude の環境の Network secrets と、シークレット `CHECK_SESSION_A` の両方に入れる。
- 試験では、`context.addCookies` に `__Host-cytellect-session` を渡す（`url` に環境の住所、`secure`、`httpOnly`、`sameSite: "Strict"`）。Playwright 1.63 と Chromium で、この名前の Cookie が送られることを手元で確かめた。

試験の流れ（`two-labs.spec.ts`）。画像は 2 組。数を基準と比べる組は E1 の 18 視野。もう 1 組は、E2-1 の幅広い画像から、置くたびに違う 3 点を番号の順に選び、期待した答え（[試験 §1.1](tests.md#11-試す画像の決まり)）と比べる。

1. A が解析を作り、18 枚を選んで送る。1 枚につき PUT が 1 回だけ。
2. 核、核小体、核質を実行し、終わるまで待つ（上限 15 分）。
3. 群と実験回を宣言し、統計と図を作り、図と CSV を保存する。
4. 個数と結論を、E1 の基準と比べる（EQ-05。CSV は E1 の比べる道具に渡す。画面の文字から数を読み取らない）。
5. A の画面が読んだ `/v1/` の住所のうち、解析、画像、版、仕事の番号を含むものをすべて集め、B のログインで開く。全部が 404。書き込みの窓口は `cloud_routes.py` が、A の番号を使って B として呼ぶ。全部が 404 で、A の解析の `updated` が変わらない。
6. B が自分の解析を作り、A の一覧に出ない。
7. 両方の解析を消す。

どこで動かすか。テスト環境では、置くたびに 3 視野で動かす。本番に出す前の版では、手動の実行の入力 `fields` で 18 視野にする。本番では、手順 2-7 と、その後の公開のたびに、確認用の 2 つの研究室だけで動かす。段階の判定の前には、E2-2 で幅広い画像の全部を通す。

**手順**
1. `create-web-session.mjs` と試験を作る（`wrangler d1 execute --local` で、ログインの表に入ることを確かめる）。
2. 手元の環境で `two-labs.spec.ts` を通す。
3. テスト環境に確認用の研究室を 2 つ作る。1 日の回数、台の秒数、月の額の見積もりを示し、オーナーの許可を得てから、`labs` の仕事を足す。
4. 段階 2 で、本番の DB の中の試験だけの DB で DB-02、DB-04 を通し（K2-3 のジョブ `cytellect-check`。[手順書](runbooks.md#14-本物の-db-で同時の試験を動かす)）、この試験を本番で 1 回通す。

**試験**
- テスト環境：`CYTELLECT_WEB_URL=https://<検証の住所> pnpm --dir apps/web test:cloud`。TN-01、TN-03（一時的な住所を、期限の後と、別のファイル名で開いて断られる）、TN-04（同じ住所を A、B の順に続けて開き、B は 404）、EQ-05。
- `services/proposal-worker/scripts/create-web-session.test.mjs`（新規）：値が SQL に出ない。2 回動かしても、利用者と研究室は 1 つ。`check-person` の試験は、`tests/test_cloud_setup.py` と `tests/test_route_access.py`、中継サービスと入口の側は `web-sessions.test.ts` と `index.test.ts`（済み）。

**完了の条件** 画像から図まで通り、ほかの研究室の番号は 1 件も通らない。本番へ出す前に、毎回動く。

**戻し方** 仕事 `labs` を外す。確認用の研究室は、`--revoke` と画面からの削除で消す。

**注意**
- 確認用の研究室は、バックアップの対象から外す：2 つの番号を `CYTELLECT_BACKUP_SKIP_LABS`（K19-1）に入れる（[手順書](runbooks.md#2-本番環境を用意する)）。写した画像は 365 日分の保管料がかかるため。
- 失敗した時に残すのは、段の名前、状態のコード、道の型だけ。画面の写真と通信の記録は残さない。

### K20-1 停止のスイッチ

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-3 | 小 | K6-1、K7、K12-3、W20-1 | なし。`api/cloud/` を読み込まない |

**目的** 費用や不具合が広がる時に、1 つのコマンドで 60 秒以内に新しい解析を止める。保存した結果を見ること、統計、図、書き出しは続ける。

**いまの動き** 止める手段がない。仕事は 2 か所だけで待ち行列に入る：`app.py:207-226` の `queue()`（種類を受け取る）と、`region_enqueue.py:32-45` の `enqueue_region_job()`（解析だけ）。種類は `analysis`、`statistics`、`table-statistics`、`figure-render`、`publication-package`、`export` の 6 つ（`child.py:73-79`）。

**変えるもの**
- `api/cloud/flags.py`（新規）：読む、書く、見るだけの状態を守る処理。
- `api/cloud/cli.py`：`cytellect cloud flag <名前> <true|false> --reason <文>`。
- `api/cloud/job_queue.py` の `claim`（K6-1）。
- `app.py` の `queue()` とやり直し（`:941`）、`region_enqueue.py`、`workspace_runs.py:445`：仕事を入れる前の確認。
- `web/lib/cloud-messages.ts`：コード `analysis_paused` と `service_read_only` の文（[契約 §8.3](contracts.md#83-失敗のコード)のまま）。
- `tests/test_service_flags.py`（新規）。

**仕様**

スイッチは、どれも表 `service_flags` の 1 行で、変えるコマンドは `flag` だけにする。止める、戻すための短い別名は作らない。形が 1 つなら、覚えることも試すことも 1 つで済むため。K16-2 の `purge` と `sweep_delete`、K5-3 の `originals_compress`、K21 の `workers_on_cloudrun` も、同じ `flags.py` の名前の一覧に入れる（先にマージしたものがコマンドを作り、後のものは名前だけを足す）。`nightly_done` のように処理が書く行は、`flag` では変えられない。

| スイッチ | 行がない時 | 受け付ける、渡す | 断る、待たせる |
|---|---|---|---|
| `accept_analysis` = `false`（停止） | `true` | 見る、輪郭の修正（K13）、統計、図、書き出し、削除 | 新しい実行、検出のやり直し、失敗した解析のやり直しは 503 `analysis_paused`。待っている解析は、`jobs.waiting = "paused"` を付けて残す |
| `read_only` = `true`（見るだけ） | `false` | 見る、書き出し（`export`、`figure-render`、`publication-package`、W18 のまとめてのダウンロード、それらを動かす `POST /v1/jobs/{jid}/run`。K22）と、何も保存しない POST（`channel-gate`、`gfp-gate`、`plans/preview`、`ai/check`）。ログインとログアウトは中継サービスが扱うので、いつも動く | ほかの書き込みはすべて 503 `service_read_only`（「いまは見るだけの状態です。新しい解析と変更は止めています。」）。待っている仕事は、書き出しの種類だけを渡す |

- `claim` は、停止の間、種類が `analysis` の仕事だけを渡さない（[契約 §6.2](contracts.md#62-渡す順番と台数)）。比べるために保存した結果をまとめる仕事（`config.cohort_sources` があるもの）は、統計の一部として、受け付けて渡す。統計、図、書き出しは、K22 まで解析の台で動くため。選ばれたファイルの圧縮（K5-3）も続ける。
- 動いている解析は最後まで動かす（1 枚の解析は最長 180 秒、複数の画像をまとめる解析は最長 540 秒）。すぐに切る時は、[手順書](runbooks.md#9-解析を止める再開する)の「強さ 3」を使う。台と定期処理の窓口（`/v1/internal/*`）は、見るだけの間も断らない。動いている仕事の結果を受け取るため。
- 停止の確認は、仕事を入れる取引と `claim` の取引の中で、毎回 DB を読む。手元に控えない。見るだけの状態は、依頼のたびの負担を避けるため、API の台ごとに 10 秒だけ控える。
- `flag` は、1 つの取引で値、理由、時刻を書き（`updated_by` は `cli`）、`flag_changed` を記録し、すべてのスイッチのいまの値を JSON で出す。何回動かしても同じ結果になる。知らない名前は、終了コード 2 で断る。
- `accept_analysis` を `true` に、`read_only` を `false` に戻した時は、続けて `dispatch()` を 1 回呼ぶ。失敗しても、10 分以内の `tick` が渡す。`waiting` は、`claim` が渡す時に空にする（K6-2）。
- 動かし方は、ジョブの引数を替える：`gcloud run jobs execute cytellect-migrate --region=asia-northeast1 --args=cytellect,cloud,flag,accept_analysis,false,--reason=<文> --wait`。

**手順**
1. `flags.py`、`flag` と試験を作る。
2. 仕事を入れる 2 か所、実行の開始、やり直し、`claim` に確認を足す。
3. 画面の文を足す。
4. テスト環境で CO-03 を行う。

**試験**
- `tests/test_service_flags.py`：停止の間、新しい実行は 503、待っている解析は渡されず、統計と書き出しは渡される。戻すと、待っていた解析が作った順に動く。行がない時の動きは、いまと同じ。見るだけの状態で、許した窓口のほかの書き込みがすべて 503（[契約 §8](contracts.md#8-http-の窓口) と `app.routes` から、書き込みの窓口を機械的に集める）。
- CO-03（テスト環境）：18 視野の解析を 3 つ続けて流し、途中で `flag accept_analysis false` を動かす。コマンドを始めた時刻から、最後の `job_started` までが 60 秒以内。その間に、書き出しが最後まで終わる。10 回試す。
- コマンド：`uv run pytest tests/test_service_flags.py`

**完了の条件** 60 秒以内に、新しい解析が止まる。

**戻し方** `cytellect cloud flag accept_analysis true --reason <文>`。誤って止めた時も同じ（RB-11）。

**注意** ジョブの起動に時間がかかり、10 回のうち 1 回でも 45 秒を超えたら、`POST /v1/internal/maintenance/flag`（`tick` と同じ確かめ方）を足し、オーナーが `gcloud auth print-identity-token` の値で直接呼ぶ形に替える。

### K20-2 監視と 5 つの通知

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-3 | 中 | W22、K6-2、K23、K16-2、K19-1、W06-1 | なし |

**目的** 少ない人数で対応できるように、通知を 5 種類だけにする。ほかの数字は、1 日 1 回のまとめで読む。

**いまの動き** Web アプリの監視と通知は、これから作る。中継サービスの、AI の額の知らせ（`relay/budget-notices.ts`）は、そのまま使う。

**変えるもの**
- `infra/cloud/monitoring/outage.json`、`cross-lab.json`、`cost.json`、`backup.json`、`waiting.json`（新規）：通知の条件。
- `api/cloud/watch.py`（新規）：`tick` の最後と `dispatch()` の最後に呼ぶ、待ち、費用、バックアップの確認。
- `services/proposal-worker`：`POST /v1/service/summary`（新規。W17 の `/v1/service/notices` と同じ置き方）。API の鍵だけで呼べ、運営者の宛先へ 1 通を送る。
- `tests/test_cloud_watch.py`、`tests/test_cloud_monitoring.py`（新規）。

**仕様**

| 通知 | 条件 | 気づくまで |
|---|---|---|
| 停止 | 画面（`/`）か操作（`/v1/ready`）の住所が、2 か所以上から 10 分続けて開けない。または、`tick` の記録が 30 分ない | 10〜12 分、30〜35 分 |
| 研究室をまたぐ疑い | `cross_lab_refused` か `lab_mismatch` が 1 件でもある | 数分 |
| 費用 | その日（日本時間）の台帳の合計（確定した額と、確保した額）が、1 日の予定 `CYTELLECT_DAILY_PLAN_USD` の 2 倍を超えた（`cost_over_plan`） | 次の受け渡しか、10 分以内の `tick` |
| バックアップ | DB の書き出しと画像のバックアップが最後に成功した時刻（`service_flags` の `nightly_done`。K19-1）から 25 時間が過ぎた（`backup_stale`）。または、段の 1 つが失敗した（`nightly_failed`） | 26 時間以内 |
| 待ち | 待っている仕事のうち最も古いものが、作られてから 15 分を過ぎた（`queue_wait`）。`waiting` が `budget`、`paused`、`lab_images`、`large` のものは数えない。`workers` と `storage`（外の会社の不調）は数える。または、DB の順番待ちが 5 秒以上（`db_lock_wait`。10 秒で依頼が 503 になる） | 15〜25 分、数分 |

- 26 時間の条件は、Google Cloud の「記録が来ない時」の条件では書けない（上限は 23.5 時間）。そのため、10 分ごとの `tick` が時刻を比べて `backup_stale` を出す。`tick` 自体が止まった時は、「停止」の 2 つ目の条件で気づく。
- 死活監視は、[Google Cloud の uptime check](https://docs.cloud.google.com/sdk/gcloud/reference/monitoring/uptime/create) を 2 つ。1 分ごと、アジア、欧州、米国の 3 か所から、証明書も確かめる。`/v1/ready` は、入口がログインなしで通す（[契約 §8.2](contracts.md#82-入口servicesapp-workerの振り分け)）。入口は、答えを 10 秒だけ使い回し（W03-1）、外からの大量の依頼で API の台が増えないようにする。
- 記録を見る条件は `conditionMatchedLog`。1 つの条件につき 1 時間に 1 回まで知らせ、1 日で閉じる。
- 届け先は 2 つ：Google Cloud のスマートフォンのアプリと、メール。アプリだけだと、その経路が止まった時に気づけない。宛先はファイルに書かず、作る時に `--notification-channels` で渡す。
- 1 日 1 回のまとめ（本番だけ。検証用の中継サービスには、API から届く住所がない）：夜間の処理の最後に、前の日の数だけを送る。解析の数、失敗のコードごとの数、待ちの最長、台帳の合計と予定、保存量、消した解析の数。研究室の名前と番号は入れない。中継サービスは、決めた名前と数だけを受け付け、ほかの項目があれば 422 にする。
- Google 自体が止まった時は、GitHub から動かす自動の利用（K20-3）の失敗のメールで気づく。

`outage.json` の「30 分ない」は、記録の指標 `cytellect_tick`（[手順書 §2](runbooks.md#2-本番環境を用意する) の 10 が作る）が来ないことで書く。設定を当てる手順も、同じ所にある。`outage.json` だけは、住所の名前 `${APP_HOST}` を `cloud_release.py render` で入れる。

**手順**
1. `watch.py` と試験を作り、`tick` と `dispatch()` につなぐ。
2. 5 つのファイルを作る。
3. まとめの窓口とメールの文を作る（本番への反映は `docs/proposal-deployment.md` の手順）。
4. テスト環境に当て、下の 5 つをわざと起こす。

**試験**
- `tests/test_cloud_watch.py`：時刻を進めて、境目の前後（15 分、25 時間、予定の 2 倍）で出る、出ないが変わる。枠や停止で待つ仕事は数えず、`workers` と `storage` で待つ仕事は数える。
- `tests/test_cloud_monitoring.py`：5 つのファイルが読め、条件に書いた `event` の名前が W22 の表と `api/` のコードにある。金額、宛先、プロジェクトの名前がない。
- テスト環境で、スマートフォンに届くまでの時間を記録する：入口の通信を止める、確認用の研究室 B で A の番号を開く、1 日の予定を小さくして流す（CO-05。10 分以内）、夜間の処理を止める（RS-05。26 時間以内）、台の数を 0 にして解析を頼む。
- コマンド：`uv run pytest tests/test_cloud_watch.py tests/test_cloud_monitoring.py`

**完了の条件** わざと起こした 5 つが、すべてスマートフォンに届く。ふつうに使った 1 週間に、誤った通知がない。

**戻し方** 1 つずつ `gcloud monitoring policies update <番号> --no-enabled` で切る。条件を緩める時は、理由を PR に書く。

**注意** 通知の文に出るのは、上の名前と数だけ。研究室の番号も入れない。番号は、記録の画面で読む。

### K20-3 自動の利用

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-9 | 中 | K12-4、W13-3、W23、W21 | なし |

**目的** 利用者と同じ道で、公開画像の解析を続けて動かし、14 日間の成功の割合（RL-03）と費用（CO-01）を確かめる。その後も動かし続け、止まったことに気づく。

**いまの動き** 公開の後に自動で使う試験はない。GitHub の定期実行は、`local-release.yml` が 6 時間ごとに使っている。

**変えるもの**
- `.github/workflows/cloud-synthetic.yml`（新規）。
- `scripts/cloud_check.py`：`gpu`、`report` を足す（`cpu` は W23 が作る）。
- `tests/test_cloud_check.py` に足す。

**仕様**

| 予定（UTC） | 確認 | 失敗とするもの |
|---|---|---|
| `*/5 * * * *` | `page`。画面、スクリプト、版、`/v1/ready`。ブラウザーは使わない | 20 秒あけて 3 回とも通らない |
| `23 * * * *` | `cpu`。画像を送り、核を解析し、消す。偶数の時は BBBC013 の A01（2 染色）、奇数の時は E2-1 の幅広い画像を番号の順に 1 点 | 同じ。または 180 秒を超える。A01 では核の数が E1 の基準と違う、ほかの画像では期待した答えと違う |
| `37 1 * * *`（日本時間 10:37） | `gpu`。同じ画像で、GFP の染色を使い、細胞を GPU で検出する | 同じ。または 600 秒を超える、数の差が 1% を超える |

`cpu` と `gpu` が呼ぶ順番。`GET /v1/auth/web/me`（ログインを延ばす）、解析を作る、`imports` でファイルを告げる、`addresses`、保管先へ PUT、`arrived`、`start`、画像が出るのを待つ、染色の役割を保存（`dapi` を `nuclear`、`gfp` を `measure`）、条件を保存、`runs`（`purpose` は `measurement`）、1 秒ごとに状態を読む、採用、測定値を読む、書き出しを 1 つ作って受け取る、消す。`gpu` の条件は `cellDefinition = {"source": "cellpose", "channel": "gfp"}`、対象は `cell`。途中で失敗しても、最後に必ず消す。

- ログインは、W23 の方法で作った確認用の研究室の値を、環境 `cloud-synthetic`（`main` だけ）のシークレット `CHECK_SESSION` に置く。画面の住所も、同じ環境のシークレット `APP_ORIGIN` に置く（変数は、CI の記録に伏せられずに出るため）。動かすのは、変数 `CLOUD_SYNTHETIC_ENABLED` が `true` の時だけ。この環境には、反映のための鍵を置かない。毎時使うので、90 日の期限は延び続ける。配置の記録を残さないように `deployment: false` を付ける。
- 3 つの予定は、同じ種類どうしだけ重ならないようにする（`concurrency` に予定の文字を使う）。`run-name` に `page`、`cpu`、`gpu` を入れ、集計で種類を見分ける。

GitHub の定期実行は、正確ではない。最短は 5 分ごとで、混んでいる時は遅れ、落とされることもある（[GitHub の説明](https://docs.github.com/en/actions/reference/workflows-and-actions/events-that-trigger-workflows#schedule)）。そのため、次のように数える。

1. 時間を、`page` は 5 分、`cpu` は 1 時間、`gpu` は 1 日の枠に区切る。枠に実行がなければ「見ていない」とし、成功にも失敗にも数えない。1 つの枠に 2 回あれば、1 回でも失敗した枠は失敗。
2. 合格は、次のすべてを満たす時。成功した枠が、見た枠の 99.5% 以上（全部見た場合は 4,382 枠で、失敗は 21 まで）。`cpu` は予定の 9 割以上、`gpu` は 14 日すべてを見た。`page` を見ていない時間が、続けて 60 分を超えない。
3. 見ていない時間も止まっていなかったことを、K20-2 の死活監視（1 分ごと）の同じ期間の割合が 99.5% 以上であることで補う。
4. 最初の 3 日で、`page` の間隔の中央値を測る。20 分を超えたら、1 回の実行の中で 5 分おきに 3 回確かめる形に替える。1 日中動き続ける実行は作らない（GitHub の利用条件が、過度な利用を制限するため）。
5. 予定の中の作業（公開、切り戻しの練習）で止まった時間も、失敗に数える。

集計は `cloud_check.py report --runs <ファイル> --days 14`。実行の一覧は、1 回の検索で 1,000 件までしか返らないので、1 日ずつ取る（[手順書](runbooks.md#10-14-日間の自動の利用の見方)）。

費用（CO-01）。始める日と終わる日に `cytellect cloud ledger --month <YYYY-MM>`（K6-2）を動かし、差を取る（月は協定世界時。月をまたぐ時は両方の月）。台帳が数えるのは、解析の台（Modal）の分だけなので、Modal の環境ごとの利用の報告と比べる（差が 10% 以内）。AI は、中継サービスの台帳と提供元の画面を比べる。Google Cloud と Cloudflare は、請求の画面の額を別紙の見込みと比べる（差が 20% 以内）。額は PR に書かず、非公開の記録に残す。

**手順**
1. `report` の数え方と試験を作る。
2. `gpu` を作り、テスト環境で 1 回だけ動かす（オーナーの許可が要る）。
3. 1 日の回数、台の秒数、月の額の見積もりを示し、オーナーの許可を得る。workflow を足し、テスト環境に向けて 3 日動かして、間隔を測る。
4. 本番に向け、14 日を数え始める。

**試験**
- `tests/test_cloud_check.py`：20 枠の失敗で合格、25 枠で不合格。実行が 20 分おきでも、失敗がなければ合格。1 時間以上見ていなければ不合格。
- RL-03（本番）：`report` が `passed: true`。CO-01（手）。
- コマンド：`uv run pytest tests/test_cloud_check.py`

**完了の条件** 14 日間で 99.5% 以上。費用が予測の 20% 以内。

**戻し方** 変数 `CLOUD_SYNTHETIC_ENABLED` を消すと、3 つとも止まる。

**注意** 合格の後も動かし続ける。公開の後に 2 回続けて失敗したら、RB-5 で戻す。失敗のメールは、`cron` の行を最後に変えた人に届く。

### W24-1 速さを測る道具と、1 研究室の測定

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-8 | 中 | W23、K6-2、K12-4、K13-3。動かす前にオーナーの許可 | なし |

**目的** 18 枚を送ってから結果が出るまでの時間を、同じ測り方で繰り返し測る。段階 2 の合格（PF-01、PF-05）に使う。

**いまの動き** `scripts/benchmark_run.py` が、公開の 18 視野（640 × 640、3 染色）を手元の API と作業プロセスで動かし、最初の視野と全体の時間を出す。入力の用意（`cytellect_showcase.build.prepare`）と、解析の作り方（同 `Workspace`）は、そのまま使える。

**変えるもの**
- `scripts/cloud_load.py`（新規）、`tests/test_cloud_load.py`（新規）。

**仕様**

```sh
uv run python scripts/cloud_load.py --origin "$APP_ORIGIN" --sessions "$SESSIONS" --labs 1 --images 18 --repeat 10 \
  --engine cpu --state warm --limit-images 200 --json result.json     # --engine は cpu か gpu、--state は warm か cold
```

- `--sessions` は、W23 の方法で作ったログインの値を 1 行に 1 つ置いたファイル。リポジトリの外に置く。
- 時間は、前の版と比べられるように、同じ 18 視野の組で測る。枚数を増やす時は、解析を分けて同じ組を繰り返す。`--variety` を付けると、E2-1 の幅広い画像で、大きさと色の数ごとの時間を測る（合否には使わず、記録する）。
- `cpu` は核、NPM1 で決める核小体、核質。`gpu` は、それに細胞の検出（GPU）を足す。
- `warm` は、測る直前に 1 枚の解析を終えてから始める。`cold` は、台が 0 になるまで 60 秒以上あけ、台の一覧が空なのを確かめてから始める。
- 時刻は、画面と同じく 1 秒ごとの問い合わせで読む。API が残す `started`、`finished` も並べて出す。
- 1 回ごとに解析を消す。`--limit-images` を超える指定は、始める前に断る。止める合図（Ctrl+C）で、動いている実行を取り消し、消してから終わる。

| 測るもの | 始まり | 終わり |
|---|---|---|
| 最初の輪郭 | 最後の画像の登録が終わった時（PF-08 は、1 枚目を送り始めた時） | どれか 1 枚の核の輪郭が読めた時 |
| 測定値 | 同じ | どれか 1 枚の、3 つの領域の測定値が読めた時 |
| 全部 | 同じ | 全部の視野の、頼んだ領域がそろった時 |

合否。10 回すべてが基準の内なら合格。外れが 1 回なら、さらに 10 回行い、20 回のうち外れが 1 回なら合格（95%）。2 回以上なら不合格にし、遅かった段（送信、待ち、起動、計算、往復）を、上の時刻の差から示す。

PF-05 は、K13 の輪郭の直しを 20 回行い、依頼を出してから新しい数字を受け取るまでと、API の中の時間、DB の 1 往復の時間を出す。

**手順**
1. 道具を作り、手元の API に向けて 3 視野で動かす。
2. 見積もり（枚数、台の秒数、枠の残り）を出し、オーナーの許可を得る。
3. テスト環境で 2 回動かして、道具の誤りを直す。
4. 本番で、`warm` の `cpu`、`cold` の `cpu`、`warm` の `gpu` を 10 回ずつ（合わせて 540 枚）動かす。

**試験**
- `tests/test_cloud_load.py`：偽の時刻の並びから、3 つの時間と合否が正しく出る。枚数の上限を超える指定を断る。結果に、住所、番号、ファイル名が入らない。
- PF-01：起きた状態で、最初の輪郭 10 秒、測定値 15 秒以内。止まった状態で、最初の輪郭 30 秒以内。全部は、CPU だけなら 60 秒、GPU も使う時は 150 秒以内。M1 の後に決め直した値があれば、それを使う。
- PF-05：数字は 1 秒以内。

**完了の条件** PF-01 と PF-05 が合格し、結果の表（時間と回数だけ）が PR にある。

**戻し方** なし（道具だけ）。測った解析は消える。

### W24-2 公開画像での負荷の試験

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-5 | 小 | W24-1、K9、K11-2、K14、K15、W07-1、W15-2。動かす前にオーナーの許可 | なし |

**目的** 5 研究室が同時に使っても失敗せず、大量に送った研究室がほかを待たせないことを確かめる。

**変えるもの** `scripts/cloud_load.py` に `--plan <ファイル>`（研究室ごとの枚数と開始の時刻）を足す。計画は `scripts/cloud_load_plans/pf-02.json`、`tn-10.json`、`pf-08.json`（新規）。

**仕様**

| 試験 | 流すもの | 回数と枚数 | 合格 |
|---|---|---|---|
| PF-02 | 5 研究室が 18 枚ずつ、同時に送り始める（1 秒以内） | 3 回、270 枚 | 失敗が 0。待ち時間の中央値と最長を記録する |
| TN-10 | 先に B だけで 18 枚を 3 回。次に A が 360 枚（18 枚の解析を 20 個）を送り、全部が待ち行列に入った後に、B が 18 枚を送る | 432 枚 | B の「全部」の時間が、単独の 3 回の中央値の 1.5 倍以内 |
| PF-08 | 1 研究室、18 枚。1 枚目を送り始めた時から測る。`cpu` と `gpu` を 10 回ずつ | 360 枚 | 最初の輪郭 10 秒、測定値 15 秒以内。全部は、CPU だけなら 60 秒、GPU も使う時は 90 秒以内。合否の決め方は W24-1 と同じ |

- 合わせて 1,062 枚。やり直しを含めて 2,000 枚を超えない。月の枠は、負荷の試験の月の値（値は別紙）に、始める前に変える。終わったら戻す。
- 行うのはテスト環境。PF-08 だけは本番で行い、ほかの研究室が使わない夜間と休日に限る。
- 送る側の回線は 100 Mbps 以上。始める前に、保管先へ 25 MB を 3 回送って測り、足りなければ中止する。GitHub の実行環境は使わない（回線の速さが決まっていないため）。
- 入口の無料プランの回数（1 日 10 万回）は、PC 版の中継サービスと分け合う。1 日の合計が 5 万回を超えないように、試験の日を分ける。分けられない時は、手順 4-8 の後に行う。
- 失敗が出たら、その場で止めて原因を直し、その試験を最初からやり直す。TN-10 が不合格なら、受け渡しの順番（[契約 §6.2](contracts.md#62-渡す順番と台数)）と、研究室ごとの同時の数（W07-1）を直す。台の数を増やして通さない。
- 始める前に、確認用の研究室の枠（W07-1）を `cytellect cloud limits show` で控え、`limits set --lab <番号> --images 2000` で上げる。同時に動く仕事の数は変えない（TN-10 が、それを含めて確かめるため）。終わったら、控えた値に戻す。
- 40 分を超えたら、`cytellect cloud flag accept_analysis false --reason load-test` で止める。

**試験** 上の 3 つ。コマンドは `uv run python scripts/cloud_load.py --origin <検証の住所> --sessions <ファイル> --plan scripts/cloud_load_plans/tn-10.json --json <結果>`。

**完了の条件** 3 つとも合格し、費用の実績が見積もりの 20% 以内。

**戻し方** 枠を元の値に戻し、待っている解析があれば消す（RB-11）。

### P1-1 確かめた変更を PC 版で有効にする

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-14 | 小 | K4-3、K8-2、K8-3、K10、K13-3、K12-4、W20-2。テスト環境での EQ-02、EQ-03、EQ-06 の合格 | 解析の起動、測定、輪郭の修正が速くなる。数値は変わらない |

**目的** テスト環境で基準と一致した新しい計算の道すじを、PC 版でも有効にする。PC 版は前の版に戻せないので、段階 1 の最後に出す。

**いまの動き**
- `main` へのマージは、CI に成功すると、Windows の EXE 版（`local-release.yml`、変数 `WINDOWS_EXE_AUTO_RELEASE`）と Microsoft Store 版（`windows-store-release.yml`、変数 `STORE_SUBMISSIONS_ENABLED`）へ自動で配布される。
- K8、K10、K13 の変更は、環境変数 `CYTELLECT_FAST_PATHS` が空の間は動かない。値を読むのは `analysis/options.py`（K8-1 が作る）だけ。クラウドの API と台は、3 つとも有効にしている。

**変えるもの**
- `analysis/options.py`（K8-1 が作る）：`DEFAULT` を、空から `"measurement,engine-start,corrections"` に変える。
- `docs/methods.md`、`docs/local.md`：変えた道すじと、変わらないもの（数値）を書く。
- `packaging/windows/release-highlights/<版>.ja.md`（新規）：研究者向けの説明。
- E1 の基準との比較の記録（PR の説明）。

**仕様**

既定を変える前に、次の 4 つがそろっていることを PR に書く。1 つでも欠けたら出さない。

| 確かめること | 所 | 合格 |
|---|---|---|
| 保存した輪郭から測り直した値（EQ-02） | テスト環境と、同じ PC | 個数と面積は同じ。測定値の相対差は 10⁻¹² 以下 |
| 核の検出（EQ-03） | テスト環境と、同じ PC | 個数が同じ。面積の差 0.02% 以内。99% の核で重なり 0.99 以上 |
| 統計（EQ-06） | CI | 9 桁以上が一致 |
| Fiji と Windows の試験 | この PR のブランチ | [手順書](runbooks.md#13-マージの前に-fiji-と-windows-の試験を動かす)の 9 つのジョブがすべて成功 |

- 3 つのうち 1 つだけが基準に合わない時は、合ったものだけを既定に入れる。
- EXE 版で出した結果のエンジンの記録に、`prepared_engine` と `class_path` がないことを確かめる。あれば、準備した部品か JAR の一覧を使えず、前の起こし方に戻っている（輪郭は同じで、起動だけが速くならない。[K10](units-analysis.md#k10-解析の起動を速くすること) の仕様の 3 と 5）。
- EXE 版を入れた 1 台の PC だけで元の道すじに戻す時は、環境変数 `CYTELLECT_FAST_PATHS` に `,` を入れて起動する。Windows は、空の値を「設定なし」とみなすため、空ではなくカンマにする。Store 版ではこの方法を使えない（`api/packaged.py` が、起動の時に `CYTELLECT_` で始まる変数をすべて消す）。Store 版は、既定を戻した新しい版を待つ。
- 配布の版の番号は、自動の配布が決める。説明のファイルは番号が決まった後にしか置けないので、間に合わない時は、公開の後にリリースの本文を、オーナーが直す。

研究者向けの説明に書くこと。解析の開始、測定、輪郭を直した後の数字の更新が速くなったこと。数値、輪郭、保存した結果は変わらないこと。古い結果を計算し直す必要がないこと。速さは、E1 と同じ PC で測った前後の秒数で書く。

**手順**
1. テスト環境の記録から、上の表を埋める。
2. 既定を変え、E1 の比較を同じ PC で動かす。
3. ブランチで Fiji と Windows の試験を動かし、結果を PR に書く。
4. オーナーのマージの許可を得る。許可は、配布の許可を兼ねる。
5. 配布された版を PC に入れ、E1 の比較をもう 1 回動かす。Store 版も、審査が終わった後に確かめる。

**試験** 既存の試験を、3 つの道すじを有効にした状態と、`CYTELLECT_FAST_PATHS=,` の状態の両方で動かす（K8-1 が CI に足す組み合わせ）。`tests/test_options.py`（K8-1 が作る）の既定の値を直す。

**完了の条件** 出した版で、結果が E1 の基準と一致する。

**戻し方** RB-1。既定を空に戻した新しい版を出す。それまでの間、`WINDOWS_EXE_AUTO_RELEASE` と `STORE_SUBMISSIONS_ENABLED` をオーナーが止めれば、まだ入れていない PC への広がりは止まる。入れた PC は、前の版へは戻せない。

**注意** 動きを変えない作り直し（K2-1、K4）は、この作業を待たずに `main` に入り、そのまま配布される。それぞれの PR で、マージの前に、同じ比較と試験を済ませる。

### W25-1 利用者向けの説明：オーナーのほかの人が使い始める日

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 3 | 3-2 | 中 | 段階 2 の判定、K16-2、K19-2、W10-2。AI の提供元での保存期間を、オーナーが画面で確かめた記録 | 文言だけ。PC 版の説明は残す |

**目的** 「研究データはクラウドに置かない」という説明を、事実に合わせる。オーナーのほかの人が使い始める日までに公開する。

**いまの動き** PC 版だけを前提に、研究データは PC に置くと書いている。下の表の行が、Web アプリの本番環境には当てはまらなくなる。

**変えるもの** PC 版の説明を消さず、「PC 版」と「Web アプリ」を分けて書く。日本語と英語を同じ PR で直す。ここに書くのは事実だけで、最後の文面はオーナーが決める。

| ページ | いま書いてあること | Web アプリについて書く事実 |
|---|---|---|
| `README.md:29`、`:47-53`、`:160-164`、`README.en.md:113-117` | 研究室の PC で完結する。研究データはクラウドに置かない | 実行環境の表に Web アプリの行を足す。画面と画像は Cloudflare、操作と DB は東京、解析は Modal |
| `SECURITY.md:5`、`:24-26`、`:36-44`、`:48-54`、`:58-67`、`:134-139`、`:145-158`（英語版は同じ番号） | 構成要素、境界、送り先の表に、クラウドの保管と DB がない | 構成要素（入口、API、DB、保管先、解析の台、バックアップ）、境界ごとの確かめ方、鍵の置き場所と範囲、1 か所が侵害された時に届く範囲。研究室ごとの分け方 |
| `SECURITY.md:177-179`、`:198-206`、`:229`、`:244-247`、`:249-258`、`:299-308`、`:316-325` | 送るのは 3 つの操作の時だけ。クラウドが保存するのは 4 区分で、研究データを含まない | Web アプリでは、画像、輪郭、測定値、図、条件を保存する。保存の期間、消した後の期間、止める手段、事故の連絡先、対象の範囲 |
| `apps/web/src/app/privacy/page.tsx:7-10`、`:20-35`、`:38-57`、`:64-76`、`:87-92` | 作業データは PC に保存する | 下の 6 項目 |
| `docs/security.md:7-13`、`docs/docker-desktop.md:46-47`、`:99`、`:113`、`docs/install-windows.ja.md:91-116` | PC 版と自分のサーバー版の説明 | 範囲（PC 版の説明であること）を足す。AI に送る内容の文は、`README.md` と `SECURITY.md` に合わせる |
| `LandingDownload.tsx:18-38`、`LandingInvite.tsx:14`、`WindowsDownload.tsx:8`、`:32-35`、`InstallGuide.tsx:62`（`apps/web/src/components/`）、`web/lib/showcase/index.ts:54`、`docs/lp-art-direction.md:78` | 使うには PC 版を入れる。画像は PC に残る | 段階 3 では変えない。招いた研究室だけが使うため。変えるのは W25-2 |

**仕様：プライバシーの 6 項目**
1. 保存するもの：元の画像、輪郭、測定値、統計と図、名前と条件、AI とのやりとり、アカウント（メールアドレス、研究室、役割）。
2. 置き場所と会社：画像と結果は Cloudflare（アジア太平洋。国は決まらない）、DB とバックアップは東京、解析の間だけ Modal（米国など）。測定で保管先を替えた時は、その場所を書く。
3. 期間：消すまで残す。消した後に戻せる期間と、バックアップからも消えるまでの期間（0-3 の決定）。解析の途中のデータは、台が止まると消える。
4. AI に送るもの：目的、染色と視野の名前、ファイルの名前、群と実験回、縮小した画像、比較の結果。送り先で残る期間と、学習に使われないこと。期間は、契約の画面で確かめた値だけを書く。アプリで消しても、送り先の期間は変わらないこと。
5. 見られる人：研究室のメンバーだけ。運営者が中を見る場合の条件と、その記録。
6. 利用者ができること：書き出し、削除、削除の確認の依頼、連絡先。

何を置くかは、研究室が決める。画像を選ぶ画面に、置けないデータの一覧や、確かめる操作を足さない。

**手順**
1. 事実を、[契約](contracts.md)と設定のファイルから拾い、出典の表を PR に付ける。数字を記憶で書かない。
2. 日本語を書き、オーナーが確かめた後に、英語を合わせる。
3. Draft PR のまま待ち、使い始める日（3-3）が決まったら、その日までにマージする。

**試験** `python3 scripts/dev.py check --related`。画面は `cytellect-screen-check` の手順で、1440 と 390 の幅で確かめる。`grep` で「クラウドに置かず」「Cytellect のクラウドには保存しない」が、PC 版と明記した文のほかにないこと。

**完了の条件** 文書とページに、事実と違う文がない。使い始める日までに、公開されている。

**戻し方** 研究画像を置くのをやめて消した場合だけ、元の文に戻す。

### W25-2 利用者向けの説明：ほかの研究室を招く日

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-9 | 小 | W25-1、W11-1。W17、K21 は、動きが決まっていればよい | PC 版の今後（0-3 の決定）を書く |

**目的** 招く前に、研究室が利用規約とデータの扱いを読めるようにする。

**変えるもの**
- 公開サイトの `apps/web/src/app/terms/page.site.tsx`（新規）：利用規約。`apps/web/src/app/data-handling/page.site.tsx`（新規）：データの扱いの取り決め。Web アプリからは、公開サイトへのリンクで開く。
- `services/proposal-worker/migrations/0011_terms.sql`（新規）：`labs` に `terms_version`、`terms_accepted_at`、`terms_accepted_by`。`relay/web-entrypoint.ts`、`services/app-worker/src/route.ts`。
- W09 の最初のログインの画面：2 つへのリンクと、「同意して始める」。版と日時を、中継サービスの研究室の行に残す。
- W25-1 の表の最後の行（公開ページと、PC 版の案内）。

**仕様** 書く事実：預かるデータ、置き場所、会社の一覧と、替える時の知らせ方。消し方と、消したことの証明の出し方。止まった時の対応の時間と、稼働の目標（値は別紙）。事故の時の連絡の期限と方法。料金の扱い（値は別紙）。GPU の検出の扱い（5-1 の決定）。PC 版の扱い（0-3 の決定）。法律の文面は、オーナーが専門家に確かめる。

同意は、`POST /v1/auth/web/terms`（`{"version"}`）で記録する。規約を変えたら版を上げ、次のログインで、変わったことを 1 行で知らせる。解析、編集、書き出しは、どの時も止めない（始めの版は、代表が同意するまで解析を止めていた）。同意を使うための条件にするかは、オーナーが段階 4 で決める。W09-2 で足した文 `terms_required` は、この作業で消す。

**試験** 規約の版と日時が残る。版を上げると、次のログインで知らせが 1 回出る。どの状態でも、解析を作る依頼が通る。

**完了の条件** 招く日に、利用規約とデータの扱いが公開されていて、最初のログインの画面から開ける。

**戻し方** 前の版の規約に戻し、招待を止める（RB-12）。

### W27 公開サイトを移す

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 5 | 5-5 | 中 | W03-2。Cloudflare の契約（オーナー） | ダウンロードのページの住所は変わらない |

**目的** 公開サイト（最初のページ、デモ、説明）を、同じ住所、同じ内容のまま Vercel から Cloudflare へ移す。

**いまの動き**
- `apps/web/next.config.ts:18-59` が、転送とヘッダーを付ける。`cytellect.vercel.app` は、`cytellect.app` の同じ道へ転送する。
- ダウンロードの案内は、配布の記録を 60 秒ごとに読み直す（`web/lib/public-windows-release.ts`）。ほかのページは、組み立てた時に決まる。
- `apps/web/public` は 15,739 個。25 MiB を超えるものが 8 つある。Workers が置けるのは、1 つ 25 MiB まで（[制限](https://developers.cloudflare.com/workers/platform/limits/#static-assets)）。

**変えるもの**
- `apps/web/next.config.ts`：公開サイト用の書き出し（`CYTELLECT_WEB_MODE=site`、新規）。`trailingSlash` は付けない（付けると、`/demo` が `/demo/` への転送になり、いまの住所と変わるため）。
- `services/app-worker/src/site.ts`、`wrangler.site.toml`（新規）：公開サイトの Worker `cytellect-site`。アプリの入口とは分ける。片方の失敗が、もう片方に及ばないように。
- `services/showcase/src/cytellect_showcase/journal_files.py` の `PART_LIMIT_BYTES` と、分け方。`web/lib/showcase/transport.ts` の `staticFile`。
- `.github/workflows/public-site.yml`（新規）。
- `docs/web.md:311-339`、`docs/deployment.md`、`docs/requirements.md:126`、`apps/web/vercel.json`。

**仕様**

| 大きいファイル（`apps/web/public/showcase/`） | すること |
|---|---|
| `seed.zip`（99 MB） | 載せない。デモを記録し直す時だけに使い、見る人は読まない（`docs/showcase.md`）。リポジトリには残す。`runtime/` も同じ |
| `snapshot/journal-….json` の 3 つ（32〜35 MB） | 1 つの場面を、24 MiB 以下の部品に分けて書く。`journal.json` はすでに部品の並びを持ち、画面はそれを順に読む |
| `snapshot/<24 桁>.zip` の 4 つ（31〜35 MB） | 20 MiB ごとに `<24 桁>.zip.0`、`.1` に分け、`snapshot/split.json`（新規）に個数、合計の大きさ、SHA-256 を書く。`staticFile` は、一覧にある名前だけを順に取り、つないで、SHA-256 を確かめて返す |

- 映像（`/marketing/*.webm`、`*.mp4`）は、`site.ts` が範囲の指定に応える。Workers の静的な配信は、範囲を頼まれても全体を 200 で返し、Safari が再生できないことがある（[説明](https://developers.cloudflare.com/workers/static-assets/billing-and-limitations/#range-requests)）。`run_worker_first` に映像の道だけを入れ、`env.ASSETS.fetch()` で読んだ中身から、206 と `Content-Range` を返す。最も大きいもので 1.8 MB なので、全体を読んでから切り出す。
- 転送：`_redirects` に `/product` から `/`（308）、`/workspace-review` と `/workspace` から `/demo`（307）。`www` は、Cloudflare の Redirect Rules で同じ道へ 308 で送る（オーナーが画面で作る。静的なファイルの応答は `site.ts` を通らず、`_redirects` は住所ごとの転送を書けないため）。
- ヘッダー：`next.config.ts` と同じ値を `_headers` に書き出す。書き出した後に、いまのサイトの応答と、ページごとに比べる。
- 古い住所 `cytellect.vercel.app` は Vercel だけが応えられる。転送だけを行う小さなプロジェクトを Vercel に残し、期限なく続ける。その置き方が契約の条件に合うかは、オーナーが確かめる。
- ダウンロードの案内は、配布の記録が変わった時に組み立て直す。`public-site.yml` を、`Verify` の成功、`Prepare Windows release` の終わり、手動で動かす。`VERCEL_ENV` を見る条件は、新しい変数 `CYTELLECT_SITE_RELEASE=production` に替える。
- 計測、検索の設定、`robots.txt`、`sitemap.xml` は同じ住所のまま変えない。

**手順**
1. 書き出しと、大きいファイルの分け方を作る。Vercel のままでマージし、デモが同じに動くことを確かめる。
2. `site.ts` を作り、仮の住所に置く。いまのサイトと、全ページの状態、ヘッダー、本文の SHA-256 を比べる。
3. 住所の向き先を変える（オーナー。[手順書](runbooks.md#3-住所とメールの設定)）。切り替えの前日に、DNS の期限を 300 秒にする。
4. 7 日のあいだ、Vercel のプロジェクトを残す。問題がなければ、転送だけにする。

**試験** `pnpm --dir apps/web test:e2e public-demo.spec.ts showcase.spec.ts marketing.spec.ts` を、仮の住所に向けて動かす。`services/app-worker/src/site.test.ts`（新規）：範囲の指定（先頭、途中、末尾、範囲の外は 416）、転送。`tests/test_showcase_journal_files.py` に、大きい場面を分けて、読むと元と同じになることを足す。書き出したフォルダーに 25 MiB を超えるファイルがない。

**完了の条件** 同じ住所で同じ内容が見られる。古い住所から転送される。映像が Safari で再生できる。

**戻し方** DNS の向き先を Vercel に戻す（RB-5。300 秒と、手元の控えの時間で戻る）。
