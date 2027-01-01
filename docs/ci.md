# CI の構成

CI は、PR の待ちを短くすることを優先して組む。PR では Linux の検査だけを実行し、Windows と統合試験は `main` で実行する。`main` は公開サイトに自動でデプロイされ、Windows 版は `main` のすべてのジョブが成功したコミットだけを配布する（2026-12-23、オーナーの判断）。

| 段階 | 実行するジョブ | 役割 |
|---|---|---|
| PR | 変更したファイルに関係する Linux のジョブ（統合試験を除く） | マージの条件。PR の head で成功してからマージする |
| `main` | すべてのジョブ（Windows と統合試験を含む。PC 版にない `cloud-image` と `bundle-tests` を除く） | 配布の根拠。失敗したら次の PR より先に直す |

`main` の実行は、後のマージで取り消さない。実行ごとに別の concurrency group にするため、次のマージの実行が待っている実行を置き換えることもなく、複数の実行が並行して走る。こうして `main` のどのコミットにも完全な結果が残り、マージが続いても、CI が通った前のコミットを配布できる（[配布の条件](#配布の条件)）。PR と、`main` 以外のブランチでの手動実行は、同じ PR・ブランチの新しい実行が古い実行を取り消す。

マージの前に `main` を取り込むのは、競合したときだけにする。取り込むと CI をはじめからやり直すため（2026-12-22 までの 50 件のマージのうち 16 件は、最後のコミットが取り込みだった）。PR の CI は、実行を始めた時点の `main` と合成した内容を検査する。検査していないのは、そのあとに `main` に入った変更との組み合わせだけで、`main` の実行が確かめる。公開サイトは `main` の CI を待たずに更新されるので、この組み合わせの不具合が先に公開サイトに出ることがある。ブランチ保護の設定は、オーナーが[取り込み必須を外す手順](branch-protection.md)で合わせる。

Windows に関わる変更をマージの前に確かめたいときは、そのブランチで手動実行する（必須ではない）。`Verify` はすべてのジョブを、`Verify Windows Store package` は MSIX の受入を実行する。

```bash
gh workflow run ci.yml --ref <ブランチ>
gh workflow run windows-msix.yml --ref <ブランチ>
```

手元では `python3 scripts/dev.py check` で、PR の `python` と `web` の検査を実行できる（[CONTRIBUTING](../CONTRIBUTING.md)）。マージの手順は[チーム開発ルール](team-development.md)の「開発の流れ」にある。

## ジョブ

| ジョブ | 確かめること | PR で実行する条件 |
|---|---|---|
| `python-tests` | Linux でのテスト一式を、前の計算の道すじ（環境変数 `CYTELLECT_FAST_PATHS` が `,`）で実行する。2 つのランナーに分けて並列に実行する | Python に関わる変更 |
| `fast-path-tests` | 同じテスト一式を、配布版の速い計算の道すじ（`cytellect_analysis/options.py` の 3 つ）で実行する。結果が変わらないことを確かめる。`python` が 1 回の実行にまとめ、科学的な検証の記録を作るのは、この結果 | Python に関わる変更 |
| `postgres-tests` | 同じテスト一式を、Web サービスの DB（PostgreSQL 17。ダイジェストで固定したイメージ）で実行する。SQLite のファイル、PC 版だけの動き、公開デモの試験は飛ばす（[PostgreSQL で試験する](../CONTRIBUTING.md#postgresql-で試験する)）。任意の依存 `cloud` をランナーに入れるのは、このジョブだけ。結果の記録は残さない（`python` が 1 回の実行にまとめるのは `fast-path-tests` だけ） | Python に関わる変更 |
| `cloud-image` | Web サービスの 2 つのイメージ（[Dockerfile.python](../infra/Dockerfile.python) の `cloud-api` と `cloud-check`）を組み立て、Cloud Run と同じ条件で起動と停止を確かめ、中身を調べる：利用者、設定の名前、エンジンと開発の道具がないこと、ライセンスとソースの一覧、シークレット（`tests/test_cloud_image.py`）。解析の台のイメージ（`cloud-worker`）も組み立て、台と同じ利用者、CPU、メモリーで Fiji が起動することを確かめる | Python に関わる変更。`main` への push では動かさない（PC 版にない部品の失敗で、PC 版の配布を止めないため） |
| `bundle-tests` | 仕事を最後まで行う試験を、Web サービスの解析の台に渡す行とファイル（束）だけで動かす（[bundle_plugin.py](../tests/bundle_plugin.py)）。仕事が新しい行やファイルを読むようになると、`bundle_incomplete` で落ちる。その時は `api/cloud/bundle.py` に足す | Python に関わる変更（`main` への push では動かさない。`cloud-image` と同じ理由） |
| `varied-images` | 種類の違う公開の実画像 12 点（合わせて 34 MB）を、選ぶところから図と保存まで通し、別の読み手と `numpy` の答えと比べる（`scripts/variety.py run --ci`、[幅広い実画像](varied-images.md#ci-で動かす-12-点)）。Fiji は使わないので、検出は動かさない。画像は配布元から取り、CI の控えに置く。取れず、控えにもない画像は「動かしていない」と数え、失敗にしない。1 点も動かせなければ失敗にする | Python か Web・API に関わる変更 |
| `python-checks` | lint と型、公開ツリーと文書、待機期間の例外の照合、依存の監査 | 常に（lint・型・依存の監査は Python に関わる変更のとき） |
| `security-scans` | シークレット走査、悪性パッケージの照合 | 常に |
| `python` | 上の 8 つがすべて成功したこと（`main` への push では `cloud-image` と `bundle-tests` を除く）と、テスト一式が 1 回の完全な実行になることの確認。必須チェックと配布の条件はこの名前を使う | 常に |
| `web` | Web のビルドと試験、API 契約、公開サイトのブラウザ試験、ローカル版の Web 出力と配布物の境界、Web サービス用の画面の書き出しと、その中にシークレットがないこと（`main` への push では調べない。`cloud-image` と同じ理由）、その画面のブラウザ試験（`apps/web/cloud-tests`。入口、中継サービス、API を `scripts/cloud_stack.py` で手元につなぐ。アカウントは要らない）、画像の確認がブラウザーと登録で同じこと | Web・API に関わる変更 |
| `lp` | LP のビルドとブラウザ試験、同じ書体で描くワークスペースの配置の試験（`workspace-layout`） | LP だけの変更 |
| `local-windows` | Windows のセットアップとランチャー | `main` と手動実行だけ |
| `windows-tests` → `python-windows-314` | Windows・Python 3.14 でのテスト一式を 4 つに分けて並列に実行し、1 回の完全な実行として照合する | `main` と手動実行だけ |
| `fiji-browser` | 実際の Fiji と ImageJ との照合。Fiji の試験は、前の道と、配布版の道（`fast-path-tests` と同じ切り替え。エンジンは `scripts/prepare_engine.py` で準備した部品から起こす）の 2 回。本番のコンテナ（同じ 2 つの起こし方）、ローカル版の配信 | `main` だけ |
| `browser-e2e` | 実際の API・worker・Fiji と画面の E2E（`pnpm test:e2e`）。失敗したか、制限時間で打ち切られた時は、失敗したテストの Playwright のトレースと、API・worker のログを、成果物 `browser-e2e-failures` に 7 日残す | 画面・API・解析に関わる変更（`fiji` の区分） |
| `cellpose-gpu-image` | GPU 推論のイメージが CPU 版と同じラベルを返すこと | `main` だけ |
| `windows-installed` | 配布 ZIP の新規導入と、前の版からの更新 | `main` と手動実行だけ |
| `windows-installer` | インストーラーの新規導入（ネットワークなし）、再実行、中断からの再開、アンインストール、0.1.0-local.20 からの更新、アプリ内の更新と失敗時の復帰（`packaging/windows/smoke.ps1`）。セットアップが途中で失敗したときは、止まった段階と固定のコード、時間を出す（インストール先の `logs/setup-latest.json` から。パスや本文は出さない） | `main` と手動実行だけ |
| `windows-sac-audit` | Smart App Control（SAC）が止めるはずのファイルの一覧（監査だけ。[下記](#smart-app-control-の監査)） | `main` と手動実行だけ。配布の条件ではない |
| `windows-msix` | 現行の Windows ZIP から作った MSIX を開発用の署名で入れ、公開実画像の解析・保存・削除・再導入を確認する。[MSIX の受入](windows-msix.md#受入) | 関連ファイルを変えた `main` への push と、手動実行だけ |
| `CodeQL`（`codeql.yml`） | GitHub Actions、JavaScript・TypeScript、Python の静的解析。結果は Security タブの Code scanning に出る。週 1 回の定期実行もある | 常に |
| `Dependency scan`（`dependency-scan.yml`） | `main` のロックファイルの依存パッケージを、OSV の悪性パッケージの記録と照合する（`scripts/scan_dependencies.py`）。入れたあとに悪性と報告された版を見つけるため、週 1 回実行する。PR と `main` への push では、同じ照合を `security-scans` ジョブが行う。同じ実行で、外す日を過ぎた待機期間の例外があれば失敗する。Web サービスだけが使う部品（任意の依存 `cloud`）の脆弱性の監査も、ここで行う。`python-checks` の監査に入れると、PC 版の配布まで止まるため | PR では実行しない（定期実行と手動実行だけ） |
| `Cloud staging`（`cloud-staging.yml`） | `main` に入った変更を、Web サービスのテスト環境に置く（[下記](#web-サービスのテスト環境への反映)）。変数 `CLOUD_STAGING_ENABLED` が `true` になるまで、何もしない | 実行しない（`main` の `Verify` の後と、手動実行だけ） |

ジョブは並行して走り、PR の待ちは最も長いジョブで決まる。Windows のテスト一式は 1 つのジョブで約 34 分かかっていたため、テストのモジュール単位で 4 つに分けた。分けた結果は `scripts/merge_test_shards.py` が、同じ収集のすべての分割がそろい、合わせて全テストになることを確かめてから 1 回の実行にまとめ、科学的な回帰試験のレシートを作る（[独立した確認](scientific-review.md)）。分け方は、モジュールごとの所要時間の記録（`tests/shard_weights.json`）で均す。記録にない新しいモジュールは、1 テストあたりの平均で見積もる。偏りが出たら、`scripts/merge_test_shards.py weights` で記録を作り直す。今の記録は、2026-11-20 に Linux の開発環境で 4 つの分割を同時に実行して測った（196 モジュール）。2026-12-27 に、記録になかったモジュールと、Windows での所要と大きくずれていた 113 モジュールを、Linux で測り直した（ほかの作業で混んでいたので、前からの記録に合わせて 1.3 で割った）。その前は、記録にない `test_live_comparison.py` が 1 テストあたりの平均で見積もられ、1 つの分割が Windows で 40 分の上限に達した。それまでの記録は 166 モジュール分で、Windows の分割のジョブの所要が 7〜18 分に偏っていた。

Linux の `python-tests` と `fast-path-tests` は、同じ分割を 8 つにし、2 つのランナーで 4 つずつ並列に実行する（`scripts/run_test_shards.py --part`）。分割ごとに一時ディレクトリと作業データの場所を分け、`python` ジョブが `fast-path-tests` の分割を、同じ `merge` で 1 回の実行にまとめる。以前は 1 つの `python` ジョブが、テスト一式（約 11 分）のあとにシークレット走査（約 4 分）などを順に実行し、約 18 分かかっていた。ブランチ保護は、飛ばしたジョブや取り消したジョブを成功と見なすことがあるため、`python` は必ず実行し、上の 8 つの結果を確かめて成否を決める。`dev.py check python` は、同じスクリプトで CPU の数（最大 4）に分けて実行する。

## ジョブの選び方

PR では、`scripts/ci_changes.py` が、`main` との差分のファイルからジョブを選ぶ。規則の正本はこのスクリプトで、試験は `tests/test_ci_changes.py` にある。

- 文書だけの変更（`docs/**`、ルートの Markdown、PR・Issue のテンプレート、Claude Code のスキル（`.claude/skills` の Markdown）、`LICENSE`、`NOTICE`）では、重いジョブを実行しない。例外はクラウド移行の[契約](drafts/cloud-migration/contracts.md)で、`web` を実行する。画面の文を、契約の失敗のコードの表と照合する試験があるため。
- LP だけの変更では `lp` だけを実行する。LP の素材（`apps/web/public/marketing`）は Windows 版にも含まれるため、そのときは `python` も実行する。
- LP の部品かどうかは、名前ではなく読み込みの関係で決める。`apps/web/src` のファイルを読み込むのが LP のファイル（`PublicLanding.tsx` など）と、同じく LP だけが読み込むファイルだけなら、そのファイルも LP の変更にする。ほかの画面や Playwright の試験（`apps/web/tests`）が読み込むファイル、どこからも読み込まれないファイルは、Web の変更のまま。単体試験（`*.test.ts`）は `lp` でも実行するので、読み込み元に数えない。
- UI の書体（`apps/web/public/fonts`）は `lp` だけを選ぶ。書体が UI の文字をすべて含むことの試験（`tests/test_web_font_subset.py`）、Windows 版の配布物の境界の試験、Web サービスの設定のファイルを手順書の鍵の表と照合する試験（`tests/test_cloud_release.py`）は、`python` のテスト一式を選ばない PR でも常に実行する。
- 公開ファイルの登録簿（`fixtures/public/allowlist.json`）の変更は、変わった項目のパスが選ぶジョブを選ぶ。文書の画像の登録は何も選ばず、書体の登録は `lp` だけを選ぶ。それ以外の公開ファイル（公開デモの場面、サンプル、試験の画像など）は Python の試験も読むため、`python` も選ぶ。
- シークレット走査と悪性パッケージの照合のツールの固定、確認済みの値（`scripts/security-tools.lock.json`）は、走査・照合とその試験がどの変更でも実行されるため、ほかのジョブを選ばない。
- Windows の区分（`windows`）は、`main` と手動実行で動くジョブを選ぶ。PR では選んでも Windows のジョブを実行しない。`windows-msix`（`windows-msix.yml`）は、関連ファイルを変えた `main` への push で必ず実行する。
- Web サービスを置く手順（`scripts/cloud_*`）と、その設定（`infra/cloud/`）は `python` だけを選ぶ。ほかの版には入らないため。`services/app-worker/` の変更では、`windows-msix` も実行しない。
- 読み込みの関係は、PR の head のファイル（CI の checkout は `main` との合成なので、その中身ではない）から作る。ES の `import`・`export ... from` だけを読むため、`apps/web/src` を `require()`、テンプレートの `import()`、CSS の `@import`、`.js` の指定、設定ファイルから読み込むと、`tests/test_ci_changes.py` が失敗する。
- workflow、lockfile、パッケージの定義、規則にないパスでは、すべての区分を選ぶ（PR では、`main` だけのジョブを除く）。トップレベルのディレクトリを追加するときは、規則と試験も更新する。

公開ツリー・文書のリンク・シークレット走査・悪性パッケージの照合は、どの変更でも実行する。公開ツリーの検査（`scripts/check_public_tree.py`）は、公開デモのファイル（`apps/web/public/showcase` の追跡ファイル）の合計が 1,300 MiB（1,300 × 1024 × 1024 バイト、DM-10）以下であることも確かめる。実行しなかったジョブは、ブランチ保護には成功として報告される。

## マージ前に境界を確かめる

画面の E2E（`browser-e2e`）を除く統合試験は PR では実行しないため、統合試験で初めて見つかっていた失敗のうち、数十秒で確かめられるものは PR のジョブで確かめる。

- **ローカル版の Web 出力**（`web`）：生成するファイルが配布物の許可リストに収まるか。例：`sitemap.xml` を加えたとき。パッケージ化のスクリプトを変えたときも実行する。
- **Web サービス用の画面の書き出し**（`web`）：書き出したファイルが、決めた一覧に収まるか。例：画面や `apps/web/public` のフォルダーを足したとき（[一覧の直し方](web.md#web-service-build)）。
- **本番の Web コンテナのビルド範囲**（`web`）：Web と契約のコードが相対パスで読み込むファイルを、`infra/Dockerfile.web` がすべてコピーしているか（`scripts/check_web_container_context.py`）。`next build` は試験ファイルも型検査するため、例えば試験が共有する `fixtures/` の JSON を読むときに要る。`infra/Dockerfile.web` を変えたときも実行する。
- **研究室ごとの区切り**（`python-tests`）：Web サービスの API のすべての窓口が、別の研究室の人とログインのない人を断るか（`tests/test_route_access.py`）。窓口、または本文や問い合わせに番号を足したときは、[`tests/route_access_cases.py`](../tests/route_access_cases.py) の表に、冒頭の説明に沿って行を足す。行がないと失敗する。

公開デモがブラウザで動かす Cytellect のホイールは、PR では作り直しを求めない（Python を変える PR がすべてホイールで競合するため）。`main` への push で解析のソースとのずれを警告として示し、ずれていれば作り直す（[公開デモ](showcase.md)）。デプロイの中で作る形に移す予定。

## 外部からの取得

Fiji を使う Linux のジョブ（`fiji-browser`、`browser-e2e`）は、固定した Fiji の配布物とプラグインを、`scripts/fiji_setup.py --cache-dir` で GitHub Actions のキャッシュに残し、次の実行で使い回す。キャッシュは Fiji の準備の直後に、準備でファイルを加えたり差し替えたりしたときだけ保存するので、後の工程が失敗しても次の実行で使え、欠けたファイルや捨てたファイルも次から使える。キャッシュは上書きできないため、保存のたびに実行ごとのキーを付け、最新のものを戻す。キーの先頭は `engines/fiji/runtime.lock.json` のハッシュで、固定の一覧を変えると取り直す。使い回すときも、ファイルごとに固定の SHA-256 と照合し、合わないものは捨てて取り直す。公開ホスト（Maven Central など）は CI のランナーに 429 や一時的な 404 を返すことがあり、毎回取りに行くと、変更と関係なく `main` が失敗していた。`fiji-browser` の worker コンテナのビルドにも、同じファイルを `--build-context fiji-downloads=<場所>` で渡す（`infra/Dockerfile.python`）。渡していなかった 2026-12-23 には、ジョブの前半で取得を済ませていても、コンテナのビルドが取り直して 429 で失敗した。手元の `docker build` や Docker 版のように渡さないビルドは、これまでどおり公開ホストから取得する。キャッシュが効くのは一度取得に成功したあとだけで、固定の一覧を変えた直後や、キャッシュが使われずに消えたあとの実行は公開ホストからの取得に頼る。そのとき、429 などは待って再試行するが、404 は再試行せずに失敗する。Windows のジョブは、同じ考え方の `windows-installer` のキャッシュを使う。

GitHub からの取り出し（`actions/checkout`）が、1 分のあいだ毎秒 500 KB に届かなければ、git が打ち切り、`actions/checkout` がやり直す（`ci.yml` と `codeql.yml` の `GIT_HTTP_LOW_SPEED_*`）。2026-12-25 に、`ci.yml` の取り出しが 20〜38 分かかることが 5 回あり、うち 4 回はジョブの上限を過ぎて打ち切られ、CI の全体が失敗した（1 回は `main`）。

シークレット走査と依存パッケージの走査が、固定版の道具を取る時に、接続が切れるか、時間切れか、5xx の答えなら、2 秒、5 秒、10 秒おいて 3 回までやり直す（`scripts/tool_download.py`）。ハッシュ値が違うものは、取り直さずに止める。

## 配布の条件

EXE の自動配布を有効にすると、`Verify` の成功後に、成功した最新の `main` のコミットを選んで既存の配布試験を行う。自動経路の互換性検査と署名には、オーナーが `main` 限定で設定する EXE 専用環境を使う。運用・停止・再開は[配布手順](release-signing.md#exe-の自動配布)を参照する。

Windows のインストーラーと Store の両配布経路は、同じソース SHA の解析提案・考察の版を `proposal-compatibility` で確かめてからパッケージを作る。Store は、ビルド済みのパッケージの提出を再開する実行でも、提出の前に同じ検査を行う。検査先は Windows に組み込む接続先と一致しなければならない。EXE の自動配布と Store への提出は、承認者のない `windows-exe-preflight` を使う。`main` へのマージが配布の承認にあたる（[チーム開発ルール §7](team-development.md#7-本番公開と配布)）。手動配布はオーナーの承認が必要な `proposal-preflight` を使う。接続先 `PROPOSAL_PREFLIGHT_URL` と資格情報 `PROPOSAL_PREFLIGHT_DEVICE_TOKEN` はそれぞれの environment に置く。repository secret は使わない。未設定・不一致は配布を止める。モデル・GPUを呼ばず、利用回数にも数えない。[課金のない検査の手順](proposal-deployment.md#required-prompt-version-check-before-distribution)と、Docker／手動配布でも同じ確認を行う。

Windows 版は、配布する `main` のコミットで次の 9 つのジョブがすべて成功している場合にだけ配布する（`.github/workflows/local-release.yml` が確かめる）。手動配布では実行時の `main` 先頭か入力 `commit` で指定した祖先、自動配布では `Verify` が成功した最新の `main` を選ぶ。どちらも、workflow のために GitHub がタグやリリースを拒むコミットは除く（[条件](release-signing.md#exe-の自動配布)）。成功の確認・ビルド・署名・タグはすべてそのコミットに対して行う（[配布する](release-signing.md#4-配布する)）。ブランチ保護の必須チェックは、`python`、`web`、`fiji-browser`、`local-windows` の 4 つ（2026-12-23 に設定を確認）。`fiji-browser` と `local-windows` は PR では飛ばされ、成功として扱われる。`browser-e2e` は PR でも実行するが、必須チェックへの追加はオーナーが設定で行う（未設定）。それまでは、マージの前に `browser-e2e` の成功も確かめる。

`python`、`web`、`fiji-browser`、`browser-e2e`、`cellpose-gpu-image`、`local-windows`、`windows-installed`、`windows-installer`、`python-windows-314`

加えて、インストーラーが同梱する GPL・LGPL などのソフトの、同梱した版ちょうどのソース（`Cytellect-<版>-gpl-sources.zip`）がそろわなければ、下書きのリリースを作らない。ソースが必要なのに固定されたソースがない部品は、例外の一覧（`engines/fiji/source-exceptions.json`）に同じ SHA-256 で載っているものだけを通し、それ以外の部品や、同梱物と合わなくなった例外があればビルドが失敗する。添付に失敗した場合、手動配布では下書きを削除し、自動配布では再試行できるよう下書きに留める（[GPL などの対応するソース](oss.md#gpl-などの対応するソース)）。

`main` で失敗した場合は、次の配布までに修正するか取り消す。

`draft` は、手動配布ではオーナーの承認を待つ `release`、自動配布では `windows-exe-publish` で動く。アプリ内更新の manifest に secret `UPDATE_SIGNING_KEY` で署名し、アプリに組み込んだ公開鍵で検証してから下書きを作る。自動配布では、添付物の照合を通過した下書きを公開する（[リリースの署名](release-signing.md)）。

リリースの本文は研究者向けの文で、`scripts/release_notes.py` が [`packaging/windows/release-notes.ja.md`](../packaging/windows/release-notes.ja.md) から作る。その版で何ができるようになったかは、`packaging/windows/release-highlights/<版>.ja.md` に利用者の言葉で書き、配布の前に `main` に入れる。このファイルがない場合、本文には前の版からのコミットの一覧へのリンクが入るので、公開する前に下書きで書き直す。自動配布では版番号が実行時に決まり、下書きを同じ実行で公開するため、本文はこのリンクのまま公開される。変更点を研究者の言葉で伝える場合は、公開後にオーナーがリリースの本文を書き直す。試験の記録は本文に入れず、実行の Summary に出す。

## Web サービスのテスト環境への反映

`Verify` が `main` で終わると、`cloud-staging.yml` が、そのコミットをテスト環境に置く。準備中で、オーナーが環境を作り、変数 `CLOUD_STAGING_ENABLED` を `true` にするまでは動かない。仕様は[クラウド移行の W20-2](drafts/cloud-migration/units-operations.md#w20-2-テスト環境への自動の反映)、環境の用意と戻し方は[手順書](drafts/cloud-migration/runbooks.md)にある。

1. `decide`：そのコミットの `python`、`web`、`fiji-browser`、`browser-e2e` が成功しているかを確かめ、いま置いてある版と比べる。文書だけの変更と、古いコミットは置かない。
2. `build`：API のイメージ、画面のファイルなどを、コミットごとに 1 回だけ作り、成果物に 90 日残す。
3. `place`（`cloud-place.yml`）：[`scripts/cloud_place.sh`](../scripts/cloud_place.sh) の部分を、DB、API、解析の台、中継サービス、入口と画面、確認の順に動かす。API と入口は、だれにも届かない状態で確かめてから切り替える。
4. `back`：`place` が途中で落ちたら、前の版に戻す。DB は戻さない。戻せなかった部分があれば、残りを続けたうえで失敗で終わり、できなかった部分を Summary に書く（[直し方](drafts/cloud-migration/runbooks.md#6-切り戻す)）。

実行の Summary に、答え、置いた版、前の版が出る。落ちた時は、その段の最後の行 `cloud_place_failed: <部分>: <していたこと>` を見る。各社の道具の出力は、アカウントや人の名前を含むので、記録に出さない。くわしくは、各社の画面で見る。鍵の値は、`main` だけに限った GitHub の環境 `cloud-staging` に置き、使う段だけに渡す。PR とフォークの実行は、この環境に入れず、同じ名前の成果物を残しても使われない。使うのは、`main` 自身の履歴にあるコミットで動いた `cloud-staging.yml` の成果物だけ。Windows 版の配布には影響しない。

## Smart App Control の監査

`windows-sac-audit` は、研究室の PC で SAC に止められるファイルを、実機で試す前に CI で洗い出す。SAC は Windows Server にはないため、同じ規則の App Control ポリシーを**監査モード**で入れ、何も止めずに「止めるはずだった」記録（Code Integrity のイベント 3076）を集める（`packaging/windows/sac-audit.ps1`）。

1. ポリシーを 2 つ入れる。Microsoft が配布する SAC の監査ポリシーのうち ISG（クラウドの評判）を使わないもの（`SmartAppControlAuditNoISG.bin`、署名済み、SHA-256 で固定）と、Windows に付属する例 `SmartAppControl.xml` を監査モードにし、SAC のある PC でだけ有効になる条件を外して ISG を有効にしたもの。どちらも `CiTool --update-policy` で入れる。
2. 署名のない試験用の実行ファイルを作って動かし、3076 に記録されることで、ポリシーが効いていることを確かめる。記録されなければジョブは失敗する。
3. インストーラーを Downloads から `%LOCALAPPDATA%\Cytellect` へ無音で導入し、ランチャーの画面、作業の作成、BBBC013 A01 の登録、Fiji による核の検出（worker の Python）、品質確認、解析パッケージの出力、アンインストールまで行う。
4. 3076・3077（と、あれば 3033・3034・3089）とスクリプトの監査（8028・8029）を集め、ファイルごとに 1 行にまとめた一覧と、インストール先にあるすべての実行ファイルの署名の状態を、成果物 `windows-sac-audit` に 14 日残す。パスはインストール先からの相対パスにし、それ以外は `<temp>`・`<downloads>` などの置き換えにする。件数はステップの要約に出す。
5. 最後にポリシーを外す。

ファイルは、Python とホイール、JDK と Fiji、Cytellect のスクリプト、Inno Setup、その他、ランナー自身のもの（`runner`、配布物ではない）に分ける。見つかっても失敗にしない（判断はオーナーに委ねる）。

まれに、手順 3 の要求が「An error occurred while sending the request」「Error while copying content to a stream」で切れて失敗する（2026-11-20 から 12-31 に少なくとも 6 回）。ランナーでの原因は確かめていない。手元では、アプリが 5 秒をまたいで止まると、uvicorn が届いた要求の接続を閉じて、似た形で切れることがあったので、PC 版は 75 秒まで閉じないようにした（`local.py` の `KEEP_ALIVE_SECONDS`）。それでも起きる時は、アプリが終わっていないかを先に疑う。

限界：ISG を使わない側の一覧は、信頼された認証局の署名がないものをすべて挙げる最悪の場合で、実際の SAC はクラウドの評判で一部を通すことがある。ISG を使う側がランナーで評判を引けているかは、要約の件数で確かめる。ISG で通った件数は、2 つのポリシーがどちらも試験用の実行ファイルで有効と確かめられたときだけ数え、そうでなければ要約と `sac-audit.json` に「未確認」と記す（片方のポリシーが入らなかったことを「評判で通った」と読み違えないため）。SmartScreen、ダウンロードの印（Mark of the Web）、SAC の評価モードからの自動切り替え、Windows 11 のクライアントでの違いはこの監査に含まれない。研究室の実機での確認（[実機の確認項目](local.md#real-machine-checklist-stage-0-acceptance-e1)）の代わりにはならない。

## 依存パッケージの記録とシークレット走査

workflow が使うアクションは、すべてコミットの SHA で固定する（`uses: actions/checkout@<40 桁の SHA> # v5.1.0`）。タグは付け替えられるため、タグの指定では、シークレットと書き込み権限のあるジョブで動くコードが、リポジトリの変更なしに変わりうる。タグ指定のアクションを足すと `tests/test_cellpose_modal.py` の試験が失敗する。更新するときは、新しい版のタグが指すコミットを確かめて、SHA とコメントの版を一緒に書き換える。

チェックアウトは、すべて `persist-credentials: false` にする。後の工程で動く依存パッケージやスクリプトが、`.git` に残ったリポジトリのトークンを読めないようにするため。例外は、Web サイトの配布の記録を push する `local-release.yml` の 1 か所だけで、そこで残すのは、このリポジトリの内容の書き込みに限った GitHub App のトークン。設定のないチェックアウトを足すと、同じ `tests/test_cellpose_modal.py` の試験が失敗する。

依存パッケージの 3 日の待機期間は、pnpm と uv が自分で守る。`pnpm install --frozen-lockfile` と `uv sync --locked` は、ロックファイルの版が待機期間と例外の設定を満たさないと失敗する。`python-checks` ジョブは、変更の種類によらず `scripts/check_dependency_cooldown.py` を実行し、設定の例外と台帳（`scripts/dependency-cooldown-exceptions.json`）が一致し、どの例外にも勧告の ID があり、待機期間が変わっていないことを確かめる。時間の経過では PR を失敗させず、外す日を過ぎた例外は注意として表示する。週次の `Dependency scan` は、外す日を過ぎた例外があると失敗する（[手順](../CONTRIBUTING.md#依存パッケージの追加と更新)）。

依存の既知の脆弱性の監査のうち、`pip-audit` は `scripts/dependency_audit_gate.py` を通して実行する。監査が失敗しても、PR が `uv.lock` と `pyproject.toml` を変えていなければ、警告だけにして CI を止めない。`main` にある版に新しい勧告が出ると、依存と無関係な変更まですべて止まっていたため（2026-11-14 から 12-16 に 5 回、うち `main` で 2 回）。その知らせは Dependabot のアラートが担う。依存を変えた PR は、今どおり失敗する。`main` への push と手動の実行は、監査の結果どおりに失敗する。EXE の自動配布と Store への提出は `main` の Verify の成功を条件にしているので、新しい勧告の出た依存を、確かめないまま配布しない。`dev.py audit` は手元で依頼したときの監査なので、従来どおり失敗する。`pnpm audit --prod --audit-level high` は重大度 high 以上だけを見ており、同じ期間に CI を止めていないので、変えていない。

修正版のない勧告のうち、オーナーが認めたものだけを、期限を付けて監査から外す。`scripts/audit_python.py` が `pip-audit` を実行する前に、台帳（`scripts/dependency-audit-exceptions.json`）の例外ごとに 3 つを確かめる：ロックファイルの版が、判断したときと同じ。期限を過ぎていない。勧告の機能の名前が、このリポジトリにも、ほかのインストール済みのパッケージの Python のファイルにも出てこない。1 つでも崩れると例外は効かず、監査は失敗する。ほかの勧告の判断は変わらない（[手順](../CONTRIBUTING.md#修正版のない勧告を一時的に外す)）。

シークレット走査は、固定版の gitleaks を検証してから、検査するコミットから到達できる Git の全履歴と、追跡中のファイルを調べる。そのため CI は `fetch-depth: 0` で checkout し、保存するのは件数と規則 ID だけ。ほかのブランチのコミットは、そのブランチの PR の実行が調べる。PR の結果は、その PR のツリーにある確認済みの例外（`scripts/security-tools.lock.json`）だけで決まり、未マージの別ブランチの内容には左右されない。`main` は push のたびに全履歴を調べる。Web サービスの画面とイメージは、誰でも取れるファイルになるので、組み立てたものも同じ規則で調べる。画面は `--directory`（`web`）で、すべてのファイルを、名前と形によらず調べる。イメージは `--image`（`cloud-image`）で、土台のイメージとほかの配布元のパッケージに加えたもののすべて（各層、設定、組み立ての手順）を調べ、もう公開されているファイルは数だけを記録する。gitleaks の標準の規則に、Web サービスの鍵とアカウントの名前の規則（`scan_secrets.py` の `WEB_SERVICE_RULES`）を足してある。

依存パッケージの記録は、Python パッケージのライセンスの根拠や、Web の直接依存のライセンス本文が欠けていると失敗する。この分類と表示の収集は根拠の確認であって、法的な適合性の判断ではない。範囲は [OSS の管理](oss.md) を参照する。依存の記録とシークレット走査の要約は 7 日で消える。生の検出結果、ログ、研究データを、成果物のアップロード対象に加えない。Windows のテストの分割は、テストの名前・結果・所要時間だけを 1 日だけ残す。

## 日本語フォントの導入

図の描画に使う日本語フォント（`fonts-noto-cjk`、約 61 MB）は、Linux のジョブで `scripts/install_figure_font.sh` が導入する。遅いミラーでテスト一式のジョブが 30 分の上限に達したことがあるため、取得が 20 秒続けて遅いミラーは打ち切り、別の公式ミラーで続きから取得する。導入するのは、apt の署名済みの索引にある SHA-256 と一致したファイルだけで、`dpkg` で直接導入する（`apt-get` は同じ版を遅いミラーから取り直すことがある）。
