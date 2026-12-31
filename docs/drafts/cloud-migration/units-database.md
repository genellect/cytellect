# クラウド移行：作業の仕様（DB、仕事の受け渡し、保存と枠）

[実装計画](plan.md)の作業のうち、DB、仕事の受け渡し、費用の台帳、定期処理、削除、研究室ごとの枠と区切りの仕様。1 つの節が 1 つの PR になる。進め方の決まりは[計画 §4](plan.md#4-進め方の決まり)、名前・値・形は[契約](contracts.md)、試験の番号は[試験](tests.md)、環境の操作は[手順書](runbooks.md)にある。

行番号は `757d2f60`。ずれていたら、書いてある関数か文で探す。「マージ前の確認」と書いた作業は、[手順書 §13](runbooks.md#13-マージの前に-fiji-と-windows-の試験を動かす)と、基準（E1）との比較（EQ-02）を、マージの前に済ませる。

### K2-1 取引の中のファイルと 2 本目の接続をなくす

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-8 | 中（約 650 行） | E1-1 | 画面と結果は変わらない。DB に列が 1 つ増える |

**目的** 書き込みの取引を、DB だけに触る短い処理にする。PostgreSQL では取引がサービス全体のロックを持つため、中でファイルを読むと全員が待ち、2 本目の接続を開くと互いに待って止まる。

**いまの動き** `Store.transaction()`（`api/db.py:398`）は接続を 1 本開く。`one()`（413）と `rows()`（417）は、取引の中から呼ばれても別の接続を開く。取引の中でファイルに触るのは次の 5 か所（構文木と、試験を動かしながらの記録の両方で確かめた）。

| 場所 | 触るもの | 外へ出す方法 |
|---|---|---|
| `api/app.py:491` `synthetic`（N4 で消した） | 6 枚の画像を作って書く | 先に 6 つのフォルダーへ書き、その後で取引を開く。確認の順（`workflow_kind_mismatch`、`field_limit`、`workspace_limit`）と答えは変えない。失敗したらフォルダーを消す（いまの `except`） |
| `api/app.py:981` `import_table` | 表の 2 つのファイルを書く | 同じ |
| `api/workspace_runs.py:177` `advance_workspace_runs` | `measurements.json` を読む（222 行と、その先の `region_enqueue.py:78`、`131`、`168`、`mask_dependencies.py:29`） | 仕様 2 と 3 |
| `worker/main.py:788` `cleanup` | 消した解析のフォルダーを消す | 仕様 4 |
| `api/local.py:609` `revoke_local_sessions` | 持ち主の番号のファイルを読む（PC 版だけ） | `_local_owner()` を取引の前に呼ぶ |

取引の中で 2 本目の接続を開くのは、`advance_workspace_runs` の先だけ（`region_enqueue.py:69`、`107`、`110`、`115`、`126`、`mask_dependencies.py:14`、`15`）。PostgreSQL の試作で、接続 10 本のプールに、実行を 1 つ進める間に 14 個の書き込みを重ねると、いまの作りでは 14 個すべてが 10 秒で失敗し、使い回す作りでは 0.6 秒で全部終わった。

**変えるもの**

- `api/db.py`：接続の使い回し、`Store.read()`、列 `revisions.outcome`、`Store.finish(…, outcome=None)`、`migrations()`（いま `__init__` にある設定の組み立て）、`schema_head()`（最新の版の番号）。
- 新しい `api/outcomes.py` と、列を足すだけの移行 `0015_revision_outcome.py`。
- `api/workspace_runs.py`、`api/region_enqueue.py`、`api/mask_dependencies.py`、`api/app.py`、`api/local.py`、`worker/main.py`、`worker/supervision.py`、`services/showcase/src/cytellect_showcase/_executor.py`、`tests/conftest.py`、`docs/architecture.md`（DB の使い方の規則）。
- `store.engine.connect()` の 14 か所を `store.read()` に替える：`channel_assignments.py:78`、`118`、`field_links.py:43`、`workspace_runs.py:427`、`442`、`analysis_spec.py:316`、`discussions.py:101`、`121`、`proposals.py:416`、`529`、`824`、`region_cohorts.py:95`、`region_enqueue.py:115`、`app_update.py:843`。以後、`engine.connect()` を呼ぶのは `api/db.py` だけにする。
- 読むだけなのに書き込みの取引を使う 8 か所も替える：`workspace_selection.py:186`、`nucleus_tables.py:62`、`region_partitions.py:255`、`worker/common_statistics.py:39`、`46`、`worker/descriptive.py:92`、`99`、`worker/region_comparisons.py:25`。

**仕様**

1. 接続の使い回し。

   ```python
   _OPEN: ContextVar[Mapping[int, Connection]]   # Store の id ごとの、開いている接続（取引と read()）
   _WRITING: ContextVar[frozenset[int]]          # 書き込みの取引を開いている Store の id
   class Store:
       def transaction(self) -> Iterator[Connection]   # 開いている接続があれば RuntimeError("nested_store_transaction")
       def read(self) -> Iterator[Connection]          # SQLite は BEGIN で始め、ROLLBACK で終える
       def open_connection(self) -> Connection | None
       def writing(self) -> bool
   ```

   - `one()`、`rows()`、`read()` は、`open_connection()` があればその接続を使い、閉じない。取引の中では、まだ確定していない自分の書き込みも見える。`read()` の中の読み取りは、すべて同じ時点の状態を見る。
   - 変数はモジュールに 1 つずつ置き、Store の `id` で引く。1 つのプロセスに複数の Store があるため（公開デモの作成、試験）。新しいスレッドには渡らないので、取引の中でスレッドを作らない。
2. `revisions.outcome`（`JSON(none_as_null=True)`、空でよい）。`jobs` に置かないのは、読む 4 か所のうち 3 か所が版（`revisions`）から引くため。中身は `analysis_outcome(report)` だけが作る。

   ```json
   {"version": 1, "measured": ["<画像>"], "masks": {"<画像>": {}}, "failures": {"<画像>": "<コード>"}}
   ```

   - `measured` は `field_tables` のキー、`masks` は `field_masks` の中身そのまま、`failures` は `field_failures` の画像ごとの最初の理由。除外は入れない（報告書の除外は版の `config["exclusions"]` と同じなので、そちらを読む）。
   - 作る時：`execute()` と `_executor.run_job()` が、`finish()` の前に `attempt_outcome(job, output)` で作って渡す。解析以外と、`measurements.json` がないか読めない時は `None`。結果はそのまま公開し、`outcome` は次に要る時に読み直して埋める。`finish()` は、解析が成功した時だけ `revisions` に書く。
   - 古い結果（空）：`outcome_of(store, row)` は、書き込みの取引の外なら、ファイルから作って返す。取引の中では、列の値だけを返す。読めないファイルは、空の値に `"unreadable": true` を付けて扱う。ほかのプログラムが少しの間だけ開いていることがあるので（Windows のウイルス対策など）、ファイルがない時と壊れている時のほかは、0.2 秒後と 0.8 秒後に読み直してから決める。`unreadable` と記録した後も、取引の外では毎回読み直す。実行は、始まる時に 1 回だけ、待たずに読み直し、読めれば値を入れ替える（少しの間だけ読めなかった結果を、ずっと使えないままにしないため）。
3. `advance_workspace_runs` の順。(1) `read()` で、動いている実行と、その解析の番号を読む。なければ、取引を開かずに `False` を返す。(2) `ensure_outcomes(store, 番号)` が、その解析の、成功していて `outcome` が空の版を探し、取引の外でファイルを読み、短い取引でまとめて書く。作業プロセスの中で同時に読むのは 1 つのスレッドだけにする（ほかの台が同じファイルを読まない）。(3) いまの取引を開き、(1) で読んだ実行だけを進める。その後に始まった実行は、元にする結果の `outcome` をまだ埋めていないので、次の回に任せる（待っている工程の数には入れる）。終わった仕事の `outcome` が空なら、その工程には触らず、次の回に任せる。`field_id` が `measured` になければ、`failures` の理由か `analysis_run_field_failed` で失敗にする。(4) `validate_region_request`、`enqueue_region`、`same_mask_dependency` は `outcome_of()` を使い、空か `unreadable` なら、いまの「使えない元」と同じ答えにする：`validate_region_request` は 422 `compartment_nuclear_source_invalid`、`enqueue_region` の `reuse_revision` は 409 `parent_revision_unavailable`、`same_mask_dependency` は `False`。
4. `cleanup` は、1 つの解析を `purge_workspace(store, wid) -> bool` に分ける。取引 1 で、消したか期限切れであることと、`lease_until` が残る仕事がないことを確かめ、`deleted=True` にし、`result_dir` と `job_attempts` の番号を読む。取引の外でフォルダーを消す（ないものは飛ばす）。取引 2 で、いまと同じ 13 の表の行を消し、`title=""`、`bytes=0`、`active_revision=None` にする。
   - 対象は `title != ""` の行だけにする。途中で止まると `title` が残り、次の回が最初からやり直す。片付いた解析を 2 秒ごとに見直すことも、なくなる。
   - 取引 1 の後に `job_attempts` が増えていたら、取引 2 では何も消さず、次の回に任せる。行を消すと、その試行のフォルダーを探せなくなるため。
   - 1 つの解析のファイルが使用中で消せない時も、ほかの解析と、終わったログインの片付けは続け、最後に例外を上げる。
   - 消した直後に終わった登録が、フォルダーや行を残すことがある。1 分ごとの片付け（`_scratch_recovery_after`）で、`title` が空の解析に、フォルダーか 13 の表の行があれば、もう一度 `purge_workspace` に渡す。生きている解析は、`purge_workspace` が消さない。
   - 期限の切れたログインは、ある時だけ、最後の短い取引で消す。
5. 見張り（`tests/conftest.py`）。`pytest_configure` で 1 回だけ取り付け（`sys.addaudithook` は外せない）、全試験にかかる `autouse` の fixture が報告する。次を一覧にためて、試験の終わりに、場所とともに失敗させる。その場で例外にすると、窓口の `except Exception` に隠れるため。
   - 書き込みの取引の間（`_WRITING`）に、保存先の下のファイルを開く、作る、消す（`sys.addaudithook` の `open`、`os.mkdir`、`os.remove`、`os.rename`、`os.rmdir`、`os.scandir`、`os.listdir`、`shutil.rmtree`、`shutil.copyfile`。`cytellect.sqlite` は除く）。`Store.safe_path()` を呼ぶ。
   - 接続が開いている間（`_OPEN`）に、同じプールからもう 1 本借りる（SQLAlchemy の `Pool` の `checkout`）。

**手順** (1) 接続の使い回し、`read()`、22 か所の置き換え。(2) 見張りを、記録するだけの形で足し、上の 5 か所だけが挙がることを確かめる。(3) 移行、`outcomes.py`、`finish()`。(4) `advance_workspace_runs` とその先。(5) 残りの 4 か所。(6) 見張りを、失敗させる形にする。

**試験**

- `tests/test_store_connections.py`：取引の中の `one()`、`rows()`、`read()` が借りる接続は 1 本で、自分の書き込みが見える。入れ子の取引は断る。`read()` の 2 回の読み取りの間に別の接続が書いても、同じ状態が見える。見張りの試験：わざと違反する試験を別の pytest で動かし、窓口が例外を隠しても、違反が 1 つずつ場所とともに挙がる。
- `tests/test_outcomes.py`：報告書から作る値。`outcome` を空にした DB で実行を続けると、ファイルを 1 回だけ読む。読めない時は工程が失敗になり、作業プロセスは止まらない。`0001` から `0014` までのどの DB も、行を残したまま上がる。`0014` で途中だった実行が、更新の後に続く。公開デモの結果（前の版が保存したもの）から、報告書と同じ値を作る。
- `tests/test_lifecycle.py`：フォルダーを消す途中で例外を起こし、次の `cleanup` で最後まで消える。同時の 2 つの `cleanup`、動いている仕事、消した後に終わる登録でも、残るものも、消しすぎるものもない。
- 版の番号 `"0014"` を直接書いた 4 つ（`test_analysis_spec.py:162`、`test_channel_assignments.py:105`、`test_lifecycle.py:248`、`test_region_upload_idempotency.py:315`）は `schema_head()` と比べる。列を消して古い DB を作る 2 つ（`test_analysis_spec.py:145`、`test_channel_assignments.py:89`）は、`command.upgrade(migrations(), "0005")` と `"0004"` で作る形（`tests/older_database.py`）に替える。古い DB から上げる試験は、この 4 つと、`tests/test_outcomes.py` の 3 つ（`test_every_earlier_database_…`、`test_a_run_under_way_…`、`test_results_of_an_earlier_release_…`）。
- 命令：`uv run pytest tests/test_store_connections.py tests/test_outcomes.py tests/test_lifecycle.py tests/test_workspace_runs.py`、続けて `python3 scripts/dev.py check`。

**完了の条件** 見張りを付けた全試験で、挙がるものがない。マージ前の確認を済ませた。

**戻し方** RB-1。直した新しい版を出す（PC 版は前の版に戻せない）。

**注意** 更新の後の最初の実行だけ、その解析の古い結果を 1 回ずつ読む（公開デモの 190 件、28 MB で 0.3 秒）。

### K2-2 PostgreSQL を SQLite と並べて使う

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-8 | 中（製品のコードは約 300 行、試験は約 1,000 行） | K2-1、K2-3 | 動きは変わらない。DB に列と索引が増える |

**目的** 同じコードと同じ移行で、SQLite と PostgreSQL 17 のどちらでも動くようにする。書き込みの順番待ちは、いまの SQLite と同じく、全体で 1 本のロックにする。

**いまの動き**

- `Store.__init__`（`api/db.py:313`）は、保存先の `cytellect.sqlite` を開き、起動のたびに移行する。`Store` を作る所は 8 つ（`app.py:116`、`cli.py:35`、`37`、`41`、`local_worker.py:69`、`worker/main.py:847`、`worker/child.py:105`、`200`）。
- 14 個の移行は、手を加えずに PostgreSQL 16 で通り、18 の表が `db.py` の定義と一致する。`workspaces.bytes` は 32 ビットになり、2 GiB 以上を書くと失敗する。1 つの解析の容量に上限はない（F6）ので、64 ビットの列にする。
- `rows()` には並び順がない。PostgreSQL では、行を直すと並びが変わる。`fields` には、登録した順を表す列がない。
- 時刻は、各計算機の `time.time()`（`claim` 440、`heartbeat` 563、565、`finish` 593、`app.py:948`）。

**変えるもの**

- 新しい `api/cloud/__init__.py`、`api/cloud/postgres.py`、`api/cloud/cli.py`（`cytellect cloud migrate`）。`api/cli.py` は、`local` と同じ形で `cloud` を渡す。
- `api/db.py`、`api/config.py`、上の 8 か所、画像を登録する 4 か所（`app.py:466`、`537`、`regions.py:291`、`region_ome.py:216`）、並び順を使う 6 か所（`workspace_selection.py:144`、`163`、`region_cohorts.py:188` とその次の仕事を探す所、`figure_render.py` の、再送された依頼を探す 2 か所）、AI の貸し出しの時刻の 2 か所（`proposals.py`、`discussions.py`）。
- `api/local.py`：PC 版の作業プロセスにも、起動した側の設定の DB を渡す。環境変数に別の DB の住所があっても、画面と作業プロセスが違う DB を使わない。
- 移行 `0016_cloud_base.py`。中身は[契約 §3.3](contracts.md#33-移行) の `0016_cloud_base`。
- `pyproject.toml` と `uv.lock`：`[project.optional-dependencies] cloud = ["psycopg[binary]>=3.2,<4"]`（K7 から `>=3.3.6`）。
- `tests/postgres_store.py`、`tests/conftest.py`、`tests/test_concurrent_actions.py`、`.github/workflows/ci.yml`、`CONTRIBUTING.md`（「PostgreSQL で試験する」）、`docs/ci.md`、`docs/architecture.md`。

**仕様**

1. 開き方。`Settings.database_url: str = field(default="", repr=False)`（`CYTELLECT_DATABASE_URL`）。`Store(root, *, workspace_retention_mode="ttl", database_url="")` と `Store.open(settings)`。8 か所は `Store.open(settings)` にする。`database_url` がある時は、目印のファイル（`.manual-workspace-retention`）を作らず、確かめず、移行もしない。`Store` を作るだけでは DB につながない（DB が止まっていても API が起動するため。K7）。保存の決まりは DB の `retention_policy` だけに置き、記録と違う決まりのプロセスは、最初の書き込みで断られる（K7 の仕様 8）。`api/cloud/postgres.py` は、この時だけ読み込む。
2. エンジンは[契約 §3.1](contracts.md#31-つなぎ方) の値に、`hide_parameters=True` と `json_serializer=lambda value: json.dumps(clean(value), allow_nan=False)` を足す。SQL の失敗の文に、保存しようとした値が入らないようにするため。サーバーが付ける説明には、行の中身が残ることがある。失敗の文は、どこにも記録しない（W22）。
3. 取引の始まり。4 つの文を 1 回で送る（psycopg は、引数がなければ、まとめた文を受け付ける）。中継を通した接続では、まだ試していない。受け付けない中継なら、同じ順に 4 回送る形へ直す。

   ```python
   BEGIN_WRITE = ("SET LOCAL lock_timeout = '10s'; SET LOCAL statement_timeout = '30s'; "
                  "SET LOCAL idle_in_transaction_session_timeout = '30s'; SELECT pg_advisory_xact_lock(1129927729)")
   BEGIN_READ = "SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY"
   NOW = "SELECT extract(epoch from clock_timestamp())::float8"
   ```

   ロックを待った時間は `Store.on_lock_wait: Callable[[float], None]`（既定は何もしない）に秒で渡す。待ち切れずに 503 になった時も渡す。いちばん長い待ちが、記録から漏れないようにするため。クラウドでは、100 ミリ秒以上の時だけ `event = "db_lock_wait"`、`ms` で記録し（W22）、95% の値を見る。

   `read()` を REPEATABLE READ にするのは、K2-1 で書き込みの取引から移した 8 か所が、続けて読む行を同じ時点で見るため。読むだけなので、やり直しの失敗は起きない。
4. 混み合い。接続を借りる時と `BEGIN_WRITE` の時だけ、次を `HTTPException(503, "busy_try_again")` に変える：プールの待ち切れ（`sqlalchemy.exc.TimeoutError`）、`sqlstate` が `55P03`、`53300`、`57P01`、`57P02`、`57P03`、`08` で始まるもの、つながらない時の `OperationalError`。`fastapi` は、その時に読み込む。`HTTPException` なので、画像の登録の `except Exception`（422 に変える）を通り抜ける。取引の途中の失敗は変えない。
   - `COMMIT` を送った後に接続が切れると、行が残ったかどうかは分からない。同じ失敗を `CommitUnanswered` に変え（`postgres.commit()`）、答えは 503 `busy_try_again` にする。画像か表を先に保存する 5 つの所（`regions.py`、`region_ome.py`、`app.py` の 3 か所）は、この時だけ、書いたファイルを消さない。もう一度送ると、染色ごとの画像と OME は、登録の番号で、残っている行が見つかる。旧形式の画像と CSV の表は 2 つになり、研究者が 1 つを消す。
   - AI の答えは、届いた時には支払いが済んでいる。その後の読み取りと保存（`proposals.py`、`discussions.py`）は、混み合う間、貸し出しの期限までやり直す（`while_busy`）。答えの中の NUL は、受け取る所（`post_to_service`）で除く。
5. `sqlalchemy.exc.DataError`（文字列の列に NUL を入れた時など）は、`create_app` で 422 `invalid_request_parameters` にする。4 と 5 は、画像を受け取る前の確認（`upload_guard.py`）でも起きる。窓口より外側の層なので、いちばん外側の `security` が、同じ答えに変える。
6. 並び順。`FIELD_ORDER = (position NULLS LAST, id)`、`row_order(table)` は、`fields` なら `FIELD_ORDER`、`created` があれば `(created, id)`、ほかは主キー。`rows()` と上の 6 か所に付ける。`next_position(conn, wid)` は `max(行の数, 最大の position + 1)`。登録の取引の中で呼ぶ。同じ PR で `field_snapshot(row)` を作り、`region_enqueue.py:188`、`app.py:627`、`proposals.py:706`（`_source_stamp`）で使う。いまの 8 つの列（`id`、`workspace_id`、`metadata`、`image_info`、`synthetic`、`client_upload_id`、`upload_fingerprint`、`display_name`）だけを返し、`fields` に足した列が、版の `config.field_snapshot`、書き出し、ハッシュ値に入らないようにする。`_source_stamp` は、保存した AI の答えを引く鍵に入るので、列が増えると前の答えが見つからず、同じ質問にもう一度費用がかかる。
7. `Store.now(conn)`。`claim`、`heartbeat`、`finish`、やり直し（`app.py:948`）、`purge_workspace`、AI の 2 か所は、取引の中でこれを読み、`lease_until` の計算と比較に使う。`created` は `time.time()` のまま。解析の子プロセスの見張り（`worker/child.py` の `lease_is_live`）は、作業プロセスと同じ計算機の SQLite を使うので、`time.time()` のまま。作業プロセスは、`database_url` があると起動しない（Web サービスでは、仕事を 1 件ずつ台に渡す。台の DB は手元の SQLite）。
8. 移行 `0016_cloud_base`：PostgreSQL だけ `bytes` を `BigInteger` にする。SQLite だけ、既存の `fields.position` を `rowid` の順で 0 から埋める。`db.py` の定義は `BigInteger().with_variant(Integer, "sqlite")`。PC 版の更新の後の最初の起動は、公開デモの DB を 25 倍にしたもの（解析 100、画像 1,800、仕事 5,475、50 MiB）で 0.1 秒長くなる。
9. `cytellect cloud migrate`：`CYTELLECT_DATABASE_DIRECT_URL` でつなぎ、ロックを取った 1 つの取引で最新まで上げる（この取引だけ `statement_timeout` を 15 分にする）。同じ取引で、その環境の保存の決まり `CYTELLECT_WORKSPACE_RETENTION_MODE`（本番は `manual`、テスト環境は `ttl`）を `retention_policy` に書き、前と後の版を 1 行の JSON で出す（`{"before": "0015", "after": "0016"}`）。もう行があれば書き換えない。行と設定が違えば、何も変えずに失敗し、違いを示す（K7 で直した。前は、どの環境でも `manual` を書いた）。失敗したら終了コード 1 で、標準エラーに `cloud_migrate_failed: <例外の型> <SQLSTATE>` だけを出す。例外の文には、住所が入ることがあるため。2 つ同時に動いても、後のほうは待って、何もしない。ロックを待つのは、ほかの書き込みと同じ 10 秒まで。PC 版と Docker 版の `cytellect migrate` は、`database_url` がある時は、何もせずに終わる代わりに断る（終了コード 2）。段階 1 の Supabase は直接の接続が IPv6 だけなので、同じ中継のセッションの方式（ポート 5432）の住所を入れる。
10. 試験を PostgreSQL で動かすしくみ（`tests/postgres_store.py`）。`CYTELLECT_TEST_DATABASE_URL` がある時、`Store(root)` と `Settings(root)` に、保存先ごとに別のスキーマを使う `database_url` を入れる。ロックの番号も、スキーマごとに変える（SQLite でも、保存先ごとに別のロック）。1 つの番号のままだと、同時に動く別の試験が互いに待ち、1 つの試験が 2 つの保存先の取引を開くと止まる。スキーマは最初に 1 回だけ作って移行し、試験の終わりに消す。移行は 1 回だけ本当に動かし、2 つ目のスキーマからは、その時に送った文を 1 回で送る（1 つ約 0.05 秒）。スキーマの選び方は `CYTELLECT_TEST_DATABASE_SCHEMA` で決める。`connection`（既定）は住所の `options=-csearch_path=…` で、子プロセスにも効く。`transaction` は SQLAlchemy の `begin` で `SET LOCAL search_path` を送り、取引ごとの中継を通す時に使う。
11. 印 `sqlite_only`（`pyproject.toml` の `markers`）を付けた試験は、PostgreSQL では飛ばす。条件（`-m`）で外さずに飛ばすのは、SQLite の時と同じ命令、同じ分割で動かすため。付けるのは、SQLite のファイルそのものを試す試験、PC 版だけの試験、公開デモの試験の時だけ。それ以外の失敗は直す。
    - ファイルごと飛ばすもの（`tests/conftest.py` の `SQLITE_ONLY`）：`test_showcase_*.py`、`test_local.py`、`test_app_update.py`。
    - 印を付けたもの：公開デモの DB を使う `test_channel_gate_api.py` と `test_descriptive_summary_seed.py`、`test_workspace_retention.py` の 2 つ（目印のファイル、Windows 版の設定）、`test_proposals_persistence.py::test_an_older_app_does_not_open_a_database_of_a_newer_schema`、古い DB から上げる 9 つ（K2-1 の「試験」の 7 つと、`tests/test_row_order.py` の 2 つ）、`tests/test_store_connections.py` の、接続の数の上限（15 本）と `PRAGMA` を使う 2 つ。
12. CI のジョブ `postgres-tests`。`python-tests` と同じ 2 分割、同じ条件、同じ命令で、次だけが違う。成果物は上げない（`python-tests-*` の名前で集めるまとめに混ぜないため）。

    ```yaml
    services:
      postgres:
        image: postgres:17-bookworm@sha256:<実装の日に取る値>   # 2026-12-25 は 17.12
        env: {POSTGRES_USER: cytellect, POSTGRES_DB: cytellect_test, POSTGRES_HOST_AUTH_METHOD: trust}
        ports: ["5432:5432"]
        options: --health-cmd "pg_isready -U cytellect" --health-interval 5s --health-timeout 5s --health-retries 10
    env:
      CYTELLECT_TEST_DATABASE_URL: postgresql+psycopg://cytellect@localhost:5432/cytellect_test
    ```

    依存は `uv sync --locked --dev --extra cloud` で入れる。任意の依存 `cloud` の部品（`psycopg`、`boto3`、`modal`、`sentry-sdk`）が要る試験は、以後のどの作業でも、試験か fixture の中で `pytest.importorskip("<部品>")` を呼び、部品もその中で読み込む。`python-tests` と、マージの後に動く `windows-tests` は、この依存を入れずに全部の試験を集めるため。呼ばないと、マージの後に Windows のジョブが落ち、PC 版の配布が止まる。ファイルの先頭では呼ばない。ファイルごと飛ばすと、分けて動かしたすべての回の記録に同じ行が出て、必須チェック `python` の照合が `duplicate_junit_testcase` で落ちる（手元で確かめた。`tests/test_merge_test_shards.py::test_no_module_is_skipped_as_a_whole` が守る）。必須チェックの名前は増やさず、`python` ジョブの `needs`、`RESULTS`、`case` の 2 行に足す。その形を確かめている `tests/test_release_workflow.py` の `test_the_python_check_passes_only_when_every_part_passed`（引数の表と 264、265 行）と、`docs/ci.md` のジョブの表も、同じ PR で直す。

**手順** (1) 並び順、`position`、索引、時刻、移行（SQLite のまま合格する）。(2) 依存とエンジン。(3) 試験のしくみと印。(4) CI。(5) `cytellect cloud migrate`。

**試験** DB-01（CI の 2 つのジョブ）と、次のファイル。

- `tests/test_row_order.py`
  - DB-06：5 枚を登録し、1 枚目と 3 枚目の画素の大きさを直しても、`region-fields` と `selection` の順が変わらない。
  - 複数の行を返す読み取りに並び順があることを、構文木で確かめる。並び順が要らない所は、一覧 `ANY_ORDER` に理由を書く。1 行だけを取る読み取り（`first()`、`Store.one()`）は、主キーか一意の列で絞っていることを確かめる。
  - `0015` の DB から上げる：公開デモの DB（前の版が、登録済みの公開画像の解析を保存したもの）を `0015` にしてから開くと、すべての表の、前からある列が 1 バイトも変わらず、画像の番号が登録した順になる。版の条件に入っている画像の写し 360 個と、AI の答えを引く鍵の材料が、上げた後のコードが作る値と 1 バイトも違わない。上げる前に尋ねた質問は、もう一度送られない。
- `tests/test_postgres.py`（PostgreSQL だけ）：契約 §3.1 の値、ロックと接続の待ちが 503 になる、`read()` では書けない、2 GiB を超える `bytes`、NaN は null、NUL は 422、DB の時刻、DB が止まっていても API が起動する、`migrate` を 2 回、同時に 2 つ、途中の失敗、`COMMIT` の答えが届かない時にファイルが残る（5 つの所）、答えが届いた後のどの段階で DB が混み合っても、モデルの呼び出しは 1 回で答えが残る。
- `tests/test_local_bundle.py`：`uv export --locked --no-dev --no-emit-project --no-header` に `psycopg` がない。Docker 版の段は、任意の依存を入れない。
- `tests/test_cloud_boundary.py`：SQLite の `create_app` と作業プロセスを読み込んでも、`cytellect_api.cloud` と `psycopg` が `sys.modules` にない。

**完了の条件** 2 つのエンジンで、同じ試験が同じ結果になる（DB-01、DB-06）。K2-3 の試験が PostgreSQL でも合格する。マージ前の確認を済ませた。

**戻し方** PC 版は RB-1。クラウドは RB-3 と RB-4（前の版のコードに戻し、足した列は残す。`position` が空の行は、並びの最後に出る）。

**注意** 索引を足すと、並び順のない問い合わせは SQLite でも順番が変わりうる。並び順と索引は同じ PR に入れる。この作業の前の `GET /v1/workspaces/{wid}/runs` は、SQLite が一意の索引を使うため、始めた順ではなく、依頼の番号（`request_id`）の順に返していた。JSON の列は `json` のままにする（`jsonb` はキーの順を変え、NUL を断る）。

### K2-3 同時に起きる場面と 54 件の試験

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1、2 | 1-8、2-7 | 中（約 420 行、試験と文書だけ） | K2-1 | なし |

**目的** ロックが効いていることを、毎回の試験で確かめる。前からの試験は、ロックがなくてもほとんど合格する。DB を替える前に足し、SQLite で合格させておく。

**いまの動き** 同時に依頼を送る試験は 4 つだけだった（`test_proposals_persistence.py`、`test_region_comparison_api.py`、`test_region_upload_idempotency.py`、`test_workspace_workflow_kind.py`）。SQLite のロック（`BEGIN IMMEDIATE`）を外しても 3 つは合格し、残る 1 つ（`test_workspace_workflow_kind.py`）も、6 回のうち 2 回は合格した。ロックそのものは `tests/test_store_connections.py` の 2 つが見るが、SQLite でしか動かない。

**変えるもの** 新しい `tests/test_concurrent_actions.py`、`tests/shard_weights.json`、`CONTRIBUTING.md`（「書き込みの処理を変えたとき」）、[手順書 §14](runbooks.md#14-本物の-db-で同時の試験を動かす) の動かし方。`CONTRIBUTING.md` の「PostgreSQL で試験する」は、切り替えを作る K2-2 が足す。試験用のイメージの段 `cloud-check` は W20-1 が作る。

**仕様** 本物の窓口と `Store` の関数を、スレッドから同時に呼ぶ（`together`）。

- `threading.Barrier` で始まりをそろえ、すべての `SELECT` の後に 15 ミリ秒待つ（別の計算機の DB との往復の代わり）。同じ人の別のタブは、`base_url`、Cookie、ヘッダーを写した別の `TestClient` にする。
- 場面 19 と 20 は、片方を、回ごとに 1 往復ずつ遅らせる。どちらが先になる順番も試すため。
- 合否を、時間の長さで決めない。待ちの上限の 300 秒は、戻らないスレッドを見つけて試験を終わらせるためだけに使う。
- 期限は、24 時間（`ttl`）と、消すまで残す（`manual`）の 2 つ。表に書いていない場面は、クラウドが使う `manual`。
- 画像は、登録済みの公開画像 6 枚（BBBC013）。
- 場面 21 だけは、`test_proposals.py` の用意をそのまま使う（期限は `ttl`、画像は 12 × 12 の数値の配列）。
- ある DB だけの文を使わない。同じ試験を、PostgreSQL でもそのまま動かすため。

| 番号 | 用意 | 同時にすること | 合格 | ロックがない時 | 試験 |
|---|---|---|---|---|---|
| 1 | 招待コード 1 つ | 6 人が使う | 200 が 1、401 が 5 | 6 人とも入れた | `test_an_invitation_admits_one_person` |
| 2 | 待つ仕事 1 件 | 6 個の作業が `claim(capacity=100)` | 受け取るのは 1 つ | 6 つ | `test_one_worker_takes_a_job[one-job]` |
| 3 | 待つ仕事 5 件 | 5 個の作業が `claim(capacity=1)` | 受け取るのは 1 つ | 5 つ | `test_one_worker_takes_a_job[one-slot]` |
| 4、5 | 空の解析。`ttl`、`manual` | 4 つのタブが、版 0 の選択を保存 | 200 が 1、409 が 3 | `manual` で 200 が 1、500 が 3 | `test_one_tab_saves_the_selection` |
| 6、7 | 解析の条件の版 1。`ttl`、`manual` | 4 つのタブが、違う値で版 1 を保存 | 200 が 1、409 が 3 | `manual` で 4 つとも保存 | `test_one_tab_saves_the_settings` |
| 8、9 | 成功した版 1 つ。`ttl`、`manual` | 4 つのタブが、条件の名前を直す（`region-metadata`） | 202 が 1、409 が 3。版は 2 つ | 4 つとも受け付けた | `test_one_tab_renames_the_condition` |
| 10、11 | 上限 3 枚。`ttl`、`manual` | 2 枚ずつ 3 回送る | 3 枚。201 が 3、413 が 3。`position` は 0、1、2 | `manual` で 4 枚 | `test_uploads_stop_at_the_limit` |
| 12、13 | 10、11 と同じ | 同じ | `workspaces.bytes` が、登録した画像の合計 | `manual` で、4 枚のうち 2 枚分 | `test_the_bytes_in_use_are_those_of_the_registered_images` |
| 14、15 | 空の解析。`ttl`、`manual` | 同じ `client_upload_id` の同じ画像を 2 回 | 201 が 2、同じ番号。画像は 1 枚 | `manual` で片方が 422 | `test_an_image_sent_twice_is_registered_once` |
| 16 | 失敗した解析の仕事 1 件 | 4 つのタブが、やり直す | 202 が 1、409 が 3。仕事は 2 件 | 4 件増えた | `test_a_failed_analysis_is_retried_once` |
| 17 | 保存した条件 | 同じ `request_id` の実行を 4 回送る | 202 が 4、番号は 1 つ | 1 つだけ答え、3 つが 500 | `test_a_run_requested_again_is_the_same_run` |
| 18 | 実行 1 つ | 4 個の作業が `advance_workspace_runs` | 仕事は 1 件 | 4 件 | `test_a_step_of_a_run_is_queued_once` |
| 19 | 実行 1 つ | 取り消しと `advance_workspace_runs`（6 回） | 実行は `cancelled`。動く仕事は 0 | 2 回か 3 回、実行と仕事が残った | `test_a_cancelled_run_starts_nothing` |
| 20 | 終わった実行 1 つ | 採用と、その画像の除外（4 回） | 200 が 1、409 が 1 | 4 回とも両方通る | `test_an_image_is_either_adopted_or_excluded` |
| 21 | 解析支援の試験用の応答 | 同じ質問を 2 回 | 呼び出しは 1 回。200 が 1、409 が 1 | 片方が 500 | `test_a_question_asked_twice_calls_the_service_once` |

- DB-02（`test_54_jobs_run_54_times`）：`statistics` の仕事 54 件を、8 個と 24 個の作業が、`claim`、0.05 秒の作業、`finish`、`lease_until=0` の順にくり返す。受け取った回数の合計がちょうど 54 で、54 件が 1 回ずつ。`finish` はすべて成功する。段階の判定では、`CYTELLECT_TEST_STAGE=1` を付けて、0.5 秒の作業で 5 回ずつ動かす。
- DB-03（`test_eighteen_large_images_are_all_counted`）：1 チャネル、3536 × 3536 画素、16 ビット（25.0 MB。細胞を写さない数値の配列）の 18 枚を同時に送り、`workspaces.bytes` が 18 枚の合計と一致する。メモリーは 1.6 GB まで。ほかにファイルを 1.1 GB まで書き、終わりに消す（Cloud Run ではファイルもメモリーに載るが、合わせて 2.7 GB までで、ジョブの 4 GiB に収まる）。W13 が入ったら、同じ試験を `complete` の窓口にも足す。
- `UploadGuardMiddleware` は同時に 2 つまでしか通さないので、この試験の中だけ 18 にする。

**ロックを外した時** worktree の外の写しで `BEGIN IMMEDIATE` を外すと、21 の場面のうち 16 と、DB-02 の 2 通り、DB-03 が落ちる。計算機が混んだ時の 5 回を含む 10 回で、落ちる試験は毎回同じだった。54 件は、8 個の作業で 122〜182 回、24 個で 240〜270 回動き、18 枚の画像は 1〜3 枚分しか数えられなかった。手元の PostgreSQL 16 に仮につなぎ（写しの `Store` に、[契約 §3.1](contracts.md#31-つなぎ方) のつなぎ方を当てた）、`pg_advisory_xact_lock` を外しても、落ちる試験は同じ。ロックがあれば、どちらの DB でも全部が合格する。

残る 5 つ（`ttl` の 4、6、10、12、14）は、場面の作り方では落とせない。`ttl` の保存と登録は、期限を延ばす書き込みから始まり、それ自体が順番待ちになるため。この 5 つは、別の誤りを見つける：ロックを残したまま、確かめる所と書く所を 2 つの取引に分けた写しでは、21 の場面のすべてが落ちる。

**K2-2 で足したもの**

- 場面 10、11 の `position` の確認。
- ロックの試し（PostgreSQL だけ。`test_without_the_lock_a_job_is_taken_more_than_once`）：`BEGIN_WRITE` からロックの文だけを除くと、場面 2 で、2 つ以上の作業が同じ仕事を受け取る。試験が効いていることの証拠になる。
- ロックを待った時間の中央値と 95%。DB-02 が `Store.on_lock_wait` から集め、8 個と 24 個の作業のそれぞれで、画面に 1 行ずつ出す。

動かす場所は 3 つ。

| 場所 | 動かし方 |
|---|---|
| CI | Python の試験一式の中で、PR と `main` の両方で毎回。`python-tests`（SQLite）と `postgres-tests`（PostgreSQL 17）の両方に入る |
| 手元 | SQLite は `uv run pytest tests/test_concurrent_actions.py`。PostgreSQL は `CONTRIBUTING.md` の「PostgreSQL で試験する」 |
| 本物の DB | 試す DB と同じ環境のプロジェクトの Cloud Run のジョブ `cytellect-check`（東京、イメージの段 `cloud-check`）。その環境の DB の中に作った、試験だけの DB `cytellect_test` へ、中継を通してつなぐ。本番で動かすのは、ほかの研究室を招く前（手順 2-7）だけ。研究室が使っていない時間を選ぶ。`CYTELLECT_TEST_DATABASE_SCHEMA=transaction` と `CYTELLECT_TEST_STAGE=1` にする |

- 本物の DB の試験を GitHub の計算機から動かさない。東京までの往復が長く、ロックを持つ時間が延びて、待ち切れ（10 秒）になる。
- 段 `cloud-check` は、`cloud-api` に、試験が読み込む部品（pytest、httpx）、`tests/`、公開画像、測定の道具（M1-1）を足したもの。本番の API のイメージには入れない。
- 記録するもの：合否、かかった秒数、ロックを待った時間の中央値と 95%。95% が 0.5 秒を超えたら、解析ごとのロックに分ける作業を起こす。
- 0.5 秒と比べるのは、DB-02 が出す、24 個の作業の 95%。待ちを測る回だけは、読み取りごとの 15 ミリ秒を入れずに、同じ 54 件をもう一度動かす。本物の DB の待ちには、本物の往復の時間がもう入っていて、15 ミリ秒を足すと二重になるため。手元の PostgreSQL 16 では、15 ミリ秒を入れると 95% が 0.47 秒、入れないと 0.04〜0.10 秒だった（計算機の混み具合で変わる）。
- SQLite の順番待ちは、来た順ではない（100 ミリ秒ごとに空きを見に行く）。24 個の作業では、1 つの作業が 5 秒ほど待たされることがある。待ちの上限は 30 秒で、1 つの CPU をほかの 10 個の処理と分け合っても、いちばん長い待ちは 8 秒だった。

**試験** 上の表がそのまま DB-02、DB-03、DB-04。命令は `uv run pytest tests/test_concurrent_actions.py`（SQLite は 24 件で約 35 秒、PostgreSQL は 25 件で約 40 秒）。

**完了の条件** 21 通り、54 件、25 MB の 18 枚が、SQLite で、CI で毎回合格する。PostgreSQL での合格は K2-2 の、本番の DB での合格は手順 2-7 の完了の条件にする。

**戻し方** 試験だけなので、外す。

### K6-1 受け渡しの順番と台数

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-10 | 中（約 700 行） | K2-2、K5-1、K7 | 動きは変わらない（`Store.claim()` はそのまま） |

**目的** 待っている仕事を、空いている台の数だけ、1 件ずつ 1 回だけ渡す。台が応えない時は、決めた時間で待ち行列に戻す。

**いまの動き** `Store.claim()`（`api/db.py:429`）は、同じ計算機の作業プロセスが 1 件ずつ取りに来る作りで、上限は全体で 1 つ、順番は実行の作られた順。待つ仕事の上限は、直接の依頼が全体で 10 件（`DIRECT_JOBS_WAITING`、`db.py:300`）、実行の工程が 1 つの解析で 8、全体で 32（`workspace_runs.py:37`、`38`）。クラウドでは、ある研究室の仕事が、ほかの研究室の依頼を断らせ、待たせる。

**変えるもの**

- 新しい `api/cloud/job_queue.py`（DB だけ）と `api/cloud/dispatch.py`（渡す）。渡す票は `api/cloud/tickets.py` の `make`（票を読むほうは K12-2 が足す）。移行 `0019_job_queue`（[契約 §3.3](contracts.md#33-移行)）。
- `api/db.py`：`jobs` の列、表 `usage_ledger` と `service_flags`、`Store.finish()` の中身を `finish_in(conn, job, …)` に分ける、`direct_jobs_waiting(conn, workspace_id)`。仕事を作る `add_job(conn, settings, …, config)`：`app.py` の `queue()` と `region_enqueue.py` の `enqueue_region_job()` が、これを呼ぶ。`config` は解析の時の、版の条件。
- `api/workspace_runs.py`：`advance_workspace_runs(store, settings, workspace_ids=None)` と、上限の関数 `run_step_limits(settings)`。
- `api/config.py`：`dispatch_mode`、`cpu_containers`、`gpu_containers`、`ticket_key`。`api/cloud/app.py`：202 を返す前の `dispatch`。

**仕様**

1. `job_queue` の関数。どれも、開いている書き込みの取引の中で呼び、`now` は `store.now(conn)`。

   ```python
   def facts(conn, workspace_id, kind, payload, config) -> dict             # 新しい仕事の列。add_job が、cloud の時だけ呼ぶ
   def claim(conn, now, *, containers: Mapping[str, int], limit: int | None = None, probe: bool = False) -> list[Handed]
   def wanted(conn, now, *, containers, probe: bool = False) -> dict[str, int]   # pull の時：いま起こす台の数。何も渡さない
   def give_back(conn, handed: Sequence[Handed]) -> None                    # 渡せなかった。queued に戻す
   def start(conn, job_id, attempt, stage, version, now) -> Mapping | None  # None なら 409 ticket_superseded
   def heartbeat(conn, job_id, attempt, now) -> bool
   def finish(store, conn, job_id, attempt, stage, *, result_dir, error, outcome, seconds, now) -> bool
   def expire(conn, now) -> int                                             # 待ち行列へ戻した数
   # Handed: job、attempt、stage、pool、run_seconds、expires
   ```

2. 仕事を作る時に `facts` が調べて列に書くこと。渡す時には、版の条件も `payload` も読まない（[契約 §6.2](contracts.md#62-渡す順番と台数)）。
   - `lab_id`：解析の研究室。
   - `stage`、`pool`：GPU の工程が要れば `gpu` と `gpu`、ほかは `main` と `cpu`。GPU の工程が要るのは、`recipe.detector.engine` が `cellpose-sam` で始まり、`nucleolar_revision_id` も `cohort_sources` もなく、`field_ids` のうち 1 枚でも、元の版（`reuse_revision`）の `outcome.masks` にない時。輪郭の直し、測り直し、比較の組み立てでは GPU を使わない。
   - `images`：解析が測る画像の数。統計、図、書き出しと、比べるために保存した結果をまとめる解析（`cohort_sources`）では空。
   - `run_created`、`run_field`、`run_step`：実行の工程の、実行の中の場所（`payload.run_step` と同じ値）。
   - やり直し（`POST /v1/jobs/{jid}/retry`）は新しい仕事を作り、同じ `payload` と条件から、もう一度調べる。PC 版では、どの列も空のままで、どこも読まない。更新の間に待っていた仕事も、いまと同じ順で動く。
3. `claim` の順。
   1. `expire`。
   2. 待っている仕事（`state = queued`）を読む。消した解析と、期限の過ぎた解析の仕事は渡さない（`retention_policy` が `manual` の DB では、期限を見ない）。
   3. `service_flags` の `accept_analysis` が `false` なら、`images` のある仕事（画像を測る解析）を渡さない（[契約 §6.2](contracts.md#62-渡す順番と台数)）。
   4. 空きは、`pool` ごとの台の数から、使っている台の数を引く。使っている台は、`lease_until` が 0 より大きい `running` と `cancelled`（止まったと、まだ言ってきていない台）。渡してから台がいなくなるまで `lease_until` を 0 より大きくしておき、いなくなった時に、必ず 0 にする。
   5. 渡す順に 1 件ずつ選び、選ぶたびに空きと研究室の数を直す。解析の実行に属さない仕事は `(0, created, id)`、実行の工程は `(1, その研究室が使っている台の数, run_created, run_field, run_step, id)`、元画像の圧縮（`originals-compress`、K5-3）は `(2, created, id)` の小さい順。使っている台の数は 4 と同じ数え方で、仕事の種類と `pool` を問わない。直接の仕事で 8 台を使っている研究室が、工程でも先に選ばれることのないようにするため。圧縮は、ほかの仕事が 1 件でも渡せるうちは選ばない。PC 版にある「1 台を直接の仕事に空けておく」決まりは使わない。直接の仕事は次に空いた台に入り、1 工程は 10 秒ほどで終わる。
   6. 行を[契約 §6.1](contracts.md#61-状態と期限) の「渡す」の値にし、解析なら版も `running` にする。
4. `give_back` は、`lease` がその試行で `started` が空の行だけを `queued` に戻し、`attempts` と `dispatches` を 1 ずつ減らし、`waiting = "workers"` を付ける。時間切れで数えた台が先に始めていたら、何もしない。その間に取り消された仕事は、`lease_until = 0` にして台を空ける。
5. `run_seconds(stage, images)`：GPU の工程と、画像 1 枚の解析は 180、ほかは 540。
6. 期限切れ（`lease_until < now`）は契約の表のとおり。`waiting` が `workers` か `storage` の仕事は、`probe` が真の時（定期処理）だけ、`pool` ごとに 1 件を候補に入れる。選ぶのは、渡した時刻 `handed` がいちばん古いもの（同じなら 3 の順）。印を外す時は、[契約 §6.2](contracts.md#62-渡す順番と台数)のとおり、`start` と `finish` の取引の中で行う。加えて、`cancelled` は `lease_until = 0` にして台を空ける。失敗にした解析は、版も `failed` にする。
7. `finish`：行は、関数の中で読む（呼ぶ側が読んだ行は、古いことがある）。
   - GPU の工程が成功したら、`stage = main`、`pool = cpu`、`state = queued`、`attempts = 0`、`started`、`lease`、`call_id` は空、`lease_until = 0` にし、結果の場所を `payload.gpu_result_dir` に書く。
   - `error` が `worker_interrupted` なら、期限切れと同じ決まりで、その場で戻す（合計 2 回まで）。`storage_unavailable` なら、回数を数えずに戻し、`waiting = "storage"` を付ける（[契約 §6.4](contracts.md#64-台が呼ぶ窓口)）。
   - それ以外は `finish_in` で確定し、同じ取引で `lease_until = 0` にする。取り消された仕事は、`lease` が一致すれば `lease_until = 0` にするだけで、`False` を返す。期限に遅れた `finish` は、何も変えずに `False`（戻すのは `expire` だけ）。
8. `start` は、`job_attempts` の行（`id` = 試行）も書く。いまの画面は、この行で「実行中」と始めた時刻を出す（`run_view`、`workspace_runs.py:61`）。渡しただけの仕事は「待ち」のまま見える。始まる前に取り消された仕事に、同じ `lease` の票が来たら、`lease_until = 0` にしてから `None` を返す（280 秒待たずに空けるため）。
9. `dispatch(store, settings, spawner, workspace_ids=(), probe=False) -> int`。`probe` は、そのまま `claim` に渡す。
   1. `advance_workspace_runs`（`workspace_ids` だけ。`None` は全部、空なら進めない）。
   2. 取引 1 つで `claim`。
   3. 取引の外で、最大 8 本を並行して `spawner.spawn(pool, ticket) -> call_id` を呼ぶ（1 件 10 秒で打ち切る。失敗したら、1 秒後に 1 回だけやり直す）。`Spawner` は `Protocol` にし、本物は K12-3 が作って `api.state.spawner` に入れる。空の間は、何もしない。
   4. 取引 1 つで `call_id` を書き、失敗した分を `give_back` する。
   - `pull` では 2 から 4 の代わりに、`pool` ごとに `min(空き, 待っている仕事)` 台（`wanted`）を、`spawner.wake(pool, ticket)` で 1 台ずつ起こす。`off` では何もしない。
10. 呼ぶ場所。仕事を足す窓口は 21 個あり、すべて 202 を返す。202 を返すほかの窓口は `/v1/app/update`（PC 版だけ）しかない（窓口を足す時は、試験 `test_every_route_that_queues_a_job_says_so_with_202` が確かめる）。そこで `api/cloud/app.py` の 1 か所で、応答が 202 の時に、返す前に `dispatch` を呼ぶ。`workspace_ids` は、道が `/v1/workspaces/{wid}/runs` ならその解析、ほかは空。失敗したら 1 秒後に 1 回だけやり直し、それでも失敗なら記録して 202 を返す（仕事は DB にあり、次の `finish` か定期処理が渡す）。ほかは、`finish`（その解析だけを進める）、断った `start`（どの解析も進めない）、定期処理（全部）。
11. 上限。クラウドでは、実行の工程は 1 つの解析につき `cpu_containers + gpu_containers` まで待たせ、全体の上限は置かない。`direct_jobs_waiting` は、同じ研究室の仕事だけを数える（`lab_id` が空なら、いまと同じく全部）。`originals-compress` と、`waiting = "budget"` の仕事は数えない。`budget` で待つ仕事には別の上限（1 つの研究室で 100 件）を置き、超えたら 429 `service_budget_exhausted` で断る。

**2 つの呼び手** 書き込みの取引は、サービス全体で 1 つずつ動く。取引の中で読んだことは、書く時にも正しいので、同じ仕事を 2 つの呼び手が選ぶことはない。残るのは、取引と取引の間に起きること。どれも、試行の番号（`lease`）、`started`、`lease_until` の 3 つだけで見分ける。

| 起きること | どうなるか | 試験（`test_cloud_job_queue.py`、`test_cloud_dispatch.py`） |
|---|---|---|
| 何人もが同時に渡す | 後の呼び手は、前の呼び手が渡した仕事を `running` と見る | `test_54_jobs_are_handed_over_54_times`、`test_two_callers_do_every_job_once` |
| 渡した後、台を頼む前か途中で、呼び手が止まる | 頼まれた台は仕事をする。残りは 280 秒の後に戻る。回数は数えない | `test_a_job_without_a_container_waits_again_and_no_run_is_counted`、`test_the_containers_of_a_dispatcher_that_stops_do_their_jobs` |
| `COMMIT` の答えが届かない（渡す時、結果を書く時） | 残っていれば上と同じ。残っていなければ、やり直しが渡す | `test_a_lost_answer_of_the_database_loses_no_job_and_repeats_none` |
| 頼む返事が遅いか、来ない | 10 秒で打ち切り、もう 1 回だけ頼む。それでもだめなら戻す。台が先に始めていれば、そのまま続く | `test_a_provider_that_says_nothing_is_given_up`、`test_a_job_that_could_not_be_handed_over_is_given_back` |
| 同じ票が 2 回届く | 始められるのは 1 台だけ。ほかは、何も変えずに断る | `test_a_ticket_that_is_shown_twice_starts_one_container` |
| 票が期限の後に届く。その間に、別の試行に替わった | 断る。新しい試行は、そのまま | `test_a_container_that_comes_too_late_is_refused_before_anybody_else_has_asked` |
| どの台も始まらない | 5 回で、失敗にせず待たせる。定期処理が `pool` ごとに 1 件ずつ試し、1 台が始まれば、残りも渡る | `test_when_no_container_starts_the_jobs_wait_and_are_tried_one_at_a_time` |
| 印の付いた仕事の 1 つが、その仕事だけの理由で、毎回だめになる | 定期処理は、毎回別の仕事を試す。どれか 1 つが進めば、残りの印が外れる | `test_the_maintenance_tries_another_job_each_time` |
| 版の条件と、その中の文 | 渡す時には読まない。文は、送られたまま残る | `test_a_hand_over_reads_nothing_that_a_researcher_has_written`、`test_the_name_of_a_region_is_kept_as_it_was_sent_and_all_jobs_go_on`、`test_the_reason_why_an_image_is_left_out_is_kept_as_it_was_sent_and_all_jobs_go_on` |
| 始まった台が消える、止まらない | 240 秒の後に戻す。止まらない台は、1 回の上限と 60 秒まで。2 回目で失敗 | `test_a_job_whose_containers_vanish_runs_twice_and_then_has_failed`、`test_a_container_that_hangs_does_not_keep_its_job` |
| 古い試行が、後から `heartbeat` か `finish` を送る | 断る。新しい試行の結果は変わらない | `test_a_word_from_an_older_attempt_changes_nothing`、`test_an_end_that_comes_too_late_is_refused` |
| 渡す前、始まる前、動いている間に取り消す | 台は、応えるか期限が切れるまで数える。始まる前なら、最初の応えで空き、その場で次の仕事に渡る | `test_a_cancelled_job_keeps_its_container_until_that_one_answers`、`test_the_places_of_a_run_that_is_cancelled_at_once_go_to_the_next_laboratory` |

**試験** `uv run pytest tests/test_cloud_job_queue.py tests/test_cloud_dispatch.py`。両方のエンジンで動く。台の代わりは `tests/fake_containers.py`（票を見せて仕事を終えるスレッド。何も計算しない）で、K6-2、K12-2、K23 の試験も使える。時刻は引数で進める。上の表のほかに、次を確かめる。
- 54 件を 8 個と 24 個の呼び手が渡しても 54 回で、同時に動くのは 9 件まで（DB-02 のクラウド版。段階の判定では、`CYTELLECT_TEST_STAGE=1` で 5 回ずつ）。
- 40 件を待たせた研究室がいても、後から来た研究室の 3 件が次の 3 台に入り、直接の仕事はその前に入る。両方が多くを待たせている間は、台を半分ずつ使う。
- 1 つの研究室の中の順番は、`Store.claim()` と同じ。
- 統計と書き出しがどう終わっても、その解析の版は変わらない。
- 仕事を作るのは `add_job` だけで、解析には版の条件を渡す（ソースを調べる試験）。PC 版の更新の間に待っていた仕事は、いまと同じ順で動く（`tests/test_row_order.py`）。
- `spawn` の失敗、202 の前に 1 回だけ渡すこと、`dispatch` が失敗しても 202 のままであること。

守りを 1 つずつ外した写しで動かすと、163 通りのすべてで、どれかの試験が落ちる（ロック、上の 3 つの見分け、台の数え方、順番、期限、回数、印、設定、列、渡す間に読むもの）。

**完了の条件** 2 つの呼び手で全部の仕事を 1 回ずつ終え、ほかの研究室を待たせない。`api/cloud/` を読み込まない PC 版で、いまの `tests/test_analysis_sessions.py` と `tests/test_workspace_runs.py` が変わらず合格する。マージ前の確認を済ませた。

**戻し方** RB-11。`CYTELLECT_DISPATCH_MODE=off` で渡すのを止め、直してから戻す。待っている仕事は残る。

### K6-2 費用の台帳と枠

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-10 | 小（約 320 行） | K6-1 | なし |

**目的** 台に渡した仕事の費用を、渡す時に確保し、終わったら実際の秒数に直す。月の枠を超える仕事は渡さず、理由を付けて待たせる。

**変えるもの** 新しい `api/cloud/ledger.py`。`api/cloud/job_queue.py`（`claim`、`start`、`finish`、`expire`、`give_back` から呼ぶ）、`api/cloud/dispatch.py`（枠を渡す）、`api/workspace_runs.py` の `run_view`、`api/config.py`、`api/cloud/cli.py`、`scripts/cloud_release.py`（値の置き場所の一覧）。表 `usage_ledger` は K6-1 の移行にある。

**仕様**

1. 定数 `UNIT_USD_PER_SECOND = {"cpu": …, "gpu": …}` と `UNIT_PRICES_CHECKED = "<日付>"`。値は、実装の日に提供元の公開価格のページから、[契約 §6.8](contracts.md#68-費用の台帳) の大きさの台で計算し、計算の式をコメントに残す。値を変えるのは、この 1 か所だけにする。台の場所を選ぶと、提供元の単価は 1.15〜1.75 倍になる。台を置く K12-3 が場所を選ぶ時は、この値に掛ける。
2. 月は `month_of(now)`（協定世界時の `YYYY-MM`）。行の `month` は、渡した時の月のまま変えない。
3. 関数。どれも、渡す処理と同じ取引の中で呼ぶ。

   ```python
   def worst_usd(pool, seconds) -> float
   def spent_usd(conn, now) -> float       # その月の settled の usd と reserved の reserved_usd の合計
   def reserve(conn, job, attempt, now, seconds) -> None       # id = f"{attempt}:{stage}"
   def settle(conn, attempt, stage, now, seconds: float | None) -> None
   def drop(conn, attempt, stage) -> None  # 台を起こさなかった試行の行を消す
   ```

   - `reserve` の秒数は、台が課金され得る最長の時間（`longest_seconds`）：起動を待つ 280 秒 + `run_seconds` + 終わりを待つ 60 秒。
   - `settle`：`seconds` があれば `min(reserved_usd, seconds × 単価)`、ないか負なら `reserved_usd` のまま。`reserved` の行だけを直すので、2 回呼んでも変わらない。
   - `finish` は台が伝えた秒数で、`expire` は秒数なしで `settle` する。`give_back`（`spawn` の失敗）と、`call_id` がないまま期限が切れた試行では、行を消す（台を起こしていないため）。台を起こしたのに始まらないまま期限が切れた試行（`call_id` がある）は、起動を待った 280 秒で `settle` する。`start` が、始まる前に取り消された仕事の台を断った時も、同じ取引で、渡してからの秒数で `settle` する。どちらも、起動の時間が課金されるため。起動で壊れる台も、これで枠に入る。
4. 枠。`CYTELLECT_BUDGET_USD` は `{"<環境の名前>": <数>}`。`claim` は、始めに残り（枠から `spent_usd` を引いた額）を 1 回だけ読み、渡すたびに `worst_usd` を引く。残りより大きい仕事は飛ばし、残りで払える次の候補へ進む。台が空いているのに残りで払えない仕事には、終わりにまとめて `waiting = "budget"` を付け、ほかの仕事からはこの印を外す。定期処理が試す 1 件も、残りで払えるものから選ぶ。すでに `workers` か `storage` が付いた仕事の理由は、そのままにする（消すと、ふだんの `claim` が渡してしまう）。渡せた時に `waiting` を空に戻す。枠を直すか月が替われば、次の `claim`（遅くとも次の定期処理）で進む。
5. `run_view` は、待っている工程の仕事に `waiting` があれば、工程に `"waiting"`（[契約 §6.2](contracts.md#62-渡す順番と台数)の値）を足す。ないキーは足さない（PC 版の応答は変わらない）。実行に属さない仕事（統計、図、直し、書き出し）は、`JobView` の `waiting` で同じ値を返す（なければ `null`）。画面は、待つ理由の文（W09-2 の表）を出し、仕事が終わるまで追う（待つ間は 5 秒ごとに読み、接続が切れても続ける）。続きの依頼（比較、ZIP）は、前の仕事が終わりしだい送る。
   - 待つ間、画面は使える。統計、書き出し、数値表は、待つ仕事だけが横で進み、別の指標や設定を選べる。結果は、計算した条件（画像、群、検定、実験回の用意のしかた）がいまの条件と同じ時だけ表示し、それまでの結果を、新しい条件の値として見せない。同じ条件の計算がまだ終わっていなければ、API は新しい仕事を足さずに、その仕事を返す（統計を開き直すたびに費用が増えないため）。図の描き直しは一度に 1 つで、終わると最後の設定で描く（変えるたびに仕事を増やさないため）。
   - 輪郭の直しと除外は、画面が閉じていても採用まで進む。画面は `POST …/region-edits` と `…/region-reconfigure` に `?adopt=true` を付け、API が、仕事の終わりと同じ取引で採用する。画面は、直しが待ち始めたら手を離し、待つ理由と視野をヘッダーの 1 行で示す。取り消しは、その視野に出す。直した所は点線で描き、ほかの輪郭と測定値が直す前のものであることを添える。狭い画面では、理由を作業の上の行に出す。核・核小体・核質の直しは、1 視野に 1 つずつ（前の直しの輪郭がまだないため）。
   - 採用するのは、直す前の版がまだ採用されている時だけ。その後の選び直しや「元に戻す」は変えない。直しを頼んだ後に採用した核小体や核質が外れる時は、採用せずに残し（`payload.adopt.kept`）、その視野で研究者が「採用」か「使わない」を選ぶ（「使わない」は `POST /v1/jobs/{jid}/cancel`）。
   - 解析を開き直すと、画面は `GET /v1/workspaces/{wid}/waiting-edits` で、待っている直しと、採用せずに残した直しを、直した内容（操作、領域、輪郭）とともに知る。
   - 待つ統計は、読んでいるものが変わった時だけ `workspace_selection_changed` で止める：まとめた視野の、その対象の輪郭と、除外した視野とその理由（`same_sources`。受け付け、計算の前、終わりの 3 か所）。採用の記録の版、いま選んでいる対象、ほかの対象の輪郭、後から足した画像では止めない。
   - 解析の実行の間に、直しやほかの画面で輪郭が新しくなった視野は、新しい方を残し、ほかの視野だけを採用する（`accept_run` の応答の `kept`。もう一度聞いても同じ）。比べるのは、実行の対象と同じ系統だけ：細胞と、互いから作る核・核小体・核質（`family_outlines`）。画面は、残した視野と、測り直しが要る核小体・核質を知らせる。
   - PC 版の画面は `adopt` を付けず、いまと同じく自分で採用する。
6. `cytellect cloud ledger --month 2027-01`：`pool` と `lab_id` ごとの、件数、秒数、`settled`、`reserved` の合計を JSON で出す。CO-01 で提供元の明細と比べる時に使う。

**試験** `tests/test_cloud_ledger.py`：54 件で 54 行、すべて `settled`。戻らない試行は確保した額のまま。台を起こさなかった試行は、行が残らない。台を起こして始まらなかった試行と、始まる前に取り消した仕事の台は、起動の時間の額が残る。枠が 2 件分なら 2 件だけ渡し、残りに理由が付き、枠を増やすか翌月にすると進む。待った直しは、画面がなくても採用される。同じ試行の `settle` を 2 回呼ぶ。JB-01 の台帳の側（K12-2 と合わせる）。テスト環境では CO-09（枠を小さくして使い切り、検証だけが待つ）。命令は `uv run pytest tests/test_cloud_ledger.py`。

**完了の条件** 台帳の行の数が、渡した回数と一致する（`warm-` で始まる行を除く。W15-1）。枠を使い切っても、受け付け、表示、書き出しの依頼は通る（書き出しの仕事は、ほかの仕事と同じく、枠が空くまで待つ）。

**戻し方** RB-11。枠を直すと、待っていた解析が続く。

**注意** 台の起動の時間と、終わった後の待機の時間も課金される。台は、起動にかかった秒数を最初の仕事の `usage.seconds` に足して伝える（K12）。それでも CO-01 の差が 10% を超えたら、単価ではなく、秒数の測り方を直す。

### K23 定期処理の窓口

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-10 | 小（約 180 行） | K6-1 | なし |

**目的** 使わない時は、API も台も 0 になる。外から 10 分ごとに起こし、期限の切れた仕事を戻して、待っている仕事を渡す。

**いまの動き** 作業プロセスが 0.25 秒ごとに `process_one`、2 秒ごとに `cleanup` を動かす（`worker/main.py:853` から `857`）。クラウドには、動き続けるプロセスがない。

**変えるもの** 新しい `api/cloud/maintenance.py`。`api/cloud/app.py` で登録する。`purge_workspace` を、作業プロセスの `main.py` から新しい `api/purge.py` へ移し、両方が使う。`api/config.py` と `scripts/cloud_release.py`（`CYTELLECT_MAINTENANCE_CALLERS`）。消す期限を過ぎたものの削除は、夜間の処理（K16-2）で行う。テスト環境の 30 日の期限（[契約 §1.1](contracts.md#11-テスト環境と本番の違い)）だけは、ここで行う。

**仕様**

1. `POST /v1/internal/maintenance/tick`（`include_in_schema=False`）。本文は読まない。
2. 呼んだ人の確認 `caller(request) -> str | None`。
   - `X-Serverless-Authorization` があればそれだけを、なければ `Authorization` を読む。Cloud Run は、両方あると前者だけを確かめ、署名を外して渡すため。入口が渡す依頼には、必ず入口のアカウントの前者が付くので、定期処理のアカウントとして通ることはない。
   - `Bearer ` の後の 3 つの部分のうち 2 つ目を base64url で戻し、`email_verified` が真の時だけ `email` を返す。署名は Cloud Run が確かめ済みなので、確かめない。
   - `email` が `CYTELLECT_MAINTENANCE_CALLERS` になければ、403 `caller_not_allowed`。
3. すること。順に、(1) 取引 1 つで `job_queue.expire`、(2) `dispatch(store, settings, spawner, None, probe=True)`（実行は解析ごとに進める。進められない解析があっても、ほかを進めて仕事を渡す）、(3) `ttl` の時だけ、`expires` を過ぎた解析を、PC 版の削除と同じ関数（`purge_workspace`）で、5 件まで消す（60 秒を過ぎたら次を始めない。順は毎回変え、時間をかけて失敗する解析が、ほかをいつまでも止めないようにする。消せない解析があっても、ほかを消す）。消した後に行が戻った解析も、もう一度消す（数えない。行のないファイルは K16-2 の掃除が消す）、(4) `read()` で数を読む。応答は `{"returned": 戻した数, "handed": 渡した数, "expired": 消した解析の数, "running": …, "waiting": …}`。同じ値を `event = "tick"` で記録する（W22 の `log`。進められない、または消せない解析があれば `severity` は `ERROR`）。W13 は期限切れの受付（`uploads.state`）の処理を、K5-3 は (1) の取引に `enqueue_originals(conn, now)` と、応答の `"originals"`（作った数）を足す。
4. 進められない、または消せない解析があれば、解析の番号と例外の型の名前を記録し（`advance_failed`、`removal_failed`）、数を記録してから 500 `maintenance_incomplete` を返す。ほかの失敗でも 500 を返し、Cloud Scheduler の失敗として残す。Cloud Scheduler の設定（[手順書 §1](runbooks.md#1-テスト環境を用意する)）：`*/10 * * * *`、時間切れ 120 秒、やり直し 1 回、ID トークンの宛先は Cloud Run の住所。
5. 同時に 2 つ来ても、書き込みの取引が順番になるので、同じ仕事を 2 回渡さない。
6. 台ごとに 1 回、仕事の後に、API の起動が先送りした部品（`LATE` と、保管先の道具）を読み込む（2026-12-31、[W20-1](units-operations.md#w20-1-api-のイメージとテスト環境の土台)）。失敗は記録するだけで、答えは変えない。手元では約 2 秒かかり、その間に来た `/v1/workspaces` は、45 ms が 60〜70 ms になる（最も遅い 1 件で約 0.2 秒）。

**試験** `tests/test_cloud_maintenance.py`：ヘッダーの 4 通り（前者だけ、後者だけ、両方で前者が違うアカウント、どちらもない）、知らないアカウント、壊れた値。JB-08 を時刻を進めて行う：18 件を渡して始め、台を消し、241 秒より後の最初の `tick` で、全部が `queued` に戻って渡し直される。`tick` を 2 つ同時に呼んでも、渡すのは 1 回ずつ。`ttl` で 30 日を過ぎた解析は、行とファイルが消える。29 日のもの、使うたびに延びたもの、`manual` のものは消えない。命令は `uv run pytest tests/test_cloud_maintenance.py`。

**完了の条件** 台をすべて止めても、15 分以内に解析が戻る（テスト環境でも 1 回確かめる）。

**戻し方** RB-11。Cloud Scheduler の仕事を一時停止する。

**注意** この確認は、Cloud Run が ID トークンのない依頼を断る設定（TN-12）に頼っている。その設定を外すと、誰でも呼べる。`local` では登録しない。渡しただけで始まっていない仕事は、受付の期限が 280 秒なので、最も遅くても 14 分 40 秒で戻る。

### K7 クラウドで動かす土台

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-9 | 小（約 380 行） | K2-2 | なし |

**目的** 同じ `create_app` を、設定 1 つでクラウド用にも起動できるようにする。記録の中身の規則は W22 が決める。

**いまの動き** `Settings.from_env()`（`api/config.py`）は `CYTELLECT_DATA_DIR` だけを必須にする。`/v1/health`（`api/app.py`）は DB を見ない。例外は `security`（`api/app.py`）が 500 `internal_error` に変え、何も残さない（K2-2 が決めた 503 と 422 を除く）。`cytellect cloud migrate`（K2-2）は、どの環境の DB にも `manual`（消すまで残す）と記録する。テスト環境を 30 日の `ttl` にすると（N2 の決まり）、その DB への書き込みは、すべて断られる。

**変えるもの** `api/config.py`、`api/app.py`（最後と `security`）、`api/cli.py`、新しい `api/cloud/app.py`、`api/cloud/cli.py`（`migrate` が記録する保存の決まりと、設定の確認）、`api/db.py`（記録と違う決まりの書き込みを断る）、`api/cloud/postgres.py`（DB を待つ秒数と、書き込めるかの確認）、`api/local.py`（作業プロセスに、起動した側の `CYTELLECT_RUNTIME` と、空の `CYTELLECT_ENVIRONMENT` を渡す）、`pyproject.toml` と `uv.lock`（`psycopg` の下限を、待つ秒数を渡せる 3.3.6 にする）。

**仕様**

1. `Settings` に `runtime`（`local` / `cloud`）、`environment`、`code_revision` を足す。`code_revision` は、いまもある `CYTELLECT_CODE_REVISION`（40 桁の Git のコミット。`compose.yaml`、`worker/provenance.py:29`）を読む。コンテナを作る時に入れる。実行の形は `config.runtime_from_env()` だけが決め、API（`Settings.from_env()`）と `cytellect cloud …` の両方が、これを呼ぶ。値がなければ `local`、ほかの値は `cloud_setting_invalid: CYTELLECT_RUNTIME`。`CYTELLECT_ENVIRONMENT` は Web サービスだけが持つので、これがあるのに `cloud` でなければ（綴りの誤り、抜け）、同じ形の文で始めない。
2. `cloud` の必須。足りなければ `ValueError("cloud_setting_missing: <変数の名前>")`、形が違えば `cloud_setting_invalid: <変数の名前>`。値と元の例外は出さない。`cytellect serve` と `cytellect cloud …` はこれを 1 行で出し、終了コード 2 で終わる。`create_app` の中で起きた時（W06-1 の公開鍵など）も同じ。確かめるのは `config.check_cloud_settings()` で、`runtime_from_env()` が呼ぶ（W20-1 の `prepare()` も、これを使う）。
   - 名前は `config.py` の表 `CLOUD_REQUIRED`（名前と、値がその環境に合うかを答える関数）に並べ、設定を足す作業が、そこに 1 行ずつ足す。この作業では `CYTELLECT_ENVIRONMENT`、`CYTELLECT_APP_ORIGIN`（ブラウザーが `Origin` に書く形。`https://` で始まり、小文字で、`:443` を付けない）、`CYTELLECT_DATABASE_URL`、`CYTELLECT_DATA_DIR`、`CYTELLECT_WORKSPACE_RETENTION_MODE`、`CYTELLECT_CODE_REVISION`。
   - 受け付ける画像を環境で変える設定は作らない（[契約 §1.1](contracts.md#11-テスト環境と本番の違い)）。`CYTELLECT_ENVIRONMENT` を読む場所の一覧を試験で固定する。
   - `CYTELLECT_DATABASE_URL` は `postgresql+psycopg://` で始まり、`sslmode` を含むこと。値は `require`、`verify-ca`、`verify-full` のどれか（ほかの値は、暗号化しない接続を許す）。`production` は `sslmode=verify-full` と `sslrootcert=/etc/ssl/certs/ca-certificates.crt`。
   - `CYTELLECT_DESKTOP_OWNER` が真なら断る（`CYTELLECT_DEMO` は N4 で消した）。`CYTELLECT_WORKSPACE_RETENTION_MODE` は、`production` では `manual`、`staging` では `ttl` だけ（`config.py:126` の「自分の PC だけ」の確認は `local` に残す）。`staging` の `CYTELLECT_RETENTION_SECONDS` は `2592000`（30 日）でなければ断る。
3. 起動の時に移行はしない（K2-2 の `Store.open`）。DB が止まっていても、API は起動する。`create_app` の最後で、`settings.runtime == "cloud"` の時だけ `from .cloud.app import install` を呼ぶ。`install(api, settings, store)` がすること。
   - 使わない窓口を外す：`POST /v1/invitations/redeem`、`DELETE /v1/session`、`POST /v1/workspaces/{wid}/fields`、`POST /v1/workspaces/{wid}/imports`（選んだファイルを置き場所に置けるようになる W13 まで）。`api.router.routes` から `(method, path)` の一覧 `REMOVED_ROUTES` で除く。一覧の窓口が見つからなければ、起動を止める（名前を変えた窓口が、開いたまま残らないように）。`/v1/app/update` と `/v1/desktop/session` は、いまの条件でもう登録されない。画像を本文で送る 3 つ（`/v1/intake/inspect`、`…/region-fields`、`…/region-fields/ome` の POST）は、W13 が入った時に一覧へ足す。
   - `GET /v1/ready` を足す（ログインなし、`include_in_schema=False`）。
   - 一番外側の ASGI の層で、`X-Request-Id`（受け取った値が UUID の形ならそれ、違えば新しい番号）と `X-Cytellect-Version`（`code_revision`）を応答に付ける。番号は `ContextVar`（`REQUEST_ID`）に置き、記録（W22）が読む。`BaseHTTPMiddleware` は使わない。後から足した層が外側になるので、ほかの層（W06-1、K6-1）は、`install` の中で、この層より前に足す。
   - `security` の、送り元と `X-Cytellect-Request` の確認を、`cloud` の時の `/v1/internal/` で始まる道だけ飛ばす（`local` の答えは変えない）。Cookie を使わず、票か ID トークンで確かめる窓口なので、偽の依頼を送らせる攻撃は成り立たない。
4. `GET /v1/ready`：`store.read()` で `alembic_version` と `retention_policy` を読む。よければ 200 `{"status": "ready", "version": …, "schema": …}`。だめなら 503 で、`database_unreachable`、`schema_outdated`（DB の番号が `schema_head()` より小さいか、まだない）、`retention_policy_missing`（この環境の決まりが記録されていない。別の環境の DB につないだ時も）、`database_read_only`（書き込めない。DB が読み取り専用の設定か、複製の台か、役割に書き込みの権利がない。書かずに、DB に尋ねる）のどれか。`schema` は DB の番号。DB のほうが新しい時は 200（切り戻した前の版が動けるようにするため）。呼ばれるたびに読むので、移行が終われば、起動し直さなくても 200 になる。
   - 5 秒以内に答える（`READY_SECONDS`。監視は 10 秒で切る）。DB に尋ねるのは別のスレッドで、答えがなければ `database_unreachable`。
   - 尋ねる間だけ、DB を待つ秒数を 3 秒にする（`postgres.patience()`）。答えない接続は捨て、残りの時間でつなぎ直す。ほかの依頼の待ち方は変えない。
   - 中身は関数 `readiness(settings, store)` に置く（W20-1 の `cloud check` も、これを呼ぶ）。
5. `/v1/health` は変えない。Cloud Run の起動の確認には `/v1/health`、公開の手順と監視には `/v1/ready` を使う。DB が短く止まっても、台が作り直されないようにするため。
6. 起動の命令は `cytellect serve --host 0.0.0.0 --port 8080`。`CYTELLECT_DATA_DIR=/tmp/cytellect` は、Cloud Run ではメモリーの上にある。いまの `configure_private_tmp` をそのまま使い、置く量は `CYTELLECT_FILE_CACHE_BYTES`（K5-1）で抑える。
7. `cytellect cloud migrate`。`CYTELLECT_WORKSPACE_RETENTION_MODE` の値を `retention_policy` に記録する。`cloud` の時は、API と同じ 2 の確認をすべて通し、ジョブだけが使う住所 `CYTELLECT_DATABASE_DIRECT_URL` にも、`CYTELLECT_DATABASE_URL` と同じ形を求める。`cloud` でない時（開発者の DB と試験）は、この住所があり、決まりが `ttl` か `manual` であればよい。合わなければ、DB に触らずに、2 と同じ文と終了コード 2 で終わる。記録済みの決まりと違えば、移行もせずに `cloud_migrate_failed: the database records the retention mode <記録>, CYTELLECT_WORKSPACE_RETENTION_MODE is <設定>` で終わる（終了コード 1）。
8. 記録と違う決まりの API は、DB に書けない。`Store.transaction()` が、PostgreSQL では書き込みのたびに記録を読み、違えば 503 `service_read_only` にする。`/v1/ready` の答えには頼らない。見ることはできる。SQLite の動きは変えない。

**手順** (1) `Settings` と必須の確認。(2) `install` の空の形と、窓口の一覧。(3) `/v1/ready`。(4) ヘッダーと、`/v1/internal/` の扱い。(5) `migrate`。

**試験** 命令は `uv run pytest tests/test_cloud_app.py`。

- `tests/test_cloud_app.py`（SQLite でも動く。`Settings(…, runtime="cloud")` を直接作る）：必須の名前を 1 つずつ抜くか、違う形にすると、`serve` と `cloud migrate` のどちらも、名前だけを出して終わる。外した 5 つの窓口が、`local` にはあり、`cloud` では 404 か 405 になる（名前を変えると失敗する）。`/v1/ready` の 5 つの答えと、DB が答えない時の時間。版と依頼の番号のヘッダーが、断る時と失敗の時の答えにも付く。`/v1/internal/` 以外では、送り元の確認が残る。`CYTELLECT_ENVIRONMENT` を読む場所の一覧。`migrate` と同じ準備をした DB に、2 つの環境の API が、それぞれ書き込める。DB が止まっていても、プロセスが起動する。`local` の窓口が契約の一覧と同じで、足したヘッダーが付かない。
- `tests/test_postgres.py`（PostgreSQL だけ）：移行の前に起動した API の `/v1/ready` が、`migrate` の後に 200 になり、書き込める（2 つの環境）。記録と設定が違う `migrate` は、何も変えない。記録と違う決まりの API は、どちらの向きでも、書くことも掃除もできない。黙った接続を捨てて、つなぎ直す。

**完了の条件** `cloud` の API が、移行の済んだ PostgreSQL で起動し、`/v1/ready` が 200 になる。`local` の起動の時間と応答が変わらない。

**戻し方** RB-5。

### K16-1 ゴミ箱と、最後まで終わる削除

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-4 | 中（約 520 行） | K5-2、K6-1、K7、K23、W13-2、消した解析の期限の判断（0-3） | 消した時の動きは変わらない（すぐに消える） |

**目的** 消すまで残す。消した解析は 14 日のあいだ戻せ、その後は、途中で止まっても続きから、最後まで消える。

**いまの動き** `DELETE /v1/workspaces/{wid}`（`app.py:345`）は `deleted` を真にし、作業プロセスの `cleanup` が数秒で消す。「消すまで残す」設定を `localhost` 以外で断る決まり（`config.py:126`）は、クラウドでは K7 が外してある。`touch`（`app.py:196`）は、この設定では何も書かない。

**変えるもの** 移行 `0022_trash`、`api/db.py`、`api/app.py`（`delete_workspace`、`touch`）、新しい `api/cloud/trash.py` と `api/cloud/deletions.py`、`api/cloud/cli.py`。

**仕様**

1. 消す（クラウド）。1 つの取引で、`deleted = True`、`trashed = 今`、`purge_after = 今 + CYTELLECT_TRASH_DAYS × 86400` にし、待っている仕事と動いている仕事、動いている実行を `cancelled` にする。取り消した仕事が `analysis` なら、版（`revisions.state`）も `cancelled` にする（戻した後に「実行中」のまま残り、やり直しも断られるのを防ぐため）。応答は `{"access_revoked": true, "files": "trash", "purge_after": …}`。`deleted` を使うのは、いまのすべての窓口、`claim`、`finish` が、これを見て断るため。PC 版は、いまのまま `trashed` を空にし、`cleanup` が消す。
2. `CYTELLECT_TRASH_DAYS` は 14 以上（足りなければ `cloud_setting_invalid`）。保管先の削除の防止が 14 日なので、これより短いと消せない。
3. `workspaces.updated` を、`touch`、`finish_in`（`originals-compress` を除く）、作成、名前の変更、復元で書く。一覧の並びと、変わった解析だけのバックアップ（K19）が使う。PC 版でも書く。いまの一覧は、列が空なので、画像、仕事、版、実行、AI の答えの新しさから読む時に求める（`Store.last_used`、2026-12-30）。「消すまで残す」設定では、設定だけを保存した時刻が分からない。この作業で列を書いたら、`last_used` をなくす。前からある解析の列は、移行の時に `last_used` の値で埋める。
4. `trash.purge(store, deletions, wid, now)` は `purges.state` の順に進む。

   | `state` | すること | 次 |
   |---|---|---|
   | 行がない | `purge_after` が過ぎ、`lease_until` が残る仕事がないことを確かめ、行を作る | `waiting` |
   | `waiting` | DB の外に `purge` の記録を書く | `objects` |
   | `objects` | 取引の外で `store.files.delete_workspace(wid, 試行の番号)`。`labs/<研究室>/<解析>/` の下のすべてと、その解析の `fields.storage`、`replaced_fields.storage`、`waiting_fields.storage`、`imports.storage` が指す、この外の `key`（圧縮の前の `incoming/…`）を消す。消した数を足す | `rows` |
   | `rows` | 1 つの取引で、解析の行がある 13 の表の行を消し、`usage_ledger` の `workspace_id` と `job_id` を空にし、`workspaces` の行も消す | `done` |

   - どこで止まっても、次の夜に同じ `state` から続ける。各段は、2 回行っても同じ結果になる。1 つの解析の失敗は、記録して次の解析へ進む。
   - `purges` の行は残す（番号と時刻だけ）。消した証明に使う。
5. DB の外の記録（`deletions.py`）。名前は `ledger/deletions/<解析>/<UNIX ミリ秒 13 桁>-<trash|restore|purge>.json`、中身は `{"version": 1, "workspace_id", "lab_id", "event", "at", "purge_after"}`。取引が確定した後に書く。書けなければ記録して続け、夜間の処理（K16-2）が、足りない分を書く。
   - 1 つの解析に 1 つのファイルでは足りない。書き直せない置き場所なので、消す、戻す、また消す、を残せず、DB を前の日に戻した時に、その後に消した解析が見える状態に戻る（RS-08）。
6. `cytellect cloud replay-deletions --since <時刻> [--apply]`：DB を戻した後に使う（RB-3）。`since` より後の、解析ごとの最後の出来事に合わせる。`trash` は記録の期限でゴミ箱へ、`restore` はゴミ箱から戻し、`purge` はその場で `trash.purge` を進める。`--apply` がなければ、数だけを出す。

**手順** (1) 移行、`updated`、消す処理。(2) `deletions.py`。(3) `trash.purge` を、手元のフォルダーで。(4) `replay-deletions`。

**試験** `tests/test_cloud_trash.py`（SQLite と、オブジェクトの代わりの手元のフォルダー）：動いている間に消して戻した解析を、もう一度実行できる、消すと 404、期限の前は残る、4 つの段のそれぞれで止めて続きから終わる、終わった後にどの表にも番号がない（`purges` を除く。表は `meta.tables` から数え、足し忘れを見つける）。消す、戻す、消す、の後に古い DB へ戻し、`replay-deletions` で最後の状態になる。OS-07 はテスト環境で行い、13 日目に戻して、すべてのファイルのハッシュ値を比べる。命令は `uv run pytest tests/test_cloud_trash.py tests/test_lifecycle.py tests/test_workspace_retention.py`。

**完了の条件** 期限の後に、ファイルも記録も残らない（消した番号と時刻の控えを除く）。途中で止まっても、続きから消せる。マージ前の確認を済ませた。

**戻し方** RB-10。`purge` のスイッチ（K16-2）を切ると、消す処理が止まる。

### K16-2 夜間の処理と、使われないファイルの掃除

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-4 | 中（約 400 行） | K16-1、W13-2 | なし |

**目的** 期限の過ぎたゴミ箱を空にし、どの行からも使われていないファイルを見つけて消す。消し過ぎは、自分で止まる。使われないファイルは、途中で止まった試行、登録の前に切れた受付、入れ替わった試行から生まれる。

**変えるもの** 新しい `api/cloud/nightly.py`、`api/cloud/sweep.py`。`api/cloud/cli.py` に `nightly` と `flag`（`flag` は、K20-1 が先に入っていれば、名前を足すだけ）。

**仕様**

1. `cytellect cloud nightly`（Cloud Run のジョブ `cytellect-nightly`、毎日 3:00 日本時間）。順に、(1) ゴミ箱を空にする、(2) 掃除、(3) DB の書き出し、(4) 画像のバックアップ。(3) と (4) は K19 が足す。1 つが失敗しても次へ進み、最後に、失敗があれば終了コード 1。段ごとに `event = "nightly_step"`、`code`、`count`、`bytes`、`seconds` を記録する。
2. スイッチ（`service_flags`）。`purge`（なければ有効）と `sweep_delete`（なければ無効）。変えるのは `cytellect cloud flag <名前> <true|false> --reason <文>` だけ（`updated_by` は `cli`）。値は処理の始めに読むので、次の夜から効く。
3. 掃除の順。
   1. `read()` で、使っている場所の集まりを作る：`fields.storage`、`replaced_fields.storage`、`waiting_fields.storage`、`imports.storage`、`numerical_tables.storage` のすべての `key`、`revisions` と `jobs` の `result_dir`、`jobs.payload.gpu_result_dir`、`lease_until` が残る試行の `runs/<試行>/`。ゴミ箱の中の解析は、行があるので使っている側に入る。
   2. `labs/` を端から読む。`fields/`、`imports/`、`tables/` の下は 1 つずつの名前で、`runs/` の下は試行の場所で比べ、集まりになく、書かれてから 14 日を過ぎたものを候補にする。決めた形でない名前は候補にせず、`unknown` として数だけを記録する。
   3. 消す直前に、候補の場所をもう一度 DB で確かめる。1 つでも使っていれば、消さずに失敗で終わる（`sweep_in_use`）。
   4. 候補のオブジェクトの数か大きさが、全体の 1%（全体が 1,000 個より少ない間は 10 個）を超えたら、消さない（`sweep_limit`）。`sweep_delete` が無効の間は、数と理由を記録するだけで、失敗にしない。有効な時は失敗にする。候補が正しいと番号で確かめたら、オーナーの許可を得て `cytellect cloud nightly --only sweep --accept <候補の数>` を動かす。数が同じ時だけ、1 回に限り、上限を超えて消す。
   5. `sweep_delete` が有効な時だけ、1,000 個ずつ消す。無効なら、数と大きさだけを記録する。
4. 始めの 14 日は `sweep_delete` を無効のまま毎晩動かす。14 日続けて `sweep_in_use` が 0 で、候補の中身が、失敗した試行と登録されなかった画像だけだと番号で確かめたら、オーナーに記録を示して有効にする。
5. `incoming/` は、書かれてから 48 時間を過ぎ、`fields.storage`、`replaced_fields.storage`、`waiting_fields.storage`、`imports.storage` のどの `key` でもないものを毎晩消す（削除の防止は付いていない）。消す直前に、その名前を DB でもう一度確かめる。登録した元画像は、圧縮が終わって `storage` から外れるまで、何日たっても消さない。取り込みの番号（名前の 3 つ目）の行が `imports` にある間は、そのものも、終わっていない分けた送信も残す。送っている途中のものと、届いたことがまだ記録されていないものを消さないため（W13-2。送信に期限はない）。この掃除は `sweep_delete` に従わず、いつも行う。その解析に動いている仕事がある時は、次の夜に回す。
6. DB の外の最後の記録と、いまの状態が違う解析には、足りない記録（ゴミ箱の中なら `trash`、戻してあるなら `restore`）を書く。

**試験** `tests/test_cloud_nightly.py`：使っているファイル、14 日より新しい候補、形の違う名前は消えない。1% と 10 個の境で止まる。`--accept` は、数が違えば消さない。確かめ直しの間に行が増えたら止まる。段の 1 つが失敗しても、残りが動く。OS-06 はテスト環境で 14 日。OS-08 は、削除の防止を付けない試験専用の置き場所を使い、`nightly --now <時刻>`（`staging` だけで使える）で 31 日進め、本体、DB、バックアップを番号で探す。消した控え（`purges` と `ledger/deletions/`）は探す対象から除く。命令は `uv run pytest tests/test_cloud_nightly.py`。

**完了の条件** 14 日のあいだ、使っているファイルが 1 つも挙がらない。1% を超える候補を入れると、何も消さずに止まり、失敗として残る。

**戻し方** RB-10。`purge` と `sweep_delete` を切り、14 日以内の分はゴミ箱から、それより前はバックアップから戻す。

### W10-1 解析の一覧、名前の変更、復元の窓口

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-4 | 小（約 180 行） | W06-1、K16-1 | 名前の変更の窓口が増える。画面は変えない |

**目的** 画面（W10 の画面の作業）が使う 3 つの窓口を足す。

**いまの動き** 一覧は `GET /v1/workspaces`（`app.py:309`）だけ。名前は作る時にしか決められない。`WorkspaceView`（`views.py:36`）に、消した日はない。`updated` は、一覧だけが、読む時に求めて返す（2026-12-30、[W09-1](units-web.md#w09-1-ログイン最初の画面アカウント)）。

**変えるもの** `api/views.py`、`api/app.py`（一覧と名前）、`api/cloud/app.py`（復元）、作り直した `packages/contracts/openapi.json` と `web/lib/generated.ts`。

**仕様**

1. `WorkspaceView` に `trashed`、`purge_after`、`created_by` を足す（どれも空でよい）。`updated` は、K16-1 が書く列の値を、一覧のほかの答えでも返す。
2. `GET /v1/workspaces?state=active|trash`（既定 `active`、ほかの値は 422）。`active` はいまと同じ中身と順。`trash` は、`trashed` があり `purge_after` が今より後のものを、消した日の新しい順。PC 版では、いつも空の一覧を返す。
3. `PATCH /v1/workspaces/{wid}`、本文 `{"title": …}`（前後の空白を除いて 1〜100 文字。作成と同じ。ほかのキーは 422）。取引の中で生きていることを確かめ、`title` と `updated` を書き、`WorkspaceView` を返す。後から保存した名前が残る（版の確認はしない）。
4. `POST /v1/workspaces/{wid}/restore`（クラウドだけで登録）。同じ持ち主で、`trashed` があり、`purge_after` が今より後で、`purges` に行がない時だけ、`deleted = False`、`trashed` と `purge_after` を空にする。違えば 404 `workspace_not_found`。取り消した仕事は戻さない。確定の後に `restore` の記録を書く。
5. 型を `python3 scripts/dev.py contracts` で作り直す。

**試験** `tests/test_workspace_list.py`：一覧の 2 つの状態、名前の境目、別の研究室の番号は 3 つとも 404、期限を過ぎた復元と、消し始めた後の復元は 404、復元の後に画像と結果が開ける。TN-01 の一覧に 3 つを足す。命令は `uv run pytest tests/test_workspace_list.py`。

**完了の条件** 期間内なら元に戻せる。消した解析が、一覧にも、ほかの窓口にも出ない。

**戻し方** RB-5。

### K15 問い合わせを減らす

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-5 | 中（約 550 行） | K2-2、K6-1 | 結果は変わらない |

**目的** DB が別の計算機にあると、文の数だけ往復の時間がかかる。画像の枚数に比例して増える所をなくし、ロックを持つ時間を短くする。

**いまの動き** 試作（SQLite、手描きの細胞だけの実行）で数えた、1 回の操作の SQL 文の数。n は画像の枚数。

| 操作 | いま | 上限 |
|---|---|---|
| `GET …/region-fields`、`GET …/runs/{id}`、`GET …/runs` | 4 から 5 | 6 |
| `POST …/runs` | 16 | 16 |
| `POST …/runs/{id}/accept` | 13 + 2n | 20 |
| `POST …/selection` | 10 + 2n | 20 |
| `POST …/region-cohorts` | 18 + 3n（接続を借りる回数は 6 + 2n） | 25（接続は 4 回） |
| `advance_workspace_runs`：変化なし | 5 + n | 8 |
| 同：1 件が終わった時 | 10 + n | 15 |
| 同：n 個の工程を待ち行列へ入れる時 | 6 + 11n | 15 + 3n（K9 が先に入っていれば 15 + 4n） |

取引の始めと終わり、接続の確認は数えない。上限は 100 枚の時の値。

**変えるもの** `api/workspace_runs.py`、`api/region_enqueue.py`、`api/workspace_selection.py`、`api/region_cohorts.py`、新しい `tests/test_statement_counts.py`。

**仕様**

1. `advance_workspace_runs`：待っている工程の仕事、始めた時刻、版の `outcome` を、`IN` で 1 回ずつ読む。
2. `RunContext`（読み取り専用の `dataclass`）に、解析の行、画像の行、染色の割り当て、使う版の行を、解析ごとに 1 回だけ読み込む。`enqueue_region` は `context=None` の引数を受け、あればそれを使う。1 工程で実行する文は、仕事の追加、版の追加、期限の更新（PC 版だけ）になる。
3. `update_target_adoption` に、使う版を番号で引ける辞書を渡す。`accept_run` と `save_selection` は、必要な版を先に 1 回で読む。確かめる中身と失敗のコードは変えない。
4. `region_cohorts.assemble`：解析の確認は 1 回、元の版は `IN` で 1 回。取引の中の確かめ直しも、まとめて 1 回にする。
5. `IN` に入れる番号は、1 回に 500 個まで（SQLite の引数の上限に余裕を持たせる）。

**試験** `tests/test_statement_counts.py`：6 枚と 12 枚で同じ操作をし、文の数が変わらない（最後の 1 行だけは 1 枚につき 3 以下）。表の上限を超えない。CI の両方のエンジンで動く。まとめて読む前と後で、応答と失敗のコードが同じことは、いまの `tests/test_workspace_runs.py`、`tests/test_workspace_selection.py`、`tests/test_region_cohorts.py` が確かめる。命令は `uv run pytest tests/test_statement_counts.py`。

**完了の条件** 100 枚の解析でも、1 回の操作の文の数が上限以内。負荷の試験（W24）で、ロックの待ちが 0.5 秒以内（95%）。超えたら、解析ごとのロックに分ける作業を別に起こす。マージ前の確認を済ませた。

**F6 で済んだこと**（2026-12-25） 仕様の 1 から 5 と、`tests/test_statement_counts.py`。1,000 視野の解析に要るので、[F6](units-images.md#f6-枚数色の数容量の上限を見直す) に入れた。数は、9 枚でも 16 枚でも同じ：`POST …/runs` 16、`accept` 14、`selection` 10、`region-cohorts` 20、`advance_workspace_runs` は変化なし 7、1 件が終わった時 9、8 個の工程を待ち行列へ入れる時 33。SQLite と PostgreSQL 16 で同じ数になる（K2-2 とのマージの後に数えた）。工程を待ち行列へ入れる時の数は、同じ選び方で始めた前の実行 1 件につき 1 つ増える（画像の数にはよらない）。残るのは、負荷の試験（W24）。

**最初の図までで済んだこと**（2026-12-31） 上の数は、ファイルが同じ計算機にある時のもの。Web サービスでは、画像と結果のファイルごとに置き場所を DB に聞いていたので、18 枚の比較で、`region-cohorts` が 217 文と 98 回の接続、まとめる仕事の受け渡し（`POST …/worker/start`）が 442 文と 238 回になっていた。いまは、画像と結果の置き場所を 1 回の答えの中で 1 度だけ、まとめて聞く（`CloudFiles.known` と `ask_ahead`）。元の結果の報告は 8 個ずつ同時に取る（`bring`）。待ち行列へ入れる工程と、台へ渡す仕事も、何件でも 1 文ずつで保存する。文の数は、画像の枚数によらない。確かめるのは `tests/test_cloud_many_images.py`。

**戻し方** RB-5（PC 版は RB-1）。

### W07-1 研究室ごとの枠（API の側）

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-3 | 中（約 420 行） | K6-2、W06-1、W13-2 | なし（上限は、いまの解析ごとの値だけ） |

**目的** 研究室ごとに、1 か月の画像の枚数、保管の容量、同時に動く仕事の数を決める。超えた分は、理由と再開日とともに待つか断る。AI の額は中継サービスの側で決める（担当は別）。

**いまの動き** 画像の数に上限はない（F6）。1 つの解析の容量は、置いた時だけ `CYTELLECT_MAX_UPLOAD_BYTES` で断る（`api/capacity.py` の `check_room`）。研究室の合計は、どこにも数えていない。

**変えるもの** 移行 `0024_lab_limits`、`api/cloud/limits.py`（新しい）、`api/cloud/job_queue.py`、`api/workspace_runs.py`、W13 の受付、`api/cloud/cli.py`。

**仕様**

1. 表。

   | 表 | 列 |
   |---|---|
   | `lab_limits` | `lab_id`（主キー）、`images_per_month`、`storage_bytes`（64 ビット）、`concurrent_jobs`、`updated`、`updated_by`。空の列は既定の値を使う |
   | `lab_usage` | `lab_id`、`month`、`field_id`（3 つで主キー）、`created` |

   既定の値は設定 `CYTELLECT_LAB_LIMITS`（JSON、同じ 3 つのキー）。段階 4 からは `production` で必須にする。値は、段階 3 の最初の研究室の、月の最大の 2 倍から始める。
2. 枚数は、その月に検出を動かした画像の数。同じ画像は、同じ月に何回動かしても 1 枚。輪郭の直し、測り直し、比較、統計は数えない。解析を消しても、`lab_usage` の行は残す（その月の枚数を減らさないため）。K16-1 の試験と OS-08 は、この表を除いて探す。月は日本時間で区切る（研究者に示す再開日のため。費用の台帳の月とは別）。
3. `claim` は、検出をする仕事（`recipe.source` が `manual`、`imported` 以外で、元の版の輪郭がない画像がある解析）を渡す時に、まだ数えていない画像を `lab_usage` に足す。検出をする画像の番号は、仕事を作る時に `job_queue.facts` で調べて書いておく（`claim` は版の条件を読まない。K6-1）。足すと枠を超えるなら、渡さずに `waiting = "lab_images"` にして、次の候補へ進む。
4. 実行を始める時（`POST …/runs`）、その月の枠が残っておらず、数えていない画像を含むなら、429 `lab_limit_reached` で断る。少しでも残っていれば受け付け、入る分だけ動かす。
5. 容量は、ゴミ箱を除く `workspaces.bytes` の合計。画像の受付で、送る分を足して超えるなら、413 `lab_storage_full` で断る。復元はいつでもできる。
6. 同時の数は、`claim` が、その研究室の動いている仕事の数（`originals-compress` を除く）で確かめる。超える分は、理由を付けずに待つ（ほかの仕事が終われば進むため）。
   確認用の研究室は、自動の利用（K20-3）だけで月に 750 枚ほど使うので、枠を先に上げておく。
7. `cytellect cloud limits show|set --lab <番号> [--images N] [--storage-bytes N] [--concurrent N]`。画面からは変えられない。

**試験** `tests/test_cloud_limits.py`：CO-02（枠 5 枚に 18 枚を送ると、5 枚の工程が最後まで動き、13 枚が `lab_images` で待つ。枠を増やすか翌月にすると進む）。同じ画像のやり直しで増えない。容量の境目。A の枠を使い切っても、B は動く。2 つの呼び手が同時に `claim` しても枠を超えない（両方のエンジン）。命令は `uv run pytest tests/test_cloud_limits.py`。

**完了の条件** 断る時と待つ時に、理由と日付が出る。

**戻し方** RB-11。`limits set` で枠を直すと、待っていた解析が続く。

### W12-1 使用量の窓口

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-3 | 小（約 120 行） | W07-1 | なし |

**目的** 研究室の使用量と枠を、画面に 1 回の依頼で渡す。いまは、使用量を返す窓口がない。

**変えるもの** 新しい `api/cloud/usage.py`、`api/cloud/app.py`（登録）、作り直した型。

**仕様**

1. `GET /v1/usage`（クラウドだけで登録）。見えるのは自分の研究室だけ。役割では分けない。

   ```json
   {"month": "2027-04", "resets": "2027-05-01T00:00:00+09:00",
    "images": {"used": 0, "limit": 0}, "storage_bytes": {"used": 0, "limit": 0, "trash": 0},
    "jobs": {"running": 0, "waiting": 0, "limit": 0}, "seconds": {"cpu": 0, "gpu": 0}, "read_only": false}
   ```

   - `images.used` は `lab_usage` の行の数、`storage_bytes` は W07-1 と同じ数え方（`trash` はゴミ箱の分）、`seconds` は `usage_ledger` の、日本時間のその月に渡した分の合計。
   - 金額は返さない。AI の使用量は、画面が中継サービスの窓口から読む。
2. 上限がない時の `limit` は `null`。
3. 画面は、使用量が枠の 80% になったら知らせる。待っている工程の `waiting`（`budget`、`lab_images`）と、429、413 の文は、`web/lib/cloud-messages.ts` に足す（W09-2、W12-2）。

**試験** `tests/test_cloud_usage.py`：返す数が、`lab_usage`、`workspaces`、`usage_ledger` を直接数えた値と一致する。別の研究室の分が混ざらない。月の境目（日本時間の 0 時の前と後）。命令は `uv run pytest tests/test_cloud_usage.py`。

**完了の条件** 台帳と一致する。

**戻し方** RB-5。

### K17-1 研究室の番号の列と、取引ごとの受け渡し

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-6 | 中（約 420 行） | K2-2、W06-1、W07-1 | 使わない列が増える |

**目的** 絞り込みを忘れた問い合わせでも、ほかの研究室の行が出ないようにする準備。すべての行に研究室の番号を付け、すべての取引と読み取りで、DB に番号を渡す。見える範囲を実際に絞るのは K17-2。2 つに分けるのは、絞った DB では、番号を渡さない前の版が 1 行も読めず、切り戻せなくなるため。

**いまの動き** 研究室の区切りは、窓口が `workspaces.owner` を比べることだけで守っている（`app.py:177`）。番号の列があるのは `workspaces` と `jobs` だけ。

**変えるもの** 移行 `0025_lab_columns`、`api/db.py`、`api/cloud/postgres.py`、W06 の確認の層、`api/cloud/` の中で全部の研究室を扱う所（`dispatch`、定期処理、台の窓口、夜間の処理）。

**仕様**

1. `lab_id` を足す表は 12：`job_attempts`、`numerical_tables`、`fields`、`revisions`、`proposal_drafts`、`assistant_messages`、`result_discussions`、`workspace_selections`、`workspace_channel_assignments`、`workspace_analysis_specs`、`workspace_analysis_runs`、`workspace_field_links`。`workspaces` と `jobs` にはもうある。空でよい列にし、`workspaces.lab_id` から埋め、索引 `(lab_id)` を付ける。
2. PostgreSQL では、14 の表の `lab_id` の既定の値を `nullif(nullif(current_setting('cytellect.lab', true), ''), '*')` にする。行を足す所を 1 つも直さずに、番号が入る。
3. `api/db.py` に `LAB: ContextVar[str | None]`、`ALL_LABS = "*"`、`as_lab(lab)`（`with` で使う）を置く。
   - PostgreSQL の `Store` は、`BEGIN_WRITE` と `BEGIN_READ` の後に `SELECT set_config('cytellect.lab', '<番号>', true)` を続ける。取引の終わりに消えるので、中継を通しても、次の利用者に残らない。文に入れる前に、UUID の形か `*` であることを確かめる。
   - `one()` と `rows()` も、PostgreSQL では `read()` を通す。
   - `cloud` で `LAB` が決まっていなければ、`RuntimeError("lab_context_missing")` にする。SQLite では使わない。
4. 決める所。画面からの依頼は、身元の書類を確かめる層が `as_lab(研究室)` にする（ASGI の層で決めた値は、別のスレッドで動く窓口にも届く。試作で確かめた）。`claim`、定期処理、夜間の処理、`/v1/ready`、`cytellect cloud` のコマンドは `ALL_LABS`。ただし `tick` の `advance_workspace_runs` は、動いている実行を研究室ごとに分け、`as_lab(<研究室>)` の別々の取引で進める（仕事と版の行を足すため）。台の窓口は、票の仕事を `ALL_LABS` の読み取りで 1 行読み、その後の取引は、その仕事の研究室で開く。
5. `ALL_LABS` のまま行を足す所（`claim` の台帳と `lab_usage`、`start` の試行、`enqueue_originals` の仕事、`purges`）は、`lab_id` を必ず書く。書き忘れは、K17-2 の後は `NOT NULL` で見つかる。

**試験** `tests/test_lab_context.py`（PostgreSQL）：14 の表のすべてに、番号の入った行ができる（表は `meta.tables` から数える。`workspace_id` か `workspaces` そのものの表が増えて、`lab_id` がなければ失敗）。決めずに取引を開くと例外。`tick` が進めた実行の、仕事と版の行にも番号が入る。1 本しかないプールで、A の取引の次に B の取引を開くと、B の番号になる。DB-07（前の版が、この列の増えた DB で動く）。命令は `uv run --extra cloud pytest tests/test_lab_context.py`。

**完了の条件** 本番の DB で、`lab_id` が空の行が 0。

**戻し方** RB-4。列は残す。

### K17-2 研究室ごとに見える範囲を DB の側でも分ける

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-6 | 小（約 260 行） | K17-1 が本番で 7 日以上動いていること。API が仕様 2 の役割でつないでいること | なし |

**目的** DB が、行ごとに研究室の番号を確かめ、違う研究室の行を見せず、書かせない。

**変えるもの** 移行 `0026_row_security`、`api/cloud/app.py`（`/v1/ready`）、`api/cloud/cli.py`（`check` に 3 つの確認を足す）、`tests/test_row_security.py`、手順書（役割の作り方と、制限を外す SQL）。

**仕様**

1. 移行 `0026_row_security`（PostgreSQL だけ。SQLite では何もしない）。`workspaces` を含む 14 の表と、`usage_ledger`、`lab_usage`、`lab_limits`、`purges` に行う。

   ```sql
   ALTER TABLE t ALTER COLUMN lab_id SET NOT NULL;      -- usage_ledger と purges を含む
   ALTER TABLE t ENABLE ROW LEVEL SECURITY;
   ALTER TABLE t FORCE ROW LEVEL SECURITY;
   CREATE POLICY lab ON t
     USING      (current_setting('cytellect.lab', true) = '*' OR lab_id = current_setting('cytellect.lab', true))
     WITH CHECK (current_setting('cytellect.lab', true) = '*' OR lab_id = current_setting('cytellect.lab', true));
   ```

2. 役割。PlanetScale の既定の役割は、見える範囲の制限を受けない（`BYPASSRLS`）。API は、画面か `pscale role` で作った、`pg_read_all_data` と `pg_write_all_data` だけを持つ役割でつなぐ。表の持ち主は移行の役割で、API の役割ではない。移行と DB の書き出し（K19）は既定の役割を使う。制限を受ける役割で書き出すと、行が欠けるため。
3. `/v1/ready` は、`SELECT rolsuper OR rolbypassrls FROM pg_roles WHERE rolname = current_user` が真なら、503 `role_ignores_row_security` を返す。
4. 番号を渡し忘れた取引には、行が 1 つも見えず、足すこともできない。

**手順** (1) 本番で、`lab_id` が空の行が 0 であることを確かめる。(2) テスト環境で移行し、TN-01、TN-06、K2-3 を動かす。(3) 本番で、書き込みの少ない時間に移行する。短い変更だが、表ごとに他の処理を待たせるため。

**試験** TN-06、`tests/test_row_security.py`（PostgreSQL。試験の中で、制限を受ける役割を作る）。すべての表で：A と B の行を入れ、絞り込みのない `SELECT` が自分の行だけを返す。番号なしでは 0 行。`*` では両方。B が A の行を直すと 0 行、A の番号で足すと断られる。行の番号を A に書き換えることも断られる。1 本の接続を続けて使い、前の番号が残らない。`claim` が全部の研究室の仕事を渡せる。同じ試験を、テスト環境の DB（本番と同じ会社）でも動かす。本番では、`cytellect cloud check` に足す確認を、API の役割で動かす：役割が制限を受けること、上の表のすべてに見える範囲の決まりがあること、番号を渡さない `SELECT` が 0 行であること。研究データのある DB に、制限を受けない役割の試験を向けない。命令は `uv run --extra cloud pytest tests/test_row_security.py`。

**完了の条件** 絞り込みを忘れた問い合わせでも、ほかの研究室の行が出ない。TN-01 と K2-3 の試験が、制限を受ける役割でも合格する。

**戻し方** 移行の役割で、すべての表に `ALTER TABLE t NO FORCE ROW LEVEL SECURITY` と `ALTER TABLE t DISABLE ROW LEVEL SECURITY` を動かし、同じ中身の移行を次の番号で出す（RB-4）。列と番号の受け渡しは残す。この SQL を手順書に入れておく。
