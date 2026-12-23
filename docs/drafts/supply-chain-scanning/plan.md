# 悪性パッケージの遮断と検出：開発案（案）

状態：2026-12-20 に作成した。同日の指示で、デメリットのない対策を先にし、待機期間を 3 日とセキュリティ修正の除外にした。オーナーの承認を待っている。段階 1 の PR 1（悪性パッケージの照合）は、同日の指示で genellect/cytellect#323 に実装し、`main` にマージした。同日、誤検出が開発の速さを落とさないよう設計を見直し、CI を止める検査を誤検出がほぼないものに限った（§2）。PR 2 は、それに沿ってチェックアウトの認証情報だけにした（§4）。2026-12-21 の指示で、残りの段階 2（3 日の待機期間と例外）と、検出したときの[対応の手順書](../../supply-chain-incident.md)を 1 つの PR にまとめて実装した（§4 の「実装」）。段階 3（Defender での走査）は、CI で実測した結果、同日の指示で採らないことにした（§4）。

**目的。** 依存パッケージ・CI・配布物を経路として悪性のコードが入ることを、遮断し、検出する。デメリットのない対策から、開発コストが低く効果の高い順に入れる。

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
| pnpm の待機期間（`minimumReleaseAge: 10080` = 7 日） | `pnpm install --lockfile-only` で、599 個がすべて方針の照合を通った。ロックファイルは変わらなかった。7 日を過ぎた版は 3 日も過ぎているので、案の 3 日でも同じ |
| uv の待機期間（`exclude-newer = "7 days"`） | 91 個の版は 1 つも変わらなかった（3 日でも同じ）。`uv.lock` に `[options]` の 3 行が加わり、`revision` が 5 から 3 に変わった。その後の `uv lock --check` は合格した |

GitHub の Dependabot のアラートは有効になっている。2026-12-20 の push のとき、GitHub は既定ブランチで 25 件（critical 2、high 10、moderate 12、low 1）を検出していると返した。件数は、上の OSV-Scanner の既知の脆弱性の記録と同じ。CI の `pnpm audit --prod --audit-level high` が合格しているのに high 以上が 12 件あるので、開発用の依存か、`--prod` の対象外の経路にあると見られる。内訳と、悪性パッケージのアラートの設定は、この開発環境の権限では読めず、未確認。

## 2. 評価の方法

- **効果：** 止められる攻撃の種類と、入る前に止めるか、入ったあとに見つけるか。
- **コスト：** 実装、保守、誤検出への対応にかかる手間と、CI の時間。
- **誤検出：** CI を止めるのは、誤検出がほぼない検査だけにする。誤検出のありうる検出は、知らせるだけにするか、採らない。誤検出は、抑止の設定と、それを読んで判断する手間を毎回の変更に足し、開発の速さを落とすため（2026-12-20 の指示）。
- **費用：** 有料のサービスは使わない。GitHub Actions は、公開リポジトリの標準ランナーなら無料（[費用と上限の一覧](../../hosting-costs.ja.md)）。OSV のデータベースと API も無料。

## 3. 候補の評価

デメリットのないものを先に入れる。待機期間は、効果が高い一方で、脆弱性の修正を遅らせるもろ刃の面がある。そのため、日数を業界の既定と同じ 3 日にし、セキュリティ修正を除外する手順と一組にする（2026-12-20 の指示）。

