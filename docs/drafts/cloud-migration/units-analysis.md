# クラウド移行：作業の仕様（解析の計算と、測定の基準）

[実装計画](plan.md)の作業のうち、比べる基準、最初の測定、計算と起動の速さ、輪郭の修正、縮小画像、GPU の改善の仕様。1 つの節が 1 つの PR になる。進め方の決まりは[計画 §4](plan.md#4-進め方の決まり)、名前・値・形は[契約](contracts.md)、試験の番号は[試験](tests.md)、環境の操作は[手順書](runbooks.md)にある。

行番号は `757d2f60`。ずれていたら、書いてある関数か文で探す。

- 新しい計算の道（K8、K10、K13）は、`CYTELLECT_FAST_PATHS` を切ったまま合流する。PC 版で有効にするのは P1-1、前の道を消すのは P1-2。両方の道がある間は、CI が全部の試験を両方で動かす。
- 「試作」「手元」と書いた数は、公開画像だけを使い、CPU 4 コア（2.1 GHz）の共用の計算機で測った。確かめていないことは、作業ごとの「注意」に書いた。

### E1-1 比べる基準と、比べる道具

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-1 | 中（約 700 行） | なし | なし（道具と試験だけ） |

**目的** 配布中の PC 版が出す輪郭と数値を、公開画像で固定する。その後の変更が結果を変えていないことを、同じ道具で、手元、CI、検証環境、オーナーの PC のどこでも確かめる。K2-1、K4-1、K8-1 などの合流より先に入れる。

**いまの動き**
- `scripts/compare_showcase_seed.py` は、公開デモを作り直した時に、測定値を完全な一致で、統計を相対差 10⁻⁹ で比べる。輪郭の重なりと、結論の変化は比べない。
- `services/showcase/src/cytellect_showcase/build.py` の `prepare`（288 行）、`Workspace`（562 行）、`scenario`（862 行）が、公開画像の用意、解析、比較の統計を、画面と同じ依頼で行う。相手は、同じプロセスの中の API に限られる（`drain`、469 行）。
- `apps/web/public/showcase/seed.zip` には、登録済みの公開画像 72 視野の元画像、核の輪郭、測定値が入っている。手元で、このうち 36 視野を、中の画像と核の輪郭だけから、いまのコードで解析し直した。保存した 135,565 個の値と、すべて一致した。Fiji もダウンロードも要らない。

**変えるもの**
- 新規 `scripts/baseline.py`：`record`、`pack`、`compare`、`conclusion`、`csv` の 5 つの命令。
- 新規 `fixtures/public/baseline/`：`manifest.json`、`outlines.npz`、`values.json.gz`、`results.json.gz`。合わせて 3 MB 以内（`actd` の 18 視野で、輪郭 0.24 MB、値 0.41 MB と測った）。
- 新規 `tests/test_baseline.py`。変更 `services/showcase/src/cytellect_showcase/build.py`（`drain`）、`fixtures/public/allowlist.json`（`outlines.npz` を足す）、`docs/validation.md`（基準の作り方と使い方）。

**仕様**

画像の組。どれも登録済みの公開画像だけを使う。一覧の場所は、上の 5 つが `services/showcase/datasets/`、下の 3 つが `fixtures/public/`。

| 組 | 一覧 | 画像 | 動かすもの | CI |
|---|---|---|---|---|
| `actd` | `zenodo-6643470-nucleolar.json` | 18 視野、640 × 640 画素、3 染色 | 核、NPM1 で決める核小体、核質。背景は「原値」と「自動」。比較の統計 | 使う |
| `cisplatin`、`oxaliplatin` | `zenodo-6643470-cisplatin.json`、`zenodo-6643470-oxaliplatin.json` | 18 視野ずつ | 同じ。背景は「自動」だけ | 使わない |
| `plk1` | `cpg0016-jump-source13-plk1.json` | 18 視野、1280 × 1080 画素、1 染色 | 核。背景は「原値」と「自動」。比較の統計 | 使う |
| `large` | `zenodo-6643470.json` | 6 視野、1536 × 1536 画素、2 染色 | 核、核小体（NPM1 と、核染色の暗い所の 2 通り）、核質。背景は「原値」 | 使わない |
| `bbbc013` | `bbbc013/manifest.json` | 3 視野 | 核 | 使う |
| `bbbc039` | `bbbc039/manifest.json` | 5 視野 | 核 | 使う |
| `nuclear-scale` | `nuclear-scale/manifest.json` | 1 視野 | 核 | 使う |

1. 上の 5 つは `prepare` が作る TIFF を使う。下の 3 つは、`fixtures/public/` にある TIFF をそのまま使い、ファイル名と染色を `scripts/baseline.py` の表 `SETS` に書く。Fiji が要るのは、核を検出し直す `record` だけ。核小体（NPM1、暗い所）、核質、測定、統計は Python だけで動く。CI は、保存した核の輪郭を使うので、Fiji を使わない。GPU の検出の基準は M1-2 が足す。
2. `record` は、画像の登録から統計までを動かし、結果のフォルダーを書く。相手は 3 通り。

   ```sh
   B="uv run python scripts/baseline.py"
   $B record --here --output <リポジトリの外> --cache <画像の置き場所> [--sets actd,plk1]   # このプロセスの中で動かす。CYTELLECT_FIJI_EXECUTABLE が要る
   $B record --api http://127.0.0.1:8001 --origin http://127.0.0.1:3087 --invite <招待の文字列> --output … --cache …   # Docker 版
   $B record --api http://127.0.0.1:<番号> --local --output … --cache …                       # 導入した Windows 版（verify_installed_regions.py:177-180 と同じ入り方）
   ```

   - `Workspace` に、`httpx.Client` を持つ `Api` を渡す。`drain(api, wid=None)` は、`api.app` がなければ、`GET /v1/workspaces/{wid}/runs` と `/jobs` を 1 秒ごとに読み、動いている仕事がなくなるまで待つ形にする。
   - 輪郭は、`POST /v1/revisions/{rid}/export` の ZIP の `masks/<画像>/labels.npy` から読む。`mask_sha256` と合わなければ止める。
3. 保存する形。画像、画素、パスは入れない。番号（UUID）は、一覧の視野の名前に置き換える。

   | ファイル | 中身 |
   |---|---|
   | `manifest.json` | `{"schema": "cytellect-baseline/1", "release": {"tag", "commit"}, "software", "engine", "machine": {"cpu", "flags", "os"}, "recorded", "recipes", "fields", "files"}`。`fields` は、視野ごとの入力の SHA-256。`files` は、残りの 3 つの SHA-256 |
   | `outlines.npz` | 名前 `<組>/<視野>/<領域>`、`uint32`。背景が違っても同じ輪郭なので 1 回だけ。`<領域>` は `nuclei`、`nucleoli`、`nucleoplasm`、核染色の暗い所で決めた分は `nucleoli-dark`、`nucleoplasm-dark` |
   | `values.json.gz` | 名前 `<組>/<視野>/<領域>/<背景>`（`<背景>` は `raw` か `automatic`）：`mask_sha256`、`status`、`failure`、`rows`、`backgrounds`、`summary`（核ごとの要約）、`exclusions` |
   | `results.json.gz` | 名前 `<組>/<比較の名前>`（`build.scenario` と同じ。`comparison`、`companion-<指標>`）：`estimates`、`comparisons`、`unit_summary`、`counts`、`missingness` |

4. 比べ方。段は[試験 §1](tests.md#1-数値の差の基準)の A から E。

   | 段 | 計算 |
   |---|---|
   | A | 入力の SHA-256、輪郭の全画素、領域の番号、`area_px`、`touches_border`、欠測の理由、除外、群が同じ |
   | B | 差の絶対値が、限度 × 尺度以下。限度は、測定値 10⁻¹²、統計 10⁻⁹。尺度は、比べる 2 つの値のうち大きいほう。`_corrected` で終わる列は、同じ行の引く前の値（`mean_corrected` なら `mean`）も含めた最大。`log2_` で始まる列は 1。差し引いてほぼ 0 になった値で、割合が意味を失うのを防ぐ |
   | C | 視野ごとに、個数が同じで、面積の合計の差が 0.02% 以内。加えて、全部の視野を合わせて、基準の核の 99% 以上が、対応する核と 0.99 以上重なる |
   | D | 視野ごとの個数の差の絶対値の合計が、基準の個数の合計の 1% 以内。重なりの一致（全部の視野を合わせて 1 つの値）が 0.99 以上 |
   | E | 比べた 2 群の差の変化が、実験回のばらつき（基準の側の値）の 10 分の 1 以下。加えて、実験回ごとの差の向き（対応のない比較では、差の向き）と、検定があれば、p 値が 0.05 のどちら側か、95% 信頼区間が 0 を含むかが同じ |

   - 重なりは、共通の画素数 ÷ 合わせた画素数。大きい順に 1 対 1 で対応させる。D の「重なりの一致」は、対応した組の共通の画素数の合計 ÷（対応した組の合わせた画素数の合計 + 相手のない領域の画素数の合計）。
   - E の「差」は、対応のある比較では `estimates.runs[].difference` の平均、対応のない比較では `estimates.groups[].mean` の差（介入 − 対照）。`estimates.difference` は、検定のない比較では値がないので使わない。「ばらつき」は、対応のある比較では `estimates.runs[].difference` の標準偏差（`ddof = 1`）、対応のない比較では `estimates.groups[].sd` の小さいほう。実験回が 1 つだけなら「判定できない」とし、合格にしない。
5. `compare` は A から D、`conclusion` は E。

   ```sh
   $B compare fixtures/public/baseline <フォルダー> --outlines exact        # 保存した輪郭から測り直した時（A と B）
   $B compare fixtures/public/baseline <フォルダー> --outlines cpu --judge ABC   # 核を検出し直した時
   $B conclusion fixtures/public/baseline actd/comparison <CSV のフォルダー>   # W23 の通しの試験（EQ-05）
   python3 scripts/baseline.py csv <PC 版で保存した CSV> <Web アプリで保存した CSV>   # オーナーの PC。標準ライブラリだけで動く
   ```

   - `--outlines` は、輪郭をどの段で比べるかを決める：`exact` は A、`cpu` は核の輪郭を C、`gpu` は核小体と細胞の輪郭を D。C か D で比べる領域では、A のうち輪郭の画素、番号、`area_px`、`touches_border` を比べない。その領域から作った領域（核を検出し直した時の核小体と核質）も、元の輪郭が違う視野では比べない。測定値（B）は、輪郭が基準と全画素で同じ視野だけで比べ、比べた視野の数を出す。
   - `--judge` の既定は `AB`。C から E の基準が承認されるまで（手順 0-3）、ほかの段は差を出すだけで、合否に入れない。
   - `conclusion` が読むのは、統計の書き出しにある `estimates-runs.csv`、`estimates-groups.csv`、`estimates.csv`（区間）、`comparisons.csv`（p 値）。どれも BOM 付き。いまの基準の組は、実験回の独立を確かめていないので検定がない。p 値と区間の条件は、作った数値で試験する。
   - 記録した組の中で視野が欠けていれば、違いとする。わざと一部の視野だけを記録した時は `--partial` を付ける。組、領域、背景を丸ごと記録していなければ、一覧に出すだけにする。
   - 合格なら終了コード 0。不合格なら 1 と、違いの先頭 60 件（組、視野、領域、列、2 つの値）を出す。
6. `csv` は、非公開のデータを手元で比べるためのもの。どちらにもフォルダーを渡せば、同じ名前の CSV を全部比べる。名前に画像の番号が入るもの（`region-partition-<番号>.csv`）は、中身が最もよく合うものどうしを比べる。
   - 2 つの版では、画像と版の番号が違う。番号、ハッシュ値、JSON、`methods` の列は比べない。残りの文字の列が同じ行どうしを、数値の列の小さい順に対応させる。行の数が違えば、その数を出す。
   - 製品が書く 17 種類、51 個の CSV（公開デモの中のもの）で試した。番号を付け替え、行を混ぜても全部の行が対応し、1 つの値の 100 万分の 1 の変化を見つけた。
   - 出すのは、CSV の種類、行の数、一致した数、列ごとの最大の相対差、10⁻⁹ を超えた数だけ。値、群の名前、ファイル名、フォルダー名は出さない。製品の数値の列ではない列は、名前ではなく位置で出す（列名が群の名前のことがあるため）。出た文字は、そのまま報告に使える。
7. 基準を作る手順（EQ-01）。いちばん新しい配布版のタグを使い、`manifest.json` に残す。

   ```sh
   git worktree add ../cytellect-released <いちばん新しい配布版のタグ> && cd ../cytellect-released
   export CYTELLECT_RUNTIME_DIR=/unused      # Compose の必須の変数。実際の置き場所はボリューム（docs/docker-desktop.md）
   export CYTELLECT_CODE_REVISION=$(git rev-parse HEAD)      # 版を manifest.json に残す
   C="docker compose --project-name cytellect-baseline -f compose.yaml -f infra/compose.desktop.yaml"
   $C up -d --build --wait --wait-timeout 300 api worker && $C exec -T api cytellect invite --hours 24
   ```

   続けて、作業中のフォルダーから `record` を 2 回行い、`compare <1 回目> <2 回目> --outlines exact` で、値まで 1 つも違わないことを確かめる。違いがなければ `pack <1 回目>` で `fixtures/public/baseline/` に置く。`pack` は、全部の組の全部の視野がそろっていない記録を断る。
8. 基準を作り直すのは、計算の版を上げて結果を意図して変えた時だけ。まだ配布されていない変更なので、その PR のコミットで作る（`release.tag` は空になる）。PR に、理由と `compare` の結果を書く。試験を通すために作り直さない。

**手順** (1) `compare` と、小さい数値の配列での試験。(2) `drain` と `record`。(3) `actd` を `--here` で 2 回。(4) Docker 版で全部の組を 2 回、`pack`。(5) `tests/test_baseline.py`。(6) `csv`、`conclusion`、文書。

**試験** `tests/test_baseline.py`（CI、Fiji なし）
- `test_saved_nuclei_give_the_baseline`（EQ-02）：画像は `seed.zip` と `fixtures/public/` から、基準の SHA-256 で探す。`cytellect_worker.regions.detect_nuclei` を、保存した核の輪郭を返す関数に替え、`Workspace.run` で核小体、核質まで動かす。核小体と核質の輪郭は A、値は B。K8-1 の後は、`CYTELLECT_FAST_PATHS` が `,` と 3 つ全部の 2 通りで動かす。手元の 1 コアで、`actd` の 2 つの背景が、前の道で約 45 秒、新しい道で約 20 秒。
- `test_the_reference_experiment_keeps_its_conclusion`（EQ-05 の CI の分）：`actd` の比較の統計が B と E。
- `test_each_level_fails_just_over_its_limit`：段ごとに、限度のすぐ内側と外側。
- `test_the_csv_comparison_prints_no_value`：目印の群の名前と値を入れた 2 つの CSV で、出力に目印がない。行の順と番号を変えても一致する。
- `test_the_files_match_the_manifest`：SHA-256 と、入力がすべて登録済みであること。
- 検証環境（オーナーの許可が要る）：M1-1 の `cpu` が、`open_set` と `measure` をクラウドの台の中で動かして同じ形の結果を返し、EQ-02 と EQ-03 を `compare` で判定する。
- 命令：`uv run pytest tests/test_baseline.py`

**完了の条件** 同じ計算機で 2 回動かし、差がない（EQ-01）。CI が、`packages/` か `services/` を変えるたびに EQ-02 を確かめる。

**戻し方** なし（道具と試験だけ）。

**注意**
- 計算機の種類が変わると、最後の桁が変わる（[試験 §1](tests.md#1-数値の差の基準)）。違う計算機の間では、値の完全な一致を求めない。
- 2026-12-24 に、配布版 `v0.1.0-local.65` の Docker 版で全部の組を記録した（4 つのファイルで 1.78 MB）。確かめていないこと：導入した Windows 版での `record`、ほかの種類の計算機。

### E1-2 統計を、公表された検証用のデータで確かめる

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-1 | 小（約 200 行） | なし | なし |

**目的** 統計の計算が、ほかの人が公表した答えと 9 桁以上合うことを、CI で毎回確かめる（EQ-06）。

**いまの動き** `tests/test_statistics_reference.py` と `tests/test_common_unit_inference.py` は、式から独立に導いた答えと比べる。公表された検証用のデータは使っていない。

**変えるもの** 新規 `fixtures/public/statistics/reference.json`（データ、公表された値、出典）、`tests/test_statistics_published.py`。変更 `docs/common-statistics.md`（使ったデータと、合った桁）。

**仕様** 手元で、いまのコードに入れた結果。

| 確かめる関数 | データ | 公表された値 | 合った桁 |
|---|---|---|---|
| `comparison_estimates._group` の平均と標準偏差 | NIST の Lew（200 個） | −177.435、277.332168044316 | 15 |
| 同じ | NIST の Michelso（100 個） | 299.8524、0.0790105478190518 | 13 |
| `compare_common_units(…, "welch-t")` | NIST の AtmWtAg（24 個ずつ 2 群） | 分散分析の F が 15.9467335677930。群の大きさが同じなので、t の 2 乗と等しい | そのまま 8.5、全部から 107.868 を引くと 14.9 |
| `correlate_common_units(…, "pearson")` | NIST の Norris（36 組） | 決定係数 0.999993745883712 が、相関係数の 2 乗と等しい | 15 |
| `correlate_common_units(…, "spearman")` | Hollander と Wolfe（1973）のマグロの明るさ（9 組） | 0.6 | 全部 |
| `compare_common_units(…, "wilcoxon")` | 同じ本の治療の前後（9 組） | 両側の p 値 10/256 | 全部 |
| `compare_common_units(…, "mann-whitney-u")` | 同じ本の膜の透過（10 個と 5 個） | U = 35、両側の p 値 764/3003 | 15 |
| `omnibus_common_units(…, "kruskal-wallis")` | 同じ本の粘膜の運搬（5、4、5 個） | H = 27/35 | 15 |

- 合格は、相対差 10⁻⁹ 以下。ただし、AtmWtAg をそのまま入れた時だけは 10⁻⁸ 以下にする。先頭の 7 桁が同じ値ばかりなので、平均どうしを引いた時点で、倍精度では 9 桁に届かない。107.868 を引いた同じデータでは 9 桁を求める。
- NIST のデータは、米国立標準技術研究所の Statistical Reference Datasets（`https://www.itl.nist.gov/div898/strd/`）から取り、行の番号も残す。本の例は、数値と書誌だけを残す。
- Welch の分散分析と、対応のある t 検定には、9 桁の公表値が見つからなかった。いまの、独立に導いた式との比較を続ける。

**試験** `tests/test_statistics_published.py::test_published_reference_values`（表の行ごと）。命令は `uv run pytest tests/test_statistics_published.py`。

**完了の条件** 表の全部が合格し、CI で毎回動く。

**戻し方** なし（試験だけ）。

### M1-1 最初の測定の道具：CPU の台、往復、保管先

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-3 | 中（約 700 行） | E1-1。動かす時は、手順 1-2 のアカウントと、オーナーの許可。`network` と `storage` は W20-1 も | なし |

**目的** クラウドの速さを公開画像で測り、台の数、仕事の渡し方、保管先、起こす時を、先に決めた規則で決める。道具は先に作り、許可が出るまでクラウドでは動かさない。

**いまの動き** `scripts/benchmark_run.py` は、手元で 18 視野の時間を測る。クラウドの起動、往復、保管先を測る道具はない。

**変えるもの**
- 新規 `infra/modal_measure.py`：測定だけのアプリ `cytellect-measure`（環境 `staging` だけ）。置いておかず、命令が動いている間だけ動かす。CPU の台の設定は、K12-3 の `Cpu` と同じ値にする。
- 新規 `scripts/cloud_measure.py`：`plan`、`start`、`cpu`、`dispatch`、`network`、`storage`、`decide`。
- 新規 `tests/test_cloud_measure.py`。変更 `runbooks.md`（[§18](runbooks.md#18-クラウドの速さを測る)。動かし方と戻し方）、`tests/shard_weights.json`。

**仕様**
1. 共通の決まり。
   - `plan` は、通信をせずに、呼び出しの数、台の数、台を使う秒数の上限を命令ごとに出す。これをオーナーに示して許可を得る。ほかの命令は `--limit-container-seconds <許可された秒数>` がなければ始めない。見込みがこれを超える時も、始めない。
   - 秒数は、起こりうるいちばん多い場合で数える。1 回の呼び出しは、起動 180 + 実行の上限 600（`dispatch` は 30）+ 次を待つ 10 + 止まるまで 40 秒。自動のやり直しは 0 回。Modal で動かす命令には、イメージの組み立ての 1,800 秒を足す。動いている間も数え、見込みを超えうる呼び出しは渡さない。3 回続けて失敗したら、その命令を止める（`network` と `storage` では、その種類の測定だけを止める）。
   - `start` と `cpu` は、`--once` を付けると、1 台だけで 1 回ずつ動く。道具を試す時に使う。
   - 使う画像は、E1-1 の `actd` と `large` だけ。結果と画面に、アカウント、住所、環境の名前、呼び出しの番号を出さない。会社が返したエラーの文は、短いコードに替える。
   - 出力は 1 回ごとに 1 行の JSON：`{"schema": "cytellect-measurement/1", "kind", "at", "run", "parts": {"<部分>": 秒}, "ok", "code", "machine": {"cpu", "gpu"}, "version"}`。`run` は回の名前（`cold/1` など）、`version` は測ったコードのコミット。`start` と `cpu` には、台の `CYTELLECT_FAST_PATHS`（`fast_paths`）も付ける。変更が残っているフォルダーからは、`--once` の時だけ測れる。`--output` のフォルダーに、種類ごとの `.jsonl` を置く。結果はリポジトリに入れず、集計だけを PR に書く。
   - 命令が途中で終わる時は、Ctrl+C でも、端末が閉じても、失敗でも、出した呼び出しを台ごと取り消し、アプリを終えてから終わる（`nohup` を付けた時は、端末が閉じても続ける）。アプリを手で止める命令を、始まった時と終わりに出す。終了コードが 0 になるのは、全部の回を記録し、失敗が 1 つもない時だけ。
2. イメージは、`infra/modal_measure.py` が作業中のフォルダーから作る。`infra/Dockerfile.python` の段 `base` の行をそのまま使い（`uv sync --frozen --no-dev --no-editable`）、`scripts/fiji_setup.py` の Fiji と、`scripts/baseline.py` が使う `httpx`（ロックファイルの版）を足す。Git が無視するファイル（手元の設定など）は写さない。K10 と K8-1 から K8-3 が `main` に入るまでは、いまの道すじで測って道具を直す。入った後に、K10 の準備を足し、`CYTELLECT_FAST_PATHS` に 3 つを入れて `start` と `cpu` をもう一度動かす。台の数、起こす時、PF-01 の秒数は、2 回目の値だけで決める（`decide` は、3 つの道すじを入れていない台の記録では、これらを「決めない」とする）。Fiji を含むので、公開の場所に置かない。
   - アプリは、置かずに命令の間だけ動かす。置いたアプリでは、起動に失敗した台を、Modal が止まらずに起こし直す。命令の間だけのアプリは、この PC が落ちた時も、Modal が終わらせる。
   - K12-3 が置いた台（`cytellect-analysis`）を測る引数は、その台ができてから足す。台の `run` は値を返さないので、何を読んで秒数にするかを、その時に決める。

| 命令 | 回数 | 残す時間 | 規則 |
|---|---|---|---|
| `start`（PF-07） | 40 回。台が 0 になってから次を始める | 渡す、台が動き始める、Python の読み込み、Fiji の起動、付属の画像での 1 回目の答え、全体 | 渡してから 1 回目の答えまで（全体）を、短い順に並べた 38 番目が 14 秒以内なら合格。外れたら、いちばん長い部分から直す（K10）。合格するまで、PF-01 の「止まった状態」の秒数を決め直さない |
| `cpu` | 3 つの台で、`actd` の全部と、`large` の 1 番目の視野を 1 回ずつ（`baseline.py` の `images`、`open_set`、`measure` を直接呼ぶ。`large` は、`compare` に `--partial` を付ける） | 背景「原値」の仕事の、領域ごとの秒数と CPU 秒、続けて終える秒数。画像 1 枚の仕事の最大の秒数。最大のメモリー（子プロセスと Java の合計）。E1-1 の形の結果も返す | 下の 3 と 4 |
| `dispatch` | 0.5 秒で終わる空の仕事を 54 件、9 台まで。`push` の形で | 台ごとの、1 件の終わりから次の始まりまで。渡す失敗の数 | 中央値が 1.0 秒以内で、失敗が 1% 以下（54 件では 0 件）なら `push`。どちらかを外れたら `pull`。K12-3 で本物の道を測り、同じ規則でもう一度決める |
| `network` | 200 回ずつ | Modal の台から入口を通した API（`POST /v1/internal/worker/start`）、東京の Cloud Run から DB（`SELECT 1`） | 台から API までの中央値の 3 倍（`start`、`outputs`、`finish`）が 1.5 秒を超えたら `pull`。DB の中央値が 5 ミリ秒を超えたら、K15 を段階 2 に早める |
| `storage` | 場所ごとに、25 MB の PUT、5 MB の GET、0.1 MB の GET を 50 回ずつ、25 MB の PUT の 18 本同時を 5 回 | 最初の 1 バイトまで、終わりまで（18 本同時は、全部が終わるまで）、失敗の数 | 下の 5 |

   どの命令でも、95% の値は、短い順に並べた ceil(0.95 × 回数) 番目。失敗した回は、いちばん長いものとして数える。`dispatch` と `network` のどちらかが `pull` なら `pull` にする。
   - `start` の「台が動き始める」は、PC と台の 2 つの時計の差を含む。長い部分を探す時だけに使い、合否は全体だけで決める。
   - `network` は、台が使う窓口に、通らない票で依頼する。API は、何もせずに断る。`/v1/ready` を使わないのは、入口が答えを 10 秒使い回すため（[契約 §8.2](contracts.md#82-入口servicesapp-workerの振り分け)）。API が付ける `X-Cytellect-Version` のない答えは、失敗とする。
   - `storage` の GET は、書いた 25 MB のファイルの先頭だけを、`Range` で読む。書けなかったファイルは読まず、書けたものをくり返し読む（PUT の失敗を、GET の失敗としても数えないため）。1 つの場所で 3.5 GB を書き、終わりに消す。
3. CPU の台の数。`S` は `start` の 38 番目、`W` は、起きている 1 台が、背景「原値」の 54 件（18 視野 × 3 つの領域）を続けて終える秒数（3 回の最大）。`n = ceil(W ÷ (60 − S − 5))`。5 秒は、往復と転送の余裕。`n` が 9 以下なら、資料の 9 のまま。10 から 27 なら、その数を検証環境の `CYTELLECT_CPU_CONTAINERS` にする。本番は、K12-3 の表の値と `n` の大きいほう。PF-01 と PF-08 の秒数は、規則に収まれば変えない。`n` が 27 を超えるか、`S` が 55 秒以上の時だけ、CPU だけの「全部」を ceil(S + W ÷ 27 + 5) 秒にした案をオーナーに示す。
4. 1 回の上限。画像 1 枚の仕事の最大が 90 秒を超えたら、`run_seconds` の 180 秒では余裕が足りない。[契約 §6.1](contracts.md#61-状態と期限)の値を直す PR を先に出す。最大のメモリー（記録の `peak_rss_mb`）が 3.2 GiB（4 GiB の 8 割）を超えたら、`memory` を `(6144, 7168)`、`worker_memory_mb` を 6144 にし、K6-2 の単価も直す。
5. 保管先（R2 と Tigris の東京）。測る場所は、日本の回線の PC、東京の Cloud Run、Modal の台の 3 つ。
   - 先に、要る機能を確かめる：`If-None-Match: *` を付けた PUT と、それを含む署名付きの住所、14 日の削除の防止、`app` の住所だけを許す CORS。Tigris に 1 つでも足りなければ R2。`--from pc` の時に、道具が両方で確かめる。14 日の削除の防止は、消した後も、前の版として中身が残り、その版を消せなければ満たす（オーナーの判断）。R2 は DELETE を断る。Tigris の Object Lock は、DELETE を受けて前の版を残す。R2 で外れたら、道具か設定の誤りなので、何も決めない。混み合っている（429）、保管先の側の失敗（500 番台）、答えがない、のどれかなら、機能については何も言えないので、記録せずに止まる。
   - そろっていれば、Tigris の失敗の数が R2 以下で、「終わりまで」の 95% の値が、3 つの場所と読み書きの種類の組み合わせのすべてで、R2 の 1.2 倍以内なら Tigris。1 つでも外れたら R2。Tigris を先に選ぶのは、置き場所が東京に決まるため。Tigris に決まった時は、既定の保持が保管先の全体にかかり、`incoming/` の消した中身も 14 日残って保存料がかかるので、[契約 §5.1](contracts.md#51-名前)の削除の防止と、前の版を消す処理を先に決め直す。R2 の 95% の値が失敗になった組（50 回のうち 3 回、18 本同時は 5 回のうち 1 回）があれば、比べる元がないので、決めない。
6. 台を起こす時（W15）。画像を選んだ時に 1 回起こす。`S` が 3 秒を超えていれば、解析の画面を開いた時にも 1 回起こす。
7. `decide <フォルダー>` は、上の規則だけで、設定の名前、値、もとの数を表にする。人が値を選ぶ引数は作らない。要る回が 1 つでも欠けている時、同じ回が 2 つある時、1 つの設定を決める記録（2 つの命令にまたがるものは、その両方）に 2 つ以上のコミットが混ざっている時は、その設定を決めず、理由を書いて、終了コード 1 で終わる。

**手順** (1) `plan`、`decide` と、偽の記録での試験。(2) `infra/modal_measure.py`。(3) 許可を得て `start` と `cpu` を 1 回ずつ動かし、道具を直す。(4) 全部を動かし、`decide` の表を PR に書く。(5) K8、K10、K12-3 の後に、`start` と `cpu` をもう一度動かし、この値で決める。

**試験** `tests/test_cloud_measure.py`（通信なし）：規則ごとに、境目の内側と外側の記録から、決まる値が正しい。欠けた記録と壊れた記録からは、何も決まらない。`plan` の合計が上限を超えると、何も呼ばずに止まる。Ctrl+C でも失敗でも、出した呼び出しが取り消される。出力に、住所と番号がない。`infra/modal_measure.py` の値が、K12-3 の表と同じ。`fiji` の印が付いた 1 件は、台の中で動くものを手元の Fiji で動かし、公開画像 1 枚の結果を E1-1 の基準と比べる。命令は `uv run pytest tests/test_cloud_measure.py`。

**完了の条件** 台数、保管先、渡し方、起こす時、PF-01 と PF-08 の秒数を、規則で決めて記録した（手順 1-3）。

**戻し方** 命令が終わると、アプリも終わる。残った時は、画面に出た命令で止める。保管先とジョブの片付けは[手順書 §18](runbooks.md#18-クラウドの速さを測る)。

**注意**
- この作業では、クラウドを 1 度も動かしていない。手元では、Modal の部品（1.6.2。台の入口も含む）を代わりのサーバーにつなぎ、`start --once`、`cpu --once`、`dispatch` を最後まで動かした。`cpu` の結果は、E1-1 の基準と、輪郭の全画素と値のすべてが同じだった。
- `cpu` は、`actd` の 1 組を 1 回の呼び出し（600 秒まで）で終える。手元では `W` が 57 秒で、全体が 266 秒だった。クラウドで `W` が約 120 秒を超えると、`time_limit` で失敗し、何も決まらない。その時は、組を分けて測る形に直す。
- 確かめていないこと：Modal が手元のファイルからイメージを作ること（作れない時は、W20-2 が作る非公開のイメージを待って測る）。Modal の操作を禁じた台（`restrict_modal_access`）が、大きい入力（`cpu` の画像は 44 MB）を受け取れること。前の台がなくなったことを、Modal の統計で見分けられること（`start`）。Cloud Run のジョブと、2 つの保管先。

### M1-2 最初の測定の道具：GPU

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-3 | 中（約 450 行） | M1-1 | なし |

**目的** GPU の種類ごとの速さと、結果の違いを測り、どの GPU を何台使うかを決める。

**いまの動き** GPU のサーバーは L4 か A10 の 1 台（`infra/modal_cellpose.py:36-40`）。2 つの種類で結果が同じことは、まだ確かめていない（`docs/cloud-gpu.ja.md`）。

**変えるもの** `infra/modal_measure.py`（クラス `Gpu`。種類を引数で選ぶ）、`scripts/cloud_measure.py`（`gpu`）、`scripts/baseline.py`（組 `cellpose`）、`fixtures/public/baseline/`（足せるのは、合わせて 3 MB までの残りの約 1.2 MB）、`tests/test_cloud_measure.py`。

**仕様**
1. イメージは、公開済みの `infra/modal_cellpose.py` の `IMAGE` と同じダイジェスト。台の中で `engines/cellpose/server.py` を起こし、同じ台の中から呼ぶ。計算は、いまの版のまま。
2. 画像は 6 枚：BBBC013 の 3 視野（核の染色を、細胞の検出 `cellpose-sam` 4.0.0 で画像全体）、4DN の NCL の 1 視野（`fixtures/public/nucleolar/manifest.json`。核は StarDist、検出は `cellpose-sam-ncl-parent` 4.3.0）、`large` の 2 視野（一覧の 1 番目の未処理と、4 番目の ActD。NPM1 を同じ検出で）。
3. L4、A10、L40S のそれぞれで、冷えた台 3 回と、続けて 3 回。残すのは、`/health` が返るまで、モデルの読み込み、画像ごとの秒数、ネットワークの呼び出しの数と秒数、GPU の名前、生のラベル。
4. 規則。順に当てはめる。
   1. L4 の生のラベルを基準（組 `cellpose`）にする。A10 と L40S を、E1-1 の D で比べる（EQ-04）。外れた種類は使わない。
   2. 続けて 3 回の、全部の画像の秒数の 95% の値（M1-1 と同じ数え方）を `t`、冷えた台 3 回の「`/health` が返るまで」と「モデルの読み込み」の合計の最大を `s` とする（モデルは、最初の依頼で読み込まれるため）。`s + ceil(18 ÷ 4) × t + 40` が 150 秒以内の種類だけを残す（40 秒は CPU の工程の分）。
   3. 残った種類のうち、`t × 1 秒の単価` がいちばん小さいもの。単価は、測った日の公式の価格表で読む（値は別紙）。同じくらい（差が 10% 以内）なら、速いほう。
   4. 台の数は、2 の式の 4 を 1 から順に増やし、150 秒に収まるいちばん小さい数。4 で収まらなければ、値を示してオーナーに決めてもらう。
   5. `t` が 60 秒を超える画像があれば、GPU の工程の上限（180 秒）に余裕がない。[契約 §6.1](contracts.md#61-状態と期限)を先に直す。

**試験** `tests/test_cloud_measure.py`：規則 4 の各段。`Gpu` のイメージが `IMAGE` と同じ。

**完了の条件** GPU の種類と台数を決め、K12-4 の `Gpu` と K6-2 の単価に入れる値を PR に書き、L4 の生のラベルを基準に足した。

**戻し方** M1-1 と同じ。

**注意** 4DN の元画像はリポジトリに置けない。測る時に出どころから取り、SHA-256 を確かめる。置いてよいのは、出どころを書いた計算の結果だけ。ここに書いた時間の見込みは計算で、測っていない。

### K8-1 切り替えと、測定を囲みの中だけで計算すること

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-6 | 中（約 650 行） | E1-1 | 切り替えを切ったまま合流するので、動きは変わらない。有効にするのは P1-1 |

**目的** 領域を 1 つ測るたびに画像全体を読むのをやめ、その領域を囲む長方形の中だけを読む。結果は 1 ビットも変えない。新しい計算の道を、配布の前に確かめるための切り替えも作る。

**いまの動き**
- #359（757d2f60）が、核ごとの要約（`analysis/compartment_summary.py:24-60` の `compartment_regions` と `compartment_summary`）を、囲みの中だけで計算する形に直し、もう配布している。公開画像の 2304 × 2304 画素の 1 視野、28 核で、確かめを含めて 1 視野 66 ミリ秒、1 染色 2 ミリ秒。ここは直さない。
- #362（86b0278f）が、下の表の上の 2 行（`region_measurement_v2.py` の原値と自動の背景、`regions.py` の確認した背景）も、囲みの中だけで計算する形に直した（`analysis/masks.py` の `region_boxes`）。もう `main` に入り、前の道は残っていないので、この 2 行に切り替えは要らない。K8-1 に残るのは、切り替え（`analysis/options.py`）と、K8-2 と K8-3 が使う囲みの関数。`bounding_boxes` は作らず、`region_boxes` を使う。始める時に、下の仕様をこれに合わせて直す。
- 下の秒数は、#362 の前に測ったもの。同じ視野で核、核小体、核質を 1 回動かすのに、原値で 10.1 CPU 秒、自動の背景で 18.5 CPU 秒かかる（核の検出を除く）。K8-1 から K8-3 の試作では、2.8 秒と 3.4 秒になり、結果は同じだった。
- 残っている所。どれも、領域の数だけ画像全体を比べる。

| 場所 | すること |
|---|---|
| `analysis/region_measurement_v2.py:450`（原値）、`500` と `516`（自動の背景） | `labels == 番号` を、領域ごと、染色ごとに作る |
| `analysis/regions.py:285-310`（確認した背景） | 同じ |
| `analysis/nucleolar_detector_v2.py:173-180`、`189-231` | K8-2 |
| `analysis/cellpose_engine.py:412-445`、`448-491`、`analysis/ncl_signal_support.py:47-50`、`worker/regions.py:451-452` | K8-2 |
| `analysis/background_candidate.py:90-131` | K8-3 |

**変えるもの**
- 新規 `analysis/options.py`、`analysis/region_windows.py`。
- 変更 `analysis/region_measurement_v2.py`、`analysis/regions.py`、`analysis/masks.py`（`label_ids`）。
- 変更 `api/app.py` の `create_app` と `worker/main.py` の `main`：起動の時に `options.enabled()` を 1 回呼ぶ。名前の打ち間違いを、最初の解析ではなく起動で見つけるため。
- 新規 `tests/test_options.py`、`tests/test_region_windows.py`。変更 `.github/workflows/ci.yml`、`tests/test_baseline.py`。

**仕様**
1. `analysis/options.py`。`CYTELLECT_FAST_PATHS` を読むのは、ここだけにする。

   ```python
   PATHS = frozenset({"measurement", "engine-start", "corrections"})
   DEFAULT = ""                              # P1-1 が "measurement,engine-start,corrections" に替える
   def enabled() -> frozenset[str]           # カンマで分け、空白を除く。知らない名前は ValueError("fast_path_unknown")
   def fast(name: str) -> bool               # PATHS にない名前は ValueError("fast_path_unknown")
   ```

   - 変数がないか空なら `DEFAULT`。`,` は「1 つも使わない」。Windows は空の値を設定なしとみなすので、P1-1 の後に前の道へ戻す時は `,` を使う。
   - 呼ばれるたびに読む。試験が、同じプロセスの中で両方の道を動かせるようにするため。
2. `analysis/region_windows.py`。

   ```python
   Window = tuple[slice, slice]
   def bounding_boxes(labels) -> dict[int, Window]     # 0 でない番号ごとの囲み。番号の小さい順
   def region_windows(labels) -> dict[int, Window]     # fast("measurement") なら bounding_boxes、違えば、どの番号にも画像全体を返す
   def grown(window, margin, shape) -> Window          # 四方に広げ、画像の端で切る
   def inside(inner, outer) -> Window                  # outer の中での inner の場所
   ```

   - `scipy.ndimage.find_objects` は、番号の最大値の数だけ場所を作る。番号が 1,048,576 を超える時は、`np.unique` と `np.searchsorted` で詰めてから渡し、元の番号に戻す。保存した輪郭には、数十億の番号がある。
   - 前の道と新しい道で、ループを 2 つ書かない。囲みの代わりに画像全体を返すだけにする。
3. 測定。領域ごとに `window = windows[id]`、`mask = labels[window] == id` を 1 回だけ作り、すべての染色で使う。値は `channels[cid][window][mask]`。画素の並び順が画像全体の時と同じなので、合計と平均は最後の桁まで同じになる。順番を変える書き方（`np.bincount` での合計、`scipy.ndimage.mean`）は使わない。
4. 端に触れるか（`touches_border`）は、画像の 4 辺にある番号の集合から決める。
5. `masks.label_ids(labels)` は、画像全体の番号を集める所で共通に使う。`np.unique(labels, return_counts=True)` を使う。いまの NumPy では、数を求めない `np.unique` より 5 倍速い（530 万画素で 11 ミリ秒と 55 ミリ秒）。
6. CI。`python-tests` の組み合わせに `paths: [",", "measurement,engine-start,corrections"]` を足し、`CYTELLECT_FAST_PATHS` に入れる。いまの試験の全部が、両方の道で動く。
   - 1 つ目の結果だけを、いまの名前 `python-tests-<番号>` で残し、`python` の仕事がまとめる。2 つ目は `fast-path-tests-<番号>` にする。`python` は `needs.python-tests.result` を見るので、どちらかが落ちれば合流できない。
   - 手元では `CYTELLECT_FAST_PATHS=measurement,engine-start,corrections python3 scripts/dev.py check --related` を足して動かす。

**手順** (1) `options.py` と試験。(2) CI の組み合わせ（まだ何も変わらない）。(3) `region_windows.py`。(4) 測定の 4 つの関数。(5) `test_region_windows.py`、基準との比較。

**試験**
- `tests/test_options.py`：既定、`,`、空白、知らない名前、起動で止まること。
- `tests/test_region_windows.py::test_both_ways_give_the_same_values`：登録済みの公開画像（`bbbc013`、`bbbc039` の公表された輪郭、`seed.zip` の 2 視野）で、面積だけ、原値、自動、確認した背景の 4 つの測定の表が、両方の道で完全に同じ。番号を 40 億近くまで飛ばした輪郭、1 画素の領域、端に触れる領域、領域のない画像も入れる。
- EQ-02：`uv run pytest tests/test_baseline.py`
- 試作では、757d2f60 との間で、公開画像の 1,364 個の照合値（輪郭、値、背景の記録、要約。2304 × 2304 画素の視野を含む）が、すべて一致した。関係する 67 の試験ファイル（1,144 件）は、切り替えを全部切っても、3 つとも入れても合格した。

**完了の条件** 公開画像のすべてで、結果が完全に一致する。切り替えを切った時の動きが、いまと同じ。

**戻し方** RB-1。配布の前なら、`CYTELLECT_FAST_PATHS` から `measurement` を外す。

### K8-2 核小体の検出と、核との結び付けを囲みの中だけで計算すること

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-6 | 中（約 400 行） | K8-1 | K8-1 と同じ |

**目的** 核小体の検出と、Cellpose の答えを核に結び付ける処理を、核を囲む範囲だけで行う。

**いまの動き** `detect_nucleoli_v2`（`analysis/nucleolar_detector_v2.py:153`）は、目印の染色の背景を画像全体で引き（`rolling_ball` とガウスのぼかし、178-180 行）、核ごとに画像全体を比べる（190、230 行）。結び付け（`cellpose_engine.py:412`、`448`）も、候補ごとに画像全体を比べる。

**変えるもの** `analysis/nucleolar_detector_v2.py`、`analysis/cellpose_engine.py`、`analysis/ncl_signal_support.py`、`worker/regions.py:451-452`、`tests/test_region_windows.py`。

**仕様** 結果を変えないための決まり。

| 処理 | 決まり |
|---|---|
| 目印の染色の背景とぼかし | 核の囲みを `reach` だけ広げた範囲で計算し、囲みの中だけを使う。`reach = background_radius_px + int(4.0 × sigma + 0.5)`。後ろの項は、`scipy` のガウスが読む幅。画像の端で切れる所は、画像全体の時と同じ端の扱いになる |
| 広げた囲みの面積の合計が、画像の面積以上の時 | 画像全体で 1 回だけ計算する（いまの式のまま）。核が密な画像で、かえって遅くならないように。どちらの式でも結果は同じ |
| 核染色の暗い所（2.0.0）のぼかし、2.2.0 の雑音の面 | 画像全体で 1 回のまま。核ごとの処理だけを囲みの中で行う |
| 縁を除く処理（`binary_erosion`） | 囲みの中。核の外は 0 なので、同じ結果になる |
| Cellpose の候補を除く、結び付ける | 核を 1 画素縮めた形を使う所は、囲みを 1 画素広げて読む |
| 候補の番号の順 | いまと同じ。`detect_nucleoli_v2` は、核の番号の小さい順、中は `regionprops` の順。Cellpose の答えの結び付けは、生のラベルの番号の小さい順、中は連結成分の順 |

- 前の式に戻る条件は、結果の都合では 1 つもない。上の 2 行目だけが、速さのために式を選ぶ。
- 2.1.0、2.0.0 の 2 つの決め方、2.2.0、確認した背景、密な画像、飛び飛びの番号のすべてで、一致を確かめた。

**試験** `tests/test_region_windows.py`：`test_nucleoli_are_the_same_both_ways`（4 つの版、縁の幅 0 と 4、ぼかし 0、半径を大きくして 1 回の式に入る場合）、`test_binding_is_the_same_both_ways`（生のラベルは、公開画像から作った数値の配列）。続けて `uv run pytest tests/test_nucleolar_detector_v2.py tests/test_cellpose_runtime.py tests/test_baseline.py`。

試作の CPU 秒（同じ入力の合計）：NPM1 の検出 12.8 から 2.8、2.2.0 が 12.4 から 2.7、暗い所 7.8 から 0.9、結び付け 5.5 から 0.15。

**完了の条件**、**戻し方** K8-1 と同じ。

### K8-3 自動の背景を、整数のまま速く計算すること

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-6 | 小（約 250 行） | K8-1 | K8-1 と同じ |

**目的** 背景の自動推定（測定の版 4.0.0）が、解析の時間の大半を占める。式を変えずに、整数の画像の性質を使って速くする。

**いまの動き** `automatic_background`（`analysis/background_candidate.py:74`）は、染色ごとに、核からの距離を画像全体で計算し（91 行）、残りの画素を小数にして、中央値とばらつきから上限を 1 回だけ求め、超える画素を除く（101-106 行。くり返しはない）。8 ビットと 16 ビットのほかの画像は、始めに断る。区画ごとの中央値と、ばらつきも、小数で並べ替える（117-131 行）。

**変えるもの** `analysis/background_candidate.py`、`analysis/region_measurement_v2.py:495-500`、`tests/test_background_candidate.py`。

**仕様**
1. 核の周りを除く範囲（8 画素。`PERINUCLEAR_MARGIN_PX`）は、染色によらない。`perinuclear(regions, windows) -> np.ndarray` に分け、1 視野で 1 回だけ、囲みを 8 画素広げた中で計算し、すべての染色に渡す。
2. 8 ビットと 16 ビットの画像では、値ごとの個数（`np.bincount`）から中央値を求める。偶数個の時は、真ん中の 2 つの平均。いまの `np.median` と同じ値になる。
3. 明るい画素を除く上限は、個数の表から求めた中央値と、中央値からの差で、いまと同じ式で 1 回だけ計算する。
4. 区画の中央値は、除く画素を最大の値に置き換えて並べ替え、数えた位置を読む。中央値からの差は、2 倍した整数で計算し、最後に 2 で割る。丸めが 1 回も起きない。
5. 記録（`AutomaticBackgroundProvenance`）の項目、理由のコード、欠測の決まりは変えない。

**試験** `tests/test_background_candidate.py::test_integer_images_give_the_same_record`：公開画像と、端の場合（領域がない、区画が足りない、8 ビット、すべて同じ値、奇数と偶数の大きさ）で、記録が両方の道で完全に同じ。試作では 292 通りがすべて一致した。CPU 秒は 33.1 から 9.5。

**完了の条件**、**戻し方** K8-1 と同じ。

### K10 解析の起動を速くすること

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-6 | 中（約 550 行） | E1-1、K8-1（`options.py`） | 切り替えを切ったまま合流する。P1-1 で有効にすると、起動のたびの展開がなくなり、最初の核が早く出る |

**目的** 核の検出に使う Fiji の起動を短くする。台を起こしてから 1 回目の答えまで、40 回中 38 回を 14 秒以内にする（PF-07）。輪郭は変えない。

**いまの動き** `analysis/engine.py`
- `_verify_runtime`（104 行）は、起動のたびに、固定した部品のハッシュ値を計算する。141 MB の TensorFlow の JAR も含む。
- `_compiled_bridge`（200 行）は、橋渡しの Java を、新しい台ごとに 1 回コンパイルする。
- `_classpath`（123 行）は、`jars/*` と `plugins/*` の 658 個（677 MB）を渡す。
- TensorFlow のネイティブの部品 189 MB を、JVM が起動のたびに一時フォルダーへ展開する。
- `warm_up`（396 行）は、付属の 640 × 640 の画像で 1 回検出する。
- Store 版だけは、作る時に `cytellect-classes` と `cytellect-natives` を用意し、それを使う（`_bridge_launch`、234 行、`scripts/build_windows_msix.py:121-138`）。

**変えるもの**
- `analysis/engine.py`：`prepare_engine`、`_prepared_engine`、起動の引数。どれも `fast("engine-start")` の時だけ使う。
- 新規 `engines/fiji/classpath.lock.json`：使う JAR 119 個（129 MB）の一覧。`scripts/build_local_bundle.py:60` が `engines/fiji/` の JSON を入れるので、EXE 版にも入る。
- 新規 `scripts/prepare_engine.py`：イメージを作る時に呼ぶ命令。変更 `infra/Dockerfile.python`（`worker` と、K12-3 の `cloud-worker`）。
- 変更 `worker/supervision.py`（`AnalysisSession(short_engine=False)`）、`worker/child.py`（`short_engine`）、`tests/test_fiji_engine.py`、新規 `tests/test_engine_prepared.py`。変更 `.github/workflows/ci.yml`（`fiji-browser` で、`pytest -m fiji` を切り替えを入れてもう 1 回）。

**仕様**
1. `prepare_engine(runtime, java, assets, target, env)` は、`target` に次を書く。
   - `classes/`：コンパイルした橋渡し。
   - `natives/`：TensorFlow の JAR から取り出した部品。Linux は `libtensorflow_jni.so` と `libtensorflow_framework.so.1`、Windows は `tensorflow_jni.dll`。
   - `prepared.json`：`{"schema": "cytellect-engine-prepared/1", "files": {"<名前>": "<SHA-256>"}}`。
2. 置き場所の名前は `engine-<識別>`。識別は、いまの `_compiled_bridge` と同じもの（部品の一覧、2 つの Java のソース、Fiji と Java の場所）から作る。探す順は、(1) `<Fiji>/cytellect-prepared/`（イメージを作る時に置く）、(2) `engine-cache/`（なければ 1 回だけ作り、`.prepare-<乱数>` に書いてから名前を替える）。EXE 版の共有の Fiji のフォルダーには書かない。入っているファイルを数える検査（`fiji_setup.verify_existing_runtime`）に落ちるため。
3. 準備した部品を使う時は、`prepared.json` のハッシュ値を、起動のたびに確かめる。その代わり、展開しなくなった 141 MB の JAR の確認は省く。ほかの部品の確認は、いまのまま。違っていたら、`engine-cache/` のものは消して 1 回だけ作り直し、`cytellect-prepared/` のものは `fiji_artifact_hash_mismatch` で止める。
4. JVM の引数に `-Djava.library.path=<natives>` と `-XX:+UseSerialGC` を足す。`-XX:TieredStopAtLevel=1` は、`enable_bridge_session(scratch_root, short=True)` の時だけ足す。大きい画像が 6 枚か 7 枚より多く続くと、これを付けないほうが合計が短いので、PC 版では付けない。クラウドの台だけが使う。JVM は子プロセスが持つので、`AnalysisSession(short_engine=True)` から、`request.json` と、起こすだけの時の記述に `short_engine` を入れて `worker/child.py` に渡し、そこで `enable_bridge_session` に使う。
5. JAR の一覧の先頭は `protobuf-java-3.25.8.jar`（いまと同じ順の決まり）。一覧は、核、GFP などの陽性の領域、NCL で決める核小体の前の方法、旧形式の 4 つの処理を `-verbose:class` で動かし、読まれた JAR を集めて作った。Fiji の版を変えた時は、`scripts/prepare_engine.py --list-jars` で作り直す。一覧の JAR が 1 つでもなければ、いまの一覧（`jars/*`、`plugins/*`）で起こし、記録に残す。
6. `warm_up` は、切り替えを入れた時、付属の画像の左上 320 × 320 を使う。答えは使わないので、結果に関係しない。
7. クラウドの台では、`runner` が、起きた直後に `AnalysisSession(short_engine=True).prepare(None, …)` を裏で呼び、子プロセスの中で `warm_up` を始める。解析の番号を `None` にすると、最初の仕事がどの解析でも、起こした JVM を使える。1 件目の票が来るまで待たない（K12-3 が作る）。`TF_NUM_INTRAOP_THREADS` と `TF_NUM_INTEROP_THREADS` は 2 にする。1 コアの台は、2 つの処理を同時に進められるため。
8. PF-07 で測るのは、台を渡した時から `warm_up` の答えまで（M1-1 の `start`）。14 秒を超えた時は、いちばん長い部分から、次の順で直す：(1) イメージの大きさ（一覧にない 539 個の JAR のうち、`runtime.lock.json` が確かめないものを消す）、(2) Python の読み込みを、Modal の CPU のメモリーの保存（スナップショット）で省く、(3) 台の CPU を起動の間だけ増やす。(3) は費用が変わるので、オーナーの許可を得る。

**手順** (1) `prepare_engine` と、作ったものを確かめる試験。(2) `_bridge_launch` と引数。(3) JAR の一覧。(4) イメージ。(5) CI。

**試験**
- `tests/test_engine_prepared.py`（CI、Fiji なし。小さい ZIP と偽の JVM で）：壊れた部品、途中で止まった準備、2 つのプロセスが同時に準備する時、Store 版の道が変わらないこと。
- `tests/test_fiji_engine.py`（印 `fiji`）：切り替えの前後で、同じ画像のラベルと記録が同じ。`uv run pytest -m fiji`。
- EQ-03：`baseline.py record --here` を両方の道で動かし、`compare --outlines exact`。
- 手元の試作：核 28 回、陽性の領域 3 回、核小体の前の方法 3 回、旧形式 2 回の 36 回で、ラベルと記録がすべて一致した。起動から 1 回目の検出まで、ディスクの控えがない時に、13.6 から 14.1 秒が 7.4 から 7.5 秒、CPU 秒は 24 から 25 が 7.5 から 7.8 になった。2 つの処理だけに絞っても 7.5 秒。

**完了の条件** Modal の冷えた台で、14 秒以内（95%）。輪郭が一致する。

**戻し方** RB-1。配布の前なら `engine-start` を外す。

**注意**
- JVM は、検出の後に 1.5 から 2.8 GB を使う。4 GiB の台では、画像を 1 枚ずつ処理する。
- 試していないこと：Modal、Windows、Docker のイメージの中での準備、320 × 320 の `warm_up`、`short` による引数の使い分け（試作は、2 つの引数をいつも付けて測った）。Windows では、名前を替える時にウイルス対策がファイルを開いていて失敗することがある。3 回まで、0.5 秒おきにやり直す。

### K13-1 触った部分だけを測り直す計算

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-13 | 中（約 550 行） | K8-3、K4-2 | 画面からは、まだ使わない |

**目的** 輪郭を 1 つ直した時に、変わらない領域の値を、保存した表から写す。書くファイルは、画像全体を測り直した時と 1 バイトも違わない。

**いまの動き** 修正は、`worker/regions.py:225` の `run_region_analysis` が、画像全体を測り直す。公開の 2304 × 2304 画素の視野では、仕事 1 件が、原値で約 0.6 秒、自動の背景で約 3.4 秒かかる（757d2f60 の 1 つ前で測った）。

**変えるもの**
- 新規 `analysis/region_corrections.py`。変更 `analysis/region_measurement_v2.py`、`analysis/regions.py`、`analysis/masks.py`。
- 変更 `worker/regions.py`（`run_region_analysis` の引数）、`worker/provenance.py`（`software_identity` の答えをプロセスの中で使い回す）。
- 新規 `tests/test_region_corrections.py`。

**仕様**
1. 1 つの輪郭を替えると、何が変わるか（公開画像で、値を 1 つずつ比べて確かめた）。

   | 直した領域 | 背景 | 変わるもの |
   |---|---|---|
   | 核 | 原値、確認した背景 | その核の行だけ。ほかの行は、番号と `mask_sha256` だけが変わる |
   | 核 | 自動 | その核の行と、すべての染色の背景の記録。背景の中央値が変わった染色では、**すべての核の補正した値**（試した 3 染色のうち 2 つ） |
   | 核小体 | すべて | その核小体の行、その核の核質の行、その核の要約の行。背景は核の輪郭から決めるので、変わらない |

2. 関数。

   ```python
   class Unchanged(NamedTuple): table; regions: frozenset[int]                 # 前の版の表と、画素が変わらなかった番号
   def changed_regions(before, after) -> frozenset[int]                        # 画素が違う所にある番号（前と後の両方）
   def unchanged_regions(table, before, after) -> Unchanged
   def measure_regions_versioned(…, unchanged: Unchanged | None = None)        # measure_regions_area、measure_regions も同じ
   ```

   - 写してよいのは、測定の版、染色の並び、画素のハッシュ値が同じ表だけ。1 つでも違えば `unchanged` を使わない。
   - 行を写す時は、`analysis_revision_id` と `mask_revision_id` を新しい番号に替える。
   - 自動の背景：除く範囲のハッシュ値（`exclusion_mask_sha256`）が前と同じなら、背景の記録を写す。違えば背景を計算し直す。中央値が前と同じ染色では、補正した値も写す。違う染色では、写した原値から、全部の行の補正した値を計算し直す：`integrated_corrected = integrated − area_px × b`、`mean_corrected = integrated_corrected ÷ area_px`、`median_corrected = median − b`。`mean − b` は、保存した値と最後の桁が違うことがある（公開画像の核 2,216 行のうち 729 行）。背景を決められない染色では、理由のコードも前と同じ時だけ写す。
3. `run_region_analysis(store, settings, job, output, *, revision=None, correction=None)`。

   ```python
   @dataclass
   class Correction:                       # 修正がもう知っていること。書くファイルは変わらず、時間だけが変わる
       loaded: dict                        # 1 回の依頼の中で 2 度読む核の輪郭
       replaced: dict | None               # 新しい核質が置き換える、前の核質の版
   ```

   - `revision` は、まだ DB にない版の行。`None` なら、いまと同じに DB から引く。
   - `correction` がある時は、元の TIFF を、あるかと大きさだけで確かめる。配列と `labels.npy` のハッシュ値は、同じパス、大きさ、更新時刻の間は、プロセスで 1 回だけ計算する（1,024 件まで覚える）。
   - 書く順、名前、中身は変えない。
4. `masks.contours(labels, only=None)`：番号を渡すと、その領域の輪郭だけを、囲みの中で作る。

**試験** `tests/test_region_corrections.py`
- `test_a_correction_writes_the_files_of_a_full_measurement`：登録済みの公開画像で、`replace`、`add`、`delete`、`split`、`merge`、2 回目の `replace`、`exclude` を、核、核小体、核質、原値、自動、確認した背景の組み合わせで行い、`measurements.json`、`provenance.json`、`labels.npy`、`compartment-summary.json`、背景のファイルが、両方の計算で 1 バイトも違わない。
- `test_a_saved_table_of_another_policy_is_not_used`。
- 試作では 131 通りが一致した。1 つは、両方の計算が同じコード（`overlap_requires_explicit_merge`）で断った。757d2f60 の上でも 68 通りを確かめ直した。

**完了の条件** 上の試験に合格する。前の道（`CYTELLECT_FAST_PATHS` に `corrections` がない）では `correction` が `None` で、いまと同じ。

**戻し方** RB-1。

### K13-2 編集を 1 回の依頼にする窓口

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-13 | 中（約 600 行） | K13-1、K2-1、K4-3 | 窓口は増えるが、画面が使うのは K13-3 の後。PC 版で有効にするのは P1-1 |

**目的** 輪郭の修正を、保存、測り直し、採用まで、1 回の依頼で終える。解析の台を使わず、API のプロセスの中で計算する（2 つの版とも）。

**いまの動き** 画面は、1 回の修正で 6 つの依頼を順に送る（`web/lib/workspace/api-adapter.ts` の `editMask`、453 行と、`correct`、423 行。中で `assertSelection`、`waitJob`、`readResult`、`adopt` を呼ぶ。236 から 261 行）。そのほかに、前の確認の 2 つと、後の読み直しがある。

| 順 | 依頼 | API の側 | 時間（公開の 2304 × 2304 画素、手元） |
|---|---|---|---|
| 1 | `GET /v1/workspaces/{wid}/selection` | `api/workspace_selection.py:140` の `selection_at` | 7 ミリ秒 |
| 2 | `POST /v1/workspaces/{wid}/current` | `api/app.py:713` | 8 |
| 3 | `POST /v1/revisions/{rid}/region-edits` | `api/regions.py:503`。仕事を 1 件足す | 13 |
| 4 | `GET /v1/workspaces/{wid}/jobs` を 1.2 秒ごと | 作業プロセスが画像全体を測り直す | 約 600（自動の背景は約 3,400） |
| 5 | `GET /v1/revisions/{rid}/region-result` | 全部の輪郭と表（210 kB） | 200 |
| 6 | `POST /v1/workspaces/{wid}/selection` | 新しい版の採用 | 11 |

- 核を直すと、その核から作った核小体と核質は、採用から外れる（`update_target_adoption`、`api/workspace_selection.py:100`）。検出し直すのは、研究者が実行した時だけ。核小体を直すと、核質が外れる。
- 計算に失敗しても、2 と 3 の後なので、失敗した版が「いまの版」に残る。

**変えるもの** 新規 `api/region_corrections.py`、`tests/test_region_corrections_api.py`。変更 `api/app.py`（登録）、`api/regions.py`（`field_result`）、`api/views.py`（応答の型）、`tests/route_access_cases.py`（W06-2 が先に入っていれば、その表に 1 行）。型は `python3 scripts/dev.py contracts` で作り直す。

**仕様**
1. `POST /v1/revisions/{rid}/region-corrections`。`{rid}` は、採用中の、画像 1 枚の版。依頼：

   ```json
   {"field_id": "…", "region_set_id": "nuclei", "operation": "replace", "ids": [12],
    "polygon": [[10.5, 20.0], [30.0, 20.0], [25.0, 44.5]], "reason": null,
    "expected_mask_revision_id": "…", "selection_version": 7, "channel_assignment_version": 2}
   ```

   - `operation` は `add`、`replace`、`split`、`merge`、`delete`、`exclude`。`ids` と `polygon` の決まりは、いまの `RegionMaskEdit` と同じ。
   - `exclude` は、輪郭を変えず、`ids` を理由（`reason`）とともに除外に足す。`polygon` は空。
2. 応答は 200。仕事を待ち行列に入れないので、202 にしない（202 は、K6-1 が台を起こす合図に使う）。

   ```json
   {"results": [{"target": "nuclei", "revision_id": "…", "report": {}, "config": {},
                 "masks": {"changed": [{"id": 12, "points": [[10.5, 20.0]]}], "removed_ids": [], "metadata": {}}}],
    "selection": {"version": 8, "entries": []},
    "dropped": [{"target": "nucleoli", "revision_id": "…"}, {"target": "nucleoplasm", "revision_id": "…"}]}
   ```

   - `results` は、作った版の順。1 つ目が直した領域。核小体を直した時は、採用中の核質を同じ依頼で作り直し、2 つ目に入れる。
   - `report` と `config` は、いまの `region-result` と同じ値。`api/regions.py:483-501` から `field_result(store, rev, root, field_id)` を分け、2 つの窓口で使う。画素の大きさを後から変えた時の、面積の直し（`current_report`）も同じになる。
   - `masks.changed` は、変わった番号の輪郭だけ。1 つの番号に輪郭が 2 つ以上あることがある。`removed_ids` は、なくなった番号。`metadata` は `field_masks` の値。前の輪郭の一覧から `changed` と `removed_ids` の番号を除き、`changed` を足して番号順に並べると、`region-result` の `masks.regions` と同じになる（試作の 15 通りで、すべて一致した）。
   - `selection` は、いまの `GET …/selection` と同じ形。`dropped` は、採用から外れた領域。
3. 確かめることと、失敗のコード。ファイルを読む前と、最後の取引の中の、2 回確かめる。

   | 確かめること | 失敗 |
   |---|---|
   | 領域の解析で、画像が 1 枚、まとめた版でない | 409 `workspace_selection_invalid_revision` |
   | `region_set_id` が版と同じ | 422 `region_set_mismatch` |
   | 核質の輪郭は直せない（`exclude` だけできる） | 422 `nucleoplasm_is_derived` |
   | 輪郭がある | 409 `field_failed` |
   | `expected_mask_revision_id` が、いまの輪郭の版 | 409 `stale_region_mask` |
   | `selection_version` が同じで、`{rid}` がまだ採用されている | 409 `workspace_selection_changed` |
   | `channel_assignment_version` が同じ | 409 `channel_assignments_changed` |
   | `exclude` に番号と理由があり、`polygon` がない | 422 `region_exclusion_requires_ids_and_reason`（新しいコード。文は「除外する領域と理由を指定してください。」を `web/lib/api.ts` に足す） |
   | 計算の失敗 | 422 と、いまの理由のコード（`unknown_label`、`polygon_outside_image` など） |

4. 順番。取引の中で、ファイルに触らない（[契約 §3.2](contracts.md#32-取引の規則)）。
   1. `ensure_outcomes(store, [<解析>])`（K2-1）を呼び、前の公開で作った結果の `outcome` を埋める（取引の中の確認は、この列だけを読むため）。続けて `store.read()` で 3 の確認をする。
   2. 取引 1：もう一度確認し、作る版の数だけ `job_attempts` の行を足す。途中で止まっても、夜間の掃除か `cleanup` がフォルダーを見つけられる。
   3. 取引の外：`store.files.work("runs", <試行>, "output")` に `run_region_analysis(…, revision=…, correction=…)` で計算する。核小体を直した時は、続けて核質を計算する。2 つ目の計算は、まだ DB にない 1 つ目の版を読むので、その行とフォルダーだけを差し込んだ `Store` の代わり（`_WithPending`）を渡す。
   4. 取引の外：`store.files.publish_run(job, output)`。クラウドでは、ここで保管先に書く。版が 2 つなら、並行して書く。
   5. 取引 2：3 の確認をもう一度行い、次をまとめて書く。`jobs`（`kind = "analysis"`、`state = "succeeded"`、`payload = {"correction": true}`）、`revisions`（`parent_id` = 直す前の版、`outcome` = `outcomes.analysis_outcome(report)`、K2-1）、`events`、`workspace_selections`（版 + 1。`update_target_adoption` を通す）、`workspaces.active_revision`。`jobs.lab_id` がある時（K6-1 の後）は、解析の値を入れる。`active_revision` と採用の記録の `revision_id` は、直した領域の版にする。
      新しい版の `config` は、直す前の版の `config` から `region_edit`、`region_metadata_edit`、`channel_annotation_edit`、`calibration_edit` を除き（いまの `regions.py:517` と同じ）、`reuse_revision` = `{rid}` を入れる。輪郭を変える時は `region_edit`、`exclude` の時は `exclusions` への追加だけを足す。作り直す核質は、前の核質の `config` の `recipe.nucleolar_revision_id` だけを替え、`reuse_revision` を付けない。
   6. どこで失敗しても、作ったフォルダーを消し、DB には何も残さない。失敗した修正が、いまの版になることはなくなる。
5. 核を直した時、核小体と核質は作り直さない。採用から外し、`dropped` で知らせる。検出し直した核小体を、研究者の確認なしに採用しないため（要件 U05）。
6. 核小体を直した時、採用中の核質がその核小体から作られていれば、同じ定義で作り直して採用する。引き算だけで決まり、検出を含まないため。前の核質の除外は、番号が残っているものだけを引き継ぐ。
7. 保存済みの統計は消さない。採用の版に結び付いていて、画面はいまの決まりで「古い」と示す。計算中の統計は、いまの `Store.finish` が `workspace_selection_changed` で止める。
8. 同時の数。1 つのプロセスで、画素の数の合計が 1,200 万までの修正を同時に計算する。1 つで超える画像は、単独で計算する。10 秒待っても空かなければ 503 `busy_try_again`。530 万画素の 3 染色で、依頼の間のメモリーの増え方は最大 160 MB だった。
9. `accept_analysis` が偽の間も動く（止めるのは、新しい解析だけ）。
10. `corrections` の切り替えが切れていても、窓口は動く。その時は `correction=None` で画像全体を測り直し、結果は同じになる。画面が使うかどうかは、K13-3 が `GET /v1/session` の `corrections` で決める。

**画面（K13-3）が呼ぶこと** この 1 つの依頼だけ。応答の `selection` で手元の採用状態を置き換え、`results` の `report` と `config` で領域の値を置き換え、`changed` と `removed_ids` で輪郭を直し、`dropped` の領域を未測定にする。開いている表（`nucleus-table`、`region-partition`、`compartment-summary`）だけ、新しい版の番号で読み直す。元に戻す時は、いまのとおり `POST …/selection`。応答が届かなかった時は、採用中の版の `parent_id` と `region_edit` が送ったものと同じかで、保存できたかが分かる（`exclude` の時は、`config.exclusions` に送った番号があるかで見る）。

**手順** (1) 依頼と応答の型、確認の表と試験。(2) 核だけの修正。(3) 核小体と核質。(4) 失敗と、同時の修正。(5) 保管先を `fake_s3` にした試験。

**試験** `tests/test_region_corrections_api.py`
- `test_one_request_equals_todays_requests`：同じ公開画像の 2 つの解析の片方に、いまの 6 つの依頼（核小体では、続けて核質の実行）、もう片方に 1 つの依頼を行い、採用中のすべての領域のファイルが、番号と時刻のほかは 1 バイトも違わない。手元の試作で、原値と自動、640 × 640 画素と 2304 × 2304 画素の 12 通りが、757d2f60 の上で一致した。
- `test_every_refusal_leaves_nothing_behind`：3 の表の行ごとに、版、仕事、フォルダーが増えない。
- `test_two_corrections_at_once_keep_one`：同じ `selection_version` の 2 つの依頼は、1 つだけが成功し、もう 1 つは 409。
- `test_a_correction_queues_nothing`：応答が 200 で、待っている仕事がない。
- `test_results_of_an_earlier_release_can_be_corrected`：`outcome` を空にした解析でも 200 になる。
- `test_an_exclusion_after_a_correction_keeps_the_outline`：輪郭を直した版に、続けて `exclude` ができ、前の修正がもう一度かからない。
- PF-05：K13-3 と W24-1 が、検証環境で 20 回測る。手元（2.1 GHz の 1 コア）では、640 × 640 画素で 0.06 から 0.4 秒、2304 × 2304 画素で、核の原値 0.3 秒、自動 0.75 から 1.0 秒、核小体と核質 0.9 から 1.3 秒（計算機の混み具合で変わる）。ここに保管先への書き込みは入っていない。

**完了の条件** 結果が、いまの道と値まで同じ。数字の更新が 1 秒以内（18 視野の組で）。

**戻し方** RB-5。`CYTELLECT_FAST_PATHS` から `corrections` を外すと、画面は前の依頼に戻る。

**注意** 検証環境で 1 秒を超えたら、この順に直す：(1) ハッシュ値を確かめたファイルの、配列の二重の確認を省く（約 0.07 秒）、(2) 核質を、直した核の囲みの中だけで作り直す（約 0.15 秒）、(3) Cloud Run の CPU を 2 にする（費用が変わるので、オーナーの許可）。どれもまだ試していない。

### K9 条件を元に戻した時に、前の結果を使い回す

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-4 | 小（約 300 行） | K2-1 | 条件を戻した時に、すぐ終わる。数値は変わらない |

**目的** 背景や検出の条件を変え、元に戻した時に、計算し直さず、前の結果を候補にする。

**いまの動き** `advance_workspace_runs`（`api/workspace_runs.py:168`）は、工程を待ち行列に入れる前に、採用中の版と、前の実行の同じ工程を見る（281-375 行）。
- 採用中の版の検出の条件が同じなら、背景が違っても、その版から測り直す。前に同じ背景で測った版があっても、探さない。
- 前の実行は、採用の記録の全部が同じ時だけ使う（314 行）。1 度でも採用すると、それより前の実行は使われなくなり、検出からやり直す。

公開画像 2 視野で、核、核小体、核質（6 工程）を動かして数えた（K2-1 の試作の上で。757d2f60 の `workspace_runs.py` は、b513c349 と同じ）。

| 操作 | いまの仕事の数 | 直した後（試作） |
|---|---|---|
| 「原値」から「自動」にし、「原値」に戻す | 6 | 0 |
| 核小体を NPM1 から暗い所にし、NPM1 に戻す | 4 | 0 |
| 核を 1 つ手で消した後に、「自動」にし、「原値」に戻す | 6 | 0（消した核は、消えたまま） |
| 核の閾値を変え、元に戻す | 6（核の検出 2 回） | 0 |

**変えるもの** 新規 `api/earlier_results.py`、`tests/test_earlier_results.py`。変更 `api/workspace_runs.py`（289-342 行の探し方を置き換える）。使い回しの決まりを `docs/methods.md` に書く。

**仕様**
1. `earlier_result(store, conn, wid, fid, request, assignments, kept) -> dict | None`。DB だけを読む。輪郭の照合には `revisions.outcome`（K2-1）を使う。
2. 探すのは、同じ解析の、成功した、画像 1 枚の版。まとめた版（`cohort_sources` がある版）は、採用できないので除く。`config` の `field_ids` の 1 つ目と、`recipe.region_set_id` を、SQLAlchemy の JSON の読み方（`as_string()`）で絞り、新しい順に見る。SQLite と PostgreSQL の両方で動く書き方にする。
3. 使ってよいのは、次がすべて同じ版だけ。
   - 検出の条件（`same_recipe`。元にした核と核小体の版の番号も含む）、測定の決まり（`measurement`）、背景、その画像の染色、除外。除外は、`kept` があれば `kept` の `config.exclusions` と、なければ空の一覧と比べる（実行の依頼は除外を持たないので、依頼とは比べない）。
   - 輪郭。`kept`（採用中で、検出の条件が同じ版）がある時は、`mask_revision_id` と `mask_sha256` が `kept` と同じもの。手で直した輪郭が、直す前に戻ることはない。`kept` がない時は、検出がそのまま作った輪郭だけ（`mask_revision_id` の版に `region_edit` がない）。
4. `kept` が、測定の決まり、背景、染色まで同じなら、前の版を探さずに `kept` を使う（いまと同じ）。ほかに全部が同じ版があれば、工程を `reused` にする。`kept` がなく、測定の決まりか背景か染色だけが違う版があれば、その輪郭から測り直す（`reuse_revision`）。検出をやり直さないので、GPU も使わない。どちらもなければ、いまと同じ。
5. 採用は、いまと同じ。使い回した結果も候補で、採用するのは研究者（要件 U05）。

**試験** `tests/test_earlier_results.py`：上の表の 4 行。仕事の数、版の番号、値が 1 回目と同じ。核を 1 つ除外してから「自動」にし、「原値」に戻すと、除外のある「原値」の版が返る。使ってはいけない時：除外が違う、まとめた版しかない、染色が違う、元にした核が違う、手で直した輪郭しかない。いまの `tests/test_workspace_runs.py` の 24 件が、そのまま合格する（試作で確かめた）。命令は `uv run pytest tests/test_earlier_results.py tests/test_workspace_runs.py`。

**完了の条件** 元の条件に戻すと、計算し直さない。

**戻し方** RB-5（PC 版は RB-1）。

**注意** 1 つの工程につき、読む文が 1 つか 2 つ増える。K15 の「n 個の工程を待ち行列へ入れる時」の上限は、この作業が入っていれば 15 + 4n になる。K15 の `RunContext` に、この版の一覧も 1 回で読み込むと、15 + 3n に戻る。PostgreSQL では、まだ動かしていない。

### W15-1 届いた画像から解析を始める（API と台）

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-4 | 中（約 350 行） | K9、K6-2、K12-3、W13-3 | API が画像ごとに比べるようになる。画面の動きは変わらない |

**目的** 最後の 1 枚を待たずに、届いた画像から核の検出を始める。画面を開いた時に、台を 1 つ起こしておく。

**いまの動き**
- 画面は、全部の画像を送り終えてから、まとめて 1 つの実行を始める（`detectNuclei`、`web/lib/workspace/use-workspace-runtime.ts:1131`）。
- 画像が 1 枚届くと、採用の記録と、染色の設定の版が上がる。実行の採用（`accept_run`、`api/workspace_runs.py:560`）は、解析全体の採用の記録と染色が、実行の始めと完全に同じことを求める。画像が届いている間は、必ず 409 になる。待っている工程も、染色の設定が変わると失敗する。
- 台を起こす窓口 `POST /v1/workspaces/{wid}/engine/warm`（`api/app.py:364`）は、PC 版の作業プロセスだけに効く。

**変えるもの** `api/workspace_runs.py`、`api/app.py` の `warm_engine`、K6-1 と K6-2 が作る `api/cloud/dispatch.py` と `api/cloud/ledger.py`、K12-3 が作る `api/cloud/spawner.py`、`tests/test_workspace_runs.py`、新規 `tests/test_cloud_wake.py`。`service_flags` のキーは `warm_until`（[契約 §3.3](contracts.md#33-移行)）。

**仕様**
1. 新しい窓口は作らない。画面は、届いた画像ごとの短い実行（候補、核だけ）をくり返し、最後に、全部の画像の実行を 1 つ始める。K9 があるので、最後の実行は、終わった画像を計算せずに集めるだけになる。採用も、開き直した後の読み直しも、この 1 つの実行だけで済む。
2. 実行の画像の分だけを比べる。`same_for_fields(run, selection, assignments, field_ids=None) -> str | None` を作り、画像ごとに、採用中の版（`revision_id` と `target_revisions`）、除外、染色の設定が、実行の始めと同じかを見る。

   | 所 | いま | 直した後 |
   |---|---|---|
   | 工程を待ち行列に入れる時 | 染色の設定の全部が同じ | その画像の染色が同じ |
   | `accept_run` | 採用の記録と染色の全部が同じ | 実行に入っている画像の分が同じ。違えば、いまと同じ 409 `workspace_selection_changed` か `channel_assignments_changed` |
   | `GET …/runs` の `spec_current` | 染色の設定の全部が同じ | 実行に入っている画像の分が同じ |
   | `same_detection_spec` | `channel_assignment_version` も比べる | 比べない（染色は画像ごとに比べるため） |

3. 台を起こす。クラウドの `POST …/engine/warm` は、新しい `dispatch.keep_warm(store, spawner)` を呼ぶ。
   - `Spawner` に `keep(pool, count)` を足す。`keep("cpu", 1)` は、Modal の `Cpu` の `run.autoscaler.update(min_containers=1)`。すでに起こしてあれば、期限だけを延ばす。
   - `service_flags` に `warm_until = 今 + 180 秒` を書く。次の `dispatch` が仕事を 1 件でも渡した時か、`warm_until` を過ぎた後の `dispatch` か `tick` が、`keep("cpu", 0)` で元に戻す。`tick` は 10 分ごとなので、使われない台が残るのは最長で 13 分。
   - 起こしておく分も、台帳に書く。起こす取引で、`id = warm-<UNIX 秒>`、その解析の `lab_id` と `workspace_id`、`job_id` は空、`pool = cpu`、`state = reserved`、180 秒分の額の行を足す。延ばすたびに 180 秒分を足す。`keep("cpu", 0)` の時に、実際の秒数で `settled` にする。`accept_analysis` が偽の時と、月の枠が残っていない時は、起こさずに 204 を返す。
   - 画面が呼ぶ時は、W15-2 の仕様 6 にある（M1-1 の規則 6 で決める）。
4. PC 版の `engine/warm` は、いまのまま。

画面の側は W15-2 が作る。

**試験** `tests/test_workspace_runs.py` に足す：`test_images_that_arrive_do_not_close_a_run`（染色を画像ごとに保存しながら 3 回に分けて実行し、最後の実行の仕事が、まだ実行していなかった画像の分だけ）、`test_a_run_is_adopted_while_another_image_arrives`、`test_a_changed_image_of_the_run_is_refused`（除外と、染色）、`test_the_values_equal_one_run_of_all_images`。4 つとも、試作では期待どおりに動いた（公開画像 6 視野）。`tests/test_cloud_wake.py`（偽の `Spawner`、時刻を引数で進める）：起こす、延ばす、渡した時と期限で戻す、枠がない時。命令は `uv run pytest tests/test_workspace_runs.py tests/test_cloud_wake.py`。

**完了の条件** 最後の 1 枚が届く前に、最初の結果が出る。PF-08 は W24-2 で測る。

**戻し方** RB-5。`engine/warm` を何もしない形に戻すと、台は起こさない。

**注意** `min_containers` を動いている間に変える方法は、Modal の公式の説明で確かめたが、動かしていない。公開で置き直すと、設定は 0 に戻る。

### W15-2 届いた画像から解析を始める画面

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-4 | 中（約 400 行） | W15-1、W14-3 | なし。`cloud` の画面だけ |

**目的** 画像を送っている間に、届いた視野から核の輪郭を出す。画面を開いた時に、台を 1 つ起こしておく。

**いまの動き**（`web/lib/workspace/use-workspace-runtime.ts`、行は 757d2f60）
- 画像の追加（`intakeOnce`、838 行）が終わるまで、ほかの操作は始まらない。追加の後に、`ConnectedWorkspace.tsx:884-897` の待ち行列が `detectNuclei`（1131 行）を 1 回呼び、全部の視野の核をまとめて検出する。
- `detectNuclei` は、もう候補がある視野を除く。そのままでは、最後の実行に、途中の実行で終わった視野が入らない。
- 台を起こす依頼（`warmEngine`、316 行）は、1 視野目の登録の後に出す（915 行）。

**変えるもの** `web/lib/workspace/arrival-runs.ts`、`arrival-runs.test.ts`（新規）、`use-workspace-runtime.ts`（W14-2 の `sendFields` を呼ぶ所、`detectNuclei`、`warmEngine` を呼ぶ所、`candidateSignature`、`adoptionOf`）、`web/components/workspace/review/ConnectedWorkspace.tsx`（追加の後の待ち行列）、`apps/web/cloud-tests/upload.spec.ts`。

**仕様**

```ts
arrivalRuns({save, run, show}): {add(field: string): void; stop(): void; done(): Promise<void>}
```

1. `sendFields` の `field`（1 視野の `complete` が終わった知らせ）から、核の染色が決まっている視野だけを `add` する。染色は、W14-3 で送る前に選んだ答えか、名前から決まるもの。決まらない視野は入れず、いまと同じに、追加の後で尋ねる。
2. `add` した視野は、次の順で処理する。同時に動かす実行は 1 つだけ。
   1. `save`：待っている視野をチャンネルの組み合わせごとに分け、1 組に 1 回、染色の設定を保存する（核の染色は `nuclear`、ほかは、いまの `applySetup` と同じく `measure`。`unused` はそのまま）。続けて `proposeDefinition()` を呼び、核小体の既定の決め方（要件 A02）を、最初の実行の前に決める。候補ができた後では、既定が暗い所のまま残るため。最後に解析の条件を保存する（`target: "nuclei"`。いまの `persistSpecification` と同じ中身）。
   2. `run`：待っている視野の全部で `POST …/runs`（`target: "nuclei"`、`purpose: "preview"`）。番号（`request_id`）は実行ごとに新しくする。
   3. `show`：実行を追い、終わった視野から候補を出す（いまの `followRun` と `readCandidates`）。
   4. 実行の間に届いた視野があれば、1 に戻る。
3. 送信が終わったら、動いている実行の終わりを待ち、追加した視野の全部（除外と、染色の決まらないものを除く）で同じ実行を 1 つ始める。`detectNuclei(ids, {all: true})` を足し、`all` の時は、候補がある視野も入れる。W15-1 と K9 により、終わった視野は計算し直さない。「N 視野の候補を採用」は、この 1 つの実行に対して行う。
4. 途中の実行の失敗は、画像の追加を止めない。失敗した視野は、3 の実行で 1 回だけやり直す。それでも失敗したら、いまと同じに、視野ごとに理由を出す。409 `channel_assignments_changed` と `workspace_selection_changed` は失敗に数えず、読み直してから 2 をやり直す。
5. 「実行を中止」は、送信と、動いている実行の両方を止める。始まっていない実行は作らない。3 の実行も始めない。
6. 台を起こす。画像を選んだ時に、`warmEngine` を 1 回呼ぶ。M1-1 の規則 6 で決めた時は、解析の画面を開いた時にも 1 回呼ぶ。それから 150 秒を過ぎても送信が続いていれば、もう 1 回呼ぶ（W15-1 の期限は 180 秒）。失敗しても、何も出さない。
7. `candidateSignature`（439 行）と `adoptionOf`（497 行）を、W15-1 の API と同じく視野ごとにする。染色はその視野の割り当ての中身、採用はその視野の版と除外で比べ、全体の版は比べない。いまのままだと、次の視野の `save` のたびに、前の視野の候補が画面から消える。
8. `local` と公開デモは、いまの順のまま。

**手順** (1) `arrival-runs.ts` と試験。(2) `detectNuclei` の `all`。(3) `sendFields` につなぐ。(4) 台を起こす時。(5) `cloud_stack.py`（W09-1）の上で、公開画像 18 視野を送る。

**試験**
- `web/lib/workspace/arrival-runs.test.ts`（API の代わりを使う）：実行の間に 3 視野が届くと、次の実行に 3 視野が入る。同時に 2 つは動かない。途中の失敗の後も、最後の実行が全部の視野を含む。`stop` の後に、新しい実行を始めない。染色の決まらない視野を入れない。2 回目の `save` の後も、1 回目の輪郭が画面に残る。NPM1 のある組で、追加の後の `settings.nucleolarDefinition` が、送り終えてから検出した時と同じになる。
- `apps/web/cloud-tests/upload.spec.ts` に足す：18 視野の PUT が終わる前に、1 視野目の核の輪郭が画面に出る。最後の実行の仕事が 0 件（全部が使い回し）。採用が 1 回で終わる。
- コマンド：`pnpm --filter @cytellect/web test`、`CYTELLECT_WEB_URL=http://localhost:8970 pnpm --dir apps/web test:cloud cloud-tests/upload.spec.ts`

**完了の条件** 最後の 1 枚が届く前に、最初の核の輪郭が画面に出る。PC 版の順番と依頼が変わらない。

**戻し方** RB-5。前の版の画面に戻すと、送り終えてから解析する形に戻る。

**注意** この作業の画面は、まだ試作していない。順番と条件は、W15-1 の試作（公開画像 6 視野）で確かめた API の動きに合わせた。

### K14 縮小画像を登録の時に 1 回だけ作る

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-4 | 中（約 600 行） | K5-3、W13-3、K19-1 | 視野の一覧が速く開く。画像の見え方は変わらない |

**目的** 解析を開いた時に、小さい画像をすぐ見せる。50 Mbps の回線で、縮小画像は 1 秒以内、原寸は 2.5 秒以内（PF-06）。

**いまの動き**
- `GET /v1/region-fields/{fid}/preview`（`api/regions.py:315`）は、縮小しない。画像の全画素を 8 ビットの PNG にして返す。公開の 2304 × 2304 画素の視野で、3 染色の合計が 6.4 MB、作るのに 1 染色 0.15 から 0.3 秒。
- 画面は、開いた時に、全部の視野の全部の染色を読む（`web/lib/workspace/review-preview.ts:143-154`）。
- 書き出しの ZIP を保管先から直接渡す形は、K5-2 の `GET /v1/jobs/{jid}/files/{name}/link` で済んでいる。ここでは作らない。

**変えるもの**
- `analysis/images.py`：表を使う描き方と、`reduced_preview`。変更 `tests/test_preview_display.py`。
- `api/regions.py` の `preview`、新規 `api/previews.py`、`api/registration.py`（W13-1）、`api/cloud/objects.py` の `field_key`、`api/cloud/files.py` の `draft`、`api/cloud/originals.py`、`api/cloud/backup.py`、`api/cloud/sweep.py`、`tests/test_cloud_outputs.py`、`tests/test_cloud_uploads.py`、`api/views.py`、`tests/route_access_cases.py`。
- `web/lib/workspace/review-preview.ts`、`web/components/workspace/review/ReviewImageCanvas.tsx`。新規 `tests/test_previews.py`。

**仕様**
1. 描き方。整数の画像は、値ごとの個数から百分位を求め、値ごとの明るさの表を作って引く。式は、いまの `render_preview_with_display` と同じ。公開画像と 4 通りの表示の設定、合わせて 288 通りで、PNG が 1 バイトも違わなかった。`PREVIEW_RENDERER` は変えない。
2. 縮小。`k = ceil(長い辺 ÷ 1024)`。いまと同じ 8 ビットの画像を、`k × k` の区画ごとに平均し、四捨五入する。端で余る区画は、ある画素だけで平均する。大きさは `ceil(辺 ÷ k)`。`k = 1` なら、縮小画像は作らず、原寸を使う。明るさの決め方は、画像全体の百分位のまま。測定には使わない。
3. 作る時。`register_field`（W13-1）が、配列を読んだ後に作る。クラウドでは、`fields.storage` に `preview<番号>.png` として入れ、`codec` は `none`。表示の記録（`PreviewDisplayMetadata`）と `k` も、同じ項目に入れる。名前は `field_key` で作り（`preview<番号>.png` を受け付けるようにする）、`<試行>` には受付の番号（`upload_id`）を使う。`draft.publish()` が保管先に書くのは、この縮小画像だけになる。書く時の種類は `image/png`。やり直しで 412 が返ったら、大きさが同じなら書けたものとする。項目には、いまの 5 つに `display` と `reduction` を足す（[契約 §5.1](contracts.md#51-名前)）。バックアップの `.tar` にも入れる（`verify` と `restore-files` が、`fields.storage` のすべての `key` を見るため）。K5-3 の `enqueue_originals` と、K19-1 の `none` の確認は、元画像（`ch<番号>.tif`、`ome.tif`、`labels.tif`）の項目だけを見るように直す。直さないと、縮小画像がいつまでも「圧縮していない」と数えられる。PC 版では、登録の時には作らず、最初に見た時に作って控えに置く（いまと同じ）。
4. `GET /v1/workspaces/{wid}/previews`（新しい窓口）：解析の全部の視野の縮小画像を、1 回で返す。

   ```json
   {"expires": 1797638400, "previews": [{"field_id": "…", "channel_id": "…", "url": "…", "reduction": 3,
     "size": [768, 768], "display": {}}]}
   ```

   - クラウドの `url` は、15 分で切れる署名付きの GET。研究室を確かめてから作る。ほかの研究室の解析には 404。
   - 画面は、`url` を `fetch`（`credentials: "omit"`、足すヘッダーなし）で取り、`blob:` にして使う（画像の住所に保管先を足さずに済み、入口の `Content-Security-Policy` を変えない）。403 なら、一覧の窓口を 1 回だけ読み直す。404 なら `/v1/region-fields/{fid}/preview?channel_id=…&size=reduced` を使う。
   - PC 版と、まだ縮小画像のない視野では、`url` は `/v1/region-fields/{fid}/preview?channel_id=…&size=reduced`。`display` は `null` にし、画面は `preview` の応答のヘッダーから読む。`preview` に `size=reduced|full`（既定 `full`）を足し、`size=reduced` の控えの鍵には `reduced` を足す（原寸の鍵は変えない）。
   - `input_mode` が `display-rgb` の画像は、いつも原寸を使う（表示の記録の形が違うため）。
5. 画面。一覧、染色の選択、2 つ並べる画面は、縮小画像を使う。大きく見せる画像は、縮小画像を先に出し、原寸（`size=full`）が届いたら替える。拡大していなくても替える。縮小画像は、幅 `size[1] × reduction`、高さ `size[0] × reduction` に広げて描く。輪郭の座標は、原寸のまま。`display` の確かめ方は、いまと同じ。
6. 原寸は保管しない。1 視野で最大 6.4 MB 増え、1 枚 20 MB の基準（CO-08）を超えるため。API が作り、手元の控えに置く。縮小画像は、2304 × 2304 画素の 3 染色で 0.46 MB。

**手順** (1) 描き方を替え、いまの PNG と比べる試験。(2) `reduced_preview` と `size`。(3) 登録の時の作成。(4) 一覧の窓口。(5) 画面。

**試験**
- `tests/test_preview_display.py::test_the_table_draws_the_same_png`：登録済みの公開画像と、8 ビット、同じ値だけの画像、`gain` の両端。
- `tests/test_previews.py`：縮小した画像の大きさと、端の区画の平均。別の研究室には 404、期限の後は 403（`fake_s3`）。縮小画像のない古い視野でも開ける。`url` が 404 の時に、`size=reduced` で開き直す。圧縮が終わった後の `tick` が仕事を作らない。夜間の処理が `backed_up` を書く。W13-3 の試験「1 バイトも書かない」は、「縮小画像のほかは書かない」に替える。
- PF-06：`apps/web/cloud-tests/` に、回線を 50 Mbps にした Chromium で、縮小画像と原寸の時間を 10 回ずつ測る試験を足す。検証環境で動かす。
- 命令：`uv run pytest tests/test_preview_display.py tests/test_previews.py`

**完了の条件** PF-06 を満たす。住所は研究室の人だけが開け、15 分で切れる。

**戻し方** RB-5。画面が `preview` の既定（原寸）を使う形に戻る。

**注意** PF-06 は、まだ測っていない。登録の時に増える時間は、2304 × 2304 画素の 1 染色で約 0.2 秒（手元）。`complete` の応答の 95% が 2 秒（この作業で決める基準）を超えたら、作るのを K5-3 の圧縮の仕事に移す。`scripts/measure_upload_memory.py` ももう一度動かし、900 MiB 以内を確かめる。

### K11-1 GPU の計算をまとめるしくみ

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-2 | 大（約 750 行） | K12-4、M1-2 | 新しい版が選べるようになるだけ。既定の検出と、配布済みの PC 版の動きは変わらない |

**目的** 核ごとに 1 回ずつ呼んでいるネットワークを、まとめて呼ぶ。新しい計算は新しい版だけに入れ（核ごとの検出 `cellpose-sam-ncl-parent` は `4.4.0`、画像全体の検出 `cellpose-sam` は `4.0.1`）、いまの版の計算は 1 行も変えない。検出の型は `protocol_version` で 1 つに決まるので（`compartment_engine.py:59`）、2 つの検出に同じ番号を使えない。

**いまの動き**
- `parent_conditioned_inference`（`engines/cellpose/runner.py:116`）は、核ごとに切り出して `network.eval` を呼ぶ。まわりの空白は 32 画素、まとめる数は 1、精度は 32 ビット（`load_network`、256 行）。公開の NCL の画像（1536 × 1739 画素、94 核）で、ネットワークを 330 回呼ぶ。8 つずつまとめると 42 回、空白を 8 画素にすると 13 回になる（回数は、部品のコードで数えた。時間は測っていない）。
- サーバーは、起きるたびに、1.23 GB の重みを 4 回読んでハッシュ値を計算する（`engines/cellpose/server.py:110-132`）。
- クライアントは、`runner_sha256` が自分の `runtime.lock.json` か `baseline_runner_sha256` と同じ答えだけを受け取る（`analysis/cellpose_engine.py:373-379`）。サーバーは、標準のモデルには前の `runner`（`baseline/`）を使う（`engines/cellpose/server.py:160`）。

**変えるもの**（1 つの PR で同時に変えないと、試験か配布済みの版が落ちるもの）

| ファイル | 変えること |
|---|---|
| `engines/cellpose/runner.py` | `4.4.0` と `4.0.1` の道。`selected_model`（42 行）と `infer`（308 行）の版の比べ方。`load_network`（256 行）の控えの鍵に精度を足し、受領の記録（304 行）には、実際に読み込んだ精度を書く |
| `engines/cellpose/server.py` | 依頼の版で `runner` を選ぶ。`PARAMETER_RANGES` に `tile_batch`。`/health` に、使える版の一覧 |
| `engines/cellpose/runtime.lock.json`、`gpu.lock.json` | `runner_sha256`。新しい項目 `earlier_runners`（`{"98db8e81…": ["4.0.0", "4.1.0", …], "a3739e14…": […]}`）。`baseline_runner_sha256` は、配布済みの版の試験のために残す |
| `infra/Dockerfile.cellpose-gpu` | 前の 2 つの `runner` を `/app/engines/cellpose/runners/<ハッシュ値>/` に入れる。重みの確認を、作る時に行い、結果を `verified.json` に残す |
| `analysis/cellpose_engine.py` | `cellpose-sam-ncl-parent` の `protocol_version` に `4.4.0`、`cellpose-sam` に `4.0.1`。版を比べている 94、561、565、584 行（輪郭の仕上げを含む）で、`4.4.0` を `4.3.0` と同じに扱う。`tile_batch`（1 から 32）と `precision`（`float32`、`bfloat16`）。受け取ってよい `runner` を、版ごとに決める |
| `packages/contracts/openapi.json`、`apps/web/src/lib/generated.ts`、`apps/web/src/lib/workspace/cellpose-settings.ts`、`use-workspace-runtime.ts:988`、`ConnectedWorkspace.tsx:1079`、`services/proposal-worker/src/contract.json` | 型と選択肢、版の比べ方 |
| `analysis/region_exports.py`（152、157 行の版の比べ方）、`docs/methods.md`、`docs/segmentation-models.ja.md`、`engines/cellpose/README.md` | 版の一覧と説明 |
| `tests/test_cellpose_remote.py`、`test_cellpose_runtime.py`、`test_cellpose_modal.py`、`test_ncl_model_profile.py`、`scripts/cellpose_modal_check.py` | 上の決まり |

**仕様**
1. まとめ方。Cellpose 4.2.1.1 は、切り出した小片を必ず `cellpose.core._forward(net, tiles)` に渡す。これを使い、Cellpose のほかの部分を変えずにまとめる。
   1. 集める：`_forward` を、受け取った小片を順に覚え、0 を返す関数に替え、全部の核で `network.eval(…, compute_masks=False)` を呼ぶ。
   2. 計算する：覚えた小片を `tile_batch` 個ずつ、本物の `_forward` に渡す。
   3. 返す：`_forward` を、2 の答えを同じ順で返す関数に替え、もう一度 `network.eval` を呼ぶ。つなぎ合わせ、大きさを戻す所、輪郭を作る所は、Cellpose のコードがいまと同じに行う。
   4. 覚えた数と返した数が違えば `cellpose_inference_failed`。`_forward` は、例外の時も必ず元に戻す。
2. 画像全体の検出（`cellpose-sam` の `4.0.1`）は、`tile_batch` を `batch_size` に渡すだけでよい。
3. `4.3.0` と `4.0.0` までの版は、いまのコードを通る。まとめ方、空白、精度のほかは、`4.4.0` を `4.3.0` と、`4.0.1` を `4.0.0` と同じに扱う。前の版の依頼に `tile_batch` か `precision` が付いていたら、クライアントは `cellpose_model_protocol_mismatch`、サーバーは `cellpose_remote_input_invalid`（どちらも、いまあるコード）。
4. `runner` の選び方。`4.4.0` と `4.0.1` は新しい `runner`。それより前の版は、標準のモデルなら `98db8e81…`、追加学習したモデルなら `a3739e14…`。配布済みの PC 版は、いまと同じ `runner` の答えを受け取る。
5. 重み。サーバーは、起きた時に、`verified.json` の大きさと更新時刻が同じことだけを確かめ、ハッシュ値を計算し直さない。イメージはダイジェストで固定しているので、中身が変わることはない。違えば、いまと同じに全部を計算する。
6. 受領の記録に `tile_batch`、`precision`、`network_calls` を足す。
7. 追加学習した重みは、いまの公開済みのイメージからそのまま引き継ぐ。新しい重みを公開の場所に置かない。

**手順** (1) `runner` のまとめる道と、偽のネットワークでの試験。(2) 前の `runner` を選ぶサーバー。(3) 型と画面の選択肢（既定は変えない）。(4) イメージを公開し、ダイジェストを `infra/modal_cellpose.py` と K12-4 の `Gpu` に入れる（公開と配置は、オーナーの許可）。

**試験**
- `tests/test_cellpose_runtime.py::test_batched_tiles_give_the_same_labels`：小片ごとに答えが決まる偽のネットワークで、まとめる数 1、8、32 のラベルと記録が、1 つずつの時と同じ。精度の違う 2 つの依頼を続けて送ると、網の読み込みが 2 回になり、受領の記録の精度がそれぞれ正しい。版の番号だけを替えた依頼で、輪郭の仕上げまで `4.3.0` と同じになる。
- `tests/test_cellpose_remote.py`：前の 2 つの `runner` を期待するクライアントが、それぞれ受け取れる。新しいクライアントが、`4.3.0` の依頼に新しい `runner` の答えを受け取らない。
- CI の `fiji-browser` にある、CPU での一致の確認（`scripts/cellpose_remote_check.py --start-service --require-identical`）が、`4.3.0` でそのまま合格する。

**完了の条件** 前の版の答えが、直す前と 1 画素も違わない。配布済みの PC 版が、新しいイメージで動く。

**戻し方** RB-6：前の版のコンテナを置き直す。

**注意** Cellpose の実物では、まだ試していない（この計算機に、Cellpose の実行環境がない）。1 の 1 と 3 で、小片の順が同じになることは、ソースで確かめた。

### K11-2 空白と精度を変えた新しい版を確かめ、既定にする

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-2 | 中（約 350 行） | K11-1 | 新しい検出の既定が変わる。結果がわずかに変わりうる。前の版は選べる |

**目的** 空白 8 画素、まとめて計算、半分の精度（`bfloat16`）を確かめ、基準に合ったものだけを、新しい版（`4.4.0`、`4.0.1`）の既定にする。

**変えるもの** `scripts/cloud_measure.py`（`gpu` に条件の一覧）、`analysis/cellpose_engine.py`（既定の値と既定の版）、`api/run_recipes.py`、`web/lib/workspace/cellpose-settings.ts`、`fixtures/public/baseline/`（組 `cellpose`）、`docs/public-nucleolar-validation.md`、`docs/methods.md`、`docs/cloud-gpu.ja.md`。

**仕様**
1. 測る前に、次を PR に書いて固定する。画像は M1-2 と同じ 6 枚に、`actd` の 18 視野（NPM1 の染色を、同じ検出で）を足す。GPU は、M1-2 で決めた種類。
2. 条件は 6 つ。空白 32 と 8、まとめる数 1 と 16、精度 `float32` と `bfloat16` のうち、(32, 1, `float32`)＝いま、(32, 16, `float32`)、(8, 16, `float32`)、(32, 16, `bfloat16`)、(8, 16, `bfloat16`)、(8, 1, `float32`)。
3. 決め方。
   1. いまの版の生のラベルと、測定まで終えた核小体を、E1-1 の D で比べる（EQ-04）。加えて、`actd` の比較の結論を E で比べる。
   2. 1 つ目（いま）は比べる相手で、候補に数えない。比べるのは、同じ日に、同じ GPU で動かした 1 つ目の結果。残りの 5 つのうち、D と E の両方に合い、1 枚の秒数（M1-2 と同じ数え方の `t`）がいちばん短いものを `4.4.0` の既定にする。
   3. 5 つとも合わなければ、既定は `4.3.0` のままにする。
      画像全体の検出（`cellpose-sam`）は、空白を使わない。まとめる数と精度の組 (1, `float32`)＝いま、(16, `float32`)、(16, `bfloat16`) の 3 つを、BBBC013 の 3 視野で比べ、同じ決め方で `4.0.1` を既定にするかを決める。
   4. 基準に合わせるために、画像を外す、基準を変える、別の値を足して試すことをしない。
4. 既定を変えるのは、新しい検出だけ。保存した結果と、保存した条件（`4.3.0` など）は、その版のまま動く。画面は、版の名前と「前の版」を選べるようにする。公開デモは変えない。
5. GPU の種類を、1 つの比較の中で混ぜない決まり（`docs/cloud-gpu.ja.md`）は、M1-2 の結果で書き直す。

**試験** `tests/test_cellpose_runtime.py`：既定の値、前の版の値が変わらないこと。`tests/test_baseline.py`：組 `cellpose` の生のラベルから、核小体と測定値までを CI で測り直す（GPU は使わない）。検証環境：EQ-04 と、18 枚の時間（PF-08 の GPU の分）。

**完了の条件** 核小体の数の差が 1% 以内、重なりの一致が 0.99 以上。前の版が選べる。既定を変えることを、オーナーが承認した。

**戻し方** RB-6。既定の版を `4.3.0` に戻す。結果に版が残るので、計算し直しを案内できる。

**注意** 時間と一致のどちらも、まだ測っていない。

### P1-2 前の計算の道を消す

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | — | 小（削る行が中心） | P1-1、K13-3 | 動きは変わらない |

**目的** 2 つの道を持ち続けない。P1-1 を配布した版の、次の版で消す。

**始める条件** P1-1 の版を配布してから 14 日たち、`CYTELLECT_FAST_PATHS=,` に戻した報告も、基準との違いの報告もない。1 つでもあれば、その道だけを残して直す。

**変えるもの**
- 消す：`analysis/options.py`、`tests/test_options.py`、`analysis/region_windows.py` の「画像全体を返す」道、`analysis/background_candidate.py` の前の式、`analysis/engine.py` の `_compiled_bridge` と、JAR の全部を渡す道。
- 残す：`Correction` がない時に元の TIFF のハッシュ値を計算し直す道（解析の仕事が使う）、Store 版の道。
- 画面の、6 つの依頼で直す道（`web/lib/workspace/api-adapter.ts` の `editMask` と `correct` の前の形）と、`SessionView.corrections`。`POST …/region-edits` の窓口は、公開デモと、前の版の画面のために残す。
- `.github/workflows/ci.yml` の 2 つ目の組み合わせ、`infra/` と[契約 §1](contracts.md#1-2-つの実行の形)、[§2](contracts.md#2-設定環境変数)の `CYTELLECT_FAST_PATHS`。
- 起動の時に、変数が残っていても無視する（オーナーの PC で起動が止まらないように）。

**試験** 基準との比較（`uv run pytest tests/test_baseline.py`）と、ブランチでの Fiji と Windows の試験。

**完了の条件** `grep -rn "FAST_PATHS\|fast(" packages services infra scripts` が 0 件。基準と一致する。

**戻し方** RB-1。
