# クラウド移行：作業の仕様（解析の計算と、測定の基準）

[実装計画](plan.md)の作業のうち、比べる基準、最初の測定、計算と起動の速さ、輪郭の修正、縮小画像、GPU の改善の仕様。1 つの節が 1 つの PR になる。進め方の決まりは[計画 §4](plan.md#4-進め方の決まり)、名前・値・形は[契約](contracts.md)、試験の番号は[試験](tests.md)、環境の操作は[手順書](runbooks.md)にある。

行番号は `757d2f60`。ずれていたら、書いてある関数か文で探す。

- 新しい計算の道（K8、K10、K13）は、`CYTELLECT_FAST_PATHS` を切ったままマージする。PC 版で有効にするのは P1-1、前の道を消すのは P1-2。両方の道がある間は、CI が全部の試験を両方で動かす。
- 「試作」「手元」と書いた数は、公開画像だけを使い、CPU 4 コア（2.1 GHz）の共用の計算機で測った。確かめていないことは、作業ごとの「注意」に書いた。

### E1-1 比べる基準と、比べる道具

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-1 | 中（約 700 行） | なし | なし（道具と試験だけ） |

**目的** 配布中の PC 版が出す輪郭と数値を、公開画像で固定する。その後の変更が結果を変えていないことを、同じ道具で、手元、CI、テスト環境、オーナーの PC のどこでも確かめる。K2-1、K4-1、K8-1 などのマージより先に入れる。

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
   | D | 視野ごとの個数の差の絶対値の合計が、基準の個数の合計の 1% 以内。重なりの一致（全部の視野を合わせて 1 つの値）が 0.99 以上。核小体と細胞は、分けて比べる |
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

   続けて、作業中のフォルダーから `record` を 2 回行い、`compare <1 回目> <2 回目> --outlines exact` で、値まで 1 つも違わないことを確かめる。違いがなければ `pack <1 回目>` で `fixtures/public/baseline/` に置く。`pack` は、全部の組の全部の視野がそろっていない記録を断る。GPU で検出する組 `cellpose` だけは別に足し、ほかの組を作り直しても残る（M1-2）。
8. 基準を作り直すのは、計算の版を上げて結果を意図して変えた時だけ。まだ配布されていない変更なので、その PR のコミットで作る（`release.tag` は空になる）。PR に、理由と `compare` の結果を書く。試験を通すために作り直さない。

**手順** (1) `compare` と、小さい数値の配列での試験。(2) `drain` と `record`。(3) `actd` を `--here` で 2 回。(4) Docker 版で全部の組を 2 回、`pack`。(5) `tests/test_baseline.py`。(6) `csv`、`conclusion`、文書。

**試験** `tests/test_baseline.py`（CI、Fiji なし）
- `test_saved_nuclei_give_the_baseline`（EQ-02）：画像は `seed.zip` と `fixtures/public/` から、基準の SHA-256 で探す。`cytellect_worker.regions.detect_nuclei` を、保存した核の輪郭を返す関数に替え、`Workspace.run` で核小体、核質まで動かす。核小体と核質の輪郭は A、値は B。K8-1 の後は、`CYTELLECT_FAST_PATHS` が `,` と 3 つ全部の 2 通りで動かす。手元の 1 コアで、`actd` の 2 つの背景が、前の道で約 45 秒、新しい道で約 20 秒。
- `test_the_reference_experiment_keeps_its_conclusion`（EQ-05 の CI の分）：`actd` の比較の統計が B と E。
- `test_each_level_fails_just_over_its_limit`：段ごとに、限度のすぐ内側と外側。
- `test_the_csv_comparison_prints_no_value`：目印の群の名前と値を入れた 2 つの CSV で、出力に目印がない。行の順と番号を変えても一致する。
- `test_the_files_match_the_manifest`：SHA-256 と、入力がすべて登録済みであること。
- テスト環境（オーナーの許可が要る）：M1-1 の `cpu` が、`open_set` と `measure` をクラウドの台の中で動かして同じ形の結果を返し、EQ-02 と EQ-03 を `compare` で判定する。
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
   - `start`、`cpu`、`gpu` は、`--once` を付けると、1 台だけで 1 回ずつ動く。道具を試す時に使う。
   - 使う画像は、E1-1 の `actd` と `large`、M1-2 の 6 枚だけ。結果と画面に、アカウント、住所、環境の名前、呼び出しの番号を出さない。会社が返したエラーの文は、短いコードに替える。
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
3. CPU の台の数。`S` は `start` の 38 番目、`W` は、起きている 1 台が、背景「原値」の 54 件（18 視野 × 3 つの領域）を続けて終える秒数（3 回の最大）。`n = ceil(W ÷ (60 − S − 5))`。5 秒は、往復と転送の余裕。`n` が 9 以下なら、資料の 9 のまま。10 から 27 なら、その数をテスト環境の `CYTELLECT_CPU_CONTAINERS` にする。本番は、K12-3 の表の値と `n` の大きいほう。PF-01 と PF-08 の秒数は、規則に収まれば変えない。`n` が 27 を超えるか、`S` が 55 秒以上の時だけ、CPU だけの「全部」を ceil(S + W ÷ 27 + 5) 秒にした案をオーナーに示す。
4. 1 回の上限。画像 1 枚の仕事（大きい画像の核の検出を除く。上限が画素から決まる）の最大が 90 秒を超えたら、`run_seconds` の 180 秒では余裕が足りない。[契約 §6.1](contracts.md#61-状態と期限)の値を直す PR を先に出す。最大のメモリー（記録の `peak_rss_mb`）が 3.2 GiB（4 GiB の 8 割）を超えたら、`memory` を `(6144, 7168)`、`worker_memory_mb` を 6144 にし、K6-2 の単価も直す。
5. 保管先（R2 と Tigris の東京）。測る場所は、日本の回線の PC、東京の Cloud Run、Modal の台の 3 つ。
   - 先に、要る機能を確かめる：`If-None-Match: *` を付けた PUT と、それを含む署名付きの住所、14 日の削除の防止、`app` の住所だけを許す CORS。Tigris に 1 つでも足りなければ R2。`--from pc` の時に、道具が両方で確かめる。14 日の削除の防止は、消した後も、前の版として中身が残り、その版を消せなければ満たす（オーナーの判断）。R2 は DELETE を断る。Tigris の Object Lock は、DELETE を受けて前の版を残す。R2 で外れたら、道具か設定の誤りなので、何も決めない。混み合っている（429）、保管先の側の失敗（500 番台）、答えがない、のどれかなら、機能については何も言えないので、記録せずに止まる。
   - そろっていれば、Tigris の失敗の数が R2 以下で、「終わりまで」の 95% の値が、3 つの場所と読み書きの種類の組み合わせのすべてで、R2 の 1.2 倍以内なら Tigris。1 つでも外れたら R2。Tigris を先に選ぶのは、置き場所が東京に決まるため。Tigris に決まった時は、既定の保持が保管先の全体にかかり、`incoming/` の消した中身も 14 日残って保存料がかかるので、[契約 §5.1](contracts.md#51-名前)の削除の防止と、前の版を消す処理を先に決め直す。R2 の 95% の値が失敗になった組（50 回のうち 3 回、18 本同時は 5 回のうち 1 回）があれば、比べる元がないので、決めない。
6. 台を起こす時（W15）。画像を選んだ時に 1 回起こす。`S` が 3 秒を超えていれば、解析の画面を開いた時にも 1 回起こす。
7. `decide <フォルダー>` は、上の規則だけで、設定の名前、値、もとの数を表にする。人が値を選ぶ引数は作らない（引数で渡すのは、公式の価格表で読んだ GPU の単価だけ。M1-2）。要る回が 1 つでも欠けている時、同じ回が 2 つある時、1 つの設定を決める記録（2 つの命令にまたがるものは、その両方）に 2 つ以上のコミットが混ざっている時は、その設定を決めず、理由を書いて、終了コード 1 で終わる。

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
| 1 | 1-3 | 中（約 450 行） | M1-1。動かす時は、手順 1-2 のアカウントと、オーナーの許可 | なし |

**目的** GPU の種類ごとの速さと、結果の違いを測り、どの GPU を何台使うかを、先に決めた規則で決める。道具は先に作り、許可が出るまで GPU を動かさない。

**いまの動き** GPU のサーバーは L4 か A10 の 1 台（`infra/modal_cellpose.py:36-40`）。2 つの種類で結果が同じことは、まだ確かめていない（`docs/cloud-gpu.ja.md`）。

**変えるもの**
- `infra/modal_measure.py`：クラス `Gpu`。種類は、命令の引数で選ぶ。アプリの名前は M1-1 と同じ `cytellect-measure` で、`Gpu` だけを入れた別のアプリにする（1 つのアプリに入れると、どの命令でも両方のイメージを組み立てるため）。
- `scripts/cloud_measure.py`：`gpu` と、`decide` の 4 つの設定。歯止めは M1-1 のものを、そのまま使う。
- `scripts/baseline.py`：組 `cellpose`。画像の用意、記録、`pack`。段 D は、核小体と細胞を分けて比べる（E1-1）。
- `fixtures/public/baseline/`：測った後に、L4 の生のラベルを足す（足せるのは、合わせて 3 MB までの残りの約 1.2 MB）。
- `tests/test_cloud_measure.py`、`tests/test_baseline.py`、`runbooks.md`（[§18](runbooks.md#18-クラウドの速さを測る)）、`docs/validation.md`、[試験 §1](tests.md#1-数値の差の基準)。

**仕様**
1. イメージは、公開済みの `infra/modal_cellpose.py` の `IMAGE` と同じダイジェスト。測る道具（`scripts/cloud_measure.py`）を横に置くだけで、重みも部品も足さない。台の大きさは K12-4 の `Gpu` と同じ（2 コア、8 から 10 GiB、時間の上限は `Cpu` と同じ）で、同時に動くのは 1 台だけ。台の中で、イメージの `engines/cellpose/server.py` を起こし、同じ台の中から呼ぶ。計算は、いまの版のまま。ネットワークの回数と秒数は、Cellpose が小片を渡す関数（`cellpose.core._forward`）の前後の時計で数える。
2. 画像は 6 枚：BBBC013 の 3 視野（核の染色を、細胞の検出 `cellpose-sam` 4.0.0 で画像全体）、4DN の NCL の 1 視野（`fixtures/public/nucleolar/manifest.json`。検出は `cellpose-sam-ncl-parent` 4.3.0）、`large` の 2 視野（一覧の 1 番目の未処理と、4 番目の ActD。NPM1 を同じ検出で）。
   - 条件は、製品の始めの値のまま。モデルはどれも標準の `cpsam_v2` なので、1 つの台が読み込むのは 1 回だけ。追加学習した重みは、台にあるが使わない。
   - 核は、`large` では基準（E1-1）の輪郭、4DN では手元の StarDist の輪郭（Fiji が要る）。基準に `cellpose` が入った後は、4DN でも基準の輪郭を使う。StarDist の核が、別の PC や別の Fiji でも同じになるとは限らず、1 画素でも違うと種類どうしを比べられない。結果のフォルダーに、別の核か別のコミットで測った回があれば、台を始める前に止まる（お金を払った後に「決めない」で終わらないようにするため）。
   - 依頼は、製品のクライアント（`analysis/cellpose_engine.py`）が送るものと 1 バイトも違わない。答えは、同じクライアントの検査（`runner`、モデル、部品の版）に合格したものだけを使う。
3. 種類ごとに 1 つの命令 `gpu --gpu L4`（`A10`、`L40S`）で、冷えた台 3 回と、続けて 3 回。1 台に 1 回の呼び出しで、3 台目の呼び出しの中で、4 回分（冷えた 1 回と、続けて 3 回）を行う。台が 0 になってから、次の台を始める。呼び出しは 3 回なので、`plan` の上限は、種類ごとに 1,800 + 3 × 830 = 4,290 秒。
4. 残すもの。1 回ごとに 1 行。`run` は `<種類>/cold/<番号>` か `<種類>/awake/<番号>`。

   | 名前 | 中身 |
   |---|---|
   | `parts.health`（冷えた回だけ） | 渡し終えてから、`/health` が返るまで。GPU の空きを待つ時間と、台の起動を含む。画像を送る時間は含まない（K12-4 の台は、番号だけを受け取るため）。この PC の時計だけで測る：全体から、渡す時間と、台が `/health` の後に使った時間を引く |
   | `parts.server`（冷えた回だけ） | サーバーを起こしてから `/health` が返るまで。長い部分を探す時だけに使う |
   | `parts.model` | モデルの読み込み。最初の依頼を、信号のない 1 画素の画像にして測る（ネットワークは動かない） |
   | `parts.<画像>` | 画像ごとの秒数。台の中で、依頼を送ってから、答えを受け取り終えるまで |
   | `network.<画像>` | ネットワークの呼び出しの数（`calls`）と秒数（`seconds`） |
   | `machine.gpu` | GPU の名前。頼んだ種類と違えば、その回は失敗（`another_gpu`） |
   | `outlines` | 生のラベルと、使った核の SHA-256。中身は、E1-1 の形で `<種類>-<回>` のフォルダーに置く |

5. 規則。順に当てはめる。どれか 1 回でも記録がない、同じ回が 2 つある、2 つ以上のコミットが混ざっている時は、決めない（M1-1 の 7）。
   1. L4 の 1 回目の生のラベルを基準（組 `cellpose`）にする。L4 の残りの 5 回と、A10 と L40S の 6 回ずつを、E1-1 の D で比べる（EQ-04）。1 回でも外れた種類は使わない。L4 の中で外れた時、別の画像か別の核で検出した記録がある時は、比べられないので決めない。
   2. 続けて 3 回の、全部の画像の秒数の 95% の値（M1-1 と同じ数え方。18 個のいちばん長いもの）を `t`、冷えた台 3 回の `health` と `model` の合計の最大を `s` とする（モデルは、最初の依頼で読み込まれるため）。`s + ceil(18 ÷ 4) × t + 40` が 150 秒以内の種類だけを残す（40 秒は CPU の工程の分）。失敗した回は、いちばん長いものとして数えるので、1 回でも失敗した種類は残らない。どの種類にも失敗があれば、決めない。
   3. 残った種類のうち、`t × 1 秒の単価` がいちばん小さいもの。単価は、K6-2 と同じ大きさの台（GPU 1 つ、2 コア、8 GiB）の合計で、測った日の公式の価格表で読む（値は別紙）。同じくらい（いちばん小さいものとの差が 10% 以内）なら、速いほう。`decide` に `--price <種類>=<値>` で渡す。2 種類以上が残ったのに単価がなければ、決めない。表には、単価も額も出さない。
   4. 台の数は、2 の式の 4 を 1 から順に増やし、150 秒に収まるいちばん小さい数。4 で収まる種類がなければ、値を示してオーナーに決めてもらう。
   5. 選んだ種類（決まらない時は、D で合った種類のどれか）の `t` が 60 秒を超えれば、GPU の工程の上限（180 秒）に余裕がない。[契約 §6.1](contracts.md#61-状態と期限)を先に直す。
6. 決まった後に、L4 の 1 回目の記録を、`uv run python scripts/baseline.py pack <フォルダー>/L4-cold-1` で基準に足す。ほかの組は変えない。いつ、どの GPU とイメージで測ったかは、`manifest.json` の `cellpose` に残る。

**手順** (1) 規則と、偽の記録での試験。(2) `Gpu` と、代わりのサーバーでの試験。(3) 許可を得て `gpu --gpu L4 --once` を動かし、道具を直す。(4) 3 つの種類を動かし、`decide` の表を PR に書く。(5) L4 のラベルを基準に足す。

**試験**（通信なし）
- `tests/test_cloud_measure.py`：規則の各段の、境目の内側と外側。欠けた記録、混ざったコミット、外れた輪郭、記録と違う輪郭からは、何も決まらない。単価が表に出ない。`Gpu` のイメージが `IMAGE` と同じで、サーバーの設定が `infra/modal_cellpose.py` と同じ。歯止め（許可された秒数、Ctrl+C、3 回続けての失敗、名前と住所を出さないこと）は、ほかの命令と同じ試験を `gpu` にも通す。台の中は、このリポジトリの `server.py` を、代わりの `runner` で動かす。
- `tests/test_baseline.py`：6 枚の画像、染色、核、条件。4DN の代わりの小さなファイルが、途中で切れた時と 1 ビット違う時に断られ、何も残らない。`pack` が、ほかの組を変えない。核小体の違いが、細胞の広さに隠れない。`fiji` の印が付いた 1 件は、手元の StarDist の核が、基準と全画素で同じことを確かめる。

**完了の条件** GPU の種類と台数を決め、K12-4 の `Gpu` と K6-2 の単価に入れる値を PR に書き、L4 の生のラベルを基準に足した。

**戻し方** M1-1 と同じ。足した組は、その PR を取り消すと消える。

**注意**
- この作業では、GPU もクラウドも 1 度も動かしていない。手元では、イメージを作った時のコミットの `server.py` と `runner.py` を、Torch と Cellpose の部品だけを代わりのものにして動かし、上の 6 枚の画像で、`gpu` から `decide` までを通した。4DN の画像の核は 94 個、ネットワークの呼び出しは 330 回で、K11-1 に書いた数と同じだった。時間と輪郭は代わりのものなので、結果ではない。
- 3 台目は、4 回分を 1 回の呼び出し（600 秒まで）で終える。終わらない種類は `time_limit` で失敗し、使わない種類になる。規則 2 の 150 秒に収まる種類なら、4 回分は 528 秒までで終わる。
- GPU の空きを約 4 分より長く待った回は、台が始まっても何もせず、`call_expired` で失敗する。150 秒には収まらないので、それも結果として数える。
- 確かめていないこと：種類を `with_options` で選んだ台が、頼んだ大きさと GPU で始まること。横に置いた道具を、台の中の利用者 10001 が読めること。4DN の画像を、出どころから取ること（代わりの小さなファイルで試験した）。それに、M1-1 の注意に書いたこと（操作を禁じた台が受け取る入力の大きさ、台がなくなったことの見分け方）。
- 4DN の元画像はリポジトリに置けない。測る時に出どころから取り、SHA-256 を確かめる。置いてよいのは、出どころを書いた計算の結果だけ。

### K8-1 速い計算への切り替えと、囲みの関数

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-6 | 小（約 250 行） | E1-1 | なし。切り替えを切ったままマージする。有効にするのは P1-1 |

**目的** 新しい計算の道を、配布の前に確かめるための切り替えを作る。領域を囲む長方形の中だけを読む処理（K8-2）が使う関数も置く。

**いまの動き**
- 領域を 1 つ測るたびに画像全体を読んでいた処理のうち、核ごとの要約（#359）と測定（#362。原値、自動の背景、確認した背景）は、囲みの中だけを読む形（`analysis/masks.py` の `region_boxes`）に直り、`main` に入っている。前の道は残っていないので、この 2 つに切り替えは要らない。
- 1536 × 1536 画素、24 核の公開画像 1 視野で、核小体と核質を 1 回動かすのに、原値で 3.8 CPU 秒、自動の背景で 6.5 CPU 秒かかる（#362 の後。核の検出を除く）。測定は 0.14 秒だけで、多くは核小体の検出（2.6 秒）と自動の背景（2.7 秒）が使う。
- 残っている所。どれも、領域の数だけ画像全体を比べる。

| 場所 | 直す作業 |
|---|---|
| `analysis/nucleolar_detector_v2.py:173-180`、`189-231` | K8-2 |
| `analysis/cellpose_engine.py:412-445`、`448-491`、`analysis/ncl_signal_support.py:47-50`、`worker/regions.py:451-452` | K8-2 |
| `analysis/background_candidate.py:90-131` | K8-3 |

**変えるもの**
- 新規 `analysis/options.py`、`analysis/region_windows.py`、`tests/test_options.py`、`tests/test_region_windows.py`。
- 変更 `api/app.py` の `create_app` と `worker/main.py` の `main`：起動の時に `options.enabled()` を 1 回呼ぶ。名前の打ち間違いを、最初の解析ではなく起動で見つけるため。
- 変更 `.github/workflows/ci.yml`、`docs/ci.md`。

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
   def region_windows(labels) -> dict[int, Window]     # fast("measurement") なら region_boxes、違えば、どの番号にも画像全体を返す
   def grown(window, margin, shape) -> Window          # 四方に広げ、画像の端で切る
   def inside(inner, outer) -> Window                  # outer の中での inner の場所
   ```

   - 前の道と新しい道で、ループを 2 つ書かない。どちらの道でも、同じ番号を、小さい順に返す。違うのは読む広さだけ。
   - 使い始めるのは K8-2。K8-3 は、囲みを使わない方法のほうが速い。
   - 2026-12-26：`region_windows` と「画像全体を返す」道は、[どんな画像も開く設計](../open-any-image/plan.md)の R3 で先に消した。核の多い視野で、核ごとに画像の全体を読むと、解析が何時間もかかるため。いまは、どの設定でも `masks.region_boxes` の囲みだけを読む。結果が同じことは、登録した画像の全部で確かめた。`grown` と `inside` は残る
3. CI。`python-tests` の組み合わせに `paths: [",", "measurement,engine-start,corrections"]` を足し、`CYTELLECT_FAST_PATHS` に入れる。いまの試験の全部が、両方の道で動く。
   - 1 つ目の結果だけを、いまの名前 `python-tests-<番号>` で残し、`python` の仕事がまとめる。2 つ目は `fast-path-tests-<番号>` にする。`python` は `needs.python-tests.result` を見るので、どちらかが落ちればマージできない。
   - 手元では `CYTELLECT_FAST_PATHS=measurement,engine-start,corrections python3 scripts/dev.py check --related` を足して動かす。

**手順** (1) `options.py` と試験。(2) CI の組み合わせ。(3) `region_windows.py` と試験。

**試験**
- `tests/test_options.py`：既定、`,`、空白、知らない名前、起動で止まること。
- `tests/test_region_windows.py`：番号を 40 億まで飛ばした輪郭、1 画素の領域、端に触れる領域、領域のない画像で、両方の道の囲みが、同じ番号の全部の画素を、同じ並び順で含む。広げた囲みと、その中での場所が正しい。
- EQ-02：`uv run pytest tests/test_baseline.py` を、`CYTELLECT_FAST_PATHS` が `,` と 3 つ全部の 2 通りで動かす。

**完了の条件** 知らない名前では起動しない。CI が、いまの試験の全部を両方の道で動かす。

**戻し方** RB-1。

### K8-2 核小体の検出と、核との結び付けを囲みの中だけで計算すること

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-6 | 中（約 400 行） | K8-1 | 切り替えを切ったままマージするので、動きは変わらない。有効にするのは P1-1 |

**目的** 核小体の検出と、Cellpose の答えを核に結び付ける処理を、核を囲む範囲だけで行う。

**いまの動き** `detect_nucleoli_v2`（`analysis/nucleolar_detector_v2.py`）は、目印の染色の背景を画像全体で引き（`rolling_ball` とガウスのぼかし）、核ごとに画像全体を比べ、縮め、連結成分を数える。結び付け（`cellpose_engine.py` の `exclude_nuclear_scale_candidates`、`bind_nucleolar_candidates`）も、候補ごとに画像全体を比べる。目印の染色の検出は、1536 × 1536 画素、24 核の公開画像 1 視野で約 3 CPU 秒（背景が 6 割）、1280 × 1080 画素、452 核の画像では約 13 CPU 秒（核ごとの処理が 9 割）かかる。

**変えるもの** `analysis/nucleolar_detector_v2.py`、`analysis/cellpose_engine.py`、`analysis/ncl_signal_support.py`（最初の確かめ）、`worker/regions.py`（核と細胞の重なり）、`tests/test_region_windows.py`、`tests/test_region_compartment_worker.py`。

**仕様** 結果を変えないための決まり。

| 処理 | 決まり |
|---|---|
| 目印の染色の背景とぼかし、核染色の暗い所（2.0.0）のぼかし | 核の囲みを `reach` だけ広げた範囲で計算し、囲みの中だけを使う。`reach` は、目印の染色で `background_radius_px + int(4.0 × sigma + 0.5)`、暗い所で後ろの項だけ。後ろの項は、`scipy` のガウスが読む幅。画像の端で切れる所は、画像全体の時と同じ端の扱いになる |
| 広げた囲みの面積の合計が、画像の面積以上の時 | 画像全体で 1 回だけ計算する（いまの式のまま）。核が密な画像で、かえって遅くならないように。どちらの式でも結果は同じ。前の道では囲みが画像全体なので、いつもこちらになる |
| 2.2.0 の雑音の面 | 画像全体で 1 回のまま。核ごとの処理だけを囲みの中で行う |
| 縁を除く処理（`binary_erosion`） | 囲みの中。核の外は 0 なので、同じ結果になる |
| Cellpose の候補を除く、結び付ける | 核を 1 画素縮めた形を使う所は、囲みを 1 画素広げて読む |
| 番号を集める | `region_windows` が返す番号を使う。0 を除いてから集めるので、`np.unique(labels)` より速い（1536 × 1536 画素で 3 ミリ秒と 23 ミリ秒） |
| 候補の番号の順 | いまと同じ。`detect_nucleoli_v2` は、核の番号の小さい順、中は `regionprops` の順。Cellpose の答えの結び付けは、生のラベルの番号の小さい順、中は連結成分の順 |

- 前の式に戻る条件は、結果の都合では 1 つもない。上の 2 行目だけが、速さのために式を選ぶ。
- 局所輝度差・形状で決める検出（`ncl_objects.py`、3.0.0）も、核ごとに画像全体を読む。この作業では変えない。

**試験** `tests/test_region_windows.py`
- `test_nucleoli_are_the_same_both_ways`：公開画像 3 枚（核が離れたもの、密なもの、8 ビット）で、2.0.0 の 2 つの決め方、2.1.0、2.2.0、縁の幅 0 と 4、ぼかし 0。番号は大きく飛び飛びにし、核がない時も比べる。輪郭、状態、しきい値の記録が、並び順まで同じ。
- `test_a_window_is_filtered_as_in_the_whole_image`：囲みの中の値が、画像全体でぼかした値と、全画素で同じ。
- `test_the_filters_read_the_windows_or_the_image_once`：核が離れた画像では囲みだけ、密な画像では画像を 1 回だけ読む。
- `test_binding_is_the_same_both_ways`：生のラベルは、公開画像の明るい所から作った数値の配列。断る理由のすべてと、核の大きさの候補が出る。
- `tests/test_region_compartment_worker.py::test_cells_record_their_overlap_with_every_nucleus`：細胞と核の重なりの記録。

続けて `uv run pytest tests/test_nucleolar_detector_v2.py tests/test_cellpose_runtime.py tests/test_baseline.py`。

2026-12-24 に手元で確かめた。登録済みの公開画像 87 視野のすべてで、変更の前のソース、切った時、入れた時の 3 つを比べ、検出 696 通りと結び付け 2,125 通りが一致した（染色が 1 つの組では、その染色を目印の代わりの数値に使った）。画像の切り抜き、8 ビット、すべて同じ値、飛び飛びの番号、1 画素の核、核なしの 6,030 通りも一致した。

72 視野（核が密な `plk1` は 3 視野だけ）の合計の CPU 秒：目印の染色の検出（2.1.0）が 90.6 から 14.6、2.2.0 が 73.8 から 15.3、暗い所が 51.1 から 2.1、結び付けが 34.2 から 1.7。

**完了の条件** 公開画像のすべてで、両方の道の結果が完全に一致する。切り替えを切った時の動きが、いまと同じ。

**戻し方** RB-1。配布の前なら、`CYTELLECT_FAST_PATHS` から `measurement` を外す。

### K8-3 自動の背景を、整数のまま速く計算すること

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-6 | 小（約 250 行） | K8-1 | K8-2 と同じ |

**目的** 背景の自動推定（測定の版 4.0.0）が、解析の時間の大半を占める。式を変えずに、整数の画像の性質を使って速くする。

**いまの動き** `automatic_background`（`analysis/background_candidate.py`）は、染色ごとに、核からの距離を画像全体で計算し、残りの画素を小数にして、中央値とばらつきから上限を 1 回だけ求め、超える画素を除く（くり返しはない）。8 ビットと 16 ビットのほかの画像は、始めに断る。区画ごとの中央値と、ばらつきも、小数で並べ替える。1536 × 1536 画素の 1 染色で約 0.4 CPU 秒かかり、距離が半分、区画が 3 分の 1 を使う。

**変えるもの** `analysis/background_candidate.py`、`analysis/region_measurement_v2.py` の `_measure_automatic_background`、`tests/test_background_candidate.py`。

**仕様**
1. 核の周りを除く範囲（8 画素。`PERINUCLEAR_MARGIN_PX`）は、染色によらない。`perinuclear(regions) -> np.ndarray` に分け、1 視野で 1 回だけ、画像全体で計算し、すべての染色に渡す。距離は計算しない。核の画素から上下に `d` 行離れた行では、左右に `isqrt(8² − d²)` 画素まで届くので、核の画素をその数だけずらして重ねる。
   - 囲みを 8 画素広げた中で距離を計算しても結果は同じだが、囲みを求める時間も含めると、公開画像の 8 つの組のどれでも、この方法より遅い。核が密な画像では囲みが重なり、差が広がる（`plk1` で 1 視野 59 ミリ秒と 8 ミリ秒）。
2. 画像の中央値と、最後に引く背景の中央値は、値ごとの個数（`np.bincount`）から求める。偶数個の時は、真ん中の 2 つの平均。いまの `np.median` と同じ値になる。
3. 明るい画素を除く上限は、個数の表から求めた中央値と、中央値からの差で、いまと同じ式で 1 回だけ計算する。
4. 区画の中央値は、除く画素を最大の値に置き換えて並べ替え、数えた位置を読む。中央値からの差は、2 倍した整数で計算し、最後に 2 で割る。丸めが 1 回も起きない。8 ビットと 16 ビットの並べ替えには `kind="stable"`（基数整列）を使う。NumPy の既定の方法は、AVX-512 のない PC では区画の計算を 3 倍遅くする。
5. 記録（`AutomaticBackgroundProvenance`）の項目、理由のコード、欠測の決まりは変えない。
6. 前の式と新しい式を 2 つの関数で持つのは、周りの範囲、画像の中央値、区画の中央値の 3 つだけ。ほかの流れは 1 つのまま。

**試験** `tests/test_background_candidate.py`
- `test_integer_images_give_the_same_record`：公開画像（8 ビットと 16 ビット、核 6 個から 350 個）と、その切り抜き（区画が足りない、奇数と偶数の大きさ）、領域がない時で、マスクと記録が両方の道で完全に同じ。測定の表も 1 文字も違わない。
- `test_edge_cases_give_the_same_record`：端に触れる 1 画素、すべて同じ値、飽和、2 つの値の間の中央値、1 行だけの画像（作った数値）。
- `test_counting_and_sorting_give_the_medians`、`test_the_margin_is_every_pixel_within_eight_pixels`：新しい式を、1 つずつ確かめる。
- `test_the_switch_chooses_the_way`：切った時は新しい式を、入れた時は前の式を 1 つも使わない。

2026-12-24 に手元で確かめた。登録済みの公開画像 87 視野の全染色と領域（記録 576 通り、表 219 通り）、その切り抜き（3,000 通り）、端の場合（作った数値 12,000 通り）で、すべて一致した。87 視野、204 染色の背景の推定は、18.8 から 2.8 CPU 秒（5 回の中央値）。測定の表まで含めると 24.2 から 8.0 CPU 秒。

**完了の条件**、**戻し方** K8-2 と同じ。

### K10 解析の起動を速くすること

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-6 | 中（約 1,000 行。半分は試験） | E1-1、K8-1（`options.py`） | 切り替えを切ったままマージする。P1-1 で有効にすると、起動のたびの展開がなくなり、最初の核が早く出る |

**目的** 核の検出に使う Fiji の起動を短くする。台を起こしてから 1 回目の答えまで、40 回中 38 回を 14 秒以内にする（PF-07）。輪郭は変えない。

**いまの動き** `analysis/engine.py`（切り替えを入れない時は、この作業の後も同じ）
- `_verify_runtime` は、起動のたびに、固定した部品のハッシュ値を計算する。141 MB の TensorFlow の JAR も含む。
- `_compiled_bridge` は、橋渡しの Java を、新しい台ごとに 1 回コンパイルする。
- `_classpath` は、`jars/*` と `plugins/*` の 658 個（555 MB）を渡す。
- TensorFlow のネイティブの部品 189 MB を、JVM が起動のたびに一時フォルダーへ展開する。
- `warm_up` は、付属の 640 × 640 の画像で 1 回検出する。
- Store 版だけは、作る時に `cytellect-classes` と `cytellect-natives` を用意し、それを使う（`_bridge_launch`、`scripts/build_windows_msix.py` の `stage_runtime`）。

**変えるもの**
- `analysis/engine.py`：`prepare_engine`、`_prepared_engine`、起動の引数。どれも `fast("engine-start")` の時だけ使う。
- 新規 `engines/fiji/classpath.lock.json`：使う JAR 120 個（131 MB）の一覧。`scripts/build_local_bundle.py` が `engines/fiji/` の JSON を入れるので、EXE 版にも入る。Windows 用の Fiji にも、同じ名前と中身で全部ある。
- 新規 `scripts/prepare_engine.py`：イメージを作る時に呼ぶ命令と、JAR の一覧を作り直す命令。変更 `infra/Dockerfile.python`（`worker`。`cloud-worker` は K12-3）。
- 変更 `worker/supervision.py`（`AnalysisSession(short_engine=False)`）、`worker/child.py`（`short_engine`）、`tests/test_fiji_engine.py`、新規 `tests/test_engine_prepared.py`。変更 `.github/workflows/ci.yml`（`fiji-browser` で、`pytest -m fiji` を切り替えを入れてもう 1 回。イメージの確認 `scripts/container_smoke.py` も 2 つの起こし方で）。
- 変更 `scripts/baseline.py`：`record --here` が、作業プロセスと同じに、部品の置き場所を渡す。置き場所がないと、切り替えを入れても、いまの道のまま記録されるため。

**仕様**
1. `prepare_engine(runtime, java, assets, target, env)` は、`target` に次を書く。
   - `classes/`：コンパイルした橋渡し。
   - `natives/`：TensorFlow の JAR から取り出した部品。Linux は `libtensorflow_jni.so` と `libtensorflow_framework.so.1`、Windows は `tensorflow_jni.dll`。
   - `prepared.json`：`{"schema": "cytellect-engine-prepared/1", "files": {"<名前>": "<SHA-256>"}}`。`natives/` の値は、JAR の中のバイトから計算する（書き終わらなかったファイルを、最初の確認で見つけるため）。
2. 置き場所の名前は `engine-<識別>`。識別は、いまの `_compiled_bridge` と同じもの（部品の一覧、2 つの Java のソース、Fiji と Java の場所）から作る。探す順は、(1) `<Fiji>/cytellect-prepared/`（イメージを作る時に置く）、(2) `engine-cache/`（なければ 1 回だけ作り、`.prepare-<乱数>` に書いてから名前を替える）。EXE 版の共有の Fiji のフォルダーには書かない。入っているファイルを数える検査（`fiji_setup.verify_existing_runtime`）に落ちるため。
   - (1) がなく、`engine-cache/` も渡されていない処理（導入の確認 `install_check` など）は、いまの道で起こす。
   - `engine-cache/` の部品は、起こすたびに、フォルダーの時刻を新しくする。1 日より長く使われていないほかの版の部品と、1 時間より前に止まった準備は、次に起こす時に消す（1 つで 190 MB あるため）。同じデータのフォルダーを使う別の版の、動いている部品は消さない。
3. 準備した部品を使う時は、`prepared.json` のハッシュ値を、JVM を起こすたびに確かめる（一覧にないファイルがあっても、違うとみなす）。その代わり、展開しなくなった 141 MB の JAR の確認は、部品を作る時と、その JAR をクラスパスに入れる時だけにする。ほかの部品の確認は、いまのまま。部品が違っていた時は、次のようにする。
   - `cytellect-prepared/` のものは、`fiji_artifact_hash_mismatch` で止める。
   - `engine-cache/` のものは、自分の JVM を閉じてから（Windows では、JVM が開いている部品を動かせない）、1 回だけ作り直して入れ替える。入れ替えは、ファイルのロックで 1 つのプロセスずつ行う（ほかのプロセスが直したばかりの部品を、動かさないため）。
   - 名前の変更は、ウイルス対策などがファイルを開いている間、10 秒まで待つ。
   - 作れない、置けない、入れ替えられない時は、検出を止めずに、いまの起こし方に戻る（橋渡しを自分の出力のフォルダーにコンパイルし、配布版の JAR を全部渡す）。結果のエンジンの記録に、`"prepared_engine": "not-used"` と `class_path` を足す。その JVM が動いている間は作り直さず、次に JVM を起こす時に、もう一度試す。
4. JVM の引数に `-Djava.library.path=<natives>` と `-XX:+UseSerialGC` を足す。`-XX:TieredStopAtLevel=1` は、`enable_bridge_session(scratch_root, short=True)` の時だけ足す。大きい画像が続くと、これを付けないほうが合計が短いので（試作では 6 枚か 7 枚を超えた時、検出できる最も大きい画像では 4 枚目から）、PC 版では付けない。クラウドの台だけが使う。JVM は子プロセスが持つので、`AnalysisSession(short_engine=True)` から、`request.json` と、起こすだけの時の記述に `short_engine` を入れて `worker/child.py` に渡し、そこで `enable_bridge_session` に使う。
5. JAR の一覧の先頭は `protobuf-java-3.25.8.jar`（いまと同じ順の決まり）。一覧は、核、GFP などの陽性の領域、NCL で決める核小体の前の方法、旧形式の 4 つの処理を、作業プロセスと同じように 1 つの JVM で続けて動かし、読まれたクラスの記録（`-Xlog:class+load`。`-verbose:class` と同じもの）から JAR を集めて作る。Fiji の版を変えた時は、`scripts/prepare_engine.py --list-jars` で作り直す（一覧に `runtime.lock.json` のハッシュ値を入れ、作り直していなければ CI が落ちる）。一覧の JAR が 1 つでもないか、並べた長さが Windows の命令の上限に近い 3 万文字を超えれば、いまの一覧（`jars/*`、`plugins/*`）で起こし、結果のエンジンの記録に `class_path` を足す。この時は TensorFlow の JAR もクラスパスに入るので、そのハッシュ値を確かめる。一覧で起こした時の記録は、いまと同じ。
6. `warm_up` は、切り替えを入れた時、付属の画像の左上 320 × 320 を使う。答えは使わないので、結果に関係しない。
7. クラウドの台では、`runner` が、起きた直後に `AnalysisSession(short_engine=True).prepare(None, …)` を裏で呼び、子プロセスの中で `warm_up` を始める。解析の番号を `None` にすると、最初の仕事がどの解析でも、起こした JVM を使える。1 件目の票が来るまで待たない（K12-3 が作る）。`TF_NUM_INTRAOP_THREADS` と `TF_NUM_INTEROP_THREADS` は 2 にする。1 コアの台は、2 つの処理を同時に進められるため。
8. PF-07 で測るのは、台を渡した時から `warm_up` の答えまで（M1-1 の `start`）。14 秒を超えた時は、いちばん長い部分から、次の順で直す：(1) イメージの大きさ（一覧にない 538 個の JAR のうち、`runtime.lock.json` が確かめないものを消す）、(2) Python の読み込みを、Modal の CPU のメモリーの保存（スナップショット）で省く、(3) 台の CPU を起動の間だけ増やす。(3) は費用が変わるので、オーナーの許可を得る。

**手順** (1) `prepare_engine` と、作ったものを確かめる試験。(2) `_bridge_launch` と引数。(3) JAR の一覧。(4) イメージ。(5) CI。

**試験**
- `tests/test_engine_prepared.py`（CI、Fiji なし。小さい ZIP と偽の JVM で）：切り替えを入れない時の引数とフォルダーが前の版と同じこと、Store 版の道が変わらないこと、壊れた部品（9 通り）、途中で止まった準備、3 つのプロセスが同時に準備する時、部品を作れない、置けない、入れ替えられない時に検出が続くこと（Windows が開いているファイルを動かせないことは、名前の変更を断る代役で作る）、ほかの版の部品を消さないこと、JAR の一覧。
- `tests/test_fiji_engine.py::test_a_prepared_engine_gives_the_same_labels_and_records`（印 `fiji`）：いまの道、準備した部品、`short`、部品を作れなかった時の 4 通りで、5 つの処理のラベルが同じ。記録は、作れなかった時に足す 2 つのほかは同じ。`uv run pytest -m fiji`。
- `tests/test_analysis_sessions.py::test_a_child_started_before_its_workspace_is_known_runs_the_first_job`：`short_engine` の受け渡しと、番号を `None` にした時。
- EQ-03：`baseline.py record --here` を両方の道で動かし、`compare --outlines exact`。87 視野の全部の組で、2 つの記録のファイルは 1 バイトも違わず、配布版の基準とも、輪郭 219、値 181,393、比較 9 のすべてが同じだった。かかった CPU は、いまの道の 43.0 分に対して 35.9 分。
- 登録済みの公開画像で、核 37 回、陽性の領域 9 回、核小体の前の方法 18 回、核と核小体を続けて 3 回、旧形式 3 回の 70 回を、準備した部品と、`short` を足した時の 2 通りでいまの道と比べ、140 回ともラベルと記録が一致した。検出できる最も大きい画像（1643 × 1643、2048 × 1318、1500 × 1800 画素など 5 枚）でも同じで、JVM の使うメモリーの最大は、いまの道の 2.8 GB に対して 2.6 GB。
- 起動の速さ（手元。3 回ずつ交互に動かした中央値。ディスクの控えを消してから、プロセスの始まりから `warm_up` の答えまで。同じ計算機で、ほかの処理も動いていた）：

  | 起こし方 | いまの道 | 準備した部品 | CPU 秒 |
  |---|---|---|---|
  | 新しい台（部品はイメージの中。`short`） | 17.5 秒 | 9.1 秒 | 37.9 から 10.3 |
  | 同じ。2 つの処理だけに絞る（1 コアの台に近い） | 34.9 秒 | 11.6 秒 | 37.7 から 11.4 |
  | PC 版の 2 回目からの起動（部品は `engine-cache/`） | 13.8 秒 | 10.0 秒 | 29.1 から 18.5 |
  | PC 版の、部品を作る最初の起動 | 17.5 秒 | 15.0 秒 | 37.9 から 29.7 |

  続けて検出する時も、いまの道より多くは使わない。検出できる最も大きい画像 6 枚を続けた CPU 秒（3 回の中央値）は、いまの道が 147、準備した部品が 122、`short` を足すと 137。`short` は、1 枚目の後は 1 枚ごとに長く、4 枚目で、付けない時の合計を超えた（99 と 93）。1 台が大きい画像を続けて多く受け持つなら、付けないほうがよい（受け持つ枚数は K12-3 で決まる）。起こした後の最初の 1 枚は、起こす時の画像が小さい分、0.2 から 0.5 秒長い。

**完了の条件** Modal の冷えた台で、14 秒以内（95%）。輪郭が一致する。

**戻し方** RB-1。配布の前なら `engine-start` を外す。

**注意**
- JVM は、検出の後に 1.5 から 2.8 GB を使う。4 GiB の台では、画像を 1 枚ずつ処理する。
- PC 版で有効にすると（P1-1）、データのフォルダーの `engine-cache/` に、部品を置く（Linux は 189 MB、Windows は 79 MB）。いまは、JVM が動いている間だけ、同じ大きさのファイルを一時フォルダーに置いている。
- 確かめていないこと：Modal（PF-07 は M1-1 で測る）、Windows での実際の起動（部品の取り出し、`java.library.path`、JAR の一覧。Store 版では、同じ部品を同じ引数で使っている）。イメージは、手元では、E1-1 で作った配布版の `worker` のイメージ（Cellpose の層なし）に、この作業の行だけを足して組み立て、読み取り専用、利用者 10001、通信なしのコンテナで、2 つの起こし方を確かめた。`infra/Dockerfile.python` の全部を組み立てるのは、`main` の CI が初めて。

### K13-1 触った部分だけを測り直す計算

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-13 | 中（約 550 行） | K8-3、K4-2 | 画面からは、まだ使わない |

**目的** 輪郭を 1 つ直した時に、変わらない領域の値を、保存した表から写す。書くファイルは、画像全体を測り直した時と 1 バイトも違わない。

**いまの動き** 修正は、`worker/regions.py` の `run_region_analysis` が、画像全体を測り直す。画面が使うのは、この作業の後もこの道。

**変えるもの**
- 新規 `analysis/region_corrections.py`。変更 `analysis/region_measurement_v2.py`、`analysis/regions.py`、`analysis/measurement.py`、`analysis/saturation.py`、`analysis/masks.py`。
- 変更 `worker/regions.py`（`run_region_analysis` の引数）、`worker/provenance.py`（コードのハッシュ値をプロセスの中で使い回す）。
- 新規 `tests/test_region_corrections.py`。

**仕様**
1. 1 つの輪郭を替えると、何が変わるか（公開画像で、値を 1 つずつ比べて確かめた）。

   | 直した領域 | 背景 | 変わるもの |
   |---|---|---|
   | 核 | 原値、確認した背景 | その核の行だけ。ほかの行は、番号と `mask_sha256` だけが変わる |
   | 核 | 原値と、背景の高さの記録（1.3.0） | その核の行と、すべての染色の背景の記録 |
   | 核 | 自動 | その核の行と、すべての染色の背景の記録。背景の中央値が変わった染色では、すべての核の補正した値 |
   | 核小体 | すべて | その核小体の行、その核の核質の行、その核の要約の行。背景は核の輪郭から決めるので、変わらない |

2. 関数。

   ```python
   class Unchanged: table; touched: frozenset[int]; boxes: dict[int, Window]   # 前の版の表、画素が違う領域の番号、そのうち今の輪郭にあるものの囲み
   def touched_regions(before, after) -> frozenset[int]                        # 画素が違う所にある番号（前と後の両方）
   def unchanged_regions(table, specification, channels, before, after) -> Unchanged | None
   def measure_regions_versioned(…, unchanged: Unchanged | None = None)        # measure_regions_area、measure_regions も同じ
   def corrected_values(average, middle, whole, count, background, dtype)      # 補正した値を、原値と背景から（measurement.py）
   ```

   - どの測定の版でも、道は 1 つ。触っていない領域の原値を表から写し、触った領域だけを囲みの中で測り、番号順に合わせる。補正した値は、写した行では、原値と背景から計算する。測った行も同じ値になる（確認した背景の 8 ビットと 16 ビットだけは画素ごとに引くが、丸めが起きない）。背景の中央値が変わったかどうかで分けない。
   - 補正した値の式：`integrated − n × b`、8 ビットと 16 ビットの平均は `(integrated − n × b) ÷ n`、ほかの型の平均は `mean − b`、中央値は `median − b`（`n` は、数のある画素の数）。8 ビットと 16 ビットでは `b` が 0.5 の倍数なので、画素ごとに引いてから計算した値と最後の桁まで同じになる。ほかの型では、画像全体の測定がもともとこの式で計算している。
   - 表を使うのは、測定の版と方針、画素の大きさ、染色の並びと設定、画素のハッシュ値、前の輪郭のハッシュ値がすべて同じ時だけ。1 つでも違えば `None` で、全部を測る。
   - 行を写す時は、`analysis_revision_id` と `mask_revision_id` を新しい番号に替える。
   - 自動の背景：除く範囲のハッシュ値（`exclusion_mask_sha256`）が前と同じなら、背景の記録を写す（核小体と核質）。違えば、画像全体から計算し直す（核）。
   - 飽和の判断と、数のない画素の数も、同じ画素の表から写す。
3. `run_region_analysis(store, settings, job, output, *, revision=None, correction=None)`。

   ```python
   @dataclass(frozen=True)
   class Correction:                       # 輪郭の修正の後の計算であること。書くファイルは変わらず、時間だけが変わる
       replaced: dict | None = None        # 新しい核質が置き換える、前の核質の版
   ```

   - `revision` は、まだ DB にない版の行。`None` なら、いまと同じに DB から引く。
   - `correction` があり、`corrections` の切り替えが入っている時だけ、`reuse_revision` の版（核質では `replaced`）の表を使う。
   - 作業プロセスの側では、さらに、画像の記録が同じで、表を作ったソフトウェアの記録（`provenance.json` の `software`：コード、コミット、Python、OS）がいまと同じ時だけ使う。測定の版を上げない直しで値の最後の桁が変わっても、前と後の値が 1 つの表に混ざらない。新しい版を置いた後の、画像ごとの最初の 1 回は、全部を測る。
   - 前の核質のファイルが読めない、または壊れている時も、全部を測る。
   - `corrections` の切り替えが入っている間は、入力のファイルのハッシュ値を、パス、大きさ、時刻、inode が同じ間は、プロセスで 1 回だけ計算する（1,024 件まで覚える）。元の TIFF も同じ。大きさだけの確認にしないのは、壊れた TIFF を、いまの道と同じ理由で断るため。
   - 書く順、名前、中身は変えない。
4. `masks.region_boxes(labels, only=None)` と `masks.contours(labels, every=1, only=None)`：番号を渡すと、その領域の囲みと輪郭だけを作る。
5. 部分だけにしていないもの：核の、自動の背景。`compartment-summary.json`（核ごとの読み込みは小さく、時間の多くは 3 つの輪郭が合うことの確認で、これは省かない）。前の案にあった `loaded`（1 回の依頼の中で 2 度読む核の輪郭）は、ハッシュ値を使い回せば読み込みがほとんどかからないので、作らない。

**試験** `tests/test_region_corrections.py`
- `test_a_correction_writes_the_files_of_a_full_measurement`：登録済みの公開画像で、`replace`（2 回続けて）、画像の端の領域、`add`、`split`、`merge`、`delete`、`exclude`、前の版に戻ってからの修正を、核、細胞、核小体、核質と、面積だけ、原値、自動、確認した背景で行い、書いたファイルがすべて 1 バイトも違わない。8、16、32 ビットと小数（数のない画素を含む）、複数の帯に分けて読む画像を含む。
- `test_only_the_touched_regions_are_measured`、`test_a_table_of_something_else_is_not_used`、`test_a_table_of_another_policy_is_not_used`、`test_the_nucleoplasm_of_another_image_or_with_lost_files_is_not_used`、`test_a_correction_that_is_refused_is_refused_in_the_same_way`、`test_a_sum_of_planes_keeps_the_saturated_pixels_of_its_planes`。

2026-12-28 に手元で確かめた。登録済みの公開画像 17 視野（520 × 696 から 2304 × 2304 画素、核 5 から 639 個、染色 2 から 4 つ、16 ビットと小数）と、4600 × 4300 画素の切り抜き（2 つの帯、領域 3,995 個）で、約 1,190 回の計算を両方の道で行い、すべて一致した。核の輪郭は保存済みのもの、大きい切り抜きの輪郭はしきい値で決めたもの。

時間は、ほかの作業も動いている共用の計算機で、3 回の中央値（秒）。前の道は `measurement` を入れた値。新しい道は `measurement,corrections` で、入力のハッシュ値を覚えた後と、（ ）に最初の 1 回。

| 直した領域 | 背景 | 1280 × 1080、2 染色、核 452 個、核小体 1,120 個 | 2304 × 2304、3 染色、核 22 個、核小体 181 個 |
|---|---|---|---|
| 核 | 原値 | 0.33 → 0.15（0.17） | 0.55 → 0.25（0.33） |
| 核 | 自動 | 0.38 → 0.22（0.26） | 1.09 → 0.84（0.85） |
| 核 | 確認した背景 | 0.28 → 0.19（0.16） | 0.54 → 0.28（0.39） |
| 核小体 | 原値 | 0.53 → 0.28（0.32） | 0.70 → 0.37（0.60） |
| 核小体 | 自動 | 0.76 → 0.45（0.53） | 1.43 → 0.53（0.50） |
| 核小体 | 確認した背景 | 0.48 → 0.32（0.31） | 0.63 → 0.39（0.54） |
| 核質 | 原値 | 0.64 → 0.79（0.60） | 0.83 → 0.56（0.65） |
| 核質 | 自動 | 0.96 → 0.69（0.82） | 1.33 → 0.52（0.75） |
| 核質 | 確認した背景 | 0.71 → 0.59（0.58） | 0.69 → 0.47（0.64） |

- `measurement` も切った、いまの既定の道は、自動の背景の時だけ、これより遅い（2304 × 2304 画素で 3.7 から 4.2 秒）。
- 核が多い画像の核質は、速くなったと言えない。別の回では 0.60 → 0.54 だった。測る核は 1 つでも、3 つの輪郭が合うことの確認、要約、書き込みに、ほとんどの時間がかかる。
- 核の自動の背景は、画像全体の背景を計算し直すので、2304 × 2304 画素では 2 割ほどしか短くならない。

**完了の条件** 上の試験に合格する。前の道（`CYTELLECT_FAST_PATHS` に `corrections` がない）では `correction` を使わず、いまと同じ。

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

**変えるもの** 新規 `api/region_corrections.py`（窓口と、依頼と応答の型）、`tests/test_region_corrections_api.py`。変更 `api/app.py`（登録）、`api/regions.py`（`field_result`、`outlines` の `only`）、`api/db.py`（`add_job` の `finished`）、`api/workspace_selection.py`（`write_selection`）、`worker/regions.py`（`nuclei_with_nucleoplasm`）、`worker/leftovers.py`、`web/lib/api.ts`（文を 1 つ）、`tests/route_access_cases.py`（W06-2 の表に 1 行）。型は `python3 scripts/dev.py contracts` で作り直す。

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
   - `report` と `config` は、いまの `region-result` と同じ値。`region_result` から `field_result(store, rev, field_id)` を分け、2 つの窓口で使う。画素の大きさを後から変えた時の、面積の直し（`current_report`）も同じになる。
   - 画面は、`region-result` とこの応答を、`Accept: application/vnd.cytellect.columns+json` で頼む。その時は、表を列ごとに、`region-result` の輪郭を角から角への歩みで返し（`api/columns.py`、`web/lib/workspace/columns.ts`）、長さのヘッダーを付けずに流す。値は最後の桁まで同じ。ヘッダーがなければ上の形で返すので、反映の途中で画面と API の版が違っても動く。
   - `masks.changed` は、変わった番号の輪郭だけ。1 つの番号に輪郭が 2 つ以上あることがある。`removed_ids` は、なくなった番号。`metadata` は `field_masks` の値。前の輪郭の一覧から `changed` と `removed_ids` の番号を除き、`changed` を足して番号順に並べると、`region-result` の `masks.regions` と同じになる（試作の 15 通りで、すべて一致した）。
   - `selection` は、いまの `GET …/selection` と同じ形。`dropped` は、採用から外れた領域。
   - 応答が届かず、同じ依頼がもう一度来た時は、何も増やさず、1 回目と同じ応答を返す。採用中の版の親が `{rid}` で、設定が同じ修正の設定と一致し、採用の版がちょうど 1 つ進んだだけの時に限る。その後に別の画面が何かを保存していれば、409 `workspace_selection_changed`（画面が知らない変更を、応答の `selection` で上書きしないため）。
3. 確かめることと、失敗のコード。変わることがあるもの（採用と染色設定）は、計算の前と、最後の取引の中の、2 回確かめる。ほかは、終わった版の内容で、後から変わらないので、始めに 1 回確かめる。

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
   | 画像が、この版の画像 | 404 `field_not_found` |
   | ディスクに、DB のための空きが残る | 413 `disk_full` |
   | 計算の失敗 | 422 と、いまの理由のコード（`unknown_label`、`polygon_outside_image` など） |

4. 順番。取引の中で、ファイルに触らない（[契約 §3.2](contracts.md#32-取引の規則)）。
   1. 変わらないものを確かめる。輪郭の版は `outcome_of`（前の公開で作った結果では、報告を読む）で見る。
   2. 取引 1：採用と染色設定を確かめ、`job_attempts` の行を足す。途中で止まっても、この行でフォルダーを見つけられる。
   3. 取引の外：`store.files.work("runs", <試行>, "output")` に `run_region_analysis(…, revision=…, correction=…)` で計算する。核小体を直した時は、続けて核質を計算する。2 つ目の計算は、まだ DB にない 1 つ目の版を読むので、その行とフォルダーだけを差し込んだ `Store` の代わり（`_Unsaved`）を渡す。核質には `Correction(replaced=<前の核質の版>)` を渡す。応答も、ここで作る。
   4. 取引の外：`store.files.publish_run(job, output)`。クラウドでは、ここで保管先に書く。版が 2 つなら、並行して書く。
   5. 取引 2：採用と染色設定をもう一度確かめ、次をまとめて書く。`jobs`（`add_job` の `finished`。`kind = "analysis"`、`state = "succeeded"`、`payload = {"correction": true, "dropped": […]}`。待ち行列には一度も入らない。Web サービスの列は、ほかの解析と同じ値）、`revisions`（`parent_id` = 直す前の版、核質では置き換える前の核質の版。`outcome` = `outcomes.analysis_outcome(report)`）、`events`、`workspace_selections`（版 + 1。`update_target_adoption` を通す）、`workspaces.active_revision`。`active_revision` と採用の記録の `revision_id` は、直した領域の版にする。
      新しい版の `config` は、直す前の版の `config` から `region_edit`、`region_metadata_edit`、`channel_annotation_edit`、`calibration_edit` を除き、`reuse_revision` = `{rid}` を入れる。輪郭を変える時は `region_edit`、`exclude` の時は `exclusions` への追加だけを足す（すでに除外した番号は、理由を置き換える）。作り直す核質は、前の核質の `config` の `recipe.nucleolar_revision_id` だけを替え、`reuse_revision` を付けない。
   6. どこで失敗しても、作ったフォルダーと `job_attempts` の行を消し、DB には何も残さない。失敗した修正が、いまの版になることはなくなる。`COMMIT` の答えが届かない時（503 `busy_try_again`）だけは、行があるかもしれないのでファイルを残す。同じ依頼をもう一度送れば、保存できていれば 1 回目の応答が、できていなければ新しい計算の応答が返る。
   7. API ごと止まった時のフォルダーは、PC 版では `forget_stopped_runs`（`worker/leftovers.py`）が、仕事の行がないまま 1 時間たった試行として消す。計算の途中で PC が眠った時に、まだ動いている修正のファイルを消さないよう、始めてから 30 分を過ぎた修正は、保存せずに 503 を返す。Web サービスでは台と一緒になくなり、保管先に書いた分は、どの行も指さないので K16-2 の掃除が消す。
   8. 計算の間に解析が削除された時は、404 `workspace_not_found`。
5. 核を直した時、核小体と核質は作り直さない。採用から外し、`dropped` で知らせる。検出し直した核小体を、研究者の確認なしに採用しないため（要件 U05）。
6. 核小体を直した時、採用中の核質がその核小体から作られていれば、同じ定義で作り直して採用する。核質の画像が測れない時は、核小体の修正だけを保存し、核質は `dropped` に入れる（修正を失わせないため）。引き算だけで決まり、検出を含まないため。前の核質の除外は、番号が残っているものだけを引き継ぐ。
7. 保存済みの統計は消さない。採用の版に結び付いていて、画面はいまの決まりで「古い」と示す。計算中の統計は、いまの `Store.finish` が `workspace_selection_changed` で止める。
8. 同時の数。1 つのプロセスで、画素の数の合計が 1,200 万までの修正を同時に計算する。1 つで超える画像は、単独で計算する。同時に計算するのは 4 件まで、順番を待つのも 4 件までで、10 秒待っても空かない時と、待つ所が埋まっている時は 503 `busy_try_again`。計算する依頼も待つ依頼も、すべての依頼に答える 40 本の処理の 1 本を使うため（待ちに限りがない時は、44 件が待つ間、`/v1/health` の答えに 8.3 秒かかった）。`store.files.taking` は使わない（中でファイルを頼めないため）。530 万画素の 3 染色で、依頼の間のメモリーの増え方は最大 160 MB だった。
9. `accept_analysis` が偽の間も動く（止めるのは、新しい解析だけ）。
   - 描いた輪郭の中の画素は、`analysis/outline_pixels.py` が、辺と行ごとに求める。前に使っていた `skimage.draw.polygon` は、頂点の数 × 囲みの画素の数だけ時間がかかり、その間はほかの依頼にも答えられなかった（10,000 頂点、2304 画素の幅で 208 秒）。画素は、`skimage` と 1 つも違わない。背景の領域と、作業プロセスでも同じものを使う。
10. `corrections` の切り替えが切れていても、窓口は動く。その時は `correction=None` で画像全体を測り直し、結果は同じになる。画面が使うかどうかは、K13-3 が `GET /v1/session` の `corrections` で決める。

**画面（K13-3）が呼ぶこと** この 1 つの依頼だけ。応答の `selection` で手元の採用状態を置き換え、`results` の `report` と `config` で領域の値を置き換え、`changed` と `removed_ids` で輪郭を直し、`dropped` の領域を未測定にする。開いている表（`nucleus-table`、`region-partition`、`compartment-summary`）だけ、新しい版の番号で読み直す。元に戻す時は、いまのとおり `POST …/selection`。応答が届かなかった時は、同じ依頼をそのまま、もう一度送る。

**手順** (1) 依頼と応答の型、確認の表と試験。(2) 核だけの修正。(3) 核小体と核質。(4) 失敗と、同時の修正。(5) 保管先を `fake_s3` にした試験。

**試験** `tests/test_region_corrections_api.py`
- `test_one_request_equals_todays_requests`：同じ公開画像の 2 つの解析の片方に、いまの 6 つの依頼（核小体では、続けて核質の実行）、もう片方に 1 つの依頼を行い、採用中のすべての領域のファイルが、番号と時刻のほかは 1 バイトも違わない。2 つの切り替えの両方で動かす。
- `test_every_refusal_leaves_nothing_behind`、`test_a_fault_on_the_way_leaves_nothing_behind`：3 の表の行と、計算、応答、保存、採用の途中の失敗ごとに、版、仕事、試行、フォルダーが増えず、同じ依頼をもう一度送れる。
- `test_two_corrections_at_once_keep_one`：同じ `selection_version` の 2 つの依頼は、1 つだけが成功し、もう 1 つは 409。同じ依頼が 2 つなら、修正は 1 つで、応答は 2 つとも同じ（`test_the_same_request_twice_at_once_is_one_correction`）。
- `test_a_correction_queues_nothing_and_waits_for_nothing`：待ち行列がいっぱいの間も、新しい解析を止めている間も、応答が 200 で、仕事を待たない。
- `test_results_of_an_earlier_release_can_be_corrected`：`outcome` を空にした解析でも 200 になる。
- `test_an_exclusion_after_a_correction_keeps_the_outline`：輪郭を直した版に、続けて `exclude` ができ、前の修正がもう一度かからない。
- PF-05：K13-3 と W24-1 が、テスト環境で 20 回測る。2026-12-28 に手元で、公開の 2304 × 2304 画素、3 染色の画像を 3 回ずつ直した時の、依頼 1 つの CPU の時間（中央値、3 つの切り替えを入れた値。切った値は → の前）：核は原値 0.41 → 0.24 秒、自動 3.9 → 0.86 秒、核小体と核質は原値 1.25 → 0.82 秒、自動 7.0 → 1.08 秒。混んだ計算機では、実際の時間はこの 1.5 から 2 倍だった。保管先への書き込みは入っていない。

**完了の条件** 結果が、いまの道と値まで同じ。数字の更新が 1 秒以内（18 視野の組で）。

**戻し方** RB-5。`CYTELLECT_FAST_PATHS` から `corrections` を外すと、画面は前の依頼に戻る。

**注意** テスト環境で 1 秒を超えたら、この順に直す：(1) ハッシュ値を確かめたファイルの、配列の二重の確認を省く（約 0.07 秒）、(2) 核質を、直した核の囲みの中だけで作り直す（約 0.15 秒）、(3) Cloud Run の CPU を 2 にする（費用が変わるので、オーナーの許可）。どれもまだ試していない。

### K9 条件を元に戻した時に、前の結果を使い回す

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-4 | 小（約 300 行） | K2-1 | 条件を戻した時に、すぐ終わる。数値は変わらない |

**目的** 背景や検出の条件を変え、元に戻した時に、計算し直さず、前の結果を候補にする。

**いまの動き** `advance_workspace_runs`（`api/workspace_runs.py:168`）は、工程を待ち行列に入れる前に、採用中の版と、前の実行の同じ工程を見る（281-375 行）。
- 採用中の版の検出の条件が同じなら、背景が違っても、その版から測り直す。前に同じ背景で測った版があっても、探さない。
- 前の実行は、その画像の採用と除外の記録が同じ時だけ使う（`_earlier_steps`。2026-12-25 までは、採用の記録の全部）。その画像を 1 度でも採用すると、それより前の実行は使われなくなり、検出からやり直す。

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
   | `accept_run` | 採用の記録と染色の全部が同じ | 実行に入っている画像の分が同じ。除外か染色が違えば、いまと同じ 409 `workspace_selection_changed` か `channel_assignments_changed`。同じ系統（細胞、または核・核小体・核質）の輪郭だけが新しくなった画像は、それを残し、ほかの画像を採用する（K6-2 の画面の PR から） |
   | `GET …/runs` の `spec_current` | 染色の設定の全部が同じ | 実行に入っている画像の分が同じ |
   | `same_detection_spec` | `channel_assignment_version` も比べる | 比べない（染色は画像ごとに比べるため） |

   **済んだ**（2026-12-25、#422。数日にわたって画像を足す PC 版の解析でも、同じことが起きるため、先に入れた）。`GET …/runs/current` と、前の実行の工程を使い回す時も、画像ごとに比べる。画面の側（`candidateSignature` と `adoptionOf`）は、W15-2 に残る。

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

**2026-12-25：[どんな画像も開く設計](../open-any-image/plan.md)の R4 で、画面の送り方を「取り込み」（`web/lib/workspace/imports.ts`）に替えた。** 下の「いまの動き」と「変えるもの」は前の形なので、始める前に書き直す。核の検出は、いまも、選んだ画像が全部届いてから 1 回で行う。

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

1. 取り込みの答えに新しい画像が出た時（`imports.ts` の `onFields`）に、核の染色が決まっている視野だけを `add` する。染色は、いまの画面が推したもの。研究者は画像の横で変える（#498。W14-3 の「送る前に選ぶ」は作らないと決めた）。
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

**先に済んだ部分（K14-1）** クラウドの保管先を待たずに、仕様 1 の描き方、仕様 2 の縮小（`reduced_picture`）、仕様 4 のうち `preview` の `size` を作った。`size` には `reduced`（長い辺が 1024 以下）のほかに、`small`（256 以下）を足した。多くの画像を、群と実験回に分けて並べる画面のため。`small` も、画像全体の百分位で明るさを決める。視野の一覧の画像は、F6 で `small` に替えた。登録の時に作ること、一覧の窓口、開いた画像の切り替えは、段階 4 で行う。

**いまの動き**
- `GET /v1/region-fields/{fid}/preview`（`api/regions.py:315`）は、`size` を付けなければ、縮小しない。画像の全画素を 8 ビットの PNG にして返す。公開の 2304 × 2304 画素の視野で、3 染色の合計が 6.4 MB、作るのに 1 染色 0.15 から 0.3 秒。
- 画面は、出ている視野の全部の染色を原寸で読み、一覧の画像は、見えている所だけを `small` で読む（F6。`web/lib/workspace/review-preview.ts`）。
- 書き出しの ZIP を保管先から直接渡す形は、K5-2 の `GET /v1/jobs/{jid}/files/{name}/link` で済んでいる。ここでは作らない。

**変えるもの**
- `analysis/images.py`：表を使う描き方と、`reduced_picture`（K14-1 で済み）。変更 `tests/test_preview_display.py`。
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
6. 原寸は保管しない。1 視野で最大 6.4 MB 増え、保存量の基準（CO-08）を圧迫するため。API が作り、手元の控えに置く。縮小画像は、2304 × 2304 画素の 3 染色で 0.46 MB。

**手順** (1) 描き方を替え、いまの PNG と比べる試験（済み）。(2) `reduced_picture` と `size`（済み）。(3) 登録の時の作成。(4) 一覧の窓口。(5) 画面。

**試験**
- `tests/test_preview_display.py` の `test_the_table_draws_the_picture_of_calculating_every_pixel` と `test_the_table_draws_the_same_picture_of_real_images`（済み）：7 通りの画素の型と、登録済みの公開画像（8 ビットと 16 ビット）。
- `tests/test_previews.py`：縮小した画像の大きさと、端の区画の平均。別の研究室には 404、期限の後は 403（`fake_s3`）。縮小画像のない古い視野でも開ける。`url` が 404 の時に、`size=reduced` で開き直す。圧縮が終わった後の `tick` が仕事を作らない。夜間の処理が `backed_up` を書く。W13-3 の試験「1 バイトも書かない」は、「縮小画像のほかは書かない」に替える。
- PF-06：`apps/web/cloud-tests/` に、回線を 50 Mbps にした Chromium で、縮小画像と原寸の時間を 10 回ずつ測る試験を足す。テスト環境で動かす。
- 命令：`uv run pytest tests/test_preview_display.py tests/test_previews.py`

**完了の条件** PF-06 を満たす。住所は研究室の人だけが開け、15 分で切れる。

**戻し方** RB-5。画面が `preview` の既定（原寸）を使う形に戻る。

**注意** PF-06 は、まだ測っていない。登録の時に増える時間は、2304 × 2304 画素の 1 染色で約 0.2 秒（手元）。`complete` の応答の 95% が 2 秒（この作業で決める基準）を超えたら、作るのを、取り込みの台が選ばれたファイルを圧縮する所（K5-3）に移す。`scripts/measure_upload_memory.py` ももう一度動かし、900 MiB 以内を確かめる。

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

**試験** `tests/test_cellpose_runtime.py`：既定の値、前の版の値が変わらないこと。`tests/test_baseline.py`：組 `cellpose` の生のラベルから、核小体と測定値までを CI で測り直す（GPU は使わない）。テスト環境：EQ-04 と、18 枚の時間（PF-08 の GPU の分）。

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
- 消す：`analysis/options.py`、`tests/test_options.py`、`analysis/background_candidate.py` の前の式、`analysis/engine.py` の `_compiled_bridge`（`engine-cache/` に、橋渡しだけを置く控え）。橋渡しを出力のフォルダーにコンパイルし、JAR を全部渡す起こし方は、準備した部品を作れない時と、部品の置き場所を持たない導入の確認（`install_check`）が使うので残す。
- 残す：`Correction` がない時に元の TIFF のハッシュ値を計算し直す道（解析の仕事が使う）、Store 版の道。
- 画面の、6 つの依頼で直す道（`web/lib/workspace/api-adapter.ts` の `editMask` と `correct` の前の形）と、`SessionView.corrections`。その道だけが使う `?adopt=true` と `GET …/waiting-edits`（K6-2）も消す。`POST …/region-edits` の窓口は、公開デモと、前の版の画面のために残す。
- `.github/workflows/ci.yml` の 2 つ目の組み合わせ、`infra/` と[契約 §1](contracts.md#1-2-つの実行の形)、[§2](contracts.md#2-設定環境変数)の `CYTELLECT_FAST_PATHS`。
- 起動の時に、変数が残っていても無視する（オーナーの PC で起動が止まらないように）。

**試験** 基準との比較（`uv run pytest tests/test_baseline.py`）と、ブランチでの Fiji と Windows の試験。

**完了の条件** `grep -rn "FAST_PATHS\|fast(" packages services infra scripts` が 0 件。基準と一致する。

**戻し方** RB-1。