| 順位 | 候補 | 効果 | デメリット | 開発コスト |
|---|---|---|---|---|
| 1 | OSV-Scanner による `MAL-` の照合（PR、`main`、週次） | 報告済みの悪性パッケージを検出する。週次の実行で、入れたあとに報告されたものも見つける | 誤報が取り下げられるまで PR が止まることがある。その場合は止まるほうが安全 | 小さい。Gitleaks と同じ仕組み（固定した版、SHA-256 の照合、件数だけの記録）を使い回せる |
| 2 | CI のチェックアウトに認証情報を残さない（zizmor の `artipacked` 20 件） | CI の後の段階で動くコードが、リポジトリのトークンを読めなくなる | ない | 小さい。設定の追加だけ |
| 3 | 3 日の待機期間と、セキュリティ修正の除外（pnpm `minimumReleaseAge`、uv `exclude-newer`） | 公開から数日以内に見つかって取り下げられる版を、報告される前でも入る前に止める。AI エージェントによる `pnpm add`、`uv add` にも効く | 依存の追加・更新で、最新の版が 3 日入らない。脆弱性の修正は、除外の手順で待たずに入れる | 小さい。設定 2 か所、除外の手順、文書 |
| 4 | GitHub の Dependabot アラート（有効になっている）で、悪性パッケージのアラートも受けているか確かめる | 報告済みの悪性パッケージを GitHub の画面で通知する。1 と重なるが、コードの変更なしに常時見張れる | ない | オーナーの設定の確認だけ |
| 判断待ち | Socket（OSS は申請すれば無料） | 振る舞いを解析し、報告される前の悪性パッケージも検出する | 外部の商用サービスが増える | 導入は GitHub App だけ |
| 判断待ち | StepSecurity Harden-Runner | CI のランナーからの外部への通信を監視・制限する | 外部サービスが増える | ジョブごとの許可先の設定が要る |
| 採らない | CI の pnpm をハッシュで照合して入れる（zizmor の `adhoc-packages` 11 件） | npm は同じ版を上書きして公開できないので、版の固定に加えて守れるのは、レジストリ自体が侵害された場合だけ。実装すると、ローカルのアクションを CodeQL がキャッシュ汚染（高）と誤検出し（2 件）、照合の仕組みと試験の保守も増えた（genellect/cytellect#325 で確かめた） | — | — |
| 採らない | zizmor で CI を止める | 38 件のうち high の 7 件（`github-env`、`dangerous-triggers`）は、確かめるとすべて設計どおりで、問題はなかった。直す途中でも、新しい規則（`self-repository`）が 12 件を出した。本物だった `artipacked` 20 件は、誤検出のない試験で守れる。ワークフローの解析は CodeQL も行う。リリースのワークフローを大きく変えるときに、手で実行して参考にする | — | — |
| 採らない | Windows の成果物の Microsoft Defender による走査（2026-12-21 に実測して判断） | 今の対策で守れていないものをほとんど埋めない。悪性の依存は公開直後にはシグネチャがなく、OSV の照合のほうが先に的確に記録する。同梱するバイナリは配布元の SHA-256 で照合済み。乗っ取られたランナーの上の走査は信用できない。研究者の PC の Defender と Store の審査が、配布後に同じ検査をする | 1.2 GB の MSIX 1 つの走査が 20 分で終わらない。署名のないインストーラーは機械学習の判定で誤検出されやすい | — |
| 採らない | ClamAV（依存パッケージの走査） | 悪性パッケージはシグネチャをほとんど持たないので、効果が小さい | — | — |
| 採らない | VirusTotal | 無料の API は非商用に限られ、送ったファイルは共有される | — | — |
| 採らない | GuardDog を CI の判定に使う | 誤検出が多く、CI を止める判定には向かない | — | — |

**待機期間の評価。** 待機期間は、2025 年の後半から主要なツールが採り入れた、多層防御の一つである。Dependabot は 2026-07 に既定を 3 日にし、セキュリティの更新を対象から外した。Renovate 42 も npm の既定を 3 日にしている。批判は 3 つある。修正が遅れること、先に入れた人の被害に頼ること（フリーライダー）、何年も潜む攻撃は止められないこと。1 つ目は、セキュリティ修正の除外で解消する。3 つ目に対しては、待機期間だけに頼らず、照合（候補 1）と組み合わせる。

## 4. 開発案

### 段階 1：デメリットのない対策

