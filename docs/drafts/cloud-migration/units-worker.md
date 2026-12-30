# クラウド移行：作業の仕様（ファイル、保管先、解析の台）

[実装計画](plan.md)の作業のうち、ファイルの窓口、オブジェクトの保管、解析の台、バックアップと復元、Modal が止まった時の備えの仕様。1 つの節が 1 つの PR になる。進め方の決まりは[計画 §4](plan.md#4-進め方の決まり)、名前・値・形は[契約](contracts.md)、試験の番号は[試験](tests.md)、環境の操作は[手順書](runbooks.md)にある。

行番号は `757d2f60`。ずれていたら、書いてある関数か文で探す。

### K4-1 ファイルの窓口と、API の読み取り

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-5 | 大 | K2-1、E1-1 | 動きは変わらない |

**目的** 保存したファイルの読み書きを `store.files` の 1 か所にまとめ、K5 で保管先を差し替えられるようにする。K4-1 は窓口を作り、API の読み取りを移す。置き場所、名前、中身は変えない。

**いまの動き**（変える前の `8f4999a6`）
- API と作業プロセスは、`Store.safe_path()`（`api/db.py`）で手元のパスを作り、直接読み書きする。構文木で数えると、API は 17 のモジュールに 219 か所ある（パスを作る 59、読む 81、メモリーに割り当てて読む 4、有無や大きさを確かめる 44、書く 22、消す 9）。作業プロセスの分は K4-2。
- 版の結果は、`result_root(rev)`（`api/app.py`）がフォルダーを返し、呼ぶ側がファイル名を足す。8 つの登録関数に引数で渡している。
- PC 版だけのモジュール（`local*.py`、`app_update.py`、`packaged.py`、`desktop.py`、`process_owner.py`、`cloud_account.py` など）は `safe_path` を使わない。この作業の対象にしない。

**変えるもの**
- 新規 `api/files.py`：`Files`、`LocalFiles`、`StoredLinkError`。`fastapi` は、応答を作る関数の中で読み込む（子プロセスの起動を遅くしない）。
- 新規 `api/results.py`：`require_result(store, rev)`（`result_root` と同じ検査。結果がなければ 409 `analysis_not_ready`、記録した場所がデータの置き場所の外なら `ValueError`）と `result_file(store, rev, *names)`。`result_root` を消し、8 つの登録関数の引数から外す。
- 変更 `api/db.py`：`Store.__init__` で `self.files = LocalFiles(self)` を持つ。
- 変更 `tests/conftest.py`：見張りが、書き込みの取引の中の `store.files` の呼び出しを、`safe_path` と同じく挙げる。
- 変更：次の API のモジュール（`api/` を省く。か所は `8f4999a6` の数）。この後に `safe_path` が残るのは、書く所と消す所の 7 か所（`app.py` 3、`intake.py` 2、`regions.py` 1、`region_ome.py` 1）だけ。`channel_gates.py` が呼ぶ `load_gate_nuclear_source` は、作業プロセスの関数（`gfp_sources.py`）なので、K4-2 で移す。

| ファイル | か所 | 変え方 |
|---|---|---|
| `app.py` | 65 | 読み取りは `result_file`。結果を使わず確かめるだけの 5 か所（`start_analysis`、`edit`、`export`、`reconfigure`、`resegment`）は `require_result`。`preview` は `files.field`、`table_statistics` は `files.table`、`job_result` と `job_file` は `files.has`、`get`、`record`、`send`。書く所と消す所は K4-3 |
| `regions.py` | 55 | 読み取りの窓口は `result_file`。`labels.npy` と `compartment-summary.json` の有無は `files.has`、確かめるだけの `metadata` は `require_result`。`preview` は `files.field`、縮小画像の控えは `files.work`（K5-1 で `files.preview` に分けた）。登録は K4-3 |
| `region_partitions.py` | 15 | `_plain_file` を消し、`files.get` と `files.field` の例外を、いまのコードに読み替える |
| `region_ome.py`、`intake.py` | 15、16 | K4-3 |
| `figure_render.py` | 8 | `result.json` は `files.get`、`analysis.zip` の有無は `files.has` |
| `common_statistics.py`、`descriptive.py`、`region_comparisons.py` | 6、6、4 | 版の結果は `result_file`、仕事の `result.json` は `files.get` |
| `nucleus_tables.py` | 6 | `_saved_field` の引数 `root` をやめ、`rev` から `result_file` で読む |
| `region_cohorts.py`、`channel_gates.py` | 5、3 | `result_file` を 1 ファイルに 1 回だけ呼び、中身とハッシュ値の両方に同じパスを使う |
| `proposals.py`、`region_sensitivity.py` | 3、4 | `files.field_has` と `files.field`、`files.get` と `files.folder` |
| `outcomes.py`、`acquisition.py`、`discussions.py` | 3、3、2 | 名前を替えるだけ |

**仕様**

```python
class Files(Protocol):
    def get(self, *parts: str) -> Path: ...                      # 記録した相対の場所と名前
    def has(self, *parts: str) -> bool: ...
    def record(self, *parts: str) -> dict[str, int | str]: ...   # {"bytes", "sha256"}
    def folder(self, result_dir: str, names: Iterable[str]) -> Path: ...
    def field(self, wid: str, fid: str, name: str) -> Path: ...
    def field_has(self, wid: str, fid: str, name: str) -> bool: ...
    def table(self, wid: str, tid: str, name: str) -> Path: ...
    def work(self, *parts: str) -> Path: ...                     # 公開しない作業場所
    def send(self, *parts: str, media_type: str, filename: str) -> Response: ...
    # draft、publish_run、delete_workspace は K4-3
```

- `LocalFiles.get`：データの置き場所に名前をつなぐ。`..`、絶対パス、空の名前は `ValueError("invalid_storage_path")`。途中のどこかがリンクか Windows のジャンクションなら `StoredLinkError`（`FileNotFoundError` の子）、ファイルでなければ `FileNotFoundError`。返すのは、いまの `safe_path` と同じパス。ファイルの代わりに、データの置き場所の中にリンクかフォルダーがある時だけは、答えのコードが変わる（今までは、リンクの先を読んでいた）。製品のコードはどちらも作らず、`result_dir` には、最初の版から `..` のない相対の場所だけを記録しているので、保存済みのデータでは動きが変わらない。データの置き場所そのものがリンクでもよい（`Store.root` は、たどった先のパス）。
- `has` は、`get` が返せる時だけ真。ファイルの有無で決まったコードを返している所（`get_masks` の `field_failed`、`preview` の `region_original_image_mismatch` など）は、先に `has` で確かめ、いまと同じコードを返す。`field` は `workspaces/<解析>/fields/<画像>/<名前>`、`table` は `workspaces/<解析>/tables/<表>/<名前>`。`send` は `FileResponse`。
- `folder` は、フォルダーを受け取る `analysis/` の関数（`validate_region_masks`、`build_export_bundle` と `build_region_bundle` の `statistics_roots`）に使う。`names` は、その関数が読むファイル。`local` は、足りないファイルを確かめずにフォルダーを返す。足りない時は、いまと同じく受け取った関数が失敗を出す。ほかに `require_result` が、記録した場所を確かめるために、`names` を空にして呼ぶ。
- `work` は、`runs`、`engine-cache`、`tmp` に使う。あるかどうかは確かめない。縮小画像の控え（`workspaces/<解析>/fields/<画像>/previews`）は、K5-1 で `preview` に分けた。
- `region_partitions.py` の読み替え：`StoredLinkError` は `partition_source_link_forbidden`、ほかの `FileNotFoundError` は `partition_source_file_missing`、`ValueError` は `partition_source_path_invalid`。大きさの上限とハッシュ値の検査は残す。ファイルを読む前に、3 つの版を `require_result` で確かめるのも、いまと同じ（データの置き場所の外を指す版は `partition_source_invalid`）。
- `job_file`：`figure.zip` と `publication.zip` は、`files.record()` と記録（`figure-archive.json`、`publication-archive.json`）を比べてから `files.send()` で返す。ほかの名前の検査と順番は変えない。

**手順**
1. `tests/test_local_layout.py` を足し、変更前のコードで期待値を記録する。
2. `api/files.py`、`api/results.py`、`Store.files`、`tests/test_files.py` を足す。
3. 表の下から上へ、1 ファイルずつ移す。そのたびに、そのファイルの試験を動かす。
4. `result_root` と `_plain_file` を消す。代役の `Store` を使う試験 3 つ（`tests/test_gfp_gated_statistics_api.py`、`tests/test_nucleolar_indeterminate.py`、`tests/test_showcase_figure_text.py`）は、ここで変えるコードを通らないので直さない。

**試験**
- `tests/test_files.py`（新規）：窓口そのもの（`test_get_returns_the_recorded_file`、`test_a_link_or_a_missing_file_is_not_found`、`test_a_junction_is_a_link`、`test_a_path_outside_the_data_folder_is_refused`、`test_has_is_false_for_a_link_and_a_folder`、`test_record_is_the_size_and_hash` など）と、移した窓口の答え（`test_a_revision_without_a_result_to_read_is_refused_everywhere_with_one_code`、`test_a_missing_file_keeps_the_code_the_screen_explains`）。答えの試験は、変える前のコードでも合格する。
- `tests/test_region_partitions_api.py`、`tests/test_nucleus_table.py`、`tests/test_workspace_runs.py`、`tests/test_proposals.py`：ファイルがない時の答えを足す。`tests/test_store_connections.py`：取引の中の `store.files` を、わざと呼ぶ試験を足す。
- `tests/test_local_layout.py::test_saved_files_keep_their_names_and_bytes`（新規）：最小の数値配列（合成と明記）で、チャンネル別と OME の登録、輪郭の取り込み、解析、編集、複数の画像のまとめ、比較の統計、図、書き出し、論文用のまとめ、数値の表、旧形式の登録と解析を 1 回ずつ動かす。相対の名前の一覧（番号は、現れた順の記号に替える）と、保存した配列（`.npy`）の SHA-256 が、手順 1 の記録と同じ。元画像と `input.csv` は、送ったバイトと同じ（TIFF を作る道具の版に左右されないように、記録ではなく、送ったものと比べる）。DB に記録する結果の場所も確かめる。
- `uv run pytest tests/test_files.py tests/test_local_layout.py tests/test_region_partitions_api.py tests/test_region_api.py` と `python3 scripts/dev.py check --related`。

**完了の条件**
- 既存の試験がすべて合格し、`result_root` が残っていない。
- 保存した輪郭から測り直した値が、E1 の基準と一致する（EQ-02）。
- マージの前に、ブランチで `gh workflow run ci.yml --ref <ブランチ>` と `gh workflow run windows-msix.yml --ref <ブランチ>` を動かし、Fiji と Windows のジョブが成功する。マージすると、Windows 版へ自動で配布されるため。

**戻し方** RB-1。直した新しい版を出す。DB と保存の形は変えないので、前のコードに戻しても、保存済みのデータはそのまま読める。

**注意** 書き込みの取引（`store.transaction()`）の中で、`store.files` と `safe_path` を呼ばない。K2-1 の見張りが、試験を失敗させる。

### K4-2 作業プロセスの読み書き

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-5 | 中 | K4-1 | 動きは変わらない |

**目的** 作業プロセスの読み書きを `store.files` に移す。K12-1 が、同じ処理を、渡されたファイルだけで動かせるようになる。

**いまの動き**（変える前の `c526215b`）
- 作業プロセスは、`Store.safe_path()` で手元のパスを作り、結果と画像を直接読む。構文木で数えると、`worker/` の 12 のファイルに 162 か所ある（パスを作る 63、読む 65、有無や大きさを確かめる 27、書く 2、消す 4、場所を記録する 1）。仕事が渡された自分の出力先に書く分と、親子のプロセスが受け渡すファイルは数えない。
- 作業場所（`runs/<試行>`、`engine-cache`）も同じ関数で作る。
- 2 か所（`worker/regions.py` の `run_region_export` と `worker/region_export_sources.py` の `labels.npy`）は、記録した相対の場所ではなく、絶対パスを `safe_path` に渡している。

**変えるもの**（`worker/` を省く）

| ファイル | か所 | 変え方 |
|---|---|---|
| `main.py` | 43 | 旧形式の解析、統計、書き出しは `files.get`、`files.has`、`files.field`。数値の表は `files.table`。消す所（`purge_workspace`、`cleanup` と、その中で呼ぶ `_returned_after_purge`）は K4-3 |
| `regions.py` | 38 | `files.get` と `files.field`。足りないファイルの失敗のコードを保つ（下の `_stored`） |
| `figure_render.py` | 22 | 図のファイルを 1 つずつ `files.has` と `files.get` で扱う |
| `compartment_sources.py`、`region_export_sources.py` | 12、9 | フォルダーを作るのをやめ、`result_dir` と名前から 1 つずつ引く |
| `child.py`、`supervision.py` | 6、5 | `runs` と `engine-cache` を `files.work` に。結果の場所を記録する 1 か所（`relative_path`）は K4-3 |
| `descriptive.py`、`common_statistics.py`、`region_comparisons.py` | 8、4、2 | 名前を替えるだけ |
| `gfp_sources.py`、`feature_sources.py` | 7、6 | 有無は `files.has`、読むのは `files.get` と `files.field`。`tests/test_gfp_gated_statistics_api.py` の代役の `Store` に `files` を持たせる |

- 新規 `analysis/saved_files.py`：`statistics_files(result: dict, field_ids: list[str]) -> list[str]`。保存した統計の結果のうち、書き出しが写すファイルの名前を返す。`spec` に `figure_policy` がある結果は `descriptive-output.json` と `figure.files` の全部、`region_sensitivity_sources` がある結果は `alternatives/<番号>/` の `revision.json`、`measurements.json`、`provenance.json`、`masks/<画像>/labels.npz`。どちらでもなければ空。K12-1 の束も、この関数を使う。

**仕様**
- いま `is_file()` で尋ねている所は `files.has`、開いて読んでいる所は `files.get` と `files.field` にする。置き場所が答えない時の失敗のコードを、Python 3.12（Docker 版）と 3.14（Windows 版）のどちらでも変えないため（3.14 の `Path.is_file` は、どの失敗にも「ない」と答える）。
- `_verify_file(path, record)` と `_load_array(path, record)` は、パスを受け取るまま残す。呼ぶ側で、`_stored(has, find, *parts)` に通す（`files.field_has` と `files.field`、または `files.has` と `files.get`）。`_stored` は、`has` が偽なら `ValueError("region_input_file_missing")` を出し、真なら `find` が返すパスを返すだけの関数。`_verify_file` の先頭にあった有無の確認は、ここに移す。これで、画面に出る失敗のコードは変わらない。
- 書き出しに渡す輪郭と元画像のパスは、`worker/region_export_sources.py` の `bundle_file(find, output, *parts)` で引く。読めないファイルは、いまと同じく、書き出しを作る `analysis/` の関数が、自分の確かめる順番の中で報告する（読めない時は、仕事の出力先の、ファイルのない場所を渡す）。先に `files.get` で失敗させると、統計の食い違いなど、ほかの失敗と重なった時に、記録するコードが変わる。
- 旧形式の書き出し（`run_export`）は、`root.glob("*/masks.npz")` をやめ、`sorted(config["field_ids"])` の順に `files.get(result_dir, fid, "masks.npz")` で引き、`FileNotFoundError` の画像（失敗した画像には輪郭がない）だけを飛ばす。いまの並び（フォルダー名の順）と同じになる。`files.has` では尋ねない。置き場所が答えない時に、輪郭のない書き出しが成功してしまうため。
- `statistics_roots` には、`files.folder(record["result_dir"], statistics_files(result, field_ids))` を渡す。
- `mmap_mode="r"` で読む所は、返ったパスのまま使う。
- リンクと Windows のジャンクションは、K4-1 と同じくたどらない。作業プロセスでも「ない」ファイルとして扱う。

**手順** 出どころを読む小さいファイル、`figure_render.py`、`regions.py`、`main.py`、`child.py` と `supervision.py` の順に移す。

**試験**
- `tests/test_saved_files.py`（新規）：`test_every_file_an_export_copies_is_named` は、名前を渡したファイルだけを別のフォルダーに写して渡す窓口に替え、そこから作った書き出しの再計算（`replay_region_bundle`、`replay`）が成功することを確かめる。ページに分けた図を持つ統計（登録済みの公開画像 BBBC039 と、その公開の輪郭）と、旧形式の領域の比較を持つ統計（最小の配列。合成と明記）で行う。旧形式の解析と書き出しで、ファイルがない時と、置き場所が答えない時の記録も確かめる。
- `tests/test_region_worker.py`、`tests/test_region_compartment_worker.py`、`tests/test_region_cohorts.py`、`tests/test_region_export.py`、`tests/test_region_dependent_exports.py`、`tests/test_compartment_observations.py`、`tests/test_nuclear_features.py`、`tests/test_gfp_gated_statistics_api.py`、`tests/test_common_statistics_api.py`：ファイルがない時、中身が変わった時、リンクに替わっている時、置き場所が答えない時の失敗のコードと、2 つの失敗が重なった時に記録するコードを足す。
- 足した試験は、リンクの場合と、名前を渡したファイルだけを写す試験を除いて、変える前のコードでも合格する。
- `uv run pytest tests/test_saved_files.py tests/test_region_worker.py tests/test_region_compartment_worker.py tests/test_region_nuclear_worker.py tests/test_descriptive_pages_api.py tests/test_region_sensitivity.py tests/test_figure_render.py tests/test_local_layout.py tests/test_concurrent_actions.py` と `python3 scripts/dev.py check --related`。

**完了の条件** `worker/` で `safe_path` が残るのは、`main.py` の `purge_workspace` と `cleanup`（`_returned_after_purge` を含む）だけ。`supervision.py` には、結果の場所を記録する `relative_path` が 1 か所残る。K4-1 と同じ基準との比較と、ブランチでの Fiji と Windows の試験に合格する。

**戻し方** RB-1。

### K4-3 書き込み、削除と、直接の読み書きを禁じる試験

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-5 | 中 | K4-2 | 動きは変わらない |

**目的** 登録、結果の公開、削除も窓口に通し、窓口を通らない読み書きが増えないことを、試験で守る。

**いまの動き**（変える前の `44d62b5c8`）
- 画像と表の登録は、公開先のフォルダーに直接書き、失敗したら消す。染色ごとの画像（`api/regions.py` の `upload_region_field`）、OME（`api/region_ome.py` の `upload_ome`）、旧形式の画像、作り物の画像、数値の表（`api/app.py` の `upload_field`、`synthetic`、`import_table`）の 5 つ。どれも、K2-1 の後は、書き終えてから取引を開く。K2-2 の後は、COMMIT の答えが届かない時（`CommitUnanswered`）だけ、書いたファイルを残す。
- 結果の場所は `store.relative_path(output)` で記録する（`worker/supervision.py` の `execute` と、公開デモの `_executor.py` の `run_job`、`build.py` の `execute_job`）。
- 削除は、`cleanup`（`worker/main.py`）が呼ぶ `purge_workspace`（K2-1）が、2 つの取引の間で行う。
- 画像の確認の写し（`api/intake.py` の 2 か所）と、`cleanup` が見る `runs` と `workspaces` は、`safe_path` で引く。

**変えるもの**
- `api/files.py`：`Draft`、`draft`、`publish_run`、`delete_workspace` を足す。
- 上の 5 つの登録、`api/intake.py`（作業場所を `files.work` に）、`worker/supervision.py`、`worker/main.py` の `purge_workspace` と `cleanup`、公開デモの 2 か所。染色ごと、OME、旧形式の 3 つは、窓口の関数が `draft` を開き、いまの処理をそのまま移した `save_region_field`、`save_ome`、`save_field` に渡す（失敗の読み替えの外で開き、消せない時の答えを変えないため）。W13-1 が、初めの 2 つを 1 つにまとめる。
- `tests/conftest.py`：見張りが、書き込みの取引の中の `Draft.publish()` と `Draft.keep()` も挙げる。確定の前に `keep()` を呼ぶと、確定に失敗した時に、行のないファイルが残るため。
- 新規 `tests/test_file_access.py`。

**仕様**

```python
class Draft:
    folder: Path                          # 書いてよいフォルダー
    def publish(self) -> dict | None: ... # DB の取引の前に 1 回。local は何もせず None
    def keep(self) -> None: ...           # DB への記録が終わった後に呼ぶ

@contextmanager
def draft(self, wid: str, kind: Literal["fields", "tables"], item: str,
          received: Mapping[str, str] | None = None) -> Iterator[Draft]: ...   # received は cloud だけ（K5-2）
def publish_run(self, job: Mapping, output: Path) -> str: ...
def delete_workspace(self, wid: str, runs: Sequence[str], legacy: Sequence[str] = ()) -> int: ...
```

- `local` の `draft`：`workspaces/<解析>/<kind>/<番号>` を作り、最初からそこに書く。`keep()` を呼ばずに抜けたら、フォルダーごと消す。別の場所に書いてから名前を替える方法は使わない（Windows では、開いているファイルがあると失敗する）。
  - `CommitUnanswered` で抜けた時だけは、`keep()` を呼ばなくても残す（[契約 §3.1](contracts.md#31-つなぎ方)）。登録する側は、この例外をほかの失敗に替えずに通すだけでよい。
    依頼が打ち切られるなど、後の失敗がこの例外に代わった時も残す（`__context__` をたどる）。
  - 抜ける時にフォルダーがもうなければ（送っている間に、解析が消された時）、何が失敗していても、答えは 404 `workspace_not_found`。
- 登録の順番は、(1) `draft` に書く、(2) 中身を確かめる、(3) `publish()`、(4) 取引で行を足す、(5) `keep()`。同じ画像の送り直しで既存の行を返す時は、`publish()` も `keep()` も呼ばない。取引の中の 2 回目の確認で見つかった時だけは、`publish()` の後なので、`keep()` を呼ばずに抜ける。行に入れる `storage` は、`publish()` の返した値（`local` では空）。列は K5-1 が足すので、それまでは使わない。
- 1 つの取引で 2 つ以上の行を足す時は、`contextlib.ExitStack` で `draft` を並べて開く（作り物の画像の 6 枚）。取引が後になる時は、`pop_all()` で開いたまま持っておける。その時は、`with held:` の中で取引を行う。`held.close()` では、取引の失敗が `draft` に伝わらず、`CommitUnanswered` でも消えてしまう。
- `publish_run` は、`local` では `store.relative_path(output)` を返すだけ。
- `delete_workspace` は、`workspaces/<解析>`、`runs/<試行>`、旧形式の場所（`artifacts` か `results` の下にある `result_dir` だけ）を消し、消したフォルダーの数を返す。ないものは飛ばす。`purge_workspace` は、1 つ目の取引で読んだ番号を渡し、2 つの取引の間でこれを呼ぶ。`cloud` の側は K5-2、呼ぶ所は K16-1。
  - 番号が、空か、1 つのフォルダーの名前でない時は `ValueError("invalid_storage_path")`（`draft` も同じ）。空の番号で、全部の解析を消さないため。
  - 置き場所が答えない時は、「ない」と数えずに、その失敗を出す。行だけを消すと、ファイルを探せなくなるため（Python 3.14 の `Path.exists` は、この時も偽を返すので使わない）。
- `tests/test_file_access.py`：`api/` と `worker/` のすべてのファイルの構文木から、`safe_path` と `relative_path` と、データの置き場所そのもの（`store.root` と `settings.data_dir`）を使う所を探す。名前をつなぐ式だけを探すと、変数に入れてからつなぐ書き方を見落とすので、使う所を全部挙げる。
  - `safe_path` と `relative_path` を使ってよいのは `api/files.py` と `api/db.py` だけ。置き場所そのものを使ってよいのは、この 2 つと `api/config.py`、K4-1 に挙げた PC 版だけのモジュールのうち、いま使っている 5 つ（`local.py`、`local_storage.py`、`app_update.py`、`desktop.py`、`cloud_account.py`）。使わなくなったら、一覧から外す。
  - 子プロセスに設定を渡す文（`configuration["data_dir"] = str(settings.data_dir)`）と、子プロセスがそれを受け取る文だけは、どこにあってもよい。設定の辞書からほかの所で `data_dir` を取り出すと、挙げる。
  - ほかで見つけたら、ファイルと行を示して失敗する。`cloud` の窓口（`api/cloud/files.py`、K5-1）は、作る時に一覧へ足す。

**手順** `api/files.py` に 3 つの関数を足す。表、チャンネル別、OME、旧形式、合成の登録の順に移す。`publish_run`、`purge_workspace` を移す。最後に `tests/test_file_access.py` を足す。

**試験**
- `tests/test_files.py`
  - `draft`：`test_a_draft_without_keep_leaves_nothing`、`test_a_kept_draft_stays`、`test_a_draft_stays_when_nobody_knows_whether_its_row_was_saved`、`test_a_draft_takes_no_place_that_is_taken`、`test_only_a_folder_of_its_own_is_made_or_deleted`。
  - 削除：`test_delete_workspace_can_be_repeated`、`test_only_results_folders_of_the_old_layout_are_deleted`、`test_a_folder_on_a_drive_that_does_not_answer_is_not_called_deleted`。
  - 5 つの登録：`test_a_registration_publishes_whole_files_before_its_row_and_keeps_them_after`（`publish()` の呼び忘れは、`local` の動きには出ないので、ここで見つける）、`test_what_is_sent_into_a_workspace_that_is_deleted_meanwhile_is_told_so`。
- `tests/test_file_access.py`：`test_only_the_window_builds_stored_paths` と、短いコードの文字列で検査そのものが見つけることを確かめる `test_the_check_finds_a_direct_use`。
- `tests/test_store_connections.py`：取引の中の `store.files.draft`、`publish_run`、`delete_workspace`、`Draft.publish`、`Draft.keep` を、わざと呼ぶ試験を足す。
- `tests/test_local_layout.py` が、記録したまま合格する。`uv run pytest tests/test_files.py tests/test_file_access.py tests/test_local_layout.py tests/test_region_api.py tests/test_lifecycle.py`。

**完了の条件** 直接の読み書きがあると CI が失敗する。K4-1 と同じ基準との比較と、ブランチでの Fiji と Windows の試験に合格する。

**戻し方** RB-1。

### K5-1 オブジェクトの窓口と圧縮の形

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-7 | 中 | K4-3、K7 | なし |

**目的** `cloud` の時だけ、保存したファイルを S3 互換の保管先から読む窓口を作る。圧縮は、戻すと 1 バイトも違わない形にする。書く側は K5-2 が足す。

**いまの動き** 保存先は手元のフォルダーだけ。登録した TIFF では、元画像と、そこから作った配列（`channel-<id>.npy`、`labels.npy`）の両方を残す。取り込み（R2）では、選ばれたファイルのほかに、測る面（`channel-<id>.npy`、Z を重ねた画像では輪郭を探す面 `outline-<id>.npy` も）と、測る面を 1 つにまとめた `ome.tif` を残す。結果のファイルの大きさとハッシュ値は、DB に記録していない。

**変えるもの**
- `pyproject.toml` と `uv.lock`：任意の依存 `cloud`（K2-2）に `boto3` を足す。
- 新規 `api/cloud/objects.py`、`api/cloud/compression.py`、`api/cloud/files.py`、`api/cloud/cache.py`、`api/stored_arrays.py`。
- 変更 `api/cloud/app.py` の `install`（K7）：`connect_files(store, settings)`（`api/cloud/files.py`）を呼び、`store.files` を `CloudFiles` に替える。保管先につながらない時は 503 `busy_try_again`、記録と違うファイルには 500 `stored_file_damaged`、元画像は記録のとおりなのに同じ配列を作れない時は 500 `image_reader_changed` を返す。
- 変更 `api/config.py`：[契約 §2.1](contracts.md#21-api解析の台夜間の処理) の `CYTELLECT_OBJECT_*` と `CYTELLECT_FILE_CACHE_BYTES`。住所、バケット、2 つの鍵は必須（`CLOUD_REQUIRED`）。
- `cytellect cloud check`（W20-1）には、保管先の確認 `check_storage(settings)`（`api/cloud/objects.py`。`incoming/` に 1 つ書き、読み、消す）を渡す。命令は W20-1 が作る。
- 新規の移行 `0018_field_storage`（取り込みの表があれば、その 2 つにも `storage` を足す。もうあれば足さない）と `api/db.py`：`fields.storage`、`numerical_tables.storage`、`job_attempts.outputs`、`job_attempts.worker`（どれも JSON、値がなくてもよい）。取り込みの表がある DB では、`replaced_fields.storage` と `imports.storage` も。
- 変更 `api/files.py`：`free() -> int | None`（書ける残り。取り込みが、受け取る前に空きを確かめる）、`preview`（描いた縮小画像を、画像の横に控える。`api/regions.py` から移した）、`taking`（PC 版では何もしない）と、`StoredFileDamaged`、`ReaderChanged`。
- 変更 `api/regions.py`：縮小画像は `preview` で、結果の輪郭は `taking` の中で作る。
- 変更 `api/app.py` の `list_tables`：いまの 5 つの列（`id`、`workspace_id`、`metadata`、`row_count`、`created`）だけを返す。画像の側は、K2-2 の `field_snapshot(row)` と画面に返す列の一覧が、足した列を外す。
- 新規 `tests/fake_s3.py`、`tests/web_service.py`、`tests/test_cloud_compression.py`、`tests/test_cloud_objects.py`、`tests/test_cloud_cache.py`、`tests/test_cloud_files.py`、`tests/test_stored_arrays.py`。

**仕様**

名前、何を残すか、記録の形は[契約 §5.1](contracts.md#51-名前)、圧縮の形は[契約 §5.2](contracts.md#52-圧縮の形式cyz)。

- 名前を作る関数は `api/cloud/objects.py` の `incoming_key`、`field_key`、`import_key`、`table_key`、`run_key`、`workspace_prefix`、`deletion_key` だけ。番号が UUID の形でない時と、契約の一覧にない名前は `ValueError("object_name_invalid")`。`belongs(key, 研究室, 解析)` は、その解析の下の名前か、その研究室の `incoming/` の名前かを答える。

```python
class Objects:                                            # boto3 は作る時に 1 回だけ読み込む（約 1 秒かかる）
    def put(self, key, data: bytes | Path, *, content_type="application/octet-stream", disposition=None) -> None: ...
    def get(self, key) -> bytes: ...                      # ない時は FileNotFoundError
    def stream(self, key) -> Generator[bytes]: ...        # 1 MiB ずつ
    def size(self, key) -> int | None: ...
    def delete(self, keys) -> list[str]: ...              # 消せなかった名前を返す
    def list(self, prefix) -> Iterator[tuple[str, int, float]]: ...   # 名前、大きさ、書いた時刻
    def url(self, method: Literal["GET", "PUT", "HEAD"], key, *, headers=None) -> str: ...   # 900 秒で切れる
```

- `put` と PUT の住所は `If-None-Match: *` を付ける。保管先が 412 か、409 `ObjectLockedByBucketPolicy`（[契約 §5.1](contracts.md#51-名前)）を返したら `ObjectExists`。429 `TooManyRequests` が続いたら、1 秒おいて、もう 1 回だけ送る。`Path` を渡すと、読みながら送る。署名は v4、つなぐまで 5 秒、読むまで 30 秒、やり直しは `standard` で合計 3 回、つないだまま残す接続は 40 本（1 つの台が同時に受ける依頼の数）。住所の形と検査値の設定は[契約 §5.3](contracts.md#53-一時的な住所)。
- 保管先につながらない時と、ほかの断りは `StorageError`（`OSError` の子）。文は、保管先のコードか失敗の種類だけにし、住所を入れない。中身の途中で切れた時と、途中で TLS の誤りが出た時は、その子の `AnswerBroken`。住所とバケットは、設定の `repr` にも、部品が書く警告の記録にも出さない。
- `pack(source, target) -> {"codec", "sha256", "bytes", "stored_bytes"}`：ファイルからファイルへ、4 MiB ずつ圧縮する。圧縮した区切りをその場で戻して元と比べ、違えば `ValueError("compression_failed")`。`restore(pieces, record, target)`：保管先から届く順に戻しながら書き、大きさか SHA-256 が記録と違えば `StoredFileDamaged`（`api/files.py`。`ValueError("stored_file_damaged")` の子）。どちらも、数 GB のファイルでも、メモリーに載せるのは 1 つの区切りの分だけで、失敗したら `target` を残さない。
- `CloudFiles.get`、`has`、`record`、`folder`：`result_dir` は `labs/<研究室>/<解析>/runs/<試行>` の形だけを受け付け（ほかは `ValueError("invalid_storage_path")`）、`job_attempts.outputs` を引く。`field`、`field_has`、`table` は `storage` を引く。名前がなければ `FileNotFoundError`。`has`、`field_has`、`record` は、保管先に聞かずに DB だけで答える。
- `result_dir` か `key` が、`workspaces.lab_id` と違う研究室か、別の解析を指す時は、保管先に聞かずに `StoredFileDamaged("lab_mismatch")` で止め、その前に `on_lab_mismatch(解析, 研究室)` を呼ぶ。W22 が、ここで `event = "lab_mismatch"` を記録する。
- 取得：大きさか SHA-256 が違う時と、途中で切れた時は、1 回だけ取り直す。保管先にない時は、行を読み直して、もう 1 回だけ取る（K5-3 が置き場所を差し替えた直後のことがある）。同じファイルを取りに行ったほかの依頼から「ない」と聞いた時も、同じ。
- 手元の控え（`api/cloud/cache.py`）は `<data_dir>/cache/` の下に、PC 版と同じ相対の名前で置く。Cloud Run では、手元のファイルもメモリーを使う。依頼ごとに違う `.partial` に書いてから名前を替える（1 つのフォルダーを 2 つのプロセスが使っても、1 つのファイルに 2 つが書かないように）。更新の時刻はいつも同じにする（縮小画像の控えが、画像の更新の時刻を鍵に使うため）。同じファイルを同時に求められたら、1 回だけ取りに行く。
- 上限は 2 つ。どちらも、何がどれだけ同時に求められても守る。
  - 控えのファイルの合計：取っている途中のものも数えて `CYTELLECT_FILE_CACHE_BYTES` まで。
  - 同時に使うメモリー（`AT_ONCE`）：ファイルを取って戻す、配列を作り直す、縮小画像を描く、輪郭を求めるのに使う分を、合わせて 256 MiB まで。使う量は、種類ごとの式で見積もる（`compression.unpacking`、`stored_arrays.rebuilding`、`regions.drawing`）。式が、実際に使う量より小さくないことを、試験が測って確かめる。輪郭は、長さで量が変わり、前もって分からないので、1 つずつ行う。
- 入らない依頼は、来た順に待つ。小さいものは、大きいものを追い越さない。1 つで上限を超えるものは、ほかが終わってから、それだけで扱う。120 秒のあいだ、誰も進まず、誰も終わらなければ、503 `busy_try_again`。
- ファイルを持ったまま次のファイルを求める依頼（輪郭の内訳の表など）は、何も持たない依頼より先に通す。全員が、ほかの依頼の持つファイルを待って止まった時は、1 つの依頼だけを、終わるまで、1 つ目の上限を超えて進める（超えるのは、その依頼が要るファイルの分だけ）。
- 渡したパスか、そこから作ったパスか、それを通して読む配列（`mmap_mode`）を誰かが持っている間、ファイルは消さない。使い終わったものを、使った時刻の古い順に消し、空になったフォルダーも消す。
- 大きい配列のメモリーは、使い終わったらすぐ計算機へ返す（`give_memory_back`。C の部品の `M_MMAP_THRESHOLD`）。スレッドごとに持ち続けると、数えた量と合わなくなるため。
- `work` は、`workspaces/` の下を受け付けない（`NotImplementedError`）。描いた縮小画像は `preview` が控えに置き、同じ上限に数える。すぐに置く場所がなければ、控えずに返す。
- 作り直し：`storage` にない `channel-<id>.npy` と `labels.npy` は、`api/stored_arrays.py` の `rebuild_arrays(info, original, source, targets, reader)` で元画像から作る。1 つの元画像からできる配列は、まとめて作る（OME-TIFF は全部の色を 1 度に読み、画面はどの色も求めるため）。`reader` は、元画像の項目に記録した読み取りの番号（[契約 §5.1](contracts.md#51-名前)）。何を残し、何を作り直すかは、同じファイルの `kept_files(info)`、`original_of(info, name)`、`arrays_of(info, original)` が決める。チャンネルは `image_info.channels` の並び順で `ch<番号>.tif` か `ome.tif` の面に対応し、読み取りは登録と同じ `read_region_channel`、`read_region_ome_channels`、`read_label_tiff`、書き方は `np.save(..., allow_pickle=False)`。`image_info` に記録したハッシュ値と違う時、読み取りが断る時、番号の指す読み取りがない時は `ReaderChanged`（元画像のハッシュ値は、取った時に確かめてある）。
- 取り込みの面は作り直さない。読み取りの部品の版で値が変わりうること、`outline-<id>.npy` がどの TIFF にもないこと、`ome.tif` には全部の色が入り、1 色を見るだけでも全部を取ることになる（色の数にも大きさにも上限がない）ことによる。
- 書き込みの取引の中（`store.writing()` が真）で `CloudFiles` を呼んだら `RuntimeError("stored_file_inside_transaction")`。
- `send`、`draft`、`publish_run`、`delete_workspace` は、K5-2 が作るまで `NotImplementedError`。コンテナと一緒に消える場所に、黙って書かないため。
- `tests/fake_s3.py` は標準ライブラリだけで書く。PUT、GET、HEAD、一覧（続きの印）、削除（1 件と複数）、`If-None-Match`、署名 v4（ヘッダーと住所の両方）、期限、削除の防止、指定した回数だけ返す 503、途中で切れる応答、書けた後に失われる応答、権利のない操作への 403 を備える。断り方は R2 に合わせる（消すことも書くことも、削除の防止を先に確かめて 409。同じ名前への 1 秒以内の書き込みは 429）。待ち受けの数（`request_queue_size`）は 128 にする（既定の 5 では、同時の 8 本が 1 秒待たされる）。`tests/web_service.py` の `moved(…)` は、PC 版の解析を、保管先に置いた Web サービスの形に写す。

**手順** 圧縮、名前と `Objects`、移行、作り直し、`CloudFiles`、`connect_files` の順に作る。

**試験**（CI。`uv run --extra cloud pytest tests/test_cloud_compression.py tests/test_cloud_objects.py tests/test_cloud_cache.py tests/test_cloud_files.py tests/test_stored_arrays.py`）
- `test_cloud_compression.py`：登録済みの公開画像と、いろいろな型の配列が 1 バイトも違わずに戻る。変わった 1 バイトを見つける（`test_a_changed_byte_is_found`）。大きいファイルがメモリーに載らない。書いた形が契約のとおりで、始めの版が書いたものを読める。
- `test_cloud_objects.py`：`test_a_second_write_is_refused`、`test_a_name_with_an_empty_number_is_refused`、`test_a_link_opens_only_its_own_object`（別の名前、別の操作、署名なし、901 秒後が 403。TN-03）、`test_an_object_is_written_read_and_deleted`。
- `test_cloud_cache.py`：20 枚の 4 色を同時に求めて、2 つの上限が一度も破られず、元画像を 1 回ずつだけ取ること。大きいものの順番、待った後の断り、ファイルを持ったまま待つ依頼、消す順、失敗の後に何も残らないこと。
- `test_cloud_files.py`：同じ試験の組を、手元のフォルダーと `fake_s3` の両方で動かす。取り直し、差し替えの直後の読み直し、取引の中の呼び出し、同時の 8 本の読み取り、別の研究室の `key`。`create_app` が保管先の画像から出す縮小画像が、PC 版と 1 バイトも違わない。12 枚の全部の色を同時に求めても、上限が破られず、すべて出る。
- `test_stored_arrays.py`：登録済みの公開画像（8 ビット、16 ビット、RGB、OME の 1 面から 3 面、2 ファイル、輪郭付き）で、作り直した配列が登録の時と 1 バイトも違わない。読み取りの番号ごとに、9 種類のファイルの配列のハッシュ値を固定する。`np.save` の見出しが変わらないことを、3 行 5 列の 0 の配列で確かめる。落ちた時にすることは[契約 §5.1](contracts.md#51-名前)。
- 本物の保管先では、`CYTELLECT_TEST_OBJECTS=real` を付けた時だけ、検証環境の `incoming/` の下で `test_cloud_objects.py` を動かす。手で行い、オーナーの許可が要る。

**完了の条件** 手元のフォルダーと `fake_s3` で同じ試験に合格し、`local` の起動で `api/cloud/` と `boto3` が読み込まれない。検証環境ができたら（W20）、本物でも合格した記録を PR に残す。

**戻し方** RB-2。まだどこからも使わないので、PR を戻すだけでよい。

### K5-2 残すファイルと公開

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-7 | 中 | K5-1 | なし |

**目的** 後で読むファイルだけを残し、途中で止まっても、中途半端な結果が見えないようにする。

**いまの動き** 作業のフォルダー（`runs/<試行>/output`）を、そのまま結果にする（`worker/supervision.py` の `execute`）。2048 × 2048 画素、3 チャンネルの公開画像では、1 枚あたり、元画像 25 MB、配列 25 MB、解析の結果 74 MB になる。

**変えるもの**
- 新規 `api/cloud/outputs.py`、`api/cloud/links.py`（新しい窓口）。変更 `api/cloud/files.py`（`draft`、`publish_run`、`delete_workspace`、`send`、`link`、`expired`）、`api/cloud/cache.py`（`take`、`forget`）、`api/files.py`（`expired`、`STORAGE_FAULTS`）、`api/app.py` の `job_file`、`api/figure_render.py`、`api/regions.py`（RGB の元画像も、`taking` の中で描く）、`api/nucleus_tables.py`（核の表も、`taking` の中で作る）、`api/views.py`（`FileLink`）、`web/lib/api.ts`（`.zip` の保存と、断られた理由。文は W09-2 が書いた）、`docs/security.md`（書き出しの期限）。
- 画像と表を登録する 3 か所（`api/regions.py`、`api/region_ome.py`、`api/app.py`）は、`draft.publish()` が返した `storage` を、行に入れる（`local` では `null`）。
- 新規 `tests/test_cloud_outputs.py`、`tests/test_cloud_publish.py`。変更 `tests/conftest.py`、`tests/web_service.py`（結果を保管先に置いた Web サービス `Service`）、`tests/test_files.py`。

**仕様**

残すファイル（[契約 §6.6](contracts.md#66-残すファイル)を、名前の形まで決めたもの。コードでは `outputs.KINDS`）。

| 仕事 | 残す | 残さない |
|---|---|---|
| `analysis` | `measurements.json`、`provenance.json`、画像ごとの `labels.npy`、`compartment-summary.json`、`background-<染色>.npy`、`engine/` の `cellpose-raw-labels.npy`、`cellpose-anchor-labels.npy`、`cellpose-signal-support-labels.npy`、`cellpose-receipt.json`。旧形式は画像ごとの `masks.npz` | 画像ごとの `engine/` の、ほかのすべて |
| `statistics`、`figure-render` | 直下にある、英小文字、数字、ハイフンの名前で、拡張子が `csv`、`svg`、`pdf`、`png`、`md`、`json`、`npz` のもの。`figure.zip`。旧形式の `alternatives/<番号>/` の `revision.json`、`measurements.json`、`provenance.json`、`masks/<画像>/labels.npz` | — |
| `table-statistics` | 上と同じものと、`analysis.zip` | `bundle/` の下（`analysis.zip` に入っている） |
| `export` | `result.json`、`methods.md`、`analysis.zip` | 同上 |
| `publication-package` | `result.json`、`publication.zip`、`publication-archive.json` | `figure-result.json`、`manifest.json`、`README.md`、`replay-figure.py`（`publication.zip` に入っている） |

- 取り込みの仕事（`import`）は、表にない。結果のフォルダーを残さず、画像を作るため。画像の残すファイルは `stored_arrays.kept_files` が決める（元画像、測る面、輪郭を探す面、`ome.tif`）。
- どちらの列にもない名前、知らない種類の仕事、リンクは、`output_not_allowed` で仕事を失敗にする。新しい種類のファイルを、黙って落とさないため。足す人は、どちらの列かをここで決める。PC 版の試験も、試験が作ったすべての結果をこの一覧と比べる（`tests/conftest.py`）ので、足した PR で気づく。
- `allowed(kind, stage, path) -> bool` は API が、`kept_files(kind, stage, output) -> list[str]` は台が使う。`kept_files` は、結果が名前を挙げるファイル（`result.json` の `files`、`figure.source_files`、`figure.files`、`figure.formats`、統計の表、`provenance.json` の検出の記録）が 1 つでも足りなければ `output_missing`。どの結果にも要るもの（解析では `measurements.json` と `provenance.json`、ほかは `result.json`、ZIP を作る仕事ではその ZIP）も同じ。
- `packed_files(kind, stage, output, folder)`：`kept_files` を 1 つずつ `pack` し、送るファイルと記録を返す。`.zip` は、そのまま送る。
- `declare(conn, store, job, attempt, files) -> dict`：ファイルごとにオブジェクトの名前を決め、`job_attempts.outputs` に入れて返す。名前の順に 0 から番号を付ける。同じ一覧でもう一度呼んだら同じものを返し、違う一覧なら `ValueError("outputs_changed")`。残す一覧にない名前、重なった名前、40,000 件を超えるもの、`.zip` を除く `stored_bytes`（圧縮した後の大きさ）の合計が 512 MiB を超えるもの、1 つが 4 GiB を超える `.zip` は `output_not_allowed`、要るファイルのない一覧は `output_missing`。解析が消されていれば 404 `workspace_not_found`。
- `missing(objects, outputs) -> list[str]`：保管先の一覧を引き（1,000 件ごとに 1 回）、足りないものと大きさの違うものを返す。
- `CloudFiles.publish_run(job, output)`：`packed_files`、`declare`（1 つ目の取引）、PUT（8 本ずつ。`ObjectExists` は、大きさが同じなら終わったものとする）、`missing`、の順に行い、`labs/<研究室>/<解析>/runs/<試行>` を返す。DB に結果を記録するのは、その後の `Store.finish(…, outcome=…)`（K2-1）の 1 つの取引だけ。台が行う時（K12-2）も、同じ関数を同じ順で使う。API がこれを使うのは、東京で計算する小さい結果（K13、K22）だけ。`output` は消さない。作ったところが、`finish` の後に消す（K13-2、K22）。

| 止まった時 | 保管先に残るもの | 画面に見えるもの |
|---|---|---|
| `declare` の前後、PUT の途中、`missing` の後 | どこからも参照しないオブジェクト。K16-2 の掃除が 14 日後に消す | 実行中のまま。期限が来ると、新しい試行の番号でやり直す |
| `finish` の後、応答の前 | すべて | 終わった結果。`finish` をもう一度呼んでも変わらない |

- `CloudFiles.draft(wid, kind, item, received=None)`：作業場所にフォルダーを作る。
  - 画像（`fields`）：`received` は `{"ch0.tif": "<incoming/ の key>"}`。`publish()` は、保管先に何も書かず、`codec` が `none` の `storage` を返す。`received` の名前がフォルダーの元画像と違うか、その研究室の `key` でなければ `ValueError("received_files_mismatch")`。元画像は、送られた場所にそのまま置く。東京から外への通信には料金がかかるので、東京で圧縮して書き戻さない。圧縮は K5-3 が Modal で行う。元画像の項目に、いまの読み取りの番号 `reader`（`stored_arrays.READER`）を入れる（[契約 §5.1](contracts.md#51-名前)）。`received` がない時（画像を本文で受け取る窓口。W13-3 まで）は、元画像を `incoming/<研究室>/<画像>/<名前>` に送ってから返す。
  - 表（`tables`）：2 つのファイル（合わせて 10 MB ほどまで）を `pack` して置き、`storage` を返す。
  - 書いたファイルは、`keep()` の後に、控えに空きがあれば移す（すぐ後の縮小画像で、取り直さないため）。
  - 抜ける時に、保管先のものを消さない。`incoming/` のものも、`labs/` のもの（14 日の削除の防止がある）も、どの行も指さなければ、K16-2 の掃除が消す。そのため、行が残ったか分からない時（`CommitUnanswered`。依頼が打ち切られて、別の失敗に代わった時も）にも、行の指すファイルはなくならない。
  - 登録の間に解析が消されたかは、フォルダーの有無では分からない（ほかの台が消しても、手元のフォルダーは残る）。失敗して抜ける時に `workspaces` の行を読み、行がないか、`store.workspace_is_live` が偽なら、404 `workspace_not_found` に替える。`CancelledError` は替えない。
  - `tests/test_files.py` の `test_a_draft_stays_when_nobody_knows_whether_its_row_was_saved` と `test_what_fails_because_the_workspace_was_deleted_says_so`（K4-3）を、両方の窓口で動かす。開いたまま持つ `draft` は、`with held:` の中で取引する（K4-3）。
- `CloudFiles.delete_workspace(wid, runs)`：`labs/<研究室>/<解析>/` の下のすべてと、その解析の行の `storage` が指す、この外の `key`（圧縮の前の `incoming/`）を消し、消した数を返す。`storage` の列を持つ表は、すべて見る（取り込みの `replaced_fields` と `imports` も入る）。手元の控えの分も消す。消せなかった名前があれば `ValueError("objects_left")`（`purges.state` は `objects` のまま残り、次の夜に続ける）。行を消す前に呼ぶ（K16-1）。
- 書き出し、論文用のまとめ、まとめてのダウンロードは 14 日で期限切れにする（`EXPORT_KINDS`、`EXPORT_DAYS = 14`。試行の `created` から数える）。1 回の書き出しと論文用のまとめで、元画像を含めると 1 枚あたり 19 MB 増え、残し続けると 20 MB の基準を超えるため。期限が過ぎたかは、窓口 `store.files.expired(result_dir)` が答える（`local` ではいつも偽）。過ぎたら、`GET /v1/jobs/{jid}/result`、`job_file` と下の窓口は 410 `export_expired`、`POST /v1/jobs/{jid}/publication-package` は 409 `publication_source_unavailable` を返す。PC 版では期限を付けない。オブジェクトは、`expire_exports(store, objects, now)` が、15 日を過ぎた試行の分を消し、`outputs` を空にする（夜間に K19-1 が呼ぶ。それまでは、誰も呼ばないので、解析を消すまで残る）。画面の文：「書き出したファイルの保存期間（14 日）が過ぎました。もう一度書き出してください。」
- `GET /v1/jobs/{jid}/files/{name}/link`（`cloud` だけ、`.zip` だけ）：いまの `job_file` と同じ確認の後に、`{"url", "expires"}` を返す。住所は 15 分で切れる GET。画面は、`.zip` の保存の時だけこれを呼び、返った住所を開く。保存した時の名前は、送る時に付けた `Cytellect-<ファイルの名前>`（`outputs.object_headers`。研究室や解析の名前は入れない）。元画像を含む ZIP が、API のメモリーと、東京から外への通信に載らないようにするため。`local` と公開デモは、いまの窓口のまま。
- 保管先につながらない時に、「結果がない」「結果が正しくない」「画像が読めない」と答えない。読み取りの失敗をまとめて別の答えに替える所は、その前で `STORAGE_FAULTS`（`StorageError`、`StoredFileDamaged`、`ReaderChanged`）を通す。答えは、503 `busy_try_again` と、500 の 2 つ（K5-1）。行にあるのに保管先にないファイルは、行を読み直してもう一度探し、それでもなければ `StoredFileDamaged` にする（解析が消されている時だけは「ない」）。当てはまるのは、`api/region_partitions.py`、`api/region_cohorts.py`、`api/common_statistics.py`、`api/descriptive.py`、`api/app.py`（`job_file`、欠けた区画の一覧、もう 1 つの版との比較）、`api/discussions.py` の `discussion_history`（飛ばすと、前の前の考察を「前の考察」と見せる）と、画像の登録の 2 か所（`api/regions.py`、`api/region_ome.py`）。W13-1 の `register_field` も同じにする。解析の部品も通す：1 枚の失敗や、画像のない図として残さず、仕事を終わらせる（`worker/child.py` の `error_code`。`storage_unavailable` は待ち行列へ戻り、`stored_file_damaged` と `image_reader_changed` は失敗）。
- 取り込み（R2）を `cloud` につなぐ時：選ばれたファイルは、ブラウザーが `incoming/<研究室>/<取り込み>/<番号>` へ直接送り（W13 と同じ一時的な住所）、置き場所を `imports.storage` に入れる。PC 版の置き場所 `work("workspaces", <解析>, "imports", …)` は使わない。`cloud` のそこは手元の控えで、使わないものから消えるので、`CloudFiles.work` が断る。測る面、輪郭を探す面、`ome.tif` は解析の台が作り、ほかの結果と同じ `declare`、PUT、`finish` で、`field_key` の名前に置く。つなぐまでは、取り込みを始める窓口を `cloud` の API から外しておく（`REMOVED_ROUTES`。K7）。取り込みがなければ、ほかの窓口は 404 を返し、何も書かない。取り込んだ画像を読む側（解析、表示、書き出し、削除）は、もう動く（`tests/test_cloud_imported.py`）。空きの確認（`free()`）は、`cloud` では行わない。
- `send`：ほかのファイルは、手元の控えから `FileResponse` で返す。30 MiB を超えるファイルは、長さのヘッダーを付けずに流す（Cloud Run は、長さを付けた応答を 32 MiB までしか返せない）。`.zip` は 404 `artifact_not_found`。`record` は `job_attempts.outputs` の値を返し、取得しない。

**手順** `outputs.py`、`publish_run`、`draft`、`delete_workspace`、`job_file` と `link`、画面の順に作る。

**試験**（CI）
- `tests/test_cloud_publish.py::test_stopping_at_each_point_shows_no_partial_result`（OS-04）：`declare` の前後、PUT の 1 件目と最後、`missing` の後、`finish` の直前と直後の 7 か所で例外を起こす。どこで止めても、画面の窓口に途中の結果が出ない。新しい試行で最後まで終わる。前の試行のオブジェクトは、掃除の候補として挙がる。
- 同じファイルの `test_every_kind_of_job_gives_the_result_of_a_pc_from_what_the_storage_keeps`：登録、解析、輪郭の修正、比べる解析、統計、図、書き出し、論文用のまとめを、残すファイルだけを保管先に置いて続け、画面への答えとファイルが PC 版と 1 バイトも違わない（時刻と番号の入る所を除く）。
- `tests/test_cloud_outputs.py`：表のとおりに残すこと、`result.json` の指すファイルが足りない時の失敗、2 回の `declare`、上限、期限切れ、画像の `publish()` が保管先に何も書かないこと、`delete_workspace` が `incoming/` の `key` も消すこと。`link` は、別の研究室には 404 を返す（W06-2 が先に入っていれば、`tests/route_access_cases.py` にも 1 行足す）。
- `tests/test_file_access.py::test_a_fault_of_the_storage_is_not_told_as_something_else`：API と解析の部品のコードを読み、保存したファイルを読む所で、`STORAGE_FAULTS` を通す前にほかの失敗へまとめる所があれば失敗する。よい所は、理由とともに一覧に書く。

**完了の条件** OS-04 に合格し、表にないファイルが保管先に 1 つもない。

**戻し方** RB-2。段階 1 の間は、前の版のコードに戻し、手元の元の画像から登録し直す。

### K5-3 元画像を Modal で圧縮する

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-7 | 中 | K12-3、K23、W13-3 | なし |

**目的** 元画像を、東京から外へ送らずに小さくする。Modal の台から保管先への通信には毎月の無料の範囲があり、東京からの通信には始めから料金がかかる。

**いまの動き** W13 は、送られた元画像を `incoming/` に置いたまま登録する（`codec` は `none`）。解析も表示も、この形で読める。

**変えるもの** 新規 `api/cloud/originals.py`、`worker/cloud/originals.py`、`tests/test_cloud_originals.py`、`tests/test_cloud_storage_size.py`。変更 `worker/child.py`（`bundle` がある時だけの種類）、`api/cloud/bundle.py`、`api/cloud/outputs.py`、`api/cloud/worker_routes.py`、`api/cloud/maintenance.py`、`api/cloud/job_queue.py`、`api/db.py` の `direct_jobs_waiting`、`api/app.py`（仕事の一覧）。

**仕様**
1. 仕事：`kind = "originals-compress"`、`revision_id` は解析の番号、`payload = {"keys": {"<画像>": {"ch0.tif": "<incoming/ の key>"}}}`。1 件は、1 つの解析の画像 20 枚まで、元画像の `bytes` の合計で 400 MiB まで（1 枚で超える画像は、1 枚で 1 件にする）。`run_seconds` は 540。
2. 作る：`tick` が、`dispatch` の前の取引で `enqueue_originals(conn, now) -> int` を呼ぶ。仕事は `db.add_job` で作る（K6-1）。`codec` が `none` の画像があり、消されておらず、この種類の待ちと実行中の仕事がない解析ごとに 1 件、画像の並び順に作る。`service_flags` の `read_only` か `workers_on_cloudrun`（K21）が真の間と、`originals_compress` が偽の間は作らない。前の 24 時間に、同じ解析でこの種類が失敗していたら、1 枚ずつの仕事にする。24 時間に 3 回失敗した画像は飛ばし、次の画像へ進む（失敗は `event = "job_failed"` で分かる）。`tick` の答えに `"originals"`（作った数）を足す。
3. 順番：`claim` は、待っているほかの仕事を渡し終えた後にだけ渡す。解析を止めるスイッチ（`accept_analysis`）では止めない。待つ仕事の上限（`direct_jobs_waiting`）、研究室の同時の数（W07）、待ちの通知（K20-2）には数えない。画面の仕事の窓口（`GET /v1/workspaces/{wid}/jobs` と、`/v1/jobs/{jid}` の下）からは見えず、番号で呼ばれても 404 を返す。
4. 束（K12-1）：`payload.keys` の画像の `fields` の行と元画像だけ。`BundleStore` は、開く時に配列を作り直して記録したハッシュ値と比べるので、圧縮の前に、元画像から配列が戻ることも確かめられる。
5. 台：`worker/cloud/originals.py` は、確かめた元画像を `<画像>/<名前>` に写すだけ。圧縮は、ほかの結果と同じ `pack`（K5-1）が行う。元画像の圧縮が、なし、LZW、Deflate、PackBits、LZMA、Zstandard のどれでもない時（JPEG など、読み取りの部品の版で画素が変わりうるもの）だけ、作り直した `channel-<id>.npy` も足す。残す一覧は `<画像>/` の下の `ch<番号>.tif`、`ome.tif`、`labels.tif`、`channel-<id>.npy`。
6. 置き場所：`declare` は、この種類だけ `field_key(研究室, 解析, 画像, 試行, 名前)` を使う。`channel-<id>.npy` は `array<番号>.npy`。
7. `finish`：`job_queue.finish` と同じ取引で `swap_originals(conn, job, outputs) -> list[str]` を呼ぶ。`fields.storage` のうち、`key` が `payload.keys` のままのものだけを、新しい値に替える。読み取りの番号 `reader` は、前の値を残す。替わっていたものは、そのままにする。`channel-<id>.npy` は、その画像の元画像がすべて替えられた時だけ足す。戻り値は、外れた `key`。
   - 確定した後、同じ解析に動いている仕事がなければ、外れた `key` を保管先から消す。あれば残す（始まったばかりの解析が、15 分の住所でまだ読んでいることがある）。残したものと、消すのに失敗したものは、K16-2 の `incoming/` の掃除が消す。
8. 保存量：`stored_bytes(store) -> (画像の数, バイト)`。`fields.storage`、`replaced_fields.storage`、`waiting_fields.storage`、`imports.storage` と、成功した仕事の `job_attempts.outputs` が指すオブジェクトの `stored_bytes` を、同じ `key` は 1 回だけ数えて足す。期限のある `EXPORT_KINDS` は除く。夜間の処理が、毎晩 `event = "nightly_step"`、`code = "stored_bytes"` で残す。
9. 取り込み（R2）で選ばれたファイル（`imports.storage` の `none`）も、この種類の仕事で、`incoming/` から `import_key` の名前へ移す。測る面、輪郭を探す面、`ome.tif` は、取り込みの仕事が、ほかの結果と同じように `pack` して `field_key` の名前に置くので、ここでは扱わない。

**手順** 束と台の処理、`declare` と `finish`、`tick`、順番と数えない所、`stored_bytes` の順。

**試験**（CI。`uv run --extra cloud pytest tests/test_cloud_originals.py tests/test_cloud_storage_size.py`）
- `tests/test_cloud_originals.py`：公開画像 18 枚で、`tick` が 1 件を作り、2 回目の `tick` は作らない。待っている解析の後に渡る。終わると 18 枚の `codec` が `cyz` になり、`incoming/` が空になる。途中で 1 枚の `key` が替わったら、その 1 枚だけが残る。同じ解析が動いている間は `incoming/` を消さない。台が途中で消えても、次の試行が最後まで終わる。圧縮の前と後の画像から、同じ解析の結果が出る。`accept_analysis` が偽でも動く。壊れた 1 枚があっても、ほかの画像は圧縮される。
- `tests/test_cloud_storage_size.py::test_one_image_stays_below_20_mb`（CO-08）：登録済みの公開画像を並べて 2048 × 2048 画素、3 チャンネルの 25 MB にし、登録、圧縮、取り込んだ輪郭からの解析、比較の統計、図まで動かして、`stored_bytes` を枚数で割る。手元の試作では 15.6 MB（元画像 15.2、解析 0.3、統計と図 0.2）。CO-08 は、登録した TIFF の基準。取り込みの画像は、選ばれたファイルのほかに、測る面と `ome.tif` で同じ画素を 2 回持つ（[契約 §5.1](contracts.md#51-名前)）。公開の 5 つのファイル（CZI 3 つ、LIF、OIB）では、圧縮の後の合計が、選ばれたファイルの大きさの 55% から 105% だった。取り込みの基準は、取り込みを `cloud` につなぐ前に決める。
- 手元の試作：18 枚の元画像 14.8 MB が、K12-2 と同じ票と窓口だけで 9.1 MB になり、替わっていた 1 枚は残り、同じ解析の結果が 1 バイトも違わなかった。

**完了の条件** CO-08 に合格する。検証環境で、登録した 18 枚が、解析の後の 2 回の `tick` までに `cyz` になる。その間に、Cloud Run から外への通信が、元画像の大きさに応じて増えていない（Google Cloud の画面の値で確かめる）。

**戻し方** RB-2。`cytellect cloud flag originals_compress false --reason <文>` で、新しい仕事を作らない。圧縮の前の元画像も、後の元画像も、そのまま読める。

### K12-1 束と、束だけで動く実行

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-10 | 大 | K2-1、K4-3、K5-2 | 動きは変わらない |

**目的** 1 件の仕事に必要な行とファイル（束）だけを渡せば、どの計算機でも、PC 版と同じ子プロセスが同じ結果を出すようにする。解析のコードは分けない。

**いまの動き** `Store.claim` が仕事を 1 件取り、`supervision.execute`（`worker/supervision.py:274`）が子プロセス（`worker/child.py`）か、起こしてある解析のセッション（`AnalysisSession`）に渡す。処理は、同じ SQLite と同じフォルダーから、必要な行とファイルを自分で探す。

**変えるもの**
- 新規 `api/cloud/bundle.py`、`worker/cloud/__init__.py`、`worker/cloud/bundle_store.py`、`worker/cloud/run.py`。
- 変更 `worker/supervision.py`：`execute(store, settings, job, session=None, extra=None)`。`extra` は `request.json` に足す項目で、いまの呼び方では何も変わらない。
- 変更 `worker/child.py`：`request.json` に `bundle` があれば、`Store` の代わりに `BundleStore` を開く。セッション（`session`）では、仕事ごとに開き直す。処理の後に `store.missing` が空でなければ、`bundle_incomplete` で失敗にする（1 枚ごとの失敗として飲み込まれた読み取りも、見逃さないため）。`worker/cloud/` は、`bundle` がある時だけ読み込む。`ERROR_CODES` に `bundle_incomplete`、`bundle_file_damaged`、`stored_file_damaged`、`image_reader_changed` を足す。
- 新規 `tests/bundles.py`、`tests/bundle_plugin.py`、`tests/bundle_files.py`、`tests/test_cloud_bundle.py`、`tests/test_cloud_run.py`。変更 `.github/workflows/ci.yml`、`worker/figure_render.py`（保存先が台の手元の時は `share_unchanged` を呼ばない）。

**仕様**

`job_bundle(store, job) -> Bundle`（`rows`、`files`、`absent_rows`、`absent_files`）。行は `store.one()`、`store.rows()`、`store.read()` で読む。保存した結果も読むので、書き込みの取引の外で呼ぶ。どの仕事にも、その `jobs` の 1 行と、`title`、`owner`、`created_by`、`analysis_plan` を空にした `workspaces` の 1 行を入れる。どの行も、`lab_id` と `storage` を空にする（結果の場所 `result_dir` とファイルの名前には、研究室の番号が残る）。保存した報告を読めない時は、そのファイルをそのまま入れ、仕事が自分のコードで失敗する。版の行は、`outcome`（K2-1）も含めてそのまま入れる。

| 仕事 | ほかの行 | ファイル |
|---|---|---|
| 解析 | 対象の版、画像の `fields`、前の版（`reuse_revision`）、まとめる元の版（`cohort_sources`）、核と核小体の出どころの版。出どころを付け替える時は、前と後の両方の版（`outcome` で比べるので、ファイルは要らない） | 元画像。取り込みの輪郭を使う時は `labels.tif`。前の版とまとめる元の版の `measurements.json`、`provenance.json`、画像ごとの `labels.npy`。核の出どころは `measurements.json` と `labels.npy`、核小体の出どころは `provenance.json` も |
| 統計 | 対象の版、`workspace_analysis_specs`、輪郭を作った版、GFP の判定に使う核の版。版が採用の記録（`workspace_selection`）を持つ時は、`selection_at()` の結果を 1 行にした `workspace_selections` | `measurements.json`、`provenance.json`。核小体の要約を使う時は `compartment-summary.json` と両方の `labels.npy`。形の値を使う時は出どころ一式。代表画像を載せる図では、測った画像すべての `labels.npy` と元画像（載せる画像は計算の後に決まる） |
| 数値の表 | `numerical_tables` の 1 行 | `table.json`、`input.csv` |
| 図 | 元の統計の仕事、同じ設定で描いた最も新しい図の仕事、代表画像の版と `fields` | 2 つの `result.json`、代表画像の `labels.npy` と元画像 |
| 論文用のまとめ | 図の仕事、書き出しの仕事 | 図の `result.json` と、それが指す図のファイル、`analysis.zip` |
| 書き出し | 対象の版、終わった統計の仕事すべて、依存する核と核小体の版 | `measurements.json`、`provenance.json`、`labels.npy`、統計の `result.json`、`result-summary.json`（F6。前の版の結果にはないので `absent`）と `statistics_files()` の名前（K4-2）、依存する版の `measurements.json` と `labels.npy`。元画像を含める時は元画像 |

- 取り込みの画像では、表の「元画像」は、保管した面（測る `channel-<id>.npy` と、輪郭を探す `outline-<id>.npy`）のこと。書き出しに元画像を含める時は `ome.tif`。面は作り直さず、記録のハッシュ値だけを確かめる（[契約 §5.1](contracts.md#51-名前)）。
- 旧形式の版では、`<役割>.npy`、`masks.npz`、`synthetic-truth.npz` を入れる。`cloud` では旧形式の登録の窓口を外す（K7）ので、使うのは PC から写した時（W19）だけになる。
- 図の描き直しは、元の結果と同じになったファイルを、同じディスクの 1 つのファイルにまとめる（`worker/kept_files.py` の `share_unchanged`、F6）。台では元の結果が手元にないので、呼ばない。
- ほかの解析の版を指す番号は、行を入れずに `absent` に入れる。ない行とないファイルも `absent` に入れ、台は、PC 版で見つからなかった時と同じように扱う。
- `BundleStore(Store)`：`run_bundle` が行を入れた手元の SQLite を、子プロセスの側で開く `Store`。行を入れ直さない（子プロセスの見張りが、親の延ばした期限を、同じ DB で読むため）。開くのは `_run_job` の `try` の中（開く時の失敗も、状態のファイルに書くため）。`files` は、宣言した名前だけを返す `BundleFiles`。宣言にも `absent` にもない行やファイルを引いたら、`missing` に書き足して `ValueError("bundle_incomplete")`。`rows()` は、`jobs` を（`revision_id`、`kind`、`state`）と（`workspace_id`、`kind`、`state`）で引く 2 つだけを許す。ファイルは、開く時に 8 本ずつ取り、`.cyz` を戻し、大きさと SHA-256 を確かめ、配列は `rebuild_arrays`（K5-1）で、記録した読み取りの番号で作る。取れなければ 3 回までやり直し、`storage_unavailable` で終える。1 つでも取れなければ、残りは取らない。ファイルが記録と違うか、保管先にない（403、408、429 を除く 4xx）時は、やり直さずに `bundle_file_damaged`、同じ配列を作れなければ `image_reader_changed`。同じ解析の次の仕事では、手元に残ったファイルを、ハッシュ値を確かめてから使い回す。
- `run_bundle(root, work, session=None, cancel=None, memory_mb=4096) -> Ended(error, output, outcome, peak_rss_mb)`：手元の SQLite（`Store(root)`）の全部の行を消し、束の行を入れ、仕事を `running` にして、いまの `supervision.execute` を `extra={"bundle": …}` で呼ぶ。`cancel` が立ったら手元の仕事を `cancelled` にする（監視が 1 秒以内に子を止める）。`outcome` は、K2-1 の `outcomes.attempt_outcome(job, output)` の値。`workspaces` の行は、`deleted` を偽、`expires` を今から 1 日後に替えて入れる（クラウドの `expires` は作った時の 24 時間後のまま延びず、手元の `Store` は `ttl` なので、替えないと、1 日たった解析の仕事がすべて止まる）。設定は `Settings(root, fiji_executable=os.environ.get("CYTELLECT_FIJI_EXECUTABLE", ""), job_timeout_seconds=work["run_seconds"], worker_memory_mb=memory_mb)` を手元で作り、AI の鍵などを渡さない。`memory_mb` は、K22 だけが 600 にする。

**手順** `worker/` の 2 つの小さな変更、`bundle.py`、`bundle_store.py`、`run.py`、`tests/bundle_plugin.py`、CI の順。

**試験**
- `tests/bundle_plugin.py` は、`PYTHONPATH=tests` と `-p bundle_plugin` で読み込むと、試験の中の `supervision.execute` を「束を作り、空のフォルダーで `run_bundle` を動かし、`kept_files` だけを戻す」形に替える。既存の試験をそのまま使えるので、処理が新しい行を読むようになった時に気づける。
- JB-10：CI に、Python に関わる変更で動く仕事 `bundle-tests` を足し、仕事を最後まで行う 47 の試験のファイル（一覧は `tests/bundle_files.py`）を、束だけで動かす。台を通さずに仕事の関数を直接呼ぶ試験（核小体、核質、まとめ、書き出し）も、同じプロセスの中で束だけを渡して動かす。配列を直接書き換える試験など、PC だけにあるものを見る 13 の試験は、`tests/bundle_plugin.py` に理由を書いて外す。
- `tests/test_cloud_bundle.py`：表の行ごとに、足りない行かファイルを 1 つ抜くと `bundle_incomplete` になる。ほかの解析の番号を条件に入れても、その行が束に入らない。ログイン、招待、AI との会話の表が束に入らない。仕事の処理が `store.read()` で直接問い合わせる所が、いまの 5 か所（`common_statistics.py`、`descriptive.py`、`region_comparisons.py`）から増えたら失敗する。
- `tests/test_cloud_run.py`：作ってから 2 日たった解析の仕事が、束だけで終わる。公開画像で、核、核小体、核質、まとめ、編集の 5 つの解析と統計を、いまの動かし方と束の両方で動かし、残すファイルが 1 バイトも違わない。書き出しと図は、時刻の入る ZIP と描画の記録を除いて中身を比べる。

**完了の条件** JB-10 に合格する。`local` の起動と試験で `worker/cloud/` が読み込まれない。

**戻し方** RB-1（`worker/` の 2 つの変更）。束は、まだどこからも使わない。

### K12-2 台の窓口と票

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-10 | 大 | K12-1、K6-2、K7 | なし |

**目的** 解析の台が、票だけを持って仕事を受け取り、結果を 1 回だけ確定できるようにする。

**いまの動き** 作業プロセスは DB と同じ計算機にあり、`Store.heartbeat` と `Store.finish` を直接呼ぶ。

**変えるもの** `api/cloud/tickets.py` の `read`（`make` は K6-1 が作った）、新規 `api/cloud/worker_routes.py`（K7 の `install` が登録）、`worker/cloud/runner.py`、`tests/test_cloud_worker_routes.py`、`tests/test_cloud_runner.py`。変更 `worker/errors.py`（`RUN_ERRORS`）、`web/lib/cloud-messages.ts`（新しいコードの文）。

**仕様**
- 票は[契約 §6.3](contracts.md)の形。中身に `use`（`start`、`session`、`claim`）を足し、窓口ごとに違う票だけを受け付ける。`tickets.make(key, claims)` と `tickets.read(key, text, *, use, environment, now)`。署名は `hmac.compare_digest` で比べ、形、署名、`use`、`env`、期限のどれが違っても `ticket_invalid` だけを返す。
- 状態を変えるのは、K6-1 の `job_queue` の関数だけ。窓口は、`store.transaction()` を開いてそれを呼び、`now` には `store.now(conn)` を渡す。
- `start`：依頼の `worker` に、台が 1 回の実行ごとに作る乱数 `nonce` を足す。(1) 1 つの取引で `job_queue.start(...)` を呼び、返った行があれば、`job_attempts.worker` に `image`、`version`、`cpu`、`gpu`、`nonce` を書く。返らなければ、同じ試行が動いていて `nonce` が同じ時だけ、同じ応答を返す（応答だけが失われた時のやり直し）。それ以外は、`dispatch(store, settings, spawner)` を呼んでから 409（始まる前に取り消された仕事の台が空くため。[契約 §6.2](contracts.md#62-渡す順番と台数)）。`run_seconds` は、返った行の `stage` と `images` から、`job_queue.run_seconds` で出す。(2) 取引を閉じてから `job_bundle` を作り、ファイルごとの GET の住所を付ける。束を作れなければ、その失敗のコードで仕事を終わらせ、409 を返す（保管先が答えなければ `storage_unavailable` で、待たせる）。DB が混んでいるか切れた時は、終わらせずに 5xx を返し、台がやり直す。応答は[契約 §6.4](contracts.md)の形。`files` の `channel-<id>.npy` は、保管していなければ入れない。
- `heartbeat`：`job_queue.heartbeat(...)` が真なら `{"continue": true}`。偽でも、`lease` が同じで仕事が取り消されていれば `{"continue": false}`、ほかは 409。
- `outputs`：取引の中で `declare()`（K5-2）を呼び、取引の外で、ファイルごとの PUT の住所を作って返す。住所に、`If-None-Match: *` と、`object_headers(path)`（K5-2）の見出しを含める：`Content-Type` と、`.zip` には `Content-Disposition`（保存する時の名前。研究室や解析の名前を入れない）。いちばん多い 40,000 件でも、一覧は約 8 MB、住所を付けた答えは約 27 MB で、1 回で済む。
- `finish`：(1) 取引の外で、`missing()` で確かめる。足りなければ `error` を `output_missing` に替える。`outcome` は、形（K2-1）と、画像の番号が版の `field_ids` にあることを確かめる。(2) 1 つの取引で `job_queue.finish(…, seconds=<台が伝えた秒数>)` を呼ぶ。台帳の `settle` は、この関数の中だけで行う（K6-2）。GPU の工程の次へ進めること、取り消された仕事の台を空けることは、`job_queue.finish` が行う。(3) `dispatch(store, settings, spawner, [解析の番号])` を呼ぶ。`job_queue.finish` が `False` の時も呼ぶ（取り消された仕事の台が空く）。
  - 同じ試行がもう確定しているか、`payload.gpu_result_dir` がその試行を指していれば、記録を変えずに (3) だけを行い、`{"accepted": true}`（確定した直後に API が止まっても、次の工程が 10 分待たないように）。
  - `error` が `worker_interrupted` か `storage_unavailable` の時は、失敗として確定しない（後のほうは、回数を数えず、`waiting = "storage"` を付ける。[契約 §6.4](contracts.md#64-台が呼ぶ窓口)）。`job_queue.finish`（K6-1）が、240 秒を待たずに、期限切れと同じ決まり（合計 2 回まで）で待ち行列へ戻す。台帳は、実際の秒数で `settle` する。
- 記録：`start` は `event = "job_started"`、`finish` は `job_finished` か `job_failed` を残す（`job_id`、`attempt`、`stage`、`pool`、`workspace_id`、`lab_id`、`code`、`seconds`）。
- `error` は、`ERROR_CODES`、`SAFE_ERRORS`、`worker/errors.py` に足す `RUN_ERRORS` にあるものだけを受け取り、ほかは `analysis_failed` に替える。`RUN_ERRORS` は、`job_time_limit`、`job_memory_limit`、`job_resource_monitor_failed`、`worker_process_failed`、`worker_process_start_failed`、`worker_process_stop_failed`、`worker_supervision_failed`、`worker_interrupted`、`job_cancelled`、`storage_unavailable`、`output_not_allowed`、`output_missing`、`compression_failed`。`outputs` が断る時は 422 `output_not_allowed` を返し、台は `finish(error="output_not_allowed")` で終える。台から来た文は、記録にも残さない。
- 窓口の本文の上限は 8 MiB（ログインのない依頼の 64 KiB の上限は、票を確かめるこの窓口には当てない）。`finish` がこれを超える時、台は `outcome` を空にして送る。応答の `rows` は、版の条件と採用の記録だけなので、100 枚の解析でも数 MB に収まる。
- `worker/cloud/runner.py`：標準入力から `{"ticket", "base", "boot_seconds"}` を 1 行ずつ読み、1 件ごとに、`start`、`run_bundle`、`pack`（K5-1）、`outputs`、PUT（16 本ずつ）、`finish` を行い、`ok`、`refused`、`failed` のどれかを 1 行返す。`usage.seconds` は、`start` から出力を送り終えるまでの秒数に、最初の 1 件だけ `boot_seconds`（台の起動にかかった秒数）を足す。`heartbeat` は別のスレッドで 30 秒ごとに呼ぶ。`false` なら子を止めて `finish(error="job_cancelled")` を呼び、止まったことを知らせる（台の数は、これで空く）。409 なら子を止めて終える。始めてから `run_seconds` を過ぎたら、子を止めて `finish(error="job_time_limit")`（監視の時間切れは、1 つの段が終わるたびに数え直すため）。`start` の 401 と 409 は、何も計算せずに終える。`outputs` の 404（解析が消された）は、取り消しと同じに `finish(error="job_cancelled")` で終える。`User-Agent` は `Cytellect-worker/1`（Python の既定の名前は、Cloudflare が断る）。5xx と通信の失敗は、0.5 秒から倍にして 4 回までやり直す。保管先への GET と PUT が 4 回とも失敗したら、`finish(error="storage_unavailable")`。PUT の 412 と、409 `ObjectLockedByBucketPolicy`（結果は、削除の防止の下に置く。[契約 §5.1](contracts.md#51-名前)）は、もう書けていたものとして進む。429 は、5xx と同じにやり直す。DB の住所も、保管先の鍵も持たない。
- セッションの使い回し：同じ解析の仕事が続く間だけ、起こした `AnalysisSession` と手元のファイルを使う。別の解析の仕事が来たら、セッションを止め、作業のフォルダーを消してから始める。

**手順** 票、4 つの窓口（`start`、`heartbeat`、`outputs`、`finish`）、`runner.py` の順。`claim` の窓口は K12-3 で足す。

**試験**（CI）
- `tests/test_cloud_worker_routes.py`：`test_the_same_request_twice_gives_one_result_and_one_ledger_row`（JB-01。4 つの窓口それぞれを 2 回ずつ）、`test_a_used_or_replaced_ticket_is_refused`、`test_a_changed_signature_environment_or_use_is_refused`、`test_an_undeclared_output_is_refused`、`test_a_missing_output_fails_the_job`、`test_an_interrupted_attempt_goes_back_to_the_queue_at_once`、`test_the_place_of_a_cancelled_job_goes_to_the_next_one`（始まる前と、動いている間に取り消した時）。
- `tests/test_cloud_runner.py`：`fake_s3` と手元の HTTP サーバーで、解析 4 種、統計、図、書き出し、論文用のまとめを、1 つの `runner` に続けて渡す。手元の試作では 8 件すべてが終わり、受け渡しに足した時間は、保管先が同じ計算機にある時で 1 件 0.2 秒以内だった。途中で応答を 1 回落としても、結果は 1 つ。

**完了の条件** JB-01 に合格する。`runner` を動かすのに、保管先の鍵も DB の住所も要らない。

**戻し方** RB-11。`CYTELLECT_DISPATCH_MODE=off` にすると、新しい仕事を渡さない。

### K12-3 受け渡しと Modal の CPU の台

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-10 | 大 | K12-2、K10。検証環境で確かめる時は W20-2 | なし |

**目的** 待っている仕事を、東京の API から Modal の台へ渡し、使わない時は 0 台に戻す。

**いまの動き** Modal にあるのは、GPU の検出だけを行うサーバー（`infra/modal_cellpose.py`）で、1 台、待機 20 秒。CPU の解析は Modal で動かしていない。

**変えるもの** 新規 `infra/modal_analysis.py`、`api/cloud/spawner.py`、`tests/test_modal_analysis.py`、`tests/test_cloud_spawner.py`。変更 `infra/Dockerfile.python`（段 `cloud-worker`）、`pyproject.toml`（依存 `cloud` に `modal`。版は `infra/modal-requirements.txt` と同じ）、`api/cloud/worker_routes.py`（`claim`）、`worker/cloud/runner.py`、`api/cloud/cli.py`（`cloud check` に、台の関数があるかの確認）、`scripts/cloud_measure.py`（置いた台を測る引数。M1-1）。

**仕様**
- 段 `cloud-worker`：API のイメージと同じ Python と部品（`cloud-python`、`cloud-packages`。W20-1）に、`fiji-build` の `/opt/fiji`、`engines/fiji`、`engines/cellpose`（検出の版を確かめる一覧だけ）を足す。1.2 GB の Cellpose のモデルと Torch は入れない。別の段で `scripts/prepare_engine.py --only-read`（K10）を root で動かして `/opt/fiji/cytellect-prepared/` を作り、エンジンが読まない JAR などを除いてから、`/opt/fiji` を写す（[docs/oss.md](../../oss.md#イメージの横に公開するソース)）。`PATH` は `/usr/local/bin` を先にする（Modal の部品は `python` と `pip` を `PATH` から探し、`/opt/venv` には `pip` がない）。`ENTRYPOINT []`、`CYTELLECT_DATA_DIR=/work/job`（`/work` は利用者 10001 のもの。別の解析に移る時と `runner` が起きた時に、中身ごと消す。落ちた `runner` の子プロセスがまだ書いていることがあるので、空になるまで 2 秒の間くり返す）、`CYTELLECT_FAST_PATHS=measurement,engine-start,corrections`。
- `infra/modal_analysis.py`：アプリ `cytellect-analysis`、クラス `Cpu`、メソッド `run(ticket: str, base: str) -> None`。イメージは、公開の手順（W20-2）が渡すダイジェストの `CYTELLECT_WORKER_IMAGE`。パッケージは公開で（W20-2）、サインインは要らないが、公開でなくなっても動くように、`Image.from_registry(…, secret=Secret.from_dict(…))` に、置く時の環境変数 `REGISTRY_USERNAME` と `REGISTRY_PASSWORD` を渡す。どれかがないか、ダイジェストでないか、`CYTELLECT_DISPATCH_MODE` が API の受け付ける値（`push`、`pull`、`off`）でなければ、置く時に失敗させる（台の中で読み込まれた時は確かめない）。

| 設定 | 値 | 理由 |
|---|---|---|
| `cpu` | `(1.0, 1.0)` | 既定では、頼んだ数より 16 コア多くまで使え、費用が読めない |
| `memory` | `(4096, 5120)` | 子プロセスの上限 4,096 MB に、`runner` の分を足す |
| `max_containers` | 9（検証）、27（本番） | 置く時の `CYTELLECT_CPU_CONTAINERS` |
| `min_containers`、`buffer_containers`、`retries` | 0 | 使わない時は 0 台。やり直しは DB の側で数える |
| `scaledown_window`、`timeout`、`startup_timeout` | 10、600、180 秒 | [契約 §6.1](contracts.md)の時間より長い |
| `restrict_modal_access` | 真 | 台から Modal の操作をさせない |

- `@modal.enter` で、`/opt/venv/bin/python -m cytellect_worker.cloud.runner` を利用者 10001 として起こす（`infra/modal_cellpose.py` と同じ形）。渡す環境変数は、`PATH`、`HOME`、`TMPDIR`、`MPLCONFIGDIR` 、`TF_NUM_INTRAOP_THREADS`、`TF_NUM_INTEROP_THREADS`（どちらも 2）と、`CYTELLECT_` の 7 つ（`DATA_DIR`、`FIJI_EXECUTABLE`、`ENGINE_ASSETS`、`CELLPOSE_ASSETS`、`FAST_PATHS`、`CODE_REVISION`、`WORKER_IMAGE`）だけ。`CODE_REVISION` は段 `cloud-worker` を作る時に入れ（結果の `git_commit` になる）、`WORKER_IMAGE` は置く時に `image.env` で入れる（`start` で伝える）。`runner` は、起きた直後に `AnalysisSession(short_engine=True).prepare(None, …)` を裏で呼ぶ（K10）。橋渡しの JVM は子プロセスが持つので、`runner` の中では起こさない（2 つ目の JVM がメモリーを使うため）。`MODAL_` で始まるものを渡さない。`run` は、`boot_seconds`（ファイルを読み込んだ時から、起動が終わるまで。2 件目からは 0）とともに 1 行書いて、1 行待つ。`@modal.exit` は `runner` に SIGTERM を送り、`runner` は、動いている仕事を `worker_interrupted` で `finish` する（猶予は 30 秒）。
- 台が落ちた時：Modal は `retries=0` でも、同じ入力を何度でも届け直す。使い終わった票は `start` が断るので、計算は増えない。`@modal.enter` と `run` は、`runner` が起きない時も断られた時も例外を出さず、入力を普通に終える（例外にすると、Modal が台を起こし続ける）。始まらなかった仕事は、280 秒で待ち行列に戻る。5 回続いたら、失敗にせず、理由を付けて待たせる（[契約 §6.2](contracts.md#62-渡す順番と台数)）。
- `api/cloud/spawner.py`：K6-1 の `Protocol` `Spawner` を実装する。`spawn(pool, ticket) -> call_id`、`wake(pool, ticket) -> None`（1 台ずつ。`claim` の票は、`push` と同じに `dispatch` が作る）。台に渡す `base` は、作る時に `CYTELLECT_APP_ORIGIN`（入口の住所）から取る。`ModalSpawner` は `modal.Cls.from_name("cytellect-analysis", …)` の `run.spawn(...)` と `pull.spawn(...)` を使い、`modal` は最初に渡す時に読み込む（約 2 秒かかる）。`LocalSpawner` は同じ計算機で `runner` を動かし、試験と手元の確認に使う。
- 渡し方：最初は `push`。検証環境で公開画像 54 枚を流し、台ごとに、1 件の `finish` から次の `start` までの時間と、`spawn` の失敗を数える。中央値が 1.0 秒以内で、失敗が 1% 以下なら `push` のままにする。どちらかを超えたら `pull` にする。
- `pull`：`dispatch` が、15 分で切れる `claim` の票で `wake(pool, ticket)` を台の数だけ呼び、それぞれがクラスのメソッド `pull(ticket, base)` を 1 回渡す（失敗した 1 台だけをやり直す）。台は、`claim` と、その仕事の実行をくり返す。`claim` の窓口は、1 つの取引で `job_queue.claim(…, containers={その pool: 数}, limit=1)` と `job_queue.start` を行い、`start` と同じ応答を返す。印（`waiting`）の付いた仕事は `probe` が真の時だけ渡るので、定期処理が起こした台の `claim` には、それを伝える（票の中身に足す）。伝えないと、`pull` では、保管先につながった後も `storage` の仕事が試されない。試すのは最初の `claim` だけで、2 回目からは `"next": true` を付け、同じ仕事をくり返し取らない。同じ `nonce` で始めた仕事がまだ動いていれば、新しい仕事を取らずに、同じ応答を返す（応答だけが失われた時のやり直し）。仕事がなければ 204。台は、204 か、始めてから 600 秒を過ぎた所か、票の期限まで 60 秒を切った所で終わる（`finish` で `"next": true` と伝えた後は、その間に時間が過ぎても `claim` をもう 1 回呼ぶ）。`pull` にする時は、`timeout` を 1,200 秒に替える（最後に取った 540 秒の仕事が終わるように）。続けて取る台は `finish` に `"next": true` を付け、API はその時、起こす台の数から、その台が取る 1 件を引く（同じ仕事のために、もう 1 台を起こさない）。

**手順** `cloud-worker` の段、`spawner.py`、`modal_analysis.py`、検証環境での測定、必要なら `claim` の順。

**試験**
- CI：`tests/test_modal_analysis.py` は、`modal` を読み込み、表の値と、イメージの指定がない時の失敗を確かめる（ネットワークは使わない）。`tests/test_cloud_spawner.py` は、`LocalSpawner` で 18 件を 9 台に、`push` と `pull` の両方で渡し、1 件ずつ 1 回だけ終わること、`runner` が起きない台で入力が普通に終わることを確かめる。`cloud-worker` を作り、`docker run … /opt/venv/bin/python -m cytellect_worker.cloud.runner --self-test` で、Fiji の起動、書き込めるフォルダー、`pip` の有無を見る。イメージに `/opt/cellpose-models` がないことも見る。
- 検証環境（オーナーの許可が要る）：公開画像 18 枚で、動いた台が 9 を超えない。48 時間使わない時の台は 0（CO-06）。冷えた台を 40 回起こす（PF-07 は M1 と K10）。

**完了の条件** 18 枚が、決めた台数だけで 1 回ずつ終わる。渡し方を、測った値とともに PR に記録する。

**戻し方** RB-11。止める時は `CYTELLECT_DISPATCH_MODE=off`、台を戻す時は、前のダイジェストで置き直す。

**注意** Modal の、前の版へ戻す機能は、契約の種類によって使えない。置いたイメージのダイジェストを公開のたびに記録し、置き直しで戻せるようにする。

### K12-4 GPU の工程

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-10 | 大 | K12-3、K6-1 | 動きは変わらない |

**目的** GPU の台では検出だけを行い、生の答えを残す。結び付けと測定は、CPU の台で、いまと同じコードが行う。

**いまの動き** `cellpose_engine._remote_inference`（`analysis/cellpose_engine.py:310`）が、画像を GPU のサーバーに送り、版を確かめ、生のラベルを受け取る。その間、CPU の側は待っている。

**変えるもの**
- `analysis/cellpose_engine.py`：答えを残す、読み返す、の 2 つの動き（約 45 行）。環境変数がなければ、いまと同じ。
- `worker/regions.py` の `REGION_FIELD_ERRORS` に `cellpose_answer_missing`、`worker/child.py`（`answers`）、`web/lib/cloud-messages.ts` に文。
- `infra/modal_analysis.py` のクラス `Gpu`、`worker/cloud/runner.py`、`api/cloud/outputs.py`、`api/cloud/bundle.py`、`api/region_enqueue.py` と `api/app.py` の `retry`（断る所）、`api/cloud/job_queue.py`、`api/views.py`、`web/lib/workspace/use-workspace-runtime.ts`。
- 新規 `tests/test_cellpose_answers.py`、`tests/test_cloud_gpu_stage.py`。

**仕様**
- `CYTELLECT_CELLPOSE_ANSWERS`（フォルダー）と `CYTELLECT_CELLPOSE_ANSWERS_MODE`（`record` か `replay`）を、`_remote_inference` だけが読む。`worker/child.py` は、`request.json` の `answers`（`folder` と `mode`）に従って、仕事の間だけこの 2 つと、`CYTELLECT_CELLPOSE_REMOTE_URL=http://127.0.0.1:8080` を設定する（`record` と `replay` で同じ値）。この住所がないと、`detect_cellpose` は `_remote_inference` に進まず、`cellpose_runtime_missing` で終わる。`replay` は、ここへつながない。受領の記録の `execution_backend.host` にも、この値が入る。答えの名前は、`cytellect-cellpose-answer/1`、送る条件の JSON、画像、核の輪郭（それぞれの型と形を付ける）の SHA-256。条件や画素が 1 つでも違えば、別の名前になる。
  - `record`：いまと同じにサーバーを呼び、版の検査に合格した応答を、受け取ったまま `<名前>.npz` に書き、`ValueError("cellpose_answer_recorded")` でその画像を終える。1 回の検出より大きな画像は、分けた全部の答えを書いてから終える（1 つ目で終えると、次の工程に残りの答えがなく、大きな画像だけが失敗する）。サーバーが失敗のコード（`cellpose_memory_exhausted` など）を返した時は、コードだけを `<名前>.json` に書く。つながらない時（502 から 504 を含む）は、待つのを合計 10 秒までにし、だめなら `<フォルダー>/interrupted` を作ってから `ValueError("cellpose_remote_unreachable")` を出す（次の画像では、もう待たない）。`worker/child.py` は、処理の後にこのファイルがあれば、状態のファイルに `worker_interrupted` を書く（画像ごとの失敗は、`run_region_analysis` が飲み込むため）。`ERROR_CODES` に `worker_interrupted` を足す。
  - `replay`：サーバーを呼ばず、`<名前>.npz` を、いまと同じ検査に通して使う。`<名前>.json` なら、そのコードで失敗させる。どちらもなければ `cellpose_answer_missing`。
- 受領の記録（使った GPU、部品の版、モデルのハッシュ値）は、応答に入っているので、1 回で動かした時と同じものが残る。
- GPU の工程が要るかどうか、工程を次へ進めること、やり直しの回数は、K6-1 の `job_queue` が決める。ここでは、工程の中身だけを作る。
- `gpu` の工程：同じ束を渡し、同じ子プロセスを `record` で動かす。台の中で、公開済みの `engines/cellpose/server.py` を `127.0.0.1:8080` に起こす。終わったら `gpu/<名前>.npz` と `.json` だけを `outputs` で送る。`allowed(kind, "gpu", path)` は、この 2 つの形だけを許す。答えが 1 つもなくても `main` へ進む（検出の前に失敗した画像は、`main` でも同じコードで失敗する）。
- 受け渡し：`gpu` の工程の `finish` に渡す `result_dir` が、`jobs.payload.gpu_result_dir` に残る。`main` の束は、その試行の `job_attempts.outputs` にある答えを足し、`replay` で動かす（`gpu` の束には足さない。やり直した解析には前の `gpu_result_dir` が残るが、`gpu` の工程は答えを読まない）。台が落ちた時（`worker_interrupted`、期限切れ）は、`gpu` のまま合計 2 回まで。計算の時間切れは、監視の `job_time_limit` だけで扱い、1 回で失敗にする。時間切れの後は、答えを待っていたサーバーがまだ計算していることがあるので、台は次の入力の前にサーバーを起こし直す（かかった秒数は、次の仕事の `boot_seconds` に足す）。台が起きた時を含めて、サーバーが起きなかった時も、起きるまで、次の入力の前に毎回起こし直す。`pull` の台は、うまく終わらなかった GPU の仕事の後は続けて取らずに終わり、残りは次に起こす台が取る。始まる前に断られた票の後と、台が終わる時は、起こし直さない。検出の途中で台が止まり、手元の期限が切れた時は `worker_interrupted` にする（答えが足りないまま `main` へ進めない）。
- 台の中では、どちらの工程も PC 版と同じに最後まで動かす。`gpu` の工程の結果は捨て、答えだけを送る。画像の失敗（検出の前の失敗を含む）は工程の失敗にせず、時間切れ、メモリー、取り消し、束の不足だけを失敗にする。
- クラス `Gpu`：`gpu` と `max_containers` は、M1-2 が決めた値（決まるまでは `L40S` と 4）。K6-2 の単価も、同じ種類にする。`cpu=(2.0, 2.0)`、`memory=(8192, 10240)`。ほかは `Cpu` と同じ。1 回の上限は 180 秒。`@modal.enter` で、サーバーを起こし、`/health` が返ってから入力を受ける。
- イメージは、`infra/modal_cellpose.py` の `IMAGE` と同じダイジェストから始め、`Image.dockerfile_commands(…, context_dir=<リポジトリ>)` で、`infra/Dockerfile.python` の段 `cloud-packages` と同じ行（`uv` の導入、`COPY pyproject.toml uv.lock README.md LICENSE`、`packages/analysis`、`services`、`uv sync --frozen --no-dev --no-editable` と、部品を先にコンパイルする `python -m compileall`）と、`engines/cellpose` の写し（`/opt/cytellect/engines/cellpose`。サーバーの側のものを上書きしない）を足す。組み立ては Modal の中だけで行い、重みの入った新しいイメージをどこにも置かない。この段の行が変わったら、`tests/test_modal_analysis.py` が違いを見つける。
- GPU の検出を外す時は、`CYTELLECT_GPU_CONTAINERS=0` だけでよい。API は、`gpu` の工程が要る新しい解析（仕事を作る時に `job_queue.facts` が決める `pool` が `gpu`）を 409 `gpu_detection_unavailable` で断り、`GET /v1/session` に `gpu_detection: false` を入れる。画面は、細胞の Cellpose を選べなくし、核小体を NCL で決める時の既定を、GPU を使わない `objects` に替える。保存した結果の表示、編集、測り直しは続けられる。`dispatch` は、`gpu` の工程で待っている仕事を `gpu_detection_unavailable` で失敗にし（版も `failed`）、その解析の実行を進める（画面に、待ちのまま残さない）。`POST /v1/jobs/{jid}/retry` も、GPU の工程が要る解析を 409 `gpu_detection_unavailable` で断る。

**手順** 答えの 2 つの動き、束と残す一覧、クラス `Gpu`、外す設定の順。

**試験**
- `tests/test_cellpose_answers.py`（CI）：残してから読み返すと、ラベルも記録も、サーバーを直接呼んだ時と同じ。画素を 1 つ変えると `cellpose_answer_missing`。環境変数がなければ、いまの試験（`tests/test_cellpose_remote.py`）がそのまま合格する。サーバーにつながらない時は、1 枚ごとの失敗として飲み込まれず、工程が `worker_interrupted` で終わる。
- `tests/test_cloud_gpu_stage.py`（CI）：細胞と核小体のそれぞれで、2 つの工程で動かした結果のファイルが、1 回で動かした時と 1 バイトも違わない（手元の試作で確かめた）。`test_a_stopped_gpu_stage_is_repeated_once`（JB-02）：1 回目の台を途中で止めると、もう 1 回だけ動き、2 回とも止めると失敗で終わる。`test_waiting_gpu_jobs_fail_when_the_gpu_is_turned_off`。`test_the_gpu_image_starts_from_the_published_digest`：`IMAGE` と同じ。
- 検証環境：18 枚のうち 1 枚の応答を止める印を付け、残り 17 枚が終わり、止まった 1 枚で使う GPU が 360 秒以内（JB-03）。

**完了の条件** JB-02 と JB-03 に合格し、公開済みの GPU のサーバーと、PC 版の GPU の経路が変わっていない。

**戻し方** RB-6。`Gpu` を前のダイジェストで置き直す。GPU だけを止める時は `CYTELLECT_GPU_CONTAINERS=0`。

### K19-1 画像と結果のバックアップ

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-4 | 中 | K5-3、K16-2 | なし |

**目的** 元画像と結果を、毎晩、本体と別の会社の保管先（Google Cloud Storage、東京）に写す。解析を消した時は、そこからも 30 日以内に消す。

**いまの動き** バックアップはない。夜間の処理 `cytellect cloud nightly`（K16-2）は、ゴミ箱を空にし、使われないファイルを掃除する。3 つ目と 4 つ目の段（DB の書き出し、画像のバックアップ）は、K19 が作るまで何もしない。

**変えるもの** 新規 `api/cloud/gcs.py`、`api/cloud/backup.py`、`infra/cloud/backup-lifecycle.json`、`tests/fake_gcs.py`、`tests/test_cloud_backup.py`。変更 `api/cloud/nightly.py`（4 つ目の段）、`api/db.py` と次に空いている番号の移行（`workspaces.backed_up`、`purges.backup_deleted`。UNIX 秒、値がなくてもよい）、`docs/security.md`。設定 `CYTELLECT_BACKUP_BUCKET`、`CYTELLECT_BACKUP_SKIP_LABS`（研究室の番号のカンマ区切り。確認用の研究室を外す）を、夜間の処理だけに足す。

**仕様**

```text
fields/<研究室>/<解析>/<画像>.tar      置く時から Archive
raw/<研究室>/<解析>/<画像>.tar         標準。30 日で消える。その夜までに圧縮が終わっていない元画像
tables/<研究室>/<解析>/<表>.tar        置く時から Archive
runs/<研究室>/<解析>/<試行>.tar        標準。30 日で Archive
database/<YYYY-MM-DD>-<HHMM>.dump      標準。14 日で消える（K19-2）。時刻は UTC
deletions/<解析>/<ミリ秒>-<出来事>.json  標準。`ledger/deletions/` の写し
```

- `.tar` の中身は、保管先にあるままのバイトと、`record.json`（`kind`、番号、ファイルごとの `name`、`key`、`codec`、`sha256`、`bytes`、`stored_bytes`）。1 枚を 1 つにまとめるのは、Archive では 1 件ごとの操作にも料金がかかるため。
- 写す解析：消されておらず（`deleted` が偽）、外す研究室でなく、`backed_up` が空か `updated`（K16-1）より前のもの。1 つの解析ごとに、次の順に行う。
  1. `read()` で `updated` と、`fields`、`numerical_tables`、`jobs`、`job_attempts` の行を読む。
  2. バックアップの一覧を引き、まだない画像、表、試行だけを写す。試行は、成功した仕事の `result_dir` が指すもので、`EXPORT_KINDS`（K5-2）を除く。書き出しは作り直せるため。
  3. 元画像（取り込みでは、選ばれたファイル、面、`ome.tif`。`replaced_fields.storage`、`waiting_fields.storage`、`imports.storage` が指すものも）は、`codec` が `cyz` になったものを、`fields/` に 1 回だけ写す。その夜までに圧縮が終わっていないもの（`none`）は、そのままの形で `raw/` に写し、圧縮の後に `fields/` へ 1 回写す。登録した日のうちに、別の会社に 1 つは写しがあるようにするため。
  4. 写すものが残っていなければ、`backed_up` に 1 で読んだ `updated` を書く。`none` の画像が残る間は書かず、次の晩にもう一度見る（`raw/` に同じ画像があれば、写し直さない）。
- 同時に 4 件、合わせて 256 MiB まで。40 分で新しい写しを始めるのを止め、残りは次の晩に回す。残った数を記録する。R2 から Cloud Run への通信と、東京の中の Cloud Run から Cloud Storage への通信なので、外への通信の料金はかからない。
- 書き込みは、標準の `urllib` で `PUT https://storage.googleapis.com/<バケット>/<名前>` を呼ぶ（依存を足さない）。ヘッダーは `x-goog-if-generation-match: 0`（同じ名前への 2 回目を断る）、`x-goog-storage-class`、`Content-MD5`。412 の時は、大きさと MD5 が同じなら写し終えたものとし、違えばその解析を失敗にして次へ進む。鍵は、Cloud Run の中からだけ使えるメタデータサーバー（`metadata.google.internal`）で、専用のサービスアカウントの短い時間のトークンを取る。鍵のファイルを作らない。
- バケットの設定（オーナーが行う。手順は手順書）：東京、14 日の保持（固定はしない）、論理削除なし、公開の禁止、`infra/cloud/backup-lifecycle.json`（`runs/` は 30 日で Archive、`raw/` は 30 日、`database/` は 14 日で削除）。書けるのは夜間のサービスアカウントだけで、API のサービスアカウントには何の権限も付けない。
- 4 つ目の段の始めに、`expire_exports`（K5-2）を呼び、`ledger/deletions/` のうち、バックアップにまだないものを写す。
- 消した解析：`purges.state` が `done` で、`finished` から 13.5 日を過ぎ、`backup_deleted` が空の解析について、`fields/`、`raw/`、`tables/`、`runs/` の下のその解析の分を消し、`backup_deleted` を書く。13.5 日にするのは、毎晩同じ時刻に動かす時、14 日ちょうどでは 1 晩遅れるため。ゴミ箱の 14 日と合わせて、30 日を超えない。番号と時刻だけの控え（`purges` の行、`ledger/deletions/`、`deletions/`）は残す（K16-1）。
- DB の書き出しと画像のバックアップが両方とも成功した時に、`service_flags` の `nightly_done` の `value` と `updated` に終わった時刻を書き、`event = "nightly_done"` を残す。どれかの段が失敗したら、`nightly_failed` も残す。`tick` が見る 25 時間の期限（`backup_stale`）は K20-2 が作る。

**手順** `gcs.py` と `fake_gcs.py`、写し、消した解析の削除、`nightly_done`、バケットの設定の順。

**試験**（CI。`fake_s3` と `fake_gcs`。`uv run --extra cloud pytest tests/test_cloud_backup.py`）
- `tests/test_cloud_backup.py`：`test_an_original_is_copied_once_and_compressed`、`test_an_original_not_yet_compressed_is_copied_the_same_night`、`test_only_changed_analyses_and_finished_results_are_copied`、`test_a_stopped_night_continues_the_next_night`、`test_a_different_object_with_the_same_name_is_reported`、`test_a_purged_analysis_leaves_nothing_after_30_days`（OS-08。時刻を進めた DB で、本体、DB、バックアップを番号で探す。控えは除く）、`test_a_skipped_laboratory_is_not_copied`。
- 検証環境：夜間のジョブを止め、26 時間以内に知らせが届く（RS-05。K20-2 と一緒に）。

**完了の条件** OS-08 と RS-05 に合格し、1 件を写しから戻して、すべてのハッシュ値が一致する（K19-2 の `restore-files`）。

**戻し方** RB-10。夜間のジョブを止める。写しは、14 日の間は誰も消せない。

### K19-2 DB の書き出しと戻し方

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-4 | 中 | K19-1 | なし |

**目的** DB の全体を毎晩書き出して 14 日残し、1 つの解析だけでも、DB の全体でも、戻せるようにする。

**いまの動き** DB の提供元の標準のバックアップは 2 日で消える。戻す道具はない。

**変えるもの** 新規 `api/cloud/dump.py`、`api/cloud/restore.py`、`tests/test_cloud_restore.py`。変更 `api/cloud/nightly.py`（3 つ目の段）、`api/cloud/cli.py`（`restore-database`、`restore-workspace`、`restore-files`、`verify`）、`infra/Dockerfile.python`（段 `cloud-api` に `pg_dump`、`pg_restore`）、手順書。

**仕様**
- 書き出し：`pg_dump --format=custom --compress=zstd:3 --no-owner --no-privileges --lock-wait-timeout=30s`。つなぐ先は `CYTELLECT_DATABASE_DIRECT_URL`（中継を通さない）。住所と鍵は、命令の引数ではなく `PGHOST`、`PGUSER`、`PGPASSWORD` などの環境変数で渡す。書いたファイルを `pg_restore --list` で読めることを確かめてから、`database/<日付>-<時刻>.dump` に置く。大きさを `event = "nightly_step"`、`code = "database_dump"` の `bytes` に残す。
- 役割は、DB の既定の役割を使う（K17-2）。行ごとの見える範囲を受ける API の役割では、行が欠けるか、`pg_dump` が失敗する。
- 道具の版：`pg_dump` の版は、サーバーの版（17）以上が要る。CI と同じ `postgres:17-bookworm` のダイジェスト（K2-2）を、ビルドの段にして写す。`libpq.so.5` も同じイメージのものを `/opt/pg/lib` に置き、この道具を呼ぶ時だけ使う。ビルドの中で `pg_dump --version` と `pg_restore --version` を動かし、足りない共有ライブラリがあれば失敗させる。
- `restore-database --prepared`：提供元の機能で別の場所に戻した DB（`CYTELLECT_RESTORE_DATABASE_URL`）に使う。書き出しは入れず、下の 1 と 2 だけを行う。この時は、表があっても始める。`restore-workspace` と、つなぎ先の切り替えの前に、必ず動かす。
- `restore-database --dump <名前>`：空の別の DB（`CYTELLECT_RESTORE_DATABASE_URL`）に `pg_restore --single-transaction --exit-on-error` で戻す。表が 1 つでもあれば始めない。続けて、戻した DB で次を行う。
  1. 実行中と待ちの仕事を `worker_interrupted` で失敗にし、解析の実行を `cancelled` にする（古い依頼が勝手に動き出さないように）。`service_flags` を空にする。
  2. `settle_originals`：`fields.storage`、`replaced_fields.storage`、`waiting_fields.storage`、`imports.storage` の `incoming/` の `key` が保管先になければ、`labs/<研究室>/<解析>/fields/<画像>/` の下で同じ名前の `.cyz` を探し、戻した SHA-256 が記録と同じなら、それに替える。書き出しの後に圧縮（K5-3）が終わると、`incoming/` の元画像は消えているため。
- 戻した後に、必ず `cytellect cloud replay-deletions --since <書き出しを始めた時刻> --apply`（K16-1）を、戻した DB に向けて動かす。その後に消した解析が、戻ったままにならないようにするため。
- `restore-workspace --workspace <番号>`：戻した別の DB から、`workspace_id` がその番号の行を、すべての表について（`workspaces` は `id` で）、いまの DB へ 1 つの取引で写す。いまの DB に同じ番号の行があれば止まり、`--replace` を付けた時だけ、いまの行を消してから写す。表の一覧は `api/db.py` の表の定義から作り、`workspace_id` のない表（`sessions`、`invitations` など）と、`usage_ledger`、`purges` は写さない。最後に、その解析だけ `settle_originals` を行う。
- `restore-files --workspace <番号>`：DB の `storage` と `outputs` が指す `key` のうち、保管先にないものを、バックアップの `.tar` から戻す。元画像は `fields/`、なければ `raw/` を見る。`.tar` の中は、名前ではなく `sha256` で探す。圧縮の前に写した画像（`codec` が `none`）は、`pack` してから DB の `key` に書き、`stored_bytes` が違えば行も直す。
- `verify [--workspace <番号>] [--sample 20]`：DB が指すオブジェクト（[契約 §5.1](contracts.md#51-名前) の 5 つの列。`job_attempts.outputs` は、成功した仕事のもの）と、保管先の一覧の大きさを比べ、`--sample` の数だけ取り出してハッシュ値を確かめる。`EXPORT_KINDS` は、期限の内のものだけを見る。食い違いの数と番号を出し、1 件でもあれば失敗で終わる。
- `restore-workspace`、`restore-files`、`verify` は、`CYTELLECT_ENVIRONMENT=production` では、`--yes-production` と、つないでいる DB の `service_flags.read_only` が真であることを求める。`restore-database` は、空の別の DB だけに書くので、`--yes-production` だけを求める（いまの DB が壊れて、読めない時に使うため）。本番で動かすのは、オーナーの許可を得てから。

戻し方の選び方（手順書に書く）。先に、夜間の処理を止める。

| 起きたこと | すること |
|---|---|
| 1 つの解析の中身を誤って変えた | 提供元の機能で指定の時刻の状態（2 日以内）を別の場所に戻して `restore-database --prepared` を動かすか、`restore-database` で書き出しを別の DB に戻す。`restore-workspace`、`verify --workspace` の順 |
| DB の全体が壊れた | 同じように別の DB に戻し、`replay-deletions`、`verify` に合格してから、つなぎ先を替える。戻した時点より後の編集は失われる |
| 保管先のファイルが足りない | `restore-files`、`verify` |

`labs/` のオブジェクトは上書きしない。掃除が消すのは、どの行も指しておらず、書かれてから 14 日を過ぎたものだけで、画像と結果の行は、できた後に指す先を変えない。そのため、14 日以内のどの時点の DB に戻しても、その DB が指すファイルは残っている。例外は、`incoming/` の元画像（`settle_originals` が直す）と、その間に消した解析（`replay-deletions` が消し直す）だけ。

**手順** 書き出し、`verify`、`restore-database`、`restore-workspace`、`restore-files`、手順書の順。

**試験**
- `tests/test_cloud_restore.py`（CI の `postgres-tests` と `fake_s3`、`fake_gcs`）：`test_a_dump_restores_the_same_rows`、`test_one_analysis_returns_without_touching_others`、`test_originals_compressed_after_the_dump_are_found_again`、`test_an_analysis_deleted_after_the_dump_stays_deleted`、`test_waiting_jobs_do_not_start_after_a_restore`（`--dump` と `--prepared` の両方）、`test_a_raw_copy_restores_a_compressed_original`、`test_verify_finds_a_missing_and_a_changed_object`。書き出し、全行の復元、1 解析の写し戻しは、手元の PostgreSQL 16 と公開画像の解析で試した（書き出し 0.1 秒、全行が一致、1 解析 101 行）。
- 手（検証環境、四半期ごと）：指定した時刻の状態に戻す（RS-01）。3 日前の書き出しと、同じ時点の画像をそろえる（RS-08）。空のアカウントから作り直す（RS-03）時も、この命令を使う。かかった時間を[様式](runbooks.md)に残す。

**完了の条件** RS-01 と RS-08 で、`verify` の食い違いが 0。3 日前に戻した後、その後に消した解析が残っていない。

**戻し方** RB-3 そのもの。誤って戻した時は、つなぎ先を元の DB に戻す（元の DB は、判定が終わるまで消さない）。

### W18 まとめてのダウンロード

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 3 | 3-1 | 中 | K12-3、W10-2 | なし |

**目的** 1 つの解析を、元画像と一緒に 1 つの ZIP で手元に写し、それだけで計算し直せるようにする。

**いまの動き** 書き出し（`api/app.py:816`、`run_region_export`）は、1 つの版について、測定表、輪郭、条件、統計を `analysis.zip` にまとめる。元画像は、選んだ時だけ入る。画像ごとに採用した版が違う時は、版の数だけ書き出す必要がある。

**変えるもの** 新規 `worker/archive.py`、`tests/test_workspace_archive.py`。変更 `api/app.py`（窓口）、`api/views.py`（`JobView.kind`）、`worker/child.py` と `services/showcase/src/cytellect_showcase/_executor.py`（仕事の種類）、`api/cloud/bundle.py`、`api/cloud/outputs.py`、`web/lib/api.ts`、W10 が作る解析の一覧の部品。型は `python3 scripts/dev.py contracts` で作り直す。

**仕様**
- `POST /v1/workspaces/{wid}/archive`、本文 `{"request_id"}`。応答は 202 と `{"job_id"}`。仕事の種類は `workspace-archive`、`revision_id` には解析の番号を入れる。同じ `request_id` なら同じ仕事を返す（`api/figure_render.py` と同じ形）。終わった解析が 1 つもなければ 409 `archive_empty`、`workspaces.bytes` が 3.5 GiB を超えれば 413 `archive_too_large`。
- 入れる版：採用中の版（`selection_at()` の `revision_id` と `target_revisions`）、終わった統計が使った版、いま選んでいる版（`active_revision`）。重なりを除く。

```text
README.md                     中身と、計算し直す手順
workspace.json                題名、実験の情報、採用の記録、版と仕事の一覧（AI との会話は入れない）
fields.csv                    画像の番号、表示名、群、実験回、元のファイルのハッシュ値
originals/<画像>/<名前>.tif     元画像。登録したファイルと 1 バイトも違わない
analyses/<版>.zip              版ごとの、いまの書き出し（元画像なし）
figures/<仕事>/…              図の仕事の figure.zip の中身
```

- 版ごとの書き出しは、いまの `run_region_export`（旧形式は `run_export`）を、作業のフォルダーに向けて呼ぶ。新しい形式を作らない。元画像は `ZIP_STORED` で 1 回だけ入れる。題名と表示名は `workspace.json` と `fields.csv` の中だけに書き、ZIP の中の名前には使わない。
- 束（K12-1）：入れる版ごとの、書き出しの束を合わせたもの。加えて、`workspaces` の題名、`workspace_analysis_specs`、`workspace_selections`、画像すべての `fields` の行と元画像、図の仕事と `figure.zip`。残すファイルは `result.json` と `archive.zip`。
- 保存は、K5-2 の `GET /v1/jobs/{jid}/files/{name}/link` で行う。`job_file` の名前の一覧に `archive.zip` を足す（`link` は、同じ一覧で確かめる）。
- 画面：解析の一覧の項目に「まとめてダウンロード」を置く。名前の下に「元画像、輪郭、測定値、統計、図」と中身を示す。押すと、できあがるまで「準備中」を出し、できたら保存を始める。期限は 14 日（K5-2）。`local` と公開デモでは出さない。
- 動かす所は、いつも `cpu`（元画像を含むので、東京では動かさない。例外は K22）。1 回の上限は 540 秒。

**手順** `worker/archive.py` と試験、窓口、束と残すファイルの一覧、画面の順。

**試験**
- `tests/test_workspace_archive.py`（CI）：`test_an_archive_alone_replays_every_analysis`。公開画像の解析から作った ZIP を別のフォルダーに開き、`replay_region_bundle(analyses/<版>, originals, …)` が、入れた版のすべてで、保存した値と一致する。`test_the_originals_are_the_registered_bytes`、`test_the_same_request_makes_one_archive`、`test_no_messages_or_owner_are_included`。手元の試作では、20 の版と元画像で 17 MB、20 版の計算し直しは 3.7 秒で、すべて一致した。
- 検証環境：ダウンロードした ZIP を、PC の Python で `README.md` のとおりに計算し直す。

**完了の条件** ダウンロードした ZIP だけで、手元で開き、計算し直せる。

**戻し方** RB-5。

### K22 統計、図、書き出しを東京で動かす

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-1 | 中 | K12-3、K6-2、K7、K23 | なし |

**目的** Modal が止まっていても、比較、図、書き出しを最後まで終えられるようにする。

**いまの動き** 統計（`run_statistics`）、図（`run_figure_render`、`run_publication_package`）、書き出し（`run_export`）は、解析と同じ作業プロセスで動く。`cloud` では、K12-3 のとおり Modal の CPU の台で動く。新しい比較は、統計の前に、複数の画像をまとめる解析（`POST /v1/workspaces/{wid}/region-cohorts`）を 1 件作る（`web/lib/workspace/comparison-adapter.ts` の `cohort`）。

**変えるもの** 変更 `api/cloud/worker_routes.py`、`worker/cloud/runner.py`、`api/app.py`、`web/lib/workspace/api-adapter.ts`、`web/lib/workspace/comparison-adapter.ts`、`web/components/workspace/review/ConnectedResults.tsx`、`web/components/workspace/review/ConnectedCsvResults.tsx`。新規 `api/cloud/inline.py`、`web/lib/workspace/run-job.ts`、`tests/test_cloud_inline.py`。`infra/Dockerfile.python`（段 `cloud-api` に図の書体）、`infra/cloud/run/api.json`。

**仕様**
- 置き場所 `pool` に `api` を足す。決めるのは、仕事を作る時の `job_queue.facts`（K6-1）。`CYTELLECT_API_JOBS=0` の時は、`claim` が、`api` の仕事を `cpu` の仕事として数えて渡す。0 に戻した時に、前に `api` と書いた仕事も進むようにするため（渡す時に、条件や `payload` を読んで決め直すことはしない）。`api` にする仕事：統計、数値の表、図、比較のために画像をまとめる解析（`config.cohort_sources` がある `analysis`）、元画像を含まない書き出しと、それを入れる論文用のまとめ。まとめる解析を入れないと、Modal が止まった時に、新しい比較を 1 つも作れない。`api` の仕事は、Modal の費用の台帳に書かない。
- 元画像を含む書き出し、それを入れる論文用のまとめ、まとめてのダウンロードは `cpu` のまま。東京で作ると、元画像の大きさの分だけ、東京から外への通信に料金がかかるため。ただし、作られてから 10 分たっても始まらない時は、下の `run` が東京で動かす（Modal が止まった時の備え）。束のファイルの元の大きさの合計が 3 GiB を超える仕事は、この時も `cpu` で待つ。
- `POST /v1/jobs/{jid}/run`（`cloud` だけ）：待っている `api` の仕事を、その依頼の中で動かす。Cloud Run は、依頼を受けている間しか計算を続けないため。
  - 新しい `job_queue.claim_one(conn, now, job_id)` が、その 1 件だけを `claim` と同じ値で `running` にする。`accept_analysis` と、研究室の同時の数（W07-1）も、`claim` と同じに確かめる。この窓口は、見るだけの間も、書き出しの種類なら受け付ける（K20-1）。続けて、K12-2 と同じ 4 つの処理（`start`、`heartbeat`、`outputs`、`finish`）を、HTTP を通さずに関数として呼ぶ。動かすのは、台と同じ `run_bundle`。終わったら 200 と仕事の状態。
  - 同時に動かすのは、1 つのインスタンスで 2 件まで（`CYTELLECT_API_JOBS=2`）。空きがない時、まだ東京で動かす条件に当たらない時、すでに動いているか終わっている時は、何もせず 200 と `{"state", "retry_after": 3}` を返す（202 にすると、K6-1 の層が `dispatch` を呼ぶ）。何回呼んでも、実行は 1 回。
- 画面：4 つの待つ所（`api-adapter.ts` の `waitJob`、`comparison-adapter.ts` の `accepted`、`ConnectedResults.tsx` の `waitJob`、`ConnectedCsvResults.tsx` の `wait`）が、仕事が `queued` の間、新しい `web/lib/workspace/run-job.ts` の `runJob(id)` を 3 秒に 1 回まで呼ぶ。応答は待たず、状態は、いまと同じ読み方で確かめる。`local` と公開デモでは呼ばない。
- 画面が閉じて依頼が切れた時：途中の仕事は、期限（240 秒）の後に待ち行列へ戻る。`tick`（K23）は、最後に、待っている `api` の仕事を 1 件ずつ動かす（Cloud Scheduler の時間切れを 600 秒に延ばす）。1 件の上限は、540 秒と、`tick` の残りの時間（始めてから 570 秒まで）の短いほうにし、切れたら `worker_interrupted` で待ち行列へ戻す。次の `tick` は、その仕事から始める。1 週間に、`tick` が動かした割合が 1% を超えたら、`run` の呼び出しを Cloud Tasks に替える作業を起こす。
- Cloud Run の設定：メモリー 2 GiB、同時 10、時間切れ 900 秒。作業の場所は、メモリーを使わない一時ディスク（`--add-volume=name=work,type=ephemeral-disk,size=10Gi` を `/work` に）で、`CYTELLECT_DATA_DIR=/work`。子プロセスの上限は 600 MB（`worker_memory_mb`）。
- メモリーの決め方：公開画像で、統計、代表画像のある図、元画像を含む書き出しを 2 件同時に動かし、インスタンスの最大の使用量を見る。80%（1.6 GiB）を超えたら `CYTELLECT_API_JOBS=1`、それでも超えたら 4 GiB にする。子が 600 MB を超えて止まった仕事は、`pool` を `cpu` に替えて 1 回だけやり直す。手元の測定では、1 件の最大が 238 MB から 315 MB。
- `CYTELLECT_API_JOBS` の既定は 0 で、その時は `api` を使わず、すべて Modal で動く。
- API のイメージには、図の日本語の書体がない（それまで API は図を描かないため、W20-1 は入れていない）。PC 版の Docker の段 `base` と同じ `fonts-noto-cjk` を足す。足りないと、図の日本語が、Modal の台で描いた図と違う字になる。

**手順** `inline.py` と `run` の窓口、`pool` の決め方（`facts` と `claim`）、`tick`、画面、検証環境でのメモリーの測定、`CYTELLECT_API_JOBS=2` の順。

**試験**
- `tests/test_cloud_inline.py`（CI）：`test_statistics_figures_and_exports_finish_without_modal`（RS-07 の CI の分。渡す側を、必ず失敗するものに替え、比較、図、書き出しまで終える。元画像を含む書き出しは、時刻を 10 分進めると終わる）、`test_ten_calls_run_a_job_once`、`test_a_third_job_is_told_to_wait`、`test_a_closed_screen_leaves_the_job_to_the_tick`、`test_too_much_memory_moves_the_job_once`、`test_turning_it_off_sends_waiting_jobs_to_the_workers`、`test_a_job_cut_by_the_tick_starts_first_the_next_time`。JB-10 と同じ比べ方で、Modal の台と同じ結果になる。
- 検証環境：`CYTELLECT_DISPATCH_MODE=off` にして、比較から書き出しまで終える（RS-07）。

**完了の条件** RS-07 に合格し、メモリーが上限の 80% 以内。

**戻し方** RB-5。`CYTELLECT_API_JOBS=0` で Modal に戻る。

### K21 Modal が止まった時の予備

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-11 | 小〜中 | K12-4、K22 | なし |

**目的** Modal が長く止まった時に、同じイメージを Cloud Run のジョブ（CPU は東京、GPU はシンガポール）で動かす。

**いまの動き** 台は Modal だけ。止まっている間、解析は待ち行列に残る。

**変えるもの** 変更 `api/cloud/spawner.py`、`worker/cloud/runner.py`（`--once`）、`api/cloud/ledger.py`（単価）、`api/workspace_runs.py`（使い回しの条件）、`tests/test_cloud_spawner.py`、手順書。新規 `infra/cloudrun_analysis.sh`（2 つのジョブを作る命令）。

**仕様**
- `service_flags` の `workers_on_cloudrun`（なければ偽）が真なら、`dispatch()` は、渡す時に `CloudRunSpawner` を使う。切り替えは手で行い（`cytellect cloud flag workers_on_cloudrun true --reason <文>`）、自動にしない（短い不調で行き来すると、GPU の種類が混ざるため）。
- `CloudRunSpawner.spawn(pool, ticket)`：`POST https://run.googleapis.com/v2/projects/<番号>/locations/<場所>/jobs/<名前>:run` を、メタデータサーバーで取ったトークンで呼び、環境変数 `CYTELLECT_TICKET` と `CYTELLECT_APP_BASE` だけを上書きする。`wake` は、`claim` の票で同じことをする。
- 台は、`runner --once` で環境変数の票を 1 件だけ処理して終わる。票、窓口、束、出力は Modal と同じ。元画像の圧縮（K5-3）だけは、東京から外への通信が増えるので、この間は渡さない。
- ジョブは 2 つ。やり直しは 0、時間切れは 600 秒。

| 名前 | 場所 | 大きさ | 同時の数 |
|---|---|---|---|
| `cytellect-analysis-cpu` | 東京 | 2 vCPU、4 GiB、`/work` は一時ディスク 10 GiB | 9 |
| `cytellect-analysis-gpu` | シンガポール | L4 1 枚、4 vCPU、16 GiB | 3（最初の割り当ての数） |

- GPU の上限は、L4 では 1 件 300 秒にする。検証環境の公開画像 18 枚で、1 件の最大の時間を 1.5 倍した値が 300 秒を超えたら、その値（上限 540 秒）にする。
- イメージは、`cloud-worker` と、K12-4 と同じ手順で作った GPU 用のもの。GPU 用のものは非公開なので、その環境の Artifact Registry に写して使う（この機能を有効にするのも、この作業で行う）。Cloud Run が鍵なしで読める GitHub のイメージは、公開のものだけのため。
- 1 つの実行の中に、2 種類の GPU の検出を混ぜない。切り替えた時、GPU の検出が 1 枚も終わっていない実行は、そのまま新しい側で続ける。1 枚でも終わっていて、まだ残りがある実行は `cancelled` にし、画面でもう一度実行してもらう。前の検出の使い回し（`advance_workspace_runs` の `previous_runs`。K9 の後は `api/earlier_results.py`）も、Cellpose の結果では、作った試行の `job_attempts.worker.gpu` が、いま使う側の種類と同じ時だけにする。使った GPU は、いまと同じ受領の記録に残る。
- 切り替える目安：`tick` の記録で、`waiting` が 1 以上、`running` が 0 の回が 6 回（1 時間）続く。戻す時は、動いている仕事が終わるのを待ってから値を替える。

**手順** `runner --once`、`CloudRunSpawner`、2 つのジョブ、手順書、検証環境での練習の順。

**試験**
- CI：`tests/test_cloud_spawner.py` で、呼び出しの形、票のほかに何も渡さないこと、途中で値を替えても 1 件が 2 か所で動かないこと、1 つの実行に 2 種類の GPU の結果が入らないこと。
- 検証環境（オーナーの許可が要る）：Modal の鍵を外して解析を始め、画面に理由が出て待つ。手順書どおりに切り替え、公開画像 18 枚が終わる（RS-06）。保管先の鍵を外した時も、送信と解析が待ち、理由が出て、鍵を戻すと続きから終わる。結果は、[試験 §1](tests.md#1-数値の差の基準)の B から D の基準の中。

**完了の条件** 手順書だけで切り替えと戻しができ、RS-06 に合格する。

**戻し方** `cytellect cloud flag workers_on_cloudrun false --reason <文>`。
