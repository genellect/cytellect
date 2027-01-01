# クラウド移行：共通の契約

[実装計画](plan.md)の作業が共有する約束をまとめる。[作業の仕様](plan.md#2-文書の構成)は、ここに書いた名前・値・形をそのまま使い、書き換えない。変える必要が出たら、先にこの文書を直す PR を出す。

場所の表記：`api/` = `services/api/src/cytellect_api/`、`worker/` = `services/worker/src/cytellect_worker/`、`analysis/` = `packages/analysis/src/cytellect_analysis/`、`web/` = `apps/web/src/`、`relay/` = `services/proposal-worker/src/`。

## 1. 2 つの実行の形

| | `local`（既定） | `cloud` |
|---|---|---|
| 使う場面 | Windows 版、Docker 版、公開デモ、試験 | テスト環境と本番 |
| DB | `data_dir` の SQLite | PostgreSQL 17 |
| ファイル | `data_dir` | オブジェクトの保管先（R2。S3 互換の呼び方だけを使う） |
| 解析 | 同じ計算機の作業プロセス | Modal の台 |
| 利用者 | 招待コード、または PC の所有者 | 研究室（ログインは中継サービス） |

- 形は設定 `CYTELLECT_RUNTIME` で決める。値がなければ `local`。
- 測定、検出、統計、作図のコードは分けない。差は、DB・ファイル・ジョブの受け渡し・利用者の 4 つの窓口だけに置く。`analysis/` は `CYTELLECT_RUNTIME` を読まない。
- 計算の道すじを変える変更（K8-1、K8-2、K8-3、K10、K13）は、`CYTELLECT_FAST_PATHS` で切り替える。値は `measurement`、`engine-start`、`corrections` のカンマ区切りで、読むのは `analysis/options.py` の `fast(name)` だけ。既定は空（いまの道すじ）で、クラウドの API と台は 3 つとも有効にする。`main` にマージした変更は PC 版へ自動で配布されるため、PC 版で有効にするのは、テスト環境で基準と一致した後（P1-1）にする。前の道は、その次の公開で消す（P1-2）。
- クラウドだけのコードは `api/cloud/` と `worker/cloud/` に置く。`local` の経路は、この 2 つを読み込まない（読み込みの試験で守る。PC 版の起動を遅くしない）。

### 1.1 テスト環境と本番の違い

違うのは、次の表のものだけにする（2026-12-25、オーナーの判断。[計画 §4](plan.md#4-進め方の決まり)の 6）。受け付ける画像、画面、計算、枚数と大きさの上限、断り方、文は同じ。テスト環境で通った動きが、そのまま本番の動きになる。

| 違うもの | テスト環境 | 本番 | 理由 |
|---|---|---|---|
| 住所、鍵、置き場所 | 専用のもの | 専用のもの | 片方の誤りを、もう片方に及ぼさない |
| 使う人 | オーナーの研究室、確認用の研究室 | 招いた研究室、確認用の研究室 | 新しい版を先に試す場所のため |
| DB の会社 | 段階 1 は Supabase。段階 2 からは本番と同じ | PlanetScale | 段階 1 の費用。段階 2 で同じにして試し直す |
| 解析、GPU、AI の月の枠 | 小さい（値は別紙） | 値は別紙 | 費用。枠に届いた時の動きは同じ |
| 解析を残す期間 | 最後に使ってから 30 日。バックアップは取らない | 消すまで。毎晩バックアップを取る | 研究画像の写しを増やさない |
| 新しい版を置く時 | マージのたびに自動 | テスト環境を通った版だけ | 公開の手順（W20-2、W21） |

`CYTELLECT_ENVIRONMENT` を読んでよいのは、必須の設定の確認、オブジェクトと票と身元の書類の宛先、管理の命令（`--yes-production`）、画面の「テスト環境」の表示だけ。`tests/test_cloud_app.py` が、ほかの場所で読んでいないことを確かめる（K7）。

## 2. 設定（環境変数）

`cloud` のときに必須の値がなければ、起動を失敗させる（コード `cloud_setting_missing` と変数の名前だけを出し、値は出さない）。`CYTELLECT_ENVIRONMENT` は Web サービスだけが持つ。これがあるのに `CYTELLECT_RUNTIME` が `cloud` でなければ、API も `cytellect cloud` のコマンドも始めない。値のうち、金額、住所、アカウント、プロジェクトの名前は公開しない（[計画 §3](plan.md#3-公開しない値)）。

### 2.1 API、解析の台、夜間の処理

| 名前 | 使う所 | 既定 | 意味 |
|---|---|---|---|
| `CYTELLECT_RUNTIME` | API、台 | `local` | 実行の形 |
| `CYTELLECT_FAST_PATHS` | API、台 | 空 | 新しい計算の道すじ（§1）。クラウドは `measurement,engine-start,corrections` |
| `CYTELLECT_ENVIRONMENT` | API、台、入口 | — | `staging` か `production`。オブジェクト、票、身元の書類の宛先に含める |
| `CYTELLECT_APP_ORIGIN` | API | — | 既存。画面の住所。ブラウザーが送る形で書く（`https://` で始まり、小文字で、`:443` を付けない）。送り元の確認に使う |
| `CYTELLECT_CODE_REVISION` | API、台 | — | 既存。40 桁の Git のコミット。イメージを作る時に入れる。版（§10）に使う |
| `CYTELLECT_DATABASE_URL` | API | — | `postgresql+psycopg://…`。取引ごとの中継（プーラー）の住所 |
| `CYTELLECT_DATABASE_DIRECT_URL` | 移行、夜間の書き出し | — | 中継を通さない住所。API には渡さない |
| `CYTELLECT_DATA_DIR` | API、台 | — | `cloud` では消えてよい作業場所。API は `/tmp/cytellect`（K22 から `/work`）、台は `/work` |
| `CYTELLECT_OBJECT_ENDPOINT` / `_BUCKET` / `_REGION` | API | リージョンは `auto` | 保管先 |
| `CYTELLECT_OBJECT_ACCESS_KEY_ID` / `_SECRET_ACCESS_KEY` | API | — | 保管先の鍵。台には渡さない |
| `CYTELLECT_FILE_CACHE_BYTES` | API | `268435456`（256 MiB） | 手元に置くファイルの合計の上限。取っている途中のものも数える。入らない依頼は、順番を待つ。使い終わったものを、古い順に消す（K5-1） |
| `CYTELLECT_IDENTITY_KEYS` | API | — | 身元の書類（§7）を確かめる公開鍵の JWKS |
| `CYTELLECT_TICKET_KEY` | API | — | 解析の票（§6.3）の署名の鍵。32 バイトの base64url |
| `CYTELLECT_MAINTENANCE_CALLERS` | API | — | 定期処理の窓口を呼べるサービスアカウント（カンマ区切り） |
| `CYTELLECT_DISPATCH_MODE` | API、台を置く時 | `push` | `push`（1 件ずつ渡す）、`pull`（台が取りに来る）、`off`。`pull` に替える時は、先に台を置き直す（台の `timeout` が変わる） |
| `CYTELLECT_CPU_CONTAINERS` / `CYTELLECT_GPU_CONTAINERS` | API、台を置く時 | `9` / `4` | 同時に動かす台の上限。GPU が `0` なら、GPU を使う検出を受け付けない |
| `CYTELLECT_BUDGET_USD` | API | — | 用途ごとの月の枠（JSON：`{"production": …}`）。値は別紙 |
| `CYTELLECT_LAB_LIMITS` | API | — | 段階 4 から。研究室ごとの枠の既定の値（JSON：`images_per_month`、`storage_bytes`、`concurrent_jobs`）。値は別紙 |
| `CYTELLECT_MAX_UPLOAD_BYTES` | API | — | 既存。1 つの解析に置ける画像の合計（バイト）。なければ上限なし（F6）。研究室の容量は `CYTELLECT_LAB_LIMITS` で決める |
| `CYTELLECT_WORKSPACE_RETENTION_MODE` | API、移行 | `ttl` | 既存。`production` では `manual`（消すまで残す）だけを受け付ける。`staging` では `ttl` だけ（§1.1）。移行が同じ値を DB に記録する（§3.3） |
| `CYTELLECT_RETENTION_SECONDS` | API | `86400` | 既存。`ttl` の時に、最後に使ってから消すまでの秒数。`staging` では `2592000`（30 日） |
| `CYTELLECT_TRASH_DAYS` | API、夜間 | `14` | 消した解析を戻せる日数。14 より小さい値は断る |
| `CYTELLECT_BACKUP_BUCKET` | 夜間 | — | バックアップの置き場所。API と台には渡さない |
| `CYTELLECT_BACKUP_SKIP_LABS` | 夜間 | 空 | バックアップから外す研究室の番号（カンマ区切り）。確認用の研究室だけに使う |
| `CYTELLECT_API_JOBS` | API | `0` | 東京で同時に動かす統計、図、書き出しの数。`0` ならすべて Modal で動かす。K22 で `2` にする |
| `CYTELLECT_RESTORE_DATABASE_URL` | 復元の命令 | — | 戻す先の、空の別の DB |
| `CYTELLECT_WORKER_IMAGE` | 台を置く時 | — | 台のイメージのダイジェスト |
| `MODAL_TOKEN_ID` / `MODAL_TOKEN_SECRET` / `MODAL_ENVIRONMENT` | API | — | 環境ごとのサービスユーザーの鍵 |
| `CYTELLECT_PROPOSAL_URL` / `CYTELLECT_PROPOSAL_TOKEN` | API | — | 既存。AI の中継サービスの住所と、API の鍵。どちらかがなければ、AI の機能だけが止まる。鍵が 32 バイトの乱数（base64url で 43 文字）より短ければ、起動しない |
| `CYTELLECT_AI_QUEUE` | API | — | 段階 5 から（K18）。AI の依頼を並べる Cloud Tasks の列。なければ、いまの待つ形のまま |
| `CYTELLECT_DAILY_PLAN_USD` | API | — | 1 日の費用の予定。2 倍を超えたら知らせる（K20-2）。値は別紙 |
| `CYTELLECT_ERROR_DSN` | API、ジョブ | — | エラーの連絡（Sentry）の宛先。なければ送らない |
| `CYTELLECT_PRICE_LIST` / `CYTELLECT_BILLING` | API、夜間 | — / `draft` | 段階 5 から（W26）。料金表（JSON）と、明細だけか、請求書も出すか。値は別紙 |
| `CYTELLECT_SECRETS` | API、ジョブ | — | 秘密の値を 1 つにまとめた JSON（`{"CYTELLECT_DATABASE_URL": "…"}`）。起動の最初に、中の名前を環境変数へ移して消す（W20-1）。クラウドでは、この表の鍵と接続先を、すべてこの形で渡す |
| `CYTELLECT_JOB_SECRETS` | ジョブ | — | 同じ形。ジョブだけが使う値（`CYTELLECT_DATABASE_DIRECT_URL`）を入れる |

### 2.2 画面、入口、中継サービス

| 名前 | 使う所 | 意味 |
|---|---|---|
| `CYTELLECT_WEB_MODE=cloud`、`CYTELLECT_BUILD_ID` | 画面を作る時 | 作り方（W02）と、画面の版。版は、API の `CYTELLECT_CODE_REVISION` と同じ 40 桁 |
| `API_ORIGIN` | 入口（公開する時に渡す） | Cloud Run の住所。ID トークンの宛先にも使う |
| `GOOGLE_SERVICE_ACCOUNT_KEY` | 入口の秘密 | API を呼ぶためだけのサービスアカウントの鍵。空か `{}` なら、API への道がすべて 503 になる |
| `WEB_ENVIRONMENT`、`WEB_APP_ORIGIN` | 中継サービス | `staging` か `production` と、画面の住所（メールの文に入れる） |
| `IDENTITY_SIGNING_KEY` | 中継サービスの秘密 | 身元の書類（§7.3）の署名の鍵 |
| `MAIL_ENDPOINT` | 中継サービス（手元と CI だけ） | メールの代わりの受け口。`http://127.0.0.1:<番号>/` か `http://localhost:<番号>/` だけを使い、ほかの値は無視する |
| `HOSTED_API_TOKEN_SHA256` | 中継サービス | API の鍵（`CYTELLECT_PROPOSAL_TOKEN`）の SHA-256。鍵を替える間だけ、カンマで 2 つ書ける。空なら、API からの依頼を断る |
| `LAB_PROPOSAL_USD_MONTH`、`LAB_HOURLY_REQUESTS` | 中継サービス | 研究室ごとの AI の月の枠（値は別紙）と、1 時間の回数（空なら 240） |
| `RUN_NOTICES`、`GOOGLE_LOGIN_CLIENT_ID`、`GOOGLE_LOGIN_CLIENT_SECRET` | 中継サービス | `RUN_NOTICES` は段階 4 から（W17）、ほかの 2 つは段階 1 から（W29） |

金額の枠、1 回の上限、通知先などの値は、環境の設定に置き、コードと公開文書に書かない。必須の一覧（`api/config.py` の `CLOUD_REQUIRED`）に足すのは、その値を初めて使う作業：`CYTELLECT_OBJECT_*` は K5-1、`CYTELLECT_TICKET_KEY` は K6-1、`CYTELLECT_BUDGET_USD` は K6-2、`CYTELLECT_MAINTENANCE_CALLERS` は K23、`MODAL_*` は K12-3、`CYTELLECT_LAB_LIMITS` は W07-1、`CYTELLECT_IDENTITY_KEYS` は W06-1、ほかは K7。足す時は、同じ PR で、値の置き場所（`infra/cloud/run/*.json` か、手順書の鍵の表）も足す。

## 3. DB

### 3.1 つなぎ方

- `Store` は、`CYTELLECT_DATABASE_URL` があれば PostgreSQL、なければ `data_dir` の SQLite を使う。
- ドライバーは `psycopg`（3 系）。`pyproject.toml` の任意の依存 `cloud` に入れ、PC 版には入れない。
- PostgreSQL の接続：`pool_size=5, max_overflow=5, pool_timeout=10, pool_pre_ping=True, pool_recycle=300`、`connect_args={"prepare_threshold": None, "connect_timeout": 10}`。`prepare_threshold=None` は、取引ごとの中継が事前に準備した文を扱えないため。検証と本番で同じ設定にする。
- 書き込みの取引（`Store.transaction()`）は、PostgreSQL では先頭で次を実行する。SQLite はいまの `BEGIN IMMEDIATE` のまま。

  ```sql
  SET LOCAL lock_timeout = '10s';
  SET LOCAL statement_timeout = '30s';
  SET LOCAL idle_in_transaction_session_timeout = '30s';
  SELECT pg_advisory_xact_lock(1129927729);  -- 'CYT1'。サービス全体で 1 本
  ```

- 読むだけの処理（`Store.read()`、`one()`、`rows()`）はロックを取らない。`read()` は、PostgreSQL では `SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY` を付け、中の読み取りがすべて同じ時点の状態を見るようにする。
- 取引か `read()` の中で `one()`・`rows()`・`read()` を呼んだときは、2 本目の接続を開かず、開いている接続を使う（`contextvars.ContextVar` で渡す）。取引の入れ子は例外にする。2 本目を開くと、接続の数に達したときに、ロックを持つ側と待つ側が互いに待つ。
- 時刻は `Store.now(conn)` で読む。PostgreSQL は `extract(epoch from clock_timestamp())`、SQLite は `time.time()`。貸し出しの期限の計算と比較は、すべてこの時刻で行う（手元の SQLite だけを使う作業プロセスの子の見張りは、同じ計算機の `time.time()`）。
- ロックの待ちが 10 秒を超えたら、HTTP 503 と `busy_try_again` を返す。
- `COMMIT` の答えが届かなければ、保存できたかどうかは分からない。同じ 503 を返し、その行のために書いたファイルは消さない。

### 3.2 取引の規則

1. 取引の中で、保存したファイル、ネットワーク、別の接続に触らない。
2. 読んでから書く処理は、同じ取引の中で読む。
3. 並び順は列で決める。`ORDER BY` のない一覧を返さない。
4. JSON の NaN・Infinity は null にする（`storage.clean()` を通す）。文字列の列に NUL を入れる依頼は、422 で断る。
5. 列を足す変更と、列を消す変更を、同じ公開に入れない。

### 3.3 移行

- 移行は 1 本の系列で、SQLite と PostgreSQL の両方で動かす。番号は、マージの時点で空いている次の番号を使う（`0017` は欠番。取り込みが使う予定だったが、`0018` と `0019` が先に入ったので、`0020` になった）。
- `main` に入った移行の前に、別の移行を差し込まない。`main` に入った版は、すぐに PC 版として配られる。その番号まで上がった DB では、前に差し込んだ移行は動かず、表がないままになる（手元で確かめた）。`main` に入った順は、`tests/test_row_order.py` の一覧 `RELEASED` が持つ。新しい移行は、その最後に足す。下の表の順と違う順で `main` に入る時は、後から入るほうが、いちばん後の番号を取る（あいだの番号は空いたままでよい）。
- `local` は、いまのとおり `Store` の起動時に移行する。`cloud` は、公開の手順の中で `cytellect cloud migrate` を 1 回だけ動かし、API の起動時には移行しない。API は `/v1/ready` のたびに版を比べ、DB が古ければ 503 にする。
- `cytellect cloud migrate` は、その環境の保存の決まり（`CYTELLECT_WORKSPACE_RETENTION_MODE`）も `retention_policy` に記録する。記録済みの決まりと違えば、何も変えずに失敗する。記録と違う決まりの API は、DB に 1 行も書けず、503 `service_read_only` を返す（残すと決めた解析を消さず、別の環境の DB に新しい解析を置かないように）。

| 番号 | 作業 | 中身 |
|---|---|---|
| `0015_revision_outcome` | K2-1 | `revisions.outcome`（JSON。測った画像、輪郭の記録、失敗の理由）。結果のファイルを読まずに、実行を先へ進めるため |
| `0016_cloud_base` | K2-2 | `workspaces.bytes` を 64 ビットに（PostgreSQL だけ）。`workspaces` に `lab_id`、`created_by`、`updated`。`fields` に `position`（既存の行は登録した順に埋める）。索引：`jobs(state, created)`、`jobs(revision_id)`、`workspace_analysis_runs(state)`、`workspaces(deleted, expires)`、`workspaces(lab_id)`、`sessions(expires)` |
| `0018_field_storage` | K5-1 | `fields.storage`、`numerical_tables.storage`（JSON。ファイルの名前から置き場所を引く。[§5.1](#51-名前)）、`job_attempts.outputs`（JSON。残したファイルの名前と置き場所）、`job_attempts.worker`（JSON。動かした台のイメージと計算機） |
| `0019_job_queue` | K6-1 | `jobs` に、仕事を作る時に書く `lab_id`、`pool`、`stage`、`images`、`run_created`、`run_field`、`run_step` と、渡す間に書く `dispatches`、`handed`、`started`、`call_id`、`version`、`waiting`（[§6.2](#62-渡す順番と台数)）。表 `usage_ledger`、`service_flags` |
| `0020_imports` | R2 | 表 `imports`（選んだファイル、計画、進み具合、使わなかったもの、組ごとに見えたもの `seen`、変更を数える `revised`・`listed`・`version`）と `replaced_fields`（置き換わった視野と、それについて決めてあったこと `said`）。どちらも `storage` を持つ（`replaced_fields` は `fields` と同じ。`imports` は、選んだファイルの番号から引く。K5-1）。`fields` に `import_id`、`import_key`、`import_form`、`import_path` と `made_of`（どのファイルの何番目の絵か）。`workspaces.readings`（ファイルの形ごとの読み方） |
| `0021_cloud_imports` | W13-3 | `jobs` に `run_seconds`（取り込みの 1 回の上限。ほかの仕事では空）。表 `waiting_fields`（台が読み、終わりの入れ替えを待つ画像。`fields` と同じ列に、`request`、`picture`、`found` を足す。PC 版では空） |
| `0022_trash` | K16-1 | `workspaces` に `trashed`、`purge_after`。表 `purges` |
| `0023_backups` | K19-1 | `workspaces.backed_up`、`purges.backup_deleted` |
| `0024_lab_limits` | W07-1 | 表 `lab_limits`、`lab_usage` |
| `0025_lab_columns` | K17-1 | 研究室の番号の列（解析の行がある表すべて） |
| `0026_row_security` | K17-2 | 行ごとの見える範囲（PostgreSQL だけ）。列を足した版が 7 日動いた後の、別の公開にする |
| その後 | W17、W19、K18、W26 | 足す列と表は、それぞれの作業に書いた |

中継サービスの D1 は別の系列で、`0006_web_access`（W05-1）、`0007_web_request_lab`（W05-2）、`0008_identities`（W29）、`0009_lab_invitations`（W11-1）、`0010_run_notices`（W17）、`0011_terms`（W25-2）の順に足す。

版の条件に入れる画像の写しは、`api/db.py` の `field_snapshot(row)` で作り、いまの 8 つの列だけを入れる。新しい列（`position`、`import_id`、`import_key`、`import_form`、`import_path`、`made_of`、`storage`、`lab_id`）が、版の条件、書き出し、ハッシュ値に入らないようにするため。最初に列を足す作業が、この関数も足す。

新しい列は、値がなくても読めるようにする（`nullable=True` か既定値）。型は、時刻が `Float`（UNIX 秒）、番号が `String`、金額が `Float`（ドル）で、いまの表に合わせる。

| 表 | 列 |
|---|---|
| `usage_ledger` | `id`（試行の番号 + 工程、主キー）、`month`（`2027-01`。索引）、`lab_id`、`workspace_id`、`job_id`、`pool`（`cpu` / `gpu`）、`state`（`reserved` / `settled`）、`seconds`、`reserved_usd`、`usd`、`created`、`settled`。`id`、`month`、`pool`、`state`、`created` のほかは空でもよい（解析を消した後と、W15-1 の行には、番号がない） |
| `service_flags` | `key`（主キー。`accept_analysis`、`read_only`、`purge`、`sweep_delete`、`originals_compress`、`nightly_done`、`workers_on_cloudrun`、`warm_until`）、`value`（JSON）、`reason`、`updated`、`updated_by` |
| `purges` | `workspace_id`（主キー）、`lab_id`、`trashed`、`purge_after`、`state`（`waiting` / `objects` / `rows` / `done`）、`objects_deleted`、`finished` |

## 4. ファイルの窓口（K4）

保存したファイルは `store.files` だけを通して読み書きする。`Store.safe_path()` と `Store.relative_path()` を使ってよいのは、`api/files.py` と `api/db.py` だけ。守られていることは、構文木を調べる試験（K4-3）で確かめる。

```python
class Files(Protocol):
    def get(self, *parts: str) -> Path: ...                      # DB に記録した相対の場所と、中の名前
    def has(self, *parts: str) -> bool: ...
    def record(self, *parts: str) -> dict[str, int | str]: ...   # {"bytes", "sha256"}
    def folder(self, result_dir: str, names: Iterable[str]) -> Path: ...
    def field(self, wid: str, fid: str, name: str) -> Path: ...  # 画像のファイル
    def field_has(self, wid: str, fid: str, name: str) -> bool: ...
    def table(self, wid: str, tid: str, name: str) -> Path: ...  # 数値の表のファイル
    def preview(self, wid: str, fid: str, names: Sequence[str], draw: Callable[[], Sequence[bytes]], memory: int) -> list[bytes]: ...  # 縮小画像。前に描いたものか、いま描いたもの
    def taking(self, memory: int | None) -> ContextManager[None]: ...   # 大きいファイルから計算する間に使うメモリー。cloud では、入るまで待つ
    def work(self, *parts: str) -> Path: ...                     # 公開しない作業場所
    def free(self) -> int | None: ...                            # あと何バイト書けるか。答えられない時は None（cloud）
    def send(self, *parts: str, media_type: str, filename: str) -> Response: ...
    def expired(self, result_dir: str) -> bool: ...              # 期限の過ぎた書き出しか。local ではいつも False
    def draft(self, wid: str, kind: Literal["fields", "tables"], item: str,
              received: Mapping[str, str] | None = None) -> ContextManager[Draft]: ...   # received は cloud だけ（送られた元画像の名前）
    def publish_run(self, job: Mapping, output: Path) -> str: ...  # result_dir に入れる値
    def delete_workspace(self, wid: str, runs: Sequence[str], legacy: Sequence[str] = ()) -> int: ...
    def free(self) -> int | None: ...                              # あと何バイト置けるか。cloud は None（上限は W07-1）

class Draft:
    folder: Path                          # 書いてよいフォルダー
    def publish(self) -> dict | None: ... # DB の取引の前に 1 回。storage に入れる値。local は None
    def keep(self) -> None: ...           # DB への記録が終わった後に呼ぶ。呼ばずに抜けると消える（CommitUnanswered の時は残る）
```

- 返すパスは読み取り専用として扱う。書き換えない。ないときは `FileNotFoundError`。置き場所につながらないだけのときは、ほかの `OSError` にする（「ない」と答えない）。読み直す側（`api/outcomes.py`）が、この 2 つを分けて扱うため。`has` も、`cloud` ではつながらない時に `False` を返さない。`local` の `has` は、いまの `Path.is_file` のまま（Python 3.14 では、つながらない時も `False`）。
- 公開したファイルは上書きしない。直すときは、新しい試行の番号で別の場所に書く。
- 登録の順番は、`draft` に書く、中身を確かめる、`publish()`、取引で行を足す、`keep()`。`draft` を後の取引まで開いたまま持つ時は、その取引を `with held:` の中で行う（取引の失敗が `draft` に伝わるように）。
- `draft` は、行が残ったか分からない時（`CommitUnanswered`。後の失敗が代わっていても）は、ファイルを消さない。登録の間に解析が消されていれば、何が失敗していても、答えは 404 `workspace_not_found`。
- `work` は、その計算機だけのファイルの場所。`cloud` では、いつ消えてもよいものだけを置く。
- 取り込み（R2）で選ばれたファイルは、`local` では `work("workspaces", <解析>, "imports", …)` に置き、解析と一緒に消す。`cloud` では、オブジェクトに置き（`imports.storage`）、`work` はこの場所を断る。
- `local` の置き場所、名前、中身は、いまと同じにする（配布済みの PC 版のデータがそのまま読める）。
- 返したパスを誰かが持っている間、そのファイルは消えない。`cloud` では、使い終わったものから消える。パスを文字列に替えて使う時は、パスも持っておく。
- `taking` には、その間に使うメモリーの上限をバイトで伝える。前もって分からない時は `None`（`cloud` では 1 つずつ行う）。中では、ファイルを求めない。`local` では何もしない。
- `cloud` は、必要な時に保管先から取り、ハッシュ値を確かめて手元に置く。登録した TIFF の配列（`channel-<id>.npy`、`labels.npy`）は保管せず、元の画像から作り直し、`image_info` のハッシュ値と一致することを確かめる。取り込みの面は、いつも保管する（[§5.1](#51-名前)）。
- 保管先が答えない時は `StorageError`（`OSError` の子）。保管したファイルが記録と違う時と、記録にあるのに保管先にない時は `StoredFileDamaged`（`ValueError("stored_file_damaged")` の子）。元画像は記録のとおりで、いまの版ではそこから同じ配列を作れない時は `ReaderChanged`（`ValueError("image_reader_changed")` の子。[§5.1](#51-名前)）。どれも `cloud` だけで起き、答えは決まっている（[§8.3](#83-新しいエラーコード)）。
- `OSError` か `ValueError` をまとめて別の答えに替える所は、その前で、上の 3 つ（`files.STORAGE_FAULTS`）をそのまま通す。「結果がない」「結果が正しくない」「画像が読めない」と、間違って答えないため。
- `cloud` の `send` は、`.zip` を送らない。ブラウザーが、保管先から直接受け取る（`GET /v1/jobs/{jid}/files/{name}/link`、K5-2）。
- 書き込みの取引の中で呼ばない（§3.2）。

## 5. オブジェクト（K5）

### 5.1 名前

```text
incoming/<研究室>/<取り込み>/<番号>                      選ばれたファイル（形式を問わない）。番号は、一覧の順（0 から）。同じ番号をもう一度送る時は `<番号>-<何回目か>`。取り込みの台が圧縮する（K5-3）まで、ここが置き場所になる
labs/<研究室>/<解析>/fields/<画像>/<試行>/<名前>.cyz     画像のファイル（ch<番号>.tif、ome.tif、labels.tif、array<番号>.npy、outline<番号>.npy）
labs/<研究室>/<解析>/fields/<画像>/<試行>/preview<番号>.png  縮小画像。段階 4 から（K14）。圧縮しない
labs/<研究室>/<解析>/imports/<取り込み>/<試行>/<番号>.cyz  取り込みで選ばれたファイル。圧縮の後
labs/<研究室>/<解析>/tables/<表>/<名前>.cyz              table.json、input.csv
labs/<研究室>/<解析>/runs/<試行>/<番号>.cyz              輪郭、測定値、統計、図。番号は 0 からの整数
labs/<研究室>/<解析>/runs/<試行>/<番号>.zip              書き出し（二重に圧縮しない）
ledger/deletions/<解析>/<ミリ秒>-<trash|restore|purge>.json  消した、戻した、消し終えた記録（DB の外の控え）
```

- 研究室、解析、画像、取り込み、表、試行の番号はすべて UUID。ファイル名、条件、染色の名前を、オブジェクトの名前とメタデータに入れない。研究者が選んだファイルの名前にも、画像の面の名前（取り込みは、色の番号をファイルの記録から作る。例：`channel-alexa488-tubulin.npy`）にも、結果のファイル名（`background-<染色>.npy`）にも、染色や条件が入るため。
- ファイルの名前とオブジェクトの名前の対応は、DB の `fields.storage`、`numerical_tables.storage`、`job_attempts.outputs` と、取り込みの `replaced_fields.storage`、`waiting_fields.storage`、`imports.storage` だけに置く。どれも同じ形：`{"<名前>": {"key", "codec", "sha256", "bytes", "stored_bytes"}}`。`<名前>` は PC 版のファイルの名前（`imports.storage` だけは、選んだファイルの番号）。`codec` は `cyz` か `none`、`sha256` と `bytes` は元のファイルの値。取り込みで選ばれたファイルの `sha256` は、読むまで `null`（W13-2。送る時は大きさだけを確かめ、W13-3 の読み取りが値を入れる）。もう一度送ったものには `copy`（何回目か）を、ブラウザーが中身を伝えたものには `content` を足す（W14-3。元のファイルの SHA-256。16 MiB を超えるものは、16 MiB ごとの SHA-256 を並べたものの SHA-256。選び直したファイルを見分けるためだけに使い、読む時の照合には使わない。圧縮したもの（K5-3）に替えても残す）。縮小画像（K14）の項目だけは、`display` と `reduction` を足す。登録した TIFF の元画像の項目には、その配列を作った読み取りの番号 `reader` を足す（下）。消す、掃除する、量を数える、写す、戻す処理（K16、K5-3、K19）は、いつもこの 6 つの列をすべて見る。
- 画像のファイルのうち、保管するものと、要る時に作り直すもの（`api/stored_arrays.py` の `kept_files`、`original_of`）：

  | 画像 | 保管するもの | 作り直すもの |
  |---|---|---|
  | 登録した TIFF | 元画像（`ch<番号>.tif` か `ome.tif`、輪郭があれば `labels.tif`） | `channel-<id>.npy`、`labels.npy` |
  | 取り込み | 測る面 `channel-<id>.npy`（`array<番号>.npy`）、輪郭を探す面 `outline-<id>.npy`（`outline<番号>.npy`）、`ome.tif`。番号は `image_info.channels` の並び順 | なし |

  作り直しに使うのは、登録の時の読み取り。その番号を元画像の項目に `reader` として記録し、`api/stored_arrays.py` の `READERS` が番号ごとに持つ。番号の指す読み取りは、後から変えない。変えると、それまでに登録した画像が開けなくなる。
  - 読み取りの側を直して、どれかのファイルの値が変わるか、前は読めたファイルを断るようになる時は、次の番号を付け、前の番号の読み取りを残す。
  - 部品（`tifffile`、`imagecodecs`、`numpy`）の版を上げて、前と同じ配列を作れなくなる時は、上げる前に、その番号の画像の配列も保管する。保管した配列は、作り直さずに使う。
  - 登録済みの公開画像から作った 9 種類のファイルについて、番号ごとの配列のハッシュ値を試験が固定する（`tests/test_stored_arrays.py`）。落ちたら、上の 2 つのどちらかを行う。
  - 同じ配列を作れない時は、元画像が壊れたとは答えない（500 `image_reader_changed`）。元画像はそのまま残り、読める版に替えれば開ける。

  取り込みの面は、選ばれたファイルからも `ome.tif` からも作り直さない。選ばれたファイルは数 GB になりえて、読み取りの部品の版で値が変わりうる。`ome.tif` には全部の色が入り、色の数にも大きさにも上限がない。輪郭を探す面は、どの TIFF にもない。
- 1 つのファイルは、1 つのオブジェクトにする。1 回の PUT で書けるのは 5 GiB まで。取り込みで選ばれたファイルのうち 16 MiB を超えるものは、分けて送る形（マルチパート）で、16 MiB ずつ送る（W13-2）。10,000 個までなので、1 つのファイルは 160 GB まで。
- 名前は `api/cloud/objects.py` の関数だけが作る。番号が UUID の形でなければ例外にする（空の番号で広い範囲を消さないため）。
- `result_dir` には、`cloud` では `labs/<研究室>/<解析>/runs/<試行>` を入れる。
- 書き込みは `If-None-Match: *` を付け、同じ名前への 2 回目を断る。保管先の答えは 412 `PreconditionFailed`。削除の防止の期間にある名前（`labs/`、`ledger/`）では、R2 は防止のほうを先に確かめ、[409 `ObjectLockedByBucketPolicy`](https://developers.cloudflare.com/r2/buckets/bucket-locks/) を返す。どちらも「その名前のものが、もうある」として扱い、大きさが記録と同じことを確かめてから先へ進む。答えだけが失われて送り直した時に、こうなる。
- R2 で同じ名前に書けるのは、[1 秒に 1 回まで](https://developers.cloudflare.com/r2/platform/limits/)（超えると 429 `TooManyRequests`）。送り直しは、間隔を空ける。
- `labs/` と `ledger/` には 14 日の削除の防止（バケットロック）を付ける。`incoming/` には付けない。保管先の自動の削除（ライフサイクル）は、終わらなかった分けた送信を 7 日で捨てる既定のもの（R2）のほかは使わず、消すのは、DB を確かめる夜間の処理と、`incoming/` だけを消す 3 つ（圧縮を終えた仕事の `finish`、取り込みやファイルを外した時、大きさが違った時の `arrived`）にする。

### 5.2 圧縮の形式（`.cyz`）

```text
4 バイト  "CYZ1"
8 バイト  元の長さ（リトルエンディアン。下の長さも同じ）
続けて、元の 4 MiB ごとに（終わりは、残った分で）：
1 バイト  並べ替えの幅（1、2、4、8）
4 バイト  この後に続く長さ
続き      バイトを並べ替えた後の zstd（水準 3）
```

- 圧縮するのはファイルの中身そのもの。戻すと、1 バイトも違わない。DB に記録したハッシュ値（元のファイルの SHA-256）は、そのまま使える。
- 4 MiB ずつに分けるのは、取り込みで選ばれた数 GB のファイルも、面の大きい画像も、メモリーに全部を載せずに圧縮し、戻すため。
- 幅は、ファイルの名前や種類では決めない。どの形式のファイルに、何バイトの画素が入っているかは、前もって分からない（16 ビットの TIFF にも、32 ビットの重ね合わせにも、CZI にもなる）。4 MiB ごとに、始め、真ん中、終わりの 64 KiB ずつを 4 つの幅で圧縮してみて、いちばん小さくなる幅にする。幅に足りない端数のバイトは、並べ替えずに末尾に付ける。
- zstd は、変わった 1 バイトの多くを見逃す（手元では、400 回のうち 394 回）。戻す側は、必ず SHA-256 を記録と比べる。
- 圧縮するのは、解析の台（結果と元画像）と、API が自分で作る小さい結果（輪郭の修正、数値の表、東京で動かす統計と図）だけ。東京から外への通信には料金がかかるので、元画像を東京で圧縮して書き戻さない。
- 実装は、既存の依存 `imagecodecs` の zstd と `numpy` で行う。依存を足さない。
- 書かれた長さは信じない。戻す側は、DB に記録した大きさと違うものを断り、それを超えて書かない。1 つの区切りは、4 MiB を超えて展開しない。

### 5.3 一時的な住所

- 15 分で切れる署名付きの住所（PUT、GET、HEAD）だけを渡す。API は、1 つのオブジェクトにつき 1 つを作る。
- 住所の発行の前に、研究室とオブジェクトの関係を DB で確かめる。
- PUT の住所は、`If-None-Match: *` を署名に含める。送る側は同じヘッダーを付ける。分けて送る 1 つ分の住所には付けない（同じ部分を 2 回送っても、1 つになる）。ブラウザーが送る住所は、どちらの形でも、中身の大きさ（`Content-Length`。ブラウザーが自分で付ける）も署名に含める。告げた大きさと違うものは、保管先が断る。R2 の説明にはこの使い方が書かれていないので、テスト環境で、小さいファイルと、分けて送る大きいファイルの 1 つずつで確かめる。断られなかった場合に備えて、`arrived` と `finish` でも大きさを保管先に尋ねる。
- 保管先の CORS は、`app` の住所からの PUT、GET、HEAD だけを許し、依頼のヘッダーは `content-type` と `if-none-match`、見せるヘッダーは `etag` だけにする。切れた住所への応答には CORS のヘッダーが付かないので、画面は、読めない失敗を「期限切れか通信の失敗」として扱う。住所を尋ね直し、届いていなければ、新しい住所で送り直す（W14-2）。
- 住所は、バケットの名前がホストの名前に入る形にする（`https://<バケット>.<保管先>/…`）。Tigris は新しいバケットでこの形だけを受け付け、R2 はこの形も受け付ける（M1-1）。バケットの名前には、点を使わない。
- S3 の呼び出しには `boto3` を使い（依存 `cloud`）、`request_checksum_calculation="when_required"`、`response_checksum_validation="when_required"` にする。中身の一致は、保管先の検査値に頼らず、API か台が SHA-256 を計算して確かめる。

## 6. 解析の受け渡し（K6、K12、K23）

### 6.1 状態と期限

`jobs.state` の種類（`queued`、`running`、`succeeded`、`failed`、`cancelled`）は増やさない。`cloud` では、`running` を `started` の有無で 2 つに分ける。

| 場面 | すること | `lease_until` |
|---|---|---|
| 渡す（`claim`） | `running`、`lease` = 試行の番号、`started` = 空、`attempts` + 1、`dispatches` + 1 | 今 + 280 秒（受付の期限） |
| 台が始める（`start`） | `started` = 今。`lease` が違う、始まっている、期限切れなら断る | 今 + 240 秒（貸し出しの期限） |
| 続いている（`heartbeat`、30 秒ごと） | 取り消されていれば `continue: false` を返す | 今 + 240 秒。ただし `started` + 実行の上限 + 60 秒まで |
| 終わる（`finish`） | いまの `Store.finish` と同じ条件（`lease` が一致し、期限内）で 1 回だけ確定する | 0 |
| 期限切れ：`started` が空 | `queued` へ戻し、`attempts` − 1。`dispatches` が 5 以上なら、失敗にせず `waiting = "workers"` を付けて残す | — |
| 期限切れ：`started` がある | `attempts` が 1 なら `queued` へ戻す。2 なら `failed`（`worker_interrupted`）。取り込みは、足した画像から続けるので、PC 版と同じ 10 回まで | — |

- 1 回の実行の上限（`run_seconds`）：画像 1 枚の解析と GPU の工程は 180 秒。複数の画像をまとめる解析、統計、図、書き出しは 540 秒。核を自動で探す解析（`fiji-stardist-2d`。保存した輪郭を使うものは除く）は、60 秒 + 100 万画素につき 45 秒（画像の画素の合計）がそれより長ければ、その時間で、2 時間まで。仕事を作る時に決め、`jobs.run_seconds` に入れる。取り込みは、大きさとファイルの数から決め、`jobs.run_seconds` に入れる（1,500 秒から 4 時間。W13-3）。台のプログラムは、どの仕事でも、上限を 60 秒過ぎたら自分で終わる。解析は、どの段（区画 1 つの検出など）も終わらないまま 540 秒たった時にも、上限を待たずに `job_time_limit` で終わる。提供元の時間切れは、最長の仕事より長くする。
- 1 件の実行は 2 回まで（GPU の工程と CPU の工程は、別に数える）。提供元の自動のやり直しは使わない（`retries=0`）。台が落ちて同じ入力がもう一度届いても、使い終わった票は `start` が断る。
- 期限切れの処理は、`claim` のたびと、10 分ごとの定期処理で行う。最も遅い場合で、台が消えてから 240 秒 + 10 分 = 14 分、渡しただけで始まっていない仕事は 280 秒 + 10 分 = 14 分 40 秒で待ち行列へ戻る。

### 6.2 渡す順番と台数

- `dispatch()` は、解析を待ち行列に入れた依頼の最後、`finish` の最後、断った `start` の最後、定期処理の 4 か所で呼ぶ。始まる前に取り消された仕事の台は、`start` を断った時に空く。そこで渡さないと、ほかの研究室の仕事が、次の `finish` か定期処理まで待つ。Cloud Run は応答を返した後に計算を続けないので、応答の前に終える。
- 渡す間は、書き込みの順番を全員が待つ。そこで、`claim`、`heartbeat`、期限切れの処理は、決まった列だけを読み、版の条件（`revisions.config`）と `jobs.payload` を読まない。
  - 渡すのに要ることは、仕事を作る時に 1 回だけ調べて、`jobs` の列に書く：研究室 `lab_id`、台の種類 `pool`、工程 `stage`、測る画像の数 `images`（保存した結果だけを使う仕事は空）、実行の中の場所 `run_created`、`run_field`、`run_step`（実行の工程だけ）。
  - 仕事を作るのは `api/db.py` の `add_job` だけ。渡す処理が新しく何かを知る必要ができたら、`job_queue.facts` と列を足す。その時は、前の版が作り、公開の間に待っている仕事（足した列が空）も進むようにする。
- 1 回の取引で、空いている台の数だけ `claim` し、取引を閉じてから、並行して `spawn` する。`spawn` は、失敗したら 1 秒後に 1 回だけやり直す。それでも失敗した分は、`queued` へ戻し（`attempts` と `dispatches` を 1 ずつ減らす）、`waiting = "workers"` を付ける。
- 台の数は、`pool` ごとに、`running` と、期限の残る `cancelled`（まだ止まったと知らせてこない台）の数で数える。`cpu` は `CYTELLECT_CPU_CONTAINERS`、`gpu` は `CYTELLECT_GPU_CONTAINERS` まで。
- 上限が 540 秒を超える解析（大きい画像の核の検出）に同時に渡す台は、`cpu` の台の 3 分の 1 まで（少なくとも 1 台）。数分で終わる仕事が、大きい画像の後ろで待たないようにする。待つ解析には `waiting = "large"` を付ける。取り込みは数えない。
- 取り込み（`import`）は、1 つの解析で同時に 1 件だけ渡す。待っているものが 2 件以上あれば、先に作ったものから。
- 順番：(1) 解析の実行に属さない仕事（統計、図、1 件の直し、取り込み）を、作った順。(2) 解析の実行の工程は、動いている仕事が少ない研究室から（台を使っている仕事を、種類と `pool` を問わずに数える）。同じ研究室の中は、いまと同じ（実行、画像、工程の順）。
- `service_flags.accept_analysis` が偽なら、`claim` は、種類が `analysis` の仕事を渡さない。ただし `config.cohort_sources` がある `analysis`（比べるために、保存した結果をまとめる仕事）は統計の一部として、停止の間も受け付けて渡す。統計、図、書き出しは渡し続ける。受け付けと表示も続ける。
- 外の会社の不調では、解析を失敗にせず、待たせる。台が始まらない仕事には `waiting = "workers"`、保管先につながらない仕事には `waiting = "storage"` を付ける。この 2 つが付いた仕事は、ふだんの `claim` では渡さず、定期処理が `pool` ごとに 1 件だけ渡して試す。試すのは、前に渡した時刻（`handed`）がいちばん古いもの。毎回別の仕事になるので、その仕事だけの理由でだめなものが 1 つあっても、ほかの仕事は待ち続けない。`workers` はどれかの `start` が届いた時、`storage` はどれかの `finish` が成功した時に、同じ `pool` の残りからも印を外し、`dispatches` を 0 にする。
- 取り込みの答え（`GET …/imports`）も、読む仕事が待つ理由を、同じ値で `waiting` に入れる。
- `jobs.waiting` の値は、`budget`（サービス全体の月の枠）、`paused`（停止中）、`lab_images`（研究室の枠。W07-1）、`large`（ほかの大きい画像の解析が、渡せる台を使っている）、`workers`、`storage`。渡した時に空にする。

### 6.3 票

- 中身の `use`（`start`、`session`、`claim`）で使い道を分け、窓口ごとに違う票だけを受け付ける。
- 形：`v1.<中身の base64url>.<署名の base64url>`。署名は `HMAC-SHA256(CYTELLECT_TICKET_KEY, "cytellect-ticket.v1." + 中身)`。
- 渡す時の票：`{"use", "env", "job", "attempt", "stage", "exp"}`。`exp` は受付の期限。台に渡すのは、この票と、呼び出し先の住所だけ。提供元に入力が残ることがあるため、画像、ファイル名、条件、結果は渡さない。
- `start` が返す `session`：同じ形で、`exp` は開始 + `run_seconds` + 120 秒。`heartbeat`、`outputs`、`finish` に使う。
- `pull` の時は、仕事を決めずに台を起こし、`claim` の票（`{"use", "env", "pool", "exp"}`、15 分）を渡す。台は `claim` で 1 件を受け取り、終わったら、次の `claim` を呼ぶ。仕事がないか、始めてから 600 秒を過ぎるか、票の期限まで 60 秒を切ったら終わる。ただし、`finish` で `next` を真にした後は、その答えを待つ間に時間が過ぎても、台が止められていない限り、`claim` をもう 1 回呼ぶ（API は、その分の台を起こしていない）。

### 6.4 台が呼ぶ窓口

住所は `https://<app の住所>/v1/internal/worker/…`。入口は、この 6 つの道だけをログインなしで通し、API が票を確かめる。

| 窓口 | 依頼 | 応答 |
|---|---|---|
| `POST start` | `{"worker": {"image", "version", "cpu", "gpu", "nonce", "reading"}}` | `{"session", "heartbeat_seconds", "run_seconds", "job", "rows", "files", "absent_rows", "absent_files"}` |
| `POST claim` | 同上に `"next"` を足す（`pull` だけ） | 同上に `"claim_seconds"`（票の残りの秒数）を足す。仕事がなければ 204 |
| `POST heartbeat` | `{}` | `{"continue": true}` |
| `POST outputs` | `{"files": [{"path", "bytes", "sha256", "stored_bytes"}]}` | `{"uploads": [{"path", "url", "headers"}]}` |
| `POST reading` | 下（取り込みだけ） | 下 |
| `POST finish` | `{"error", "outcome", "usage": {"seconds", "peak_rss_mb"}, "next"}`。取り込みを途中で返す時（`import_paused`、`storage_unavailable`）は `"carried"`、取り込みが止まった時は、記録のための `"trouble": {"error", "where", "status"}` も | `{"accepted": true}` |

- `reading` は、取り込みの台が、読む物を聞き、見つけた画像を伝え、終える窓口（W13-3）。`session` の票を使う。期限は延ばさない（延ばすのは `heartbeat`）。1 回の依頼に、次のどれか 1 つを入れる。同じ依頼がもう一度届いても、結果は 1 回分のまま。本文は 30 MiB まで。どの応答にも `continue` があり、偽なら、だれももう望んでいない（取り消した、解析を消した）。

  | 依頼 | 応答 | すること |
  |---|---|---|
  | `{"ask": {"part": "record", "seen"}}` | `{"record", "request", "arrived", "forms", "assignments", "aside", "used", "started", "carried"}` | 取り込みの行と、解析の中の、画像のほかの決まり。`request` は、画像をどう読み、どう組み合わせるかの指紋。変わると、終わりを待つ画像を忘れる。`carried` は、前の台が残したもの。`seen` が偽なら、台がもう持っている `seen` を省く |
  | `{"ask": {"part": "rows"｜"former"｜"waiting", "after", "info"}}` | `{"rows", "next", "revised", "listed"}` | いまの画像、入れ替わって外れた画像、終わりを待つ画像を、500 枚ずつ。読み取りを決めるのに要る項目だけ。`info` が偽なら、台がもう持っている `image_info` を省く |
  | `{"addresses": [[番号, 何回目か]]}` | `{"files": [{"number", "copy", "url", "codec", "bytes", "sha256"}]}` | 選んだファイルの住所。100 件まで。外されたか、送り直されたものは入らない |
  | `{"news": {"progress": {"read", "now"}, "found", "seen", "hashes": [{"number", "copy", "sha256"}], "field", "request"}}`（どれもなくてよい） | `{"now": {"revised", "listed", "out"}}` | 進み具合を書く。`field` があれば、その画像を足す。ほかの画像と入れ替わるもの（`waits`）は、`waiting_fields` で待つ。`hashes` は、`copy` がいまのものと同じで、まだ空の時だけ入れる |
  | `{"end": {"number", "last", "base", "came", "gone", "heirs", "facts", "changed", "returned", "open", "found", "read", "seconds"}}` | `{"more"}` | 決まった入れ替えを、1 つの取引で行う。どれも画像の番号で書く。`last` が真で `more` が偽なら、仕事も終わっている。`number` は、その試行の何回目の終わりか。答えは `job_attempts.worker` に残し、同じ番号には同じ答えを返す |
  | `{"pack": [{"number", "copy"}]}` | `{"files": [{"number", "put", "headers", "get"}]}` | 仕事が終わった後だけ。圧縮したファイルの送り先と、読み返す住所。100 件まで。圧縮しないものは入らず、スイッチ `originals_compress` が偽なら空（K5-3） |
  | `{"packed": {"files": [{"number", "copy", "sha256", "bytes", "stored_bytes"}], "seconds"}}` | `{"kept": [番号]}` | 置き場所を、圧縮したものに替え、元を消す。`kept` は、いま圧縮したものを指す番号。`seconds` は台が動いた秒数で、台帳に足す |

  - 何を読み、どの画像がどれと入れ替わるかは、台が、PC 版と同じコード（`import_book.Book`）で決める。API は、行を足す前に確かめ、書く。
  - 伝える画像（`field`）には、`outputs` に伝えたのと同じ `files` を入れる。API は、名前とハッシュ値が画像の記録と合うか、保管先にあるかを確かめてから、行を足す。`end` の取引の中では、保管先に聞かない。
  - 台が送る番号は、どれも、その仕事の取り込み、解析、研究室のものかを、API が確かめる。画像の番号は、ほかの画像のものなら断る。
  - 版：`start` と `claim` の `worker` に、台が話す `reading` の版（整数）を入れる。API の版と違う台には、取り込みを渡さない。その仕事は、回数を数えずに待ち行列へ戻り、`waiting = "workers"` で、定期処理の試しを待つ。公開の途中の数分だけ起きる。ほかの仕事は、いつもどおり渡す。
- `files` は `{"path", "url", "codec", "sha256", "bytes"}` の並び。`path` は DB に記録した相対の場所。
- `nonce` は、台が 1 回の実行ごとに作る乱数。応答だけが失われて `start` を呼び直した時に、同じ台だと分かるようにする。
- `next` は、続けて次の仕事を取る台（`pull`）だけが真にする。GPU の仕事がうまく終わらなかった時は、サーバーを起こし直すために続けて取らないので、真にしない。`finish` では、API は、その台が取る 1 件を除いた数だけ台を起こす。`claim` では、2 回目からの依頼を表し、印（`waiting`）の付いた仕事を渡さない。
- `absent_rows` と `absent_files` は、PC 版でも見つからない行とファイル。台は、見つからなかった時と同じように扱う。
- `outputs` は、§6.6 の一覧にない名前、40,000 件を超えるもの（1 回の依頼と答えに収まる数）、`.zip` を除く `stored_bytes`（圧縮した後の大きさ）の合計が 512 MiB を超えるもの、1 つが 4 GiB を超える `.zip` を断る（`output_not_allowed`）。その種類の結果に要るファイルがなければ `output_missing`。
- 取り込みの `outputs` は、画像 1 つごとに呼ぶ：`{"field": {"id", "channels": [色の番号の並び]}, "files": […]}`。`path` は PC 版の名前（`channel-<id>.npy`、`outline-<id>.npy`、`ome.tif`）で、オブジェクトの名前は、`fields/<画像>/<試行>/` の下の、色の並び順の番号（[§5.1](#51-名前)）。前からある画像で、ファイルがもうあるものは、`uploads` が空。合計の上限は、画像 1 つごとに 4 GiB。
- `outcome` は、`revisions.outcome` に入れる。
- `finish` は、宣言したすべての出力を保管先に問い合わせ、大きさが一致してから、1 つの取引で確定する。足りなければ `output_missing` で失敗にする。`error` が `worker_interrupted` の時は、期限を待たずに、その場で待ち行列へ戻す（回数は数える）。`import_paused`（取り込みを、時間の前に返す）の時は、回数を数えずに戻し、`carried` を `jobs.payload` に置く。取り込みの `storage_unavailable` も同じ。どちらも、続けて 20 回までで、その後は失敗にし、次にすることを文で出す。`storage_unavailable`（保管先の 5xx か通信の失敗が、4 回のやり直しの後も続いた）の時は、回数を数えずに戻し、`waiting = "storage"` を付ける。
- 断る時：票の署名か期限が違う 401 `ticket_invalid`、別の試行に替わった 409 `ticket_superseded`。台は、どちらでも何も計算せずに終わる。

### 6.5 束（台に渡す行とファイル）

- `api/cloud/bundle.py` の `job_bundle(store, job)` が、仕事の種類ごとに、必要な行とファイルを決める（一覧は K12-1）。保存した結果を読んで決めるので、取引の外で呼ぶ。台は、渡された行を手元の SQLite に、ファイルを手元の作業フォルダーに置き、PC 版と同じ子プロセスを動かす。
- 種類 `import` の束は、`jobs` と `workspaces` の行だけ。DB を読み書きする半分は API が行い、台は、読む物を `reading` で聞く。
- 束に含めない：ログイン、招待、利用者、AI との会話、ほかの解析の行。
- 束だけで同じ結果になることを、すべての仕事の種類で試験する（[試験](tests.md)の JB-10）。束にない行やファイルを読もうとしたら、`bundle_incomplete` で失敗させる。

### 6.6 残すファイル

- 後で読むファイルだけを残す。仕事の種類ごとの一覧は K5-2 の表が正本で、`api/cloud/outputs.py` に 1 つだけ置き、台と API の両方が使う。
- 取り込みの仕事は、結果のフォルダーを残さない。残すのは、画像ごとの `stored_arrays.kept_files`。
- 残さない：`engine/` の作業ファイル（Cellpose の生のラベルと受領の記録を除く）、ZIP に入れたファイルの、展開したままの写し（この 2 つは、F6 から PC 版でも残さない）。結果のフォルダーの外にある `request.json`（子プロセスに渡す指示の写し）、`status.json`、Java の一時ファイルも送らない。
- 一覧には、残すものと残さないものの両方を書く。どちらにもないファイルを作った仕事は、失敗する（`output_not_allowed`）。新しいファイルが、Web サービスだけで黙って消えないように。
- 書き出し、論文用のまとめ、まとめてのダウンロードは、いつでも作り直せるので、14 日で期限切れにする。

### 6.7 GPU の工程

- `jobs.stage` は、GPU を使う解析では `gpu` → `main`、それ以外は `main` だけ。
- `gpu`：元の 1 チャンネルと、必要なら核の輪郭を受け取り、Cellpose の生のラベルと受領の記録を `runs/<試行>/gpu/` に残す。終わると、同じ仕事を `stage = main` で `queued` に戻す（`attempts` は 0 から数え直す）。
- `main`：残した生のラベルを読み、いまと同じ処理で核と結び付けて測る。GPU は使わない。
- 使った GPU の種類、精度、コンテナの版は、いまと同じ受領の記録に残す。

### 6.8 費用の台帳

- 渡す時に、最悪の額（起動を待つ 280 秒（GPU の台がモデルを読む時間を含む） + `run_seconds` + 終わりを待つ 60 秒に、単価を掛けた額）を `reserved` で書き、`finish` で実際の秒数に直して `settled` にする。始まった後に戻らなかった試行は、最悪の額のまま `settled` にする。台を起こしたのに始まらなかった試行は、起動を待った時間の額で `settled` にする（起動の時間も課金されるため）。台を起こさなかった試行は、行を消す。
- 単価は、公式の公開価格を `api/cloud/ledger.py` の定数に、確かめた日とともに置く。CPU の台は 1 コア + 4 GiB、GPU の台は、M1-2 が決めた種類（決まるまでは L40S）+ 2 コア + 8 GiB の合計。
- `claim` は、その月の `settled` + `reserved` + 今回の最悪の額が枠（`CYTELLECT_BUDGET_USD`）を超える仕事を渡さず、`jobs.waiting = "budget"` を付けて残す。枠を直すか月が替わると、そのまま続く。
- PC 版の GPU の枠は、いまの中継サービスの上限で止める。検証と本番は DB が別なので、それぞれの枠を、それぞれの DB で数える。1 つを使い切っても、ほかは止まらない。

## 7. 利用者と研究室（W05、W06）

### 7.1 流れ

1. ブラウザーは `https://<app の住所>` だけと話す。画面と `/v1/*` は同じ住所になる。
2. ログインと研究室の記録は、中継サービス（`relay/`）の D1 が持つ。入口の Worker は、Service Binding の名前付きの入口（`WebSessions`）で中継サービスを呼ぶ。この入口は、外の住所からは呼べない。
3. 入口は、Cookie を中継サービスで確かめ、5 分で切れる「身元の書類」を受け取り、API への依頼に付ける。書類は、切れる 1 分前まで入口のメモリーで使い回す。
4. 入口は、専用のサービスアカウントの ID トークンを `X-Serverless-Authorization` に付けて Cloud Run を呼ぶ。Cloud Run は、このトークンのない依頼を断る。
5. Web サービスを使えるのは、研究室に入っていて、利用を止められていない人。PC 版のクラウド機能の許可とは、別に扱う。
6. 抜けた人や止めた人の依頼は、最長 5 分で断られる（書類の期限と同じ）。

### 7.2 Cookie

`__Host-cytellect-session`。`Secure; HttpOnly; SameSite=Strict; Path=/; Max-Age=34560000`（ブラウザーが許す最長の 400 日。ログインの時にだけ書き、延ばさない）。ログイン状態は、最後に使ってから 90 日で、中継サービスが終わらせる（PC 版のログインと同じ）。使い続けていても、400 日に 1 回はログインし直す。値は 32 バイトの乱数の base64url。D1 には SHA-256 だけを置く。

### 7.3 身元の書類

- ヘッダー `X-Cytellect-Identity`。JWS の短い形（`EdDSA`、Ed25519）。
- 中身：`iss` = `cytellect-relay`、`aud` = `cytellect-api:<環境>`、`sub` = 利用者の番号、`lab` = 研究室の番号、`role` = `owner` / `admin` / `member`、`iat`、`exp`（`iat` + 300 秒）。利用を終えた研究室だけは、`access` = `read` を足す（W07-3）。項目がなければ制限しない。名前とメールアドレスは入れない。
- API（`api/cloud/identity.py`）は、`alg` が `EdDSA` であること、`kid` が `CYTELLECT_IDENTITY_KEYS` にあること、署名、`iss`、`aud`、期限（ずれは 30 秒まで）を確かめる。1 つでも違えば 401 `session_required`。どれが違ったかは示さず、Cookie も見ない。署名は既存の依存 `cryptography` で確かめる。
- 中継サービスが書いた書類の見本が `fixtures/identity-statement.json` にあり、中継サービス、入口、API の試験が同じものを使う。形を変える時は、新しい形も読める API を先に公開し、その後で中継サービスを替える。
- 鍵の交換：新しい公開鍵を `CYTELLECT_IDENTITY_KEYS` に足す → 中継サービスの署名を新しい鍵に替える → 10 分後に古い公開鍵を消す。

### 7.4 API の中の持ち主

- 持ち主を表す文字列は、`cloud` では `lab:<研究室の番号>`、`local` ではいまのまま。`workspaces.owner` に入れ、いまの「同じ持ち主か」の比較をそのまま使う。これで、同じ研究室の人は開け、別の研究室には 404 が返る。
- 持ち主は 1 つの関数 `principal(request)` だけが決める。`app.py` の `owner()`、`upload_guard.py` のセッションの読み取り、`local` の招待コードと PC の所有者は、すべてこの関数を通す。
- `workspaces.lab_id` と `created_by`（利用者の番号）も書く。`lab_id` は、置き場所、枠、台帳、DB の側の区切り（K17）に使う。
- 役割で断るのは、メンバーと枠の操作だけ（段階 4）。解析の操作は、研究室の全員ができる。

### 7.5 API から中継サービスへ

API は、AI の依頼、完了のメール、1 日のまとめのために、中継サービスの公開の住所を `CYTELLECT_PROPOSAL_TOKEN` で呼ぶ。AI の依頼には、ヘッダー `X-Cytellect-Lab`（研究室の番号）を付ける。番号は、解析の持ち主（§7.4）から取り、本文やブラウザーの値から取らない。中継サービスは、鍵が `HOSTED_API_TOKEN_SHA256` と一致した時だけ、この番号を読み、金額と回数を研究室ごとに数える。

## 8. HTTP の窓口

### 8.1 新しい窓口

| 窓口 | 作業 | 呼ぶ人 |
|---|---|---|
| `GET /v1/ready` | K7 | 公開の手順、監視、入口（画面を開いた人のために、止まった API を起こす） |
| `GET /v1/workspace-cards?newest=`、`?ids=&ids=` | W09-1 | 画面（解析のカードに出すものを、24 件まで 1 回で受け取る。自分の研究室のものだけを返し、1 つもなければ 404） |
| `POST /v1/internal/maintenance/tick` | K23 | 定期処理（Cloud Scheduler） |
| `POST /v1/internal/worker/{start,claim,heartbeat,outputs,reading,finish}` | K12、W13-3 | 解析の台 |
| `POST /v1/workspaces/{wid}/imports/{iid}/addresses`、`POST /v1/workspaces/{wid}/imports/{iid}/arrived` | W13-2 | 画面（選んだファイルを保管先へ送る。`local` では登録しない） |
| `POST /v1/revisions/{rid}/region-corrections` | K13-2 | 画面。応答は 200（仕事を待ち行列に入れない） |
| `PATCH /v1/workspaces/{wid}`、`GET /v1/workspaces?state=trash`、`POST /v1/workspaces/{wid}/restore` | W10 | 画面 |
| `POST /v1/workspaces/{wid}/archive` | W18 | 画面 |
| `GET /v1/jobs/{jid}/files/{name}/link` | K5-2 | 画面（`.zip` を保管先から直接受け取る） |
| `POST /v1/jobs/{jid}/run` | K22 | 画面（東京で動かす仕事を始める） |
| `GET /v1/workspaces/{wid}/previews` | K14 | 画面（全部の視野の縮小画像の住所を 1 回で受け取る） |
| `GET /v1/usage` | W12 | 画面 |
| `POST /v1/workspaces/imports` | W19 | 画面 |
| `POST /v1/internal/ai/run` | K18 | Cloud Tasks |
| `/v1/auth/web/{logout,me}`、`{google/start,google/callback}`（W29。前の `code` と `verify` はなくなる）、`{usage}`（W07-2）、`{members}`（W11-1）、`{settings}`（W17）、`{terms}`（W25-2） | W05、W09 と、かっこの作業 | 画面（入口が中継サービスへ渡す） |
| `/v1/admin/labs` | W05-2 | 中継サービスの管理の画面 |
| `GET /v1/billing/invoices`、`GET /v1/billing/invoices/{id}` | W26 | 画面（代表と管理だけ） |
| `POST /v1/service/summary`（K20-2）、`POST /v1/service/notices`（W17）、`GET /v1/service/usage`（W26） | かっこの作業 | API（中継サービスの公開の住所で受ける） |

- `/v1/internal/*` は OpenAPI に出さない。`local` では登録しない。Cookie を使わず、票か ID トークンで確かめる窓口なので、送り元（`Origin`）の確認はしない。
- 入口は、`/v1/internal/maintenance/*` を 404 にする。`tick` は、Cloud Run が確かめた ID トークンの `email` が `CYTELLECT_MAINTENANCE_CALLERS` にある時だけ動く。読むのは `X-Serverless-Authorization`、なければ `Authorization`（Cloud Run は、前者があればそれだけを確かめ、署名を消してからコンテナへ渡す）。
- 画面から使う窓口は `register_contract_schemas` に入れ、`python3 scripts/dev.py contracts` で型を作り直す。

### 8.2 入口（`services/app-worker`）の振り分け

| 道 | すること |
|---|---|
| `/v1/auth/web/*` | 中継サービスの `WebSessions` へ |
| `/v1/internal/worker/{start,claim,heartbeat,outputs,reading,finish}` | `Authorization: Bearer v1.` で始まる POST だけを、身元の書類なしで API へ |
| `/v1/internal/*`（そのほか） | 404 |
| `GET /v1/ready` | ログインなしで API へ。答えは 10 秒だけ使い回す |
| `/v1/*` | Cookie を確かめ、身元の書類を付けて API へ。Cookie がなければ 401 `session_required` |
| `/`、`/workspace/`、`/account/` | ログインの Cookie も、その印（`__Host-cytellect-here`）もなければ `/login/?next=` へ移す（302）。あれば画面のファイル。この 3 つと `/login/` では、答えを待たずに API を起こす |
| `/_next/static/*` | 静的なファイル。名前が中身で変わるので、200 と 304 の時だけ `immutable` を付ける |
| そのほか | 静的なファイル（Worker を動かさない） |

- 依頼の本文の上限は 32 MiB（Cloud Run の上限）。画像は、保管先へ直接送る。
- 外から来た `X-Cytellect-Identity`、`X-Serverless-Authorization`、`X-Forwarded-*` は消してから、入口が付け直す。
- `/v1/*` の応答に、書類の人と研究室を `X-Cytellect-Account: <人の番号>.<研究室の番号>` で書く。画面は、誰がログインしているかを知る前に頼んだ答えを、これで見分ける。
- `/v1/*` の応答は `Cache-Control: private` か `no-store` のままにし、共用のキャッシュに置かない。
- ログインが終わったと言えるのは、中継サービスだけ。API が書類を断った時（401）は、入口が書類を取り直し、本文のない依頼だけを 1 回やり直す。だめなら 503 `busy_try_again`。画面がログインを求めるのは、401 を受けた時だけ。
- 画面は、自分のタブを開いた人を `X-Cytellect-Account: <人の番号>.<研究室の番号>` で名乗る。身元の書類と違えば、入口が 409 `account_changed` で断る（ほかのタブで、別の人がログインした時）。画面は、すぐ中身を捨てて、いまの人の画面を開き直す。このヘッダーは API へ渡さない。

### 8.3 失敗のコード

形はいまと同じ `{"detail": "<コード>"}`。画面の文は、PC 版でも起きる失敗を `web/lib/api.ts`、Web サービスだけの失敗を `web/lib/cloud-messages.ts`（W09-2）に足す。Web サービスの文に、PC 版だけに当てはまる言葉（この PC、管理者、招待コードなど）を使わない。

| コード | 状態 | 画面の文 |
|---|---|---|
| `session_required` | 401 | ログインの期限が切れました。ログインし直してください。 |
| `account_changed` | 409 | ほかの人がログインしました。画面を開き直してください。 |
| `workspace_not_found` | 404 | 解析が見つかりません。 |
| `busy_try_again` | 503 | 混み合っています。少し待ってから、もう一度試してください。 |
| `analysis_paused` | 503 | 点検のため、新しい解析を止めています。保存した結果は見られます。 |
| `service_read_only` | 503 | いまは見るだけの状態です。新しい解析と変更は止めています。 |
| `upload_storage_unreachable` | 画面だけ | 画像の保管先に接続できません。通信の状態を確認してください。 |
| `upload_body_limit` | 413 | 送る内容が大きいため、受け付けられません。 |
| `disk_full` | 413、結果 | ディスクの空きが足りません。使わないファイルを削除して、もう一度実行してください。 |
| `worker_interrupted` | 結果 | 解析が途中で止まりました。もう一度実行してください。 |
| `job_time_limit` | 結果 | 解析が制限時間内に終わりませんでした。大きい画像は、必要な部分を切り出して使ってください。 |
| `region_exclusion_requires_ids_and_reason` | 422 | 除外する領域と理由を指定してください。 |
| `gpu_detection_unavailable` | 409 | GPU を使う検出は、いま使えません。ほかの検出を選んでください。 |
| `export_expired` | 410 | 書き出したファイルの保存期間（14 日）が過ぎました。もう一度書き出してください。 |
| `archive_empty` | 409 | 終わった解析がありません。 |
| `archive_too_large` | 413 | 画像の合計が大きいため、まとめてダウンロードできません。 |
| `stored_file_damaged` | 500、結果 | 保存した画像か結果を読めませんでした。お問い合わせください。 |
| `image_reader_changed` | 500、結果 | この画像は、いまの版では開けません。画像は保存されています。お問い合わせください。 |
| `bundle_incomplete`、`bundle_file_damaged`、`compression_failed`、`output_missing`、`output_not_allowed`、`cellpose_answer_missing` | 結果 | 解析を続けられませんでした。もう一度実行してください。 |
| `service_budget_exhausted` | 429 | 今月の計算枠（全利用者の合計）を使い切りました。再開日：{日付} |
| `lab_limit_reached` | 429 | 今月の枠を使い切りました。再開日：{日付}（日付は `GET /v1/usage` の `resets`） |
| `lab_storage_full` | 413 | 保管の容量がいっぱいです。使わない解析を消すと、続けられます。 |
| `lab_closing` | 403 | この研究室の利用は終わりました。{日付} まで、見ることと書き出しができます。（W07-3） |

`disk_full` は、ディスクに置く形だけの失敗（[要件](../../requirements.md#limits-that-stay-i07) I07）。`cloud` では、台のディスクが足りなくなっても、研究者に消せるものはないので、ふつうの失敗にする（`capacity.py`）。

ログインの失敗（`account_*`）と、メンバー、招待、Google のログインの失敗は、W09-1、W11、W29 に書いた。

## 9. 記録（W22）

- 1 行に 1 つの JSON。残してよい項目は次だけ：`time`、`severity`、`event`、`route`（番号を入れる前の型）、`method`、`status`、`ms`、`request_id`、`job_id`、`attempt`、`stage`、`pool`、`workspace_id`、`lab_id`、`code`、`version`、`instance`、`count`、`bytes`、`seconds`、`error`（例外の型の名前）、`where`（自分たちのコードのファイルと行）、`tick` の数（`returned`、`handed`、`expired`、`running`、`waiting`、`uploads_expired`）。
- `job_id`、`workspace_id`、`lab_id`、`request_id` は、UUID の形だけを通す。ほかの文字は、英数字と `-_.:/{}` だけで 200 文字まで。外れた値は `"invalid"` にする。URL の番号の所に書かれた文字が、そのまま残るのを防ぐ。
- 残さない：ファイル名、フォルダー名、目的、条件、群の名前、測定値、画像、メールアドレス、利用者の IP アドレス、依頼の本文と問い合わせ文字列、例外の文と変数の中身。
- 一覧にない項目を渡すと、`local` の試験では例外、`cloud` では項目を捨てて `event = "log_field_dropped"` を残す。

出来事の名前。足す時は、この表も直す。

| `event` | 出す所 | 通知（K20-2） |
|---|---|---|
| `request`、`library`、`process_error`、`log_field_dropped` | W22 | — |
| `job_started`、`job_finished`、`job_failed` | K12 | — |
| `import_read`（取り込みを読み終えた時。`count` に画像の数、`bytes` に選ばれた大きさ）、`import_left`（画像にならなかった理由ごと。`code` に理由、`count` に件数）、`job_paused`（時間が来て、次の台が続ける時）、`reading_refused`（台の知らせを断った時。例外の型と場所だけ） | W13-3 | — |
| `originals_packed`（選ばれたファイルを圧縮したものに替えた時。`count` に数、`bytes` に減った大きさ） | K5-3 | — |
| `tick` | K23 | 停止（30 分出ない時） |
| `queue_wait` | K20-2 | 待ち |
| `db_lock_wait`（100 ミリ秒以上待った時。`ms`） | K2-2（`Store.on_lock_wait`）が渡し、W22 が記録する | 待ち（5 秒以上の時だけ） |
| `cross_lab_refused` | W06-1 が呼び、W22 が記録する | 研究室 |
| `lab_mismatch` | K5、K12 | 研究室 |
| `dispatch_failed`（202 の前に、2 回とも渡せなかった時。`error`）、`spawn_failed`（台を頼めなかった時。1 回ごと。`error`） | K6-1（例外の型と場所だけ） | — |
| `advance_failed`（実行を進められなかった解析）、`removal_failed`（消せなかった解析）。`workspace_id` と `error` | K23（例外の型と場所だけ） | — |
| `cost_over_plan` | K20-2 | 費用 |
| `nightly_step`（段ごと。`code` に `purge`、`sweep`、`database_dump`、`backup`、`stored_bytes` など） | K16-2、K19 | — |
| `nightly_done`（書き出しとバックアップが成功した時）、`nightly_failed`（どれかの段が失敗した時） | K19-1 | バックアップ（`nightly_failed` だけ） |
| `backup_stale` | K20-2 | バックアップ |
| `flag_changed`（`code` にスイッチの名前、`count` に 0 か 1） | K20-1 | — |

## 10. 版と互換

- 版は Git のコミット。応答のヘッダー `X-Cytellect-Version` に入れる。画面は、自分の版と違う応答を続けて受けたら、読み直しを促す（描きかけの輪郭は残す）。
- 1 つ前の版の画面と 1 つ前の版の台は、新しい API でも動く。窓口の応答から項目を消すのは、次の公開にする。
- 配布済みの PC 版が使う住所 `api.cytellect.app`、依頼の形、90 日のログインは変えない。

## 11. 置く場所と名前

| もの | 名前 | 作る所 |
|---|---|---|
| API | Cloud Run のサービス `cytellect-api`（東京 `asia-northeast1`） | `infra/Dockerfile.python` の新しい段 `cloud-api` |
| DB の移行 | Cloud Run のジョブ `cytellect-migrate` | 同じイメージ |
| 夜間の処理 | Cloud Run のジョブ `cytellect-nightly` | 同じイメージ |
| 定期処理 | Cloud Scheduler `cytellect-tick`（10 分ごと）、`cytellect-nightly`（毎日 3:00 JST） | — |
| 画面と入口 | Workers `cytellect-app-staging` / `cytellect-app` | `services/app-worker` |
| 公開サイト（段階 5） | Workers `cytellect-site` | `services/app-worker`（W27） |
| AI の依頼の列（段階 5） | Cloud Tasks `cytellect-ai`（東京） | K18 |
| 本物の DB での試験 | Cloud Run のジョブ `cytellect-check`（東京） | `infra/Dockerfile.python` の新しい段 `cloud-check`（W20-1。`cloud-api` に試験を足したもの。本番の API には使わない） |
| 解析の台 | Modal のアプリ `cytellect-analysis`（環境 `staging` / `production`） | `infra/modal_analysis.py`、`infra/Dockerfile.python` の新しい段 `cloud-worker` |
| 測定（段階 1 の最初だけ） | Modal のアプリ `cytellect-measure`（環境 `staging` だけ） | `infra/modal_measure.py`（M1-1） |
| 保管先 | R2 のバケット（検証と本番で別） | — |
| 中継サービス | 本番はいまの `cytellect-proposal`（住所は `api.cytellect.app` のまま）。検証は `cytellect-proposal-staging`（AI の上限は 0） | `services/proposal-worker` |
| イメージ | `ghcr.io/<所有者>/cytellect-cloud-api`、`-check`、`-worker`（どれも公開。GPL などの部品のソースは、同じパッケージの `sources-…` のタグ） | `infra/Dockerfile.python` |

### 11.1 `cytellect cloud` のコマンド

| コマンド | 作る作業 | すること |
|---|---|---|
| `migrate` | K2-2、K7 | 移行を 1 回当て、保存の決まりを記録する。最新なら何もしない |
| `check [--skip-workers]` | W20-1（K5-1、K12-3、K17-2 が足す） | その環境の設定で動くかを確かめる |
| `nightly [--only <段>] [--accept <数>]` | K16-2（K19 が足す） | 夜間の処理。`--accept` は、掃除の上限を 1 回だけ超える時 |
| `flag <名前> <true か false> --reason <文>` | K20-1 と、先に必要になった作業 | スイッチを変える |
| `ledger --month <YYYY-MM>` | K6-2 | 台帳の合計 |
| `limits show`、`limits set` | W07-1 | 研究室ごとの枠 |
| `close-lab`、`purge-report` | W07-3 | 利用を終えた研究室の解析を消す、消した記録を出す |
| `replay-deletions` | K16-1 | 消した記録を、戻した DB に当て直す |
| `restore-database --dump <名前> / --prepared`、`restore-workspace`、`restore-files`、`verify` | K19-2 | 復元と、食い違いの確認 |
| `billing draft`、`billing issue`、`billing paid` | W26 | 明細と請求書 |