#### PR 1：悪性パッケージの照合（目安 0.5〜1 日。genellect/cytellect#323 で実装）

実装で決めたこと：

- **照合の方式：** オフラインのデータベースにした。パッケージの名前と版を外部へ送らないので、§6 の 3 の判断を先取りせず、外部サービスの一覧も変えずに済む。データベースの取得を含めて、1 回の照合は約 9 秒だった（開発環境）。
- **ツールの取得元：** GitHub のリリースではなく、ghcr.io の公式イメージ `google/osv-scanner:v2.8.0`（amd64）の層にした。開発環境から GitHub のリリースを取得できず、SHA-256 を確かめられなかったため。層には実行ファイル 1 つだけが入っている。層のダイジェストと実行ファイルの SHA-256 の 2 段で固定した。実行ファイルが示すコミット（5c1b03db）は、上流の `v2.8.0` タグと一致する。
- **リポジトリの設定を読まない：** OSV-Scanner は、リポジトリの `osv-scanner.toml` に書いた記録を無視する。これで悪性パッケージの記録を隠せることを確かめたので、空の設定を強制した。
- **実行の場所：** PR と `main` への push は `ci.yml` の `security-scans` ジョブ（どの変更でも実行される。2026-12-23 までは `python` ジョブ）、週次は `dependency-scan.yml`。週次を `ci.yml` に足さないのは、`Verify` の完了を合図に Windows 版のリリースのワークフローが動くため。
- **確かめた動き：** いまのロックファイルは、3 つとも読めて（91、599、29 個）悪性パッケージは 0 件だった。公開の記録（PyPI の MAL-2023-1354・MAL-2023-1356、npm の MAL-2022-1468）を書いた試験用のロックファイルでは、3 件とも検出して失敗した。

当初の案：


1. `scripts/scan_dependencies.py` を作る。
   - OSV-Scanner の版と SHA-256 を `scripts/security-tools.lock.json` に固定し、`scan_secrets.py` と同じく、照合してから実行する。
   - 照合するのは `uv.lock`、`pnpm-lock.yaml`、`infra/modal-requirements.txt`。
   - 判定：取り下げられていない `MAL-` の記録が 1 件でもあれば失敗にする。既知の脆弱性は件数だけを記録し、失敗にはしない。脆弱性の判定は `pnpm audit` と `pip-audit` がすでに担っており、いまの 25 件で CI が止まるのを避けるため。
   - 出力は、件数、ID、パッケージ名と版だけにする。
2. PR と `main` への push に加え、週次で実行する。入れたあとに悪性と報告された版を見つけるため。既存の `ci.yml` に足すか、`codeql.yml` のような小さなワークフローに分けるかは、実装のときに CI の時間を見て決める。`dev.py audit` にも加える。
3. 試験：照合する件数、取り下げられた記録の除外、ツールのハッシュの不一致の拒否を、公開されている OSV の記録で試す。

#### PR 2：CI のチェックアウトに認証情報を残さない（genellect/cytellect#325）

1. 残っていた 20 か所のチェックアウトに `persist-credentials: false` を付ける。どのジョブも、チェックアウトのあとに認証付きの git の操作をしないことを確かめた（リポジトリは公開なので、`git fetch` は認証なしで動く）。`true` のままなのは、配布の記録を push する `local-release.yml` の 1 か所だけ。
2. 設定のないチェックアウトを足すと失敗する試験を、Actions の SHA の固定の試験と並べて置く（`tests/test_cellpose_modal.py`）。規則が明確なので、誤検出は起きない。

当初は、pnpm のハッシュでの照合と、zizmor で CI を止めることも、この PR に含めていた。実装して誤検出と手間を確かめ、同日の見直しで採らないことにした（§3）。

### 段階 1 と並行：オーナーの操作（目安 5 分）

