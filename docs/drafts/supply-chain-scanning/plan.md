# 悪性パッケージの遮断と検出：開発案（案）

状態：2026-12-20 に作成した。オーナーの承認を待っており、実装はまだ。検出したときの対応手順書は、この計画の段階 1 を実装したあと、別の PR で書く。

**目的。** 依存パッケージ・CI・配布物を経路として悪性のコードが入ることを、開発コストが低く効果の高いものから順に、遮断し、検出する。

いまの CI が照合しているのは、既知の脆弱性（CVE）と認証情報の混入だけである。乗っ取られて公開された版や、名前を似せたパッケージ（タイポスクワッティング）は、遮断も検出もできない。EXE 版と Store 版は依存パッケージを同梱し、署名付きの更新で研究者の PC に届く。署名が守るのは配布の経路であり、署名する前に入ったものは防げない。また、AI エージェントが依存パッケージを追加・更新するので、人の目を通らずに新しい版が入る機会が増えている。

## 1. 現状（2026-12-20 に確かめた事実）

### 1.1 導入済みの対策

[SECURITY.md §3.5](../../../SECURITY.md#35-配布とサプライチェーン)と[§4.2](../../../SECURITY.md#42-漏えいの防止と検出)にあるもの。

| 対策 | 内容 |
|---|---|
| ハッシュでの固定 | `uv.lock`、`pnpm-lock.yaml`。CI は `uv sync --locked` と `pnpm install --frozen-lockfile` で入れる。Modal のデプロイは `pip install --require-hashes` で入れる |
| 同梱物の照合 | Fiji、検出モデル、Windows 版の Python 実行環境は、SHA-256 で照合する |
| Actions の固定 | 外部の Actions はコミット SHA で固定する |
| インストール時のスクリプト | `pnpm-workspace.yaml` の `allowBuilds` で、実行してよいパッケージを許可リストに限る |
| 既知の脆弱性 | CodeQL、`pip-audit`、`pnpm audit --prod --audit-level high` |
| 認証情報の混入 | ハッシュを照合した Gitleaks で、Git の全履歴を走査する（`scripts/scan_secrets.py`、`scripts/security-tools.lock.json`） |

### 1.2 計測した値

この開発環境で、各ツールをいまのリポジトリ（`origin/main` の ff2b171b）に対して実行した。CI ではまだ実行していない。

| 項目 | 結果 |
|---|---|
| OSV-Scanner 2.8.0（オフラインのデータベース） | 照合したのは `uv.lock` の 91 個、`pnpm-lock.yaml` の 599 個、`infra/modal-requirements.txt` の 29 個。悪性パッケージの報告（`MAL-`）は 0 件。既知の脆弱性の記録は、npm の 9 個のパッケージに 25 件あった（`pnpm audit --prod --audit-level high` は CI で合格している。開発用の依存か、重大度が high 未満のものと見られるが、内訳は未確認） |
| zizmor 1.33.1（`--offline`） | 38 件（このほかに既定の抑止が 51 件）。内訳は、チェックアウトの認証情報の残り（`artipacked`）20 件、pnpm をハッシュなしで導入する（`adhoc-packages`）11 件、`GITHUB_ENV` への書き込み（`github-env`）5 件、`workflow_run` での起動（`dangerous-triggers`）2 件。重大度は high 7 件、medium 20 件、low 11 件 |
| pnpm の待機期間（`minimumReleaseAge: 10080` = 7 日） | `pnpm install --lockfile-only` で、599 個がすべて方針の照合を通った。ロックファイルは変わらなかった |
| uv の待機期間（`exclude-newer = "7 days"`） | 91 個の版は 1 つも変わらなかった。`uv.lock` に `[options]` の 3 行が加わり、`revision` が 5 から 3 に変わった。その後の `uv lock --check` は合格した |

GitHub の Dependabot のアラートは有効になっている。2026-12-20 の push のとき、GitHub は既定ブランチで 25 件（critical 2、high 10、moderate 12、low 1）を検出していると返した。件数は、上の OSV-Scanner の既知の脆弱性の記録と同じ。CI の `pnpm audit --prod --audit-level high` が合格しているのに high 以上が 12 件あるので、開発用の依存か、`--prod` の対象外の経路にあると見られる。内訳と、悪性パッケージのアラートの設定は、この開発環境の権限では読めず、未確認。

## 2. 評価の方法

- **効果：** 止められる攻撃の種類と、入る前に止めるか、入ったあとに見つけるか。
- **コスト：** 実装、保守、誤検出への対応にかかる手間と、CI の時間。
- **費用：** 有料のサービスは使わない。GitHub Actions は、公開リポジトリの標準ランナーなら無料（[費用と上限の一覧](../../hosting-costs.ja.md)）。OSV のデータベースと API も無料。

## 3. 候補の評価

| 順位 | 候補 | 効果 | 開発コスト | ROI |
|---|---|---|---|---|
| 1 | 待機期間（pnpm `minimumReleaseAge`、uv `exclude-newer`） | 公開直後に見つかって取り下げられる版を、入る前に止める。報告されていない悪性の版にも効く。AI エージェントによる `pnpm add` と `uv add` にも効く | 設定 2 か所と文書。計測では、いまのロックファイルは変わらない | 最も高い |
| 2 | OSV-Scanner による `MAL-` の照合（PR、`main`、週次） | 報告済みの悪性パッケージを検出する。週次の実行で、入れたあとに報告されたものも見つける | 小さい。Gitleaks と同じ仕組み（固定した版、SHA-256 の照合、件数だけの記録）を使い回せる | 高い |
| 3 | GitHub の Dependabot アラート（有効になっている）で、悪性パッケージのアラートも受けているか確かめる | 報告済みの悪性パッケージを、GitHub の画面で通知する。2 と重なるが、コードの変更なしに常時見張れる | オーナーの設定の確認だけ | 高い（オーナーの操作） |
| 4 | zizmor と、その指摘の修正 | 署名と Store への提出を担う CI そのものが乗っ取られるのを防ぐ | 中くらい。38 件の修正と判断が必要 | 中〜高い |
| 5 | Windows の成果物の Microsoft Defender による走査 | 同梱物に既知のマルウェアが混じったのを、配布する前に見つける | 小〜中くらい。ランナーで Defender が動くかの確認から始める | 中くらい |
| 判断待ち | Socket（OSS は申請すれば無料） | 振る舞いを解析し、報告される前の悪性パッケージも検出する | 導入は GitHub App だけ。ただし外部の商用サービスが増える | 高いが、オーナーの判断が要る |
| 判断待ち | StepSecurity Harden-Runner | CI のランナーからの外部への通信を監視・制限する | ジョブごとの許可先の設定が要る。外部サービスが増える | 中くらい |
| 採らない | ClamAV（依存パッケージの走査） | 悪性パッケージはシグネチャをほとんど持たないので、効果が小さい | — | 低い |
| 採らない | VirusTotal | 無料の API は非商用に限られ、送ったファイルは共有される | — | 不適 |
| 採らない | GuardDog を CI の判定に使う | 誤検出が多く、CI を止める判定には向かない | — | 低い |

## 4. 開発案

### 段階 1：待機期間と、悪性パッケージの照合（PR 1、目安 0.5〜1 日）

1. **待機期間。** `pnpm-workspace.yaml` に `minimumReleaseAge: 10080`、`pyproject.toml` に `[tool.uv] exclude-newer = "7 days"` を書く。
   - CI の `--frozen-lockfile` と `--locked` が、7 日に満たない版を含むロックファイルを止めるかを確かめる。止めない場合は、照合を CI に足す。
   - `uv.lock` の `revision` が下がる理由を確かめ、CI の uv 0.12.2 で `uv sync --locked` が通ることを確かめる。
2. **緊急の例外。** 7 日を待てないセキュリティ修正は、`minimumReleaseAgeExclude`（pnpm）と `exclude-newer-package`（uv）でパッケージを名指しして入れる。PR に理由と外す日を書き、7 日がたったら外す。この手順を CONTRIBUTING に書く。
3. **OSV-Scanner。** `scripts/scan_dependencies.py` を作る。
   - OSV-Scanner の版と SHA-256 を `scripts/security-tools.lock.json` に固定し、`scan_secrets.py` と同じく、照合してから実行する。
   - 照合するのは `uv.lock`、`pnpm-lock.yaml`、`infra/modal-requirements.txt`。
   - 判定：取り下げられていない `MAL-` の記録が 1 件でもあれば失敗にする。既知の脆弱性は件数だけを記録し、失敗にはしない。脆弱性の判定は `pnpm audit` と `pip-audit` がすでに担っており、いまの 25 件で CI が止まるのを避けるため。
   - 出力は、件数、ID、パッケージ名と版だけにする。
4. **実行の時機。** PR と `main` への push に加え、週次で実行する。入れたあとに悪性と報告された版を見つけるため。既存の `ci.yml` に足すか、`codeql.yml` のような小さなワークフローに分けるかは、実装のときに CI の時間を見て決める。`dev.py audit` にも加える。
5. **試験。** 照合する件数、取り下げられた記録の除外、ツールのハッシュの不一致の拒否を、公開されている OSV の記録で試す。

**開発 UX への影響（2026-12-20 に `main` の履歴で確かめた値）。** 2026-10-03 から 12-20 までのロックファイルの更新で、ある版が追加されたとき、公開からの日数を数えた。最初のコミットと、`pnpm-lock.yaml` を新しく作ったコミットは除いた。

| ロックファイル | 更新したコミット | 7 日未満の版 | 内容 |
|---|---|---|---|
| `uv.lock` | 9 | 3（2 コミット） | どれも脆弱性の修正。Pillow 13.0.0（公開から 6.1 日）、certifi（3.0 日）（genellect/cytellect#70）。filelock 4.2.4（5.3 日） |
| `pnpm-lock.yaml` | 7 | 3（1 コミット） | 開発用に jsdom を追加したときに入った、間接の依存（undici 8.13.1、tldts）。pnpm は範囲内で 7 日を過ぎた版を選ぶので、待機期間があっても止まらず、少し古い版が入るだけ |

- **日々の開発：** 影響はない。`pnpm install --frozen-lockfile`、`uv sync --locked`、`dev.py serve` はロックファイルどおりに入れるだけで、いまのロックファイルはすべての版が 7 日を過ぎている（§1.2）。
- **依存の追加・更新：** 最新の版ではなく、7 日を過ぎた最新の版が入る。7 日未満の版をちょうど指定したときだけ失敗する。pnpm の失敗のメッセージは、例外の設定（`minimumReleaseAgeExclude`）を示す。
- **影響が最も大きいもの：** 脆弱性の修正が最大 7 日遅れる。上の 3 件は、例外の手順を使うことになる。
- **AI エージェント：** 失敗を解消しようとして、例外を勝手に足すおそれがある。例外は、理由と外す日を PR に書いたときだけ足せることを、AGENTS.md と CONTRIBUTING に書く。
- **解析支援の Worker：** モデルの SDK を使わず、API を直接呼んでいる。新しいモデルを使うのに、パッケージの更新は要らない。
- **確かめること：** 開発者の uv の版が違うと `uv.lock` の `revision` が書き換わらないか。同じロックファイルを日を変えて作り直したとき、選ばれる版が変わることがある（7 日の窓が動くため）が、ロックファイルに記録されるので再現性は保たれる。

### 段階 1 と並行：オーナーの操作（目安 5 分）

- GitHub の Settings → Code security で、悪性パッケージのアラートを選べる場合は有効にする。Dependabot のアラート自体は有効になっている。
- いま出ている 25 件のアラート（critical 2、high 10）は、この計画とは別に、対象の依存と影響を確かめて対処する。

### 段階 2：ワークフローの静的解析（PR 2、目安 1〜2 日）

1. zizmor を uv の開発用の依存に入れ、`uv.lock` のハッシュで固定する。PyPI で配布されているので、ハッシュは `uv.lock` で照合される。
2. 指摘を直す。
   - `artipacked`（20 件）：チェックアウトに `persist-credentials: false` を付ける。リリースのワークフローは、push が要る 1 か所を除いて付け済み。
   - `adhoc-packages`（11 件）：`npm install --global pnpm@11.19.0` はハッシュで照合されていない。SHA で固定した pnpm のセットアップの Action か、ハッシュ付きの `packageManager` の指定に置き換える。
   - `github-env`（5 件）と `dangerous-triggers`（2 件）：`local-release.yml` と `windows-store-release.yml` の `workflow_run` と、`GITHUB_ENV` への書き込み。実行を `main` の push の `Verify` に限っていることを 1 件ずつ確かめ、問題がなければ理由を書いて抑止する。問題があれば直す。
3. 直したあと、high 以上の指摘で CI を失敗させる。

### 段階 3：Windows の成果物の走査（PR 3、目安 0.5〜1 日。実現できるかの確認を含む）

1. GitHub の Windows ランナーで、Defender のサービスが動き、定義ファイルを更新できるかを確かめる。動かない場合は、この段階をやめる。
2. インストーラーと MSIX を作ったあとで、`MpCmdRun.exe -Scan -ScanType 3 -File <成果物>` で走査し、検出したら公開の前で止める。

### 判断を待つもの

Socket と Harden-Runner は、外部サービスが増えるので、オーナーが判断する。採るときは、[SECURITY.md §2.3](../../../SECURITY.md#23-外部サービス)の外部サービスの一覧に、送る情報（公開の依存関係の情報だけ、またはランナーの通信の記録）を加える。

## 5. 検出したときの最小の動き

手順書ができるまでのつなぎとして、段階 1 で次を決めておく。

- PR で `MAL-` を検出したら、CI を失敗させる。その PR はマージしない。原因の依存を外すか、版を戻す。
- `main` や週次の実行で検出したら、オーナーに知らせ、EXE 版の自動の配布を止める（[SECURITY.md §6.4](../../../SECURITY.md#64-停止と失効の手段)の「EXE 版の自動の配布」）。影響した版の特定、研究者への通知、修正版の配布は手順書で定める。
- 記録が誤報として取り下げられた場合は、取り下げを確かめてから、止めたものを戻す。

## 6. オーナーに判断を求める点

1. **待機期間の日数。** 案は 7 日。長くするほど、緊急の修正は例外の手順に頼ることになる。
2. **必須チェックにするか。** `MAL-` の照合を `main` へのマージの必須チェックにするか。
3. **OSV の照合の方式。** 案はオンラインの API。公開のロックファイルにあるパッケージの名前と版を `api.osv.dev` に送る。研究データは含まない。オフラインのデータベースを使えば何も送らずに済むが、実行ごとに約 250 MB を取得する。
4. **Socket と Harden-Runner を採るか。**

## 7. 実装の PR で更新する文書

- [SECURITY.md](../../../SECURITY.md) と [SECURITY.en.md](../../../SECURITY.en.md)：§3.5 の「依存パッケージ、同梱物、検出モデルの差し替え」と「既知の脆弱性の悪用」、§6.2 の検知
- [CONTRIBUTING](../../../CONTRIBUTING.md)：緊急の例外の手順と、`dev.py audit` の内容
- [開発の原則](../../development-principles.md)の「モデル・依存関係・外部サービス」：待機期間
- [docs/README.md](../../README.md)：この計画の状態

## 8. 出典

- OSV と OpenSSF Malicious Packages：[Detecting Malicious Packages using the OSV API](https://openssf.org/?p=11003)、[ossf/malicious-packages](https://github.com/ossf/malicious-packages)、[How we took malware advisories beyond npm](https://github.blog/security/supply-chain-security/how-we-took-malware-advisories-beyond-npm/)、[OSV Withdraws 157 Malware Reports](https://socket.dev/blog/osv-withdraws-157-malware-reports)
- 待機期間：[pnpm 10.16](https://pnpm.io/blog/releases/10.16)、[Renovate: minimum release age](https://docs.renovatebot.com/key-concepts/minimum-release-age/)、[Package managers need to cool down](https://nesbitt.io/2026/03/04/package-managers-need-to-cool-down.html)
- Socket：[FAQ](https://docs.socket.dev/docs/faq)、[Free Business Plan Upgrades for Open Source Maintainers](https://socket.dev/blog/free-business-plan-upgrades-for-open-source)
- zizmor：[Audit rules](https://docs.zizmor.sh/audits/)