- GitHub の Settings → Code security で、悪性パッケージのアラートを選べる場合は有効にする。Dependabot のアラート自体は有効になっている。
- いま出ている 25 件のアラート（critical 2、high 10）は、この計画とは別に、対象の依存と影響を確かめて対処する。

### 段階 2：3 日の待機期間と、セキュリティ修正の除外（PR 3、目安 0.5〜1 日）

1. **待機期間。** `pnpm-workspace.yaml` に `minimumReleaseAge: 4320`（分）、`pyproject.toml` に `[tool.uv] exclude-newer = "3 days"` を書く。
   - CI の `--frozen-lockfile` と `--locked` が、3 日に満たない版を含むロックファイルを止めるかを確かめる。止めない場合は、照合を CI に足す。
   - `uv.lock` の `revision` が下がる理由を確かめ、CI の uv 0.12.2 で `uv sync --locked` が通ることを確かめる。
2. **セキュリティ修正の除外。** 既知の脆弱性を直す版は、3 日を待たずに入れる。
   - pnpm は `minimumReleaseAgeExclude`、uv は `exclude-newer-package` で、パッケージを名指しして外す。版まで指定できるかは、実装のときに確かめる。
   - 除外には、脆弱性の ID（GHSA、CVE、PYSEC）と、外す日（入れた日から 3 日後）を書く。
   - CI に小さな検査を足す。ID のない除外と、外す日を過ぎた除外があれば失敗させる。これで、除外がほかの目的に使われたり、残り続けたりするのを防ぐ。
   - 手順を CONTRIBUTING に、AI エージェントが除外を勝手に足さないことを AGENTS.md に書く。
3. 試験：除外の検査（ID がない、期限切れ、正しい）を試す。

**実装（2026-12-21）。** 確かめた事実と、計画から変えた点。

- pnpm 11.19.0 は、`--frozen-lockfile` でもロックファイルのすべての版に待機期間を当て直し、満たさない版があると失敗する（`ERR_PNPM_MINIMUM_RELEASE_AGE_VIOLATION`）。uv 0.12.2 も、`uv lock --check` と `uv sync --locked` で当て直す。CI に別の照合は要らなかった。いまのロックファイルは、どちらも 3 日で通る（`uv.lock` の版は変わらない）。
- `uv.lock` の `revision` は 5 から 3 に下がった。相対の `exclude-newer` を書くと uv 0.12.2 がこの値で書く。CI と同じ uv 0.12.2 で `uv lock --check` が通る。
- 版まで指定できるか：pnpm は `名前@版` で版ごとに外せる。uv は版ではなく、パッケージごとに「この時刻より前に公開された版」を許す（`exclude-newer-package`）。
- 例外の台帳は `scripts/dependency-cooldown-exceptions.json`。検査（`scripts/check_dependency_cooldown.py`）は、設定と台帳の不一致、勧告の ID の欠け、範囲やワイルドカードでの除外、待機期間の変更で失敗する。
- **変えた点：期限切れの扱い。** 期限切れで PR を失敗させると、日付が変わっただけで無関係の PR がすべて止まり、§2 の誤検出の原則に反する。PR では注意として表示し、週次の `Dependency scan` を失敗させてオーナーに知らせる形にした。

**開発 UX への影響（2026-12-20 に `main` の履歴で確かめた値）。** 2026-10-03 から 12-20 までのロックファイルの更新で、ある版が追加されたとき、公開からの日数を数えた。最初のコミットと、`pnpm-lock.yaml` を新しく作ったコミットは除いた。

| ロックファイル | 更新したコミット | 3 日未満の版 | 参考：7 日未満の版 |
|---|---|---|---|
| `uv.lock` | 9 | 1：certifi（公開から 2.95 日。脆弱性の修正、genellect/cytellect#70）。除外の手順で入れられる | 3：上の certifi と、Pillow 13.0.0（6.13 日）、filelock 4.2.4（5.3 日）。どれも脆弱性の修正 |
| `pnpm-lock.yaml` | 7 | 0 | 3：jsdom を追加したときに入った間接の依存（undici 8.13.1、tldts） |

- **日々の開発：** 影響はない。`pnpm install --frozen-lockfile`、`uv sync --locked`、`dev.py serve` はロックファイルどおりに入れるだけで、いまのロックファイルはすべての版が 7 日を過ぎている（§1.2）。
- **依存の追加・更新：** 最新の版ではなく、3 日を過ぎた最新の版が入る。3 日未満の版をちょうど指定したときだけ失敗する。pnpm の失敗のメッセージは、除外の設定（`minimumReleaseAgeExclude`）を示す。
- **脆弱性の修正：** 除外の手順で待たずに入れられる。この期間で除外が要ったのは 1 件だった。
- **解析支援の Worker：** モデルの SDK を使わず、API を直接呼んでいる。新しいモデルを使うのに、パッケージの更新は要らない。
- **確かめること：** 開発者の uv の版が違うと `uv.lock` の `revision` が書き換わらないか。同じロックファイルを日を変えて作り直したとき、選ばれる版が変わることがある（3 日の窓が動くため）が、ロックファイルに記録されるので再現性は保たれる。

### 段階 3：Windows の成果物の走査（PR 4、目安 0.5〜1 日。実現できるかの確認を含む）

1. GitHub の Windows ランナーで、Defender のサービスが動き、定義ファイルを更新できるかを確かめる。動かない場合は、この段階をやめる。
2. インストーラーと MSIX を作ったあとで、`MpCmdRun.exe -Scan -ScanType 3 -File <成果物>` で走査する。誤検出がありうるので、はじめは知らせるだけにする。誤検出の割合を確かめてから、公開の前で止めるかを決める（§2）。

**結果（2026-12-21）：採らない。** 報告だけの走査を実装し、この PR の CI で測った。
- ランナーで Defender は動いた。定義の更新は 43 秒だった。
- ランナーは `D:\` をドライブごと除外していた。外さなければ、何を走査しても「問題なし」になる。外したうえで、EICAR の試験ファイルは検出できた。
- 1.2 GB の MSIX の走査は 20 分の上限で終わらなかった。配布のジョブは同じ大きさの 2 ファイルを走査する。
- 効果も小さい（§3 の「採らない」）。そのため、同日の指示で実装を外した。

ビルドの乗っ取りという残る穴には、走査ではなく、ビルドの出所の証明（GitHub の artifact attestation）が効く。採るかは、別に判断する。

### 判断を待つもの

Socket と Harden-Runner は、外部サービスが増えるので、オーナーが判断する。採るときは、[SECURITY.md §2.3](../../../SECURITY.md#23-外部サービス)の外部サービスの一覧に、送る情報（公開の依存関係の情報だけ、またはランナーの通信の記録）を加える。

### CI を止める既存の検査の見直し（2026-12-21）

同日の指示で、CI の失敗の履歴（直近 100 回）を調べた。今回の対策（悪性パッケージの照合、待機期間の検査、トークンを残さない試験）による失敗はなかった。以前からある検査では次の 2 つが目立った。

- **pip-audit：** 2026-11-14 から 12-16 に 5 回 CI を止め、うち 2 回は `main` だった。どれも `uv.lock` を変えていない変更で、`main` の版に新しい勧告が出たためだった。PR では依存を変えたものだけを失敗にし、ほかは警告にした。`main` では今どおり失敗し、自動の配布を止める（`scripts/dependency_audit_gate.py`、[CI の構成](../../ci.md)）。
- **秘密情報の走査（gitleaks の `generic-api-key`）：** 11-13 から 11-26 に 12 回止めた。原因はフォントの目録に書いたファイルの SHA-256 で、11-30 に目録の形式を変えて（genellect/cytellect#308）から、失敗は起きていない。確認済みの例外 35 件は、Git の履歴にある古い目録のためのもので、いまは増えない。変えない。

## 5. 検出したときの最小の動き

2026-12-21 に[対応の手順書](../../supply-chain-incident.md)を書いた。以下は、その要点として PR 1 で決めたもの。

- PR で `MAL-` を検出したら、CI を失敗させる。その PR はマージしない。原因の依存を外すか、版を戻す。
- `main` や週次の実行で検出したら、オーナーに知らせ、EXE 版の自動の配布を止める（[SECURITY.md §6.4](../../../SECURITY.md#64-停止と失効の手段)の「EXE 版の自動の配布」）。影響した版の特定、研究者への通知、修正版の配布は手順書で定める。
- 記録が誤報として取り下げられた場合は、取り下げを確かめてから、止めたものを戻す。

## 6. オーナーに判断を求める点

1. **待機期間の日数。** 2026-12-20 の指示で、3 日とセキュリティ修正の除外にした。
2. **必須チェックにするか。** `MAL-` の照合を `main` へのマージの必須チェックにするか。
3. **OSV の照合の方式。** PR 1 は、何も送らないオフラインのデータベースで実装した（実行ごとに約 250 MB を取得し、約 9 秒）。オンラインの API に変えると取得は要らなくなるが、公開のロックファイルにあるパッケージの名前と版を `api.osv.dev` に送ることになる。変えるかどうか。
4. **Socket と Harden-Runner を採るか。**

## 7. 実装の PR で更新する文書

- [SECURITY.md](../../../SECURITY.md) と [SECURITY.en.md](../../../SECURITY.en.md)：§3.5 の「依存パッケージ、同梱物、検出モデルの差し替え」と「既知の脆弱性の悪用」、§6.2 の検知
- [CONTRIBUTING](../../../CONTRIBUTING.md)：緊急の例外の手順と、`dev.py audit` の内容
- [開発の原則](../../development-principles.md)の「モデル・依存関係・外部サービス」：待機期間とセキュリティ修正の除外
- [AGENTS.md](../../../AGENTS.md)：AI エージェントが待機期間の除外を勝手に足さないこと
- [docs/README.md](../../README.md)：この計画の状態

## 8. 出典

- OSV と OpenSSF Malicious Packages：[Detecting Malicious Packages using the OSV API](https://openssf.org/?p=11003)、[ossf/malicious-packages](https://github.com/ossf/malicious-packages)、[How we took malware advisories beyond npm](https://github.blog/security/supply-chain-security/how-we-took-malware-advisories-beyond-npm/)、[OSV Withdraws 157 Malware Reports](https://socket.dev/blog/osv-withdraws-157-malware-reports)
- 待機期間：[pnpm 10.16](https://pnpm.io/blog/releases/10.16)、[Renovate: minimum release age](https://docs.renovatebot.com/key-concepts/minimum-release-age/)、[Package managers need to cool down](https://nesbitt.io/2026/03/04/package-managers-need-to-cool-down.html)、[Dependabot version updates introduce default package cooldown](https://github.blog/changelog/2026-07-14-dependabot-version-updates-introduce-default-package-cooldown/)、[Datadog Security Labs: Dependency cooldowns](https://securitylabs.datadoghq.com/articles/dependency-cooldowns/)
- 待機期間への批判：[Sonatype: Software Dependency Cooldowns Are a Symptom, Not a Strategy](https://www.sonatype.com/blog/software-dependency-cooldowns-are-a-symptom-not-a-strategy)、[Dependency cooldowns turn you into a free-rider](https://calpaterson.com/deps.html)
- Socket：[FAQ](https://docs.socket.dev/docs/faq)、[Free Business Plan Upgrades for Open Source Maintainers](https://socket.dev/blog/free-business-plan-upgrades-for-open-source)
- zizmor：[Audit rules](https://docs.zizmor.sh/audits/)
