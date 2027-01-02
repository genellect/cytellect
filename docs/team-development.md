# チーム開発ルール / Team development rules

[日本語](#日本語) · [English](#english)

## 日本語

Cytellect の開発に参加するメンバーのためのルール。開発の進め方、Git の運用、研究データの扱いを定める。人も AI エージェントも守る原則は[開発の原則](development-principles.md)、開発環境の構築と起動は [CONTRIBUTING](../CONTRIBUTING.md) にある。AI エージェント向けの指示は [AGENTS.md](../AGENTS.md) にあり、この文書と同じ内容を前提にする。

### 1. 役割

| 役割 | 担当 | 責任 |
|---|---|---|
| プロダクトオーナー | `@genellect` | 優先順位、`main` へのマージ、本番公開と配布、外部サービスと費用の判断 |
| 開発メンバー | リポジトリの Collaborator | 担当タスクの実装、PR の作成、他のメンバーの PR のレビュー |
| AI エージェント | Claude Code、Codex など | 依頼者の指示による実装と検証。成果物の責任は依頼者が持つ |

### 2. 開発の流れ

1. **タスクを決める。** 目的と完了条件を Issue またはタスクの依頼に書く。
2. **ブランチを作る。** 最新の `origin/main` から作る。名前は `<種類>/<内容>` とする（例: `fix/nucleolus-boundary`）。種類は `feat`、`fix`、`docs`、`test`、`chore`、`ci` のいずれかで、内容は英小文字とハイフンで短く書く。日付や非公開の研究対象は名前に入れない。`release/`、`feature/`、`review/` と、種類のない名前は使わない。エージェントのツールがブランチ名を自動で決める場合に限り、その接頭辞（`claude/`、`codex/`）のままでよい。
3. **変更する。** 1 つの PR では 1 つの目的だけを扱う。仕様・テスト・文書は、コードと同じ PR で更新する。
4. **PR を出す。** [PR テンプレート](../.github/pull_request_template.md)のすべての項目を書く。作業途中の共有には Draft PR を使う。
5. **CI とレビューを通す。** 必須 CI がすべて成功し、必要なレビューを得て、[マージの条件](#4-レビュー)を満たすまでマージしない。PR の CI は、変更したファイルに関係する Linux の検査だけを実行する。Windows の試験と、Fiji・Cellpose の画像の統合試験は `main` への取り込み後に実行し、Windows 版の配布は、配布するコミットでこれらすべての成功を確認してから行う（[CI の構成](ci.md)）。`main` で失敗した場合は、次の配布より前に修正するか取り消す。
6. **マージする。** オーナーが squash merge で `main` に取り込む。PR のタイトルがそのままコミットの件名になるため、変更の内容が分かるタイトルにする。`main` はルールセットで更新を制限しており、PR をマージできるのはバイパス権限を持つオーナーだけ。マージの前に、PR の head で必須 CI がすべて成功したことを確かめる。`main` を取り込むのは、競合したときだけにする（[CI の構成](ci.md)）。オーナーは CI の完了を待たずにエージェントへマージを指示でき、エージェントは CI が成功し、[マージの条件](#4-レビュー)を満たした時点でマージする。満たさなければマージせずに報告する（2026-12-23、オーナーの判断）。オーナーはマージ画面でルールのバイパスを選ぶか、`gh pr merge <番号> --squash --admin --match-head-commit <確かめた SHA>` を実行する。GraphQL を使えない Claude Code のクラウドセッションでは、同じ操作を REST で行う：`gh api -X PUT repos/genellect/cytellect/pulls/<番号>/merge -f merge_method=squash -f sha=<確かめた SHA>`。CI の結果は `gh api repos/genellect/cytellect/commits/<SHA>/check-runs` で確かめる。バイパスは必須 CI の条件も飛ばすため、成功を確かめずに実行しない。

### 3. Git の運用

- `main` への直接 push、force push、ブランチ保護の変更をしない。
- 新しいブランチは、`git fetch origin main` のあと最新の `origin/main` から作る。作業中と PR を出したあとに `main` を取り込むのは、競合したときだけにする。取り込み後は、影響する検証をやり直す。
- 他のメンバーのブランチには、本人の了承なく push しない。
- 並行作業では、タスクごとに `git worktree` または別の checkout を使う。他の人やエージェントが使用中の checkout は編集しない。
- マージ済みのブランチは削除する。オーナーはリポジトリ設定の **Automatically delete head branches** を有効にしておき、マージと同時に削除されるようにする。
- マージせずに閉じた PR のブランチも削除する。コミットは PR に残り、PR の画面からブランチを復元できる。残したい案は Issue に記録する。
- PR のないブランチは残さない。作業を共有するときは Draft PR を出す。
- 配布した版はタグと GitHub Releases で示し、版ごとのブランチは作らない。タグとリリースは配布の workflow が `main` のコミットに作る（[配布する](release-signing.md#4-配布する)）。

### 4. レビュー

- オーナー以外が作成した PR には、作成者とは別のメンバー 1 名以上の承認が要る。
- オーナー自身の PR は、人によるレビューを省略できる。PR、必須 CI、次のマージの条件は省略できない。
- エージェントが作成した変更は、作業を依頼した人の変更として扱う。オーナーのアカウントで動くエージェントが他のメンバーの依頼で作成した変更にも、レビューが要る。
- レビューで最も重視するのは次の 2 点である。
  1. 変更が目的に合い、合理的で、無関係な修正を含まないか
  2. 本番への影響（公開サイト、Windows 版、Docker 版、AI サービス）と、画素値・マスク・測定値・統計・図への影響が検証されているか
- 課題、設計、PR は、いつもユーザー起点の UX と、保守性の高い SaaS インフラの 2 つから見る（2027-01-01、オーナーの指示。[レビューの 2 つの観点](development-principles.md#レビューの-2-つの観点)）。
- あわせて次の点を確認する。
  - 原因が証拠で特定され、個別の対症ではなく一般則や構造で対処しているか（[問題への対処](development-principles.md#問題への対処)）
  - 非公開データや認証情報が含まれていないか
  - 検証の結果が事実どおりに書かれ、未実施の項目が明示されているか

**マージの条件。** 人によるレビューとは別に、AI によるレビューを行い、結果を PR の「レビュー」に書く（2026-12-25、オーナーの判断）。

| 変更 | レビュー（Claude Code のスキル） | マージを止める指摘 |
|---|---|---|
| 文書と文言だけの PR を除く、すべての PR | コード（`/code-review high`） | important |
| 認証・認可、アップロードの受け入れ、更新の署名、workflow の権限とシークレット | セキュリティ（`/security-review`） | High |
| 画面（文言だけの変更を除く） | デザイン（`design:design-critique`） | Critical |
| 画面（文言だけの変更を除く） | アクセシビリティ（`design:accessibility-review`） | Critical |

- マージを止めるのは、その変更が生んだ指摘だけ。前からある問題は「残る課題」に書く。
- 止める指摘が残る PR はマージしない。例外は、オーナーがその指摘を認めたときだけ。
- セキュリティの Medium とアクセシビリティの Major は、直すか、残す理由を PR に 1 行で書く。それより軽い指摘への対応は任意。
- 誤りの指摘は、再現かコードで示せれば数えない。
- 止める指摘を直したとき、または指摘が 5 件以上あったときは、直した差分だけを見直す。見直しは 2 回までで、まだ止める指摘が出るならオーナーに報告する。
- 同じスキルを使えないツールでは、同じ観点と重さで見る。

### 5. AI エージェントの利用

- エージェントへの依頼は、目的、対象範囲、完了条件を明確にする。
- 並行して動かすエージェントには、別々のブランチと worktree を割り当て、同じファイルを編集させない。
- エージェントの成果物は、依頼者が内容を確認してからレビューに出す。
- エージェントが作成したコミットには、ツールが付ける `Co-Authored-By` 行を残す。
- エージェントにマージをさせるのは、オーナーがその PR について明示的に指示した場合に限る。マージの許可は、マージした内容の本番デプロイと本番配布の許可を兼ねる（[7](#7-本番公開と配布)）。
- 作業の引き継ぎは、PR の説明と [roadmap](roadmap.md) に記録する。セッションごとの引き継ぎ文書は新たに作らない。

### 6. 研究データの扱い

研究データは、次の区分で管理する。

| 区分 | 例 | 保存場所 | Git・CI・開発用 AI |
|---|---|---|---|
| 非公開データ | 研究室の未発表画像、正解の輪郭、測定表、論文草稿、ファイル名とパス、参加者情報 | 研究室が管理するストレージ（checkout の外）。その研究室が使う Web アプリ（[実装計画](drafts/cloud-migration/plan.md)）にも置く。いつ、何を置くかは、その研究室が決める | 使用不可（開発用 AI は下の隔離ローカル環境の例外だけ） |
| 公開データ | 出典とライセンスを確認した公開画像。種類を幅広く集める | 出典、染色情報、再配布条件、ハッシュを記録した一覧と fixture | 使用可（リポジトリに置くのは再配布できるものだけ） |
| 合成データ | 計算の照合に使う最小の数値・ラベルの配列（細胞を模した画像は除く） | リポジトリ | [開発の原則](development-principles.md#研究データと検証)の条件を満たす場合に限り使用可 |
| 認証情報 | API キー、トークン、招待リンク | 各サービスの secret 管理 | 値はどこにも書かない。開発用 AI は、値を見ない形で使える（下の「鍵を使う」） |

- 非公開データは、コード、ログ、Issue、PR、スクリーンショット、CI、開発用 AI（チャットへの貼り付けを含む）に含めない。開発用 AI の例外は、次の隔離ローカル環境だけ。
- **隔離ローカル環境の例外。** オーナーが指定した隔離ローカル領域で、オーナーが指定した開発用 AI とそのモデル提供元に限り、指定した目的のために非公開データを扱ってよい（2026-11-09、オーナーの判断）。領域・AI と送信先・目的と条件は[ローカル研究データの利用](drafts/research-measurements/local-data.md#隔離ローカル環境での-ai-の利用)に従い、その外（クラウド開発、Git、PR、CI、公開デモ、ほかの AI）には適用しない。
- **鍵を使う。** 開発用 AI は、[オーナーの環境](../CONTRIBUTING.md#オーナーの環境)で、作業に要る鍵を使ってよい。守るのは、鍵を安全に管理することで、AI に使わせないことではない（2026-12-29、オーナーの判断）。
  - 値が AI の作業環境に入らない形を選ぶ：通信の途中で付ける（ネットワークシークレット）、接続先が持つ（コネクタ）、GitHub Actions の環境が持ち、AI は起動して結果を読む。開発環境ごとに発行し、個別に失効できる端末トークンと接続キーは、環境変数でもよい（[外部サービス](../CONTRIBUTING.md#外部サービス)）。
  - 鍵の範囲は、用途に要る分だけにする。読むだけなら、読み取りの権限だけにする。
  - 読み取りは自由に行う。配置、削除、費用が出る操作は、§7 に従う。
- **テスト環境の中を読む。** Web アプリのテスト環境に公開画像だけを置いている間、開発用 AI は、その保管先、DB、記録、画面を読み、不具合の調査と確認に使ってよい（2026-12-29、オーナーの判断）。読んだメールアドレス、鍵の値、番号は、Git、Issue、PR、CI に写さない。研究室が未公開の画像を置く時は、それを非公開データとして扱う。置くことに条件は付けず、AI が読める所とどう分けるかを、その時にオーナーが決める。
- **テスト環境に入る。** 開発用 AI は、ログインした後の画面を、確認用の利用者で確かめる（2026-12-31、オーナーの判断）。人のセッションは使わない。入れるのは研究室「確認用 A」だけで、その中で公開画像の解析を作り、消してよい。画像の取り込みと解析は計算の費用が出るので、見積もりを示して、その都度の許可を得る。用意と止め方は[手順書](drafts/cloud-migration/runbooks.md)の `check-person` にある。
- プロダクトの解析支援（解析提案と考察）は、利用者の同意のもとで、[定められた研究データ](../SECURITY.md#51-pc-の外部へ送信する情報)（目的、チャネル名、視野の名前と記録、視野を追加したときに選んだフォルダーの名前と、その中のフォルダー名・ファイル名、実験回と群の名前、代表的な視野の縮小画像、保存した結果）を LLM に示す。この機能は、開発で非公開データを扱ってよい根拠にはならない。
- **幅広く集める。** 設計・試験・評価・学習には、対象、染色、撮り方、ファイルの形、写りの違う画像を幅広く使い、都合のよい画像を選ばない。結果は種類ごとに、失敗も数えて示す（2026-12-25、オーナーの判断。[開発の原則](development-principles.md#研究データと検証)）。
- **評価データを分ける。** 検出精度の評価には、学習と条件調整に使わない実験回の画像を使う。分割は実験回の単位で行い、どの画像をどちらに使ったかを記録する。評価データを見て閾値やモデルを調整しない。
- **学習済みモデルを管理する。** 独自に追加学習した重みは公開しない（2026-12-20、オーナーの判断）。非公開データで学習した重みを公開・配布する場合は、オーナーとデータ提供元の承認を得る。学習データ、重み、推論条件は組にして版を管理する。
- **共同研究先のデータ。** 提供元との取り決め（利用目的、保存場所、保存期間）の範囲内で使う。
- **結果の公開。** 非公開データによる検証結果は、オーナーが承認した匿名化済みの集計だけを公開する。
- **誤って含めた場合。** 非公開データや認証情報をコミット・送信した場合は、すぐにオーナーへ連絡する。追加のコミットで削除しても履歴には残るため、単独で履歴を書き換えずに対応を相談する。認証情報は直ちに無効化して再発行する。

### 7. 本番公開と配布

- **`main` へのマージの許可は、マージした内容のすべての本番デプロイと本番配布の許可を兼ねる**（2026-11-27、オーナーの判断）。対象は、公開サイト（Vercel）、公開デモの作り直し、AI の中継 Worker、Cellpose の GPU サーバー（Modal）とそのイメージ、Docker 版、Windows 版の EXE と Microsoft Store への提出、Web アプリのテスト環境と本番環境（[実装計画](drafts/cloud-migration/plan.md)に従って作った後から）。マージのあとに、デプロイや配布ごとの承認を求めない。EXE の自動配布（[#261](https://github.com/genellect/cytellect/issues/261)、[#263](https://github.com/genellect/cytellect/pull/263)）で仕組みにした方針を、すべての経路に当てはめる。
- **自動の経路は、マージからそのまま進む。** Vercel は本番サイトをデプロイする。EXE の[自動配布](release-signing.md#exe-の自動配布)と [Microsoft Store への提出](windows-msix.md#main-から提出する)は、`main` で CI に成功した最も新しいコミットだけを対象にし、CI に失敗したコミットは配布しない。Web アプリのテスト環境も、作った後は自動で反映する。承認に代わる安全策は、マージの前のレビューと必須 CI、`main` での CI と配布試験にある。
- **手で行う手順が残る経路も、`main` にマージした版については承認済み。** 中継 Worker、Modal、公開デモの作り直し、Web アプリの本番環境などは、各文書の手順と検証に従って行い、前後の版を記録する。EXE の[手動配布](release-signing.md#手動配布)は、版や対象のコミットを指定してオーナー自身が起動する経路で、起動したオーナーが `release` 環境で確かめる。マージした版の配布は自動配布が行うので、これはマージの後に求める承認ではない。
- **次は、マージの許可に含まれない。** オーナーが対象を指示する：`main` へのマージそのもの、`main` にマージしていない内容（PR の head など）の本番へのデプロイ・配布、ロールバック、有料サービスの利用（有料 API での評価など）、有料サービスの契約、外部サービスの追加、費用が発生する設定。
- **費用が出る操作は、対象と見積もりを示して許可を得る**（2026-12-19、オーナーの判断）。モデルの API の呼び出し、GPU の起動、上限や予算の変更、契約プランの変更の前に、どのサービスに、何を単位に課金され、何回・いくらの見積もりで、どの上限・予算の内に収まるかを示す。許可は対象ごとに得る。モデルの呼び出しの許可に、上限・予算の変更や契約プランの変更は含まれない。`main` にマージした版のデプロイに伴う受入（GPU サーバーのデプロイ後の確認など）は、マージの許可に含まれる。各サービスの費用と上限、当面の枠は[費用と上限の一覧](hosting-costs.ja.md)にある。
- Windows 版の配布には、配布物の導入後の受入確認を要する。

### 8. このルールの変更

変更は PR で提案し、オーナーの承認を得る。日本語と英語は同じ PR で更新し、[AGENTS.md](../AGENTS.md) と内容を一致させる。

文書間の矛盾を見つけた場合は、いずれかの誤りとして扱い、自分の判断で直さない。コード・設定・記録と事実を照合したうえで、ただちにオーナーに確認する。

## English

These rules apply to everyone contributing to Cytellect. They define how we work, how we use Git and how we handle research data. The principles that people and AI agents follow are in [Development principles](development-principles.md) (Japanese), and setting up a development environment is covered in [CONTRIBUTING](../CONTRIBUTING.md) (Japanese). Instructions for AI agents are in [AGENTS.md](../AGENTS.md) and are consistent with this document.

### 1. Roles

| Role | Who | Responsibilities |
|---|---|---|
| Product owner | `@genellect` | Priorities, merges into `main`, production release and distribution, external services and spending |
| Developer | Repository collaborators | Implementing assigned tasks, opening PRs, reviewing other members' PRs |
| AI agent | Claude Code, Codex and similar tools | Implementation and validation on a requester's instruction; the requester is accountable for the output |

### 2. Workflow

1. **Define the task.** State the purpose and completion criteria in an issue or task request.
2. **Create a branch** from the latest `origin/main`, named `<type>/<summary>` (for example `fix/nucleolus-boundary`). The type is one of `feat`, `fix`, `docs`, `test`, `chore` or `ci`, and the summary is short, in lowercase English words joined by hyphens. Do not put dates or unpublished research targets in the name. Do not use `release/`, `feature/`, `review/` or names without a type. Only when an agent tool chooses the branch name itself may its prefix (`claude/`, `codex/`) remain.
3. **Make the change.** Keep each PR to one purpose. Update specifications, tests and documentation in the same PR as the code.
4. **Open a PR** and fill in every section of the [PR template](../.github/pull_request_template.md) (Japanese). Use a draft PR to share work in progress.
5. **Pass CI and review.** Do not merge until all required checks pass, the required review is complete and the [merge conditions](#4-review) are met. Pull-request CI runs only the Linux checks the changed files can affect. The Windows jobs and the Fiji and Cellpose-image integration jobs run after merge on `main`, and a Windows release proceeds only when all of them have passed on the commit it releases ([CI design](ci.md)). A failure on `main` is fixed or reverted before the next release.
6. **Merge.** The owner squash-merges into `main`. The PR title becomes the commit subject, so make it describe the change. A ruleset restricts updates to `main`, so only the owner, who holds bypass permission, can merge PRs. Before merging, confirm that every required check passed on the PR head. Integrate `main` only to resolve a conflict ([CI design](ci.md)). The owner may tell an agent to merge before CI has finished: the agent merges once CI passes and the [merge conditions](#4-review) are met, and otherwise reports without merging (owner's decision, 2026-12-23). To merge, the owner selects the rule bypass on the merge screen or runs `gh pr merge <number> --squash --admin --match-head-commit <verified SHA>`. Claude Code cloud sessions cannot use GraphQL, so they do the same through REST: `gh api -X PUT repos/genellect/cytellect/pulls/<number>/merge -f merge_method=squash -f sha=<verified SHA>`, after checking `gh api repos/genellect/cytellect/commits/<SHA>/check-runs`. The bypass also skips the required-check condition, so never use it before confirming success.

### 3. Git

- Do not push directly to `main`, force-push, or change branch protection.
- Run `git fetch origin main` and create a new branch from the latest `origin/main`. While working and after opening a PR, integrate `main` only to resolve a conflict. Rerun affected checks after integrating.
- Do not push to another member's branch without their agreement.
- For parallel work, use a separate `git worktree` or checkout per task. Do not edit a checkout that another person or agent is using.
- Delete branches after they are merged. The owner keeps the repository setting **Automatically delete head branches** enabled so that merging deletes the branch.
- Also delete the branch of a PR closed without merging. Its commits stay with the PR, and the branch can be restored from the PR page. Record any idea worth keeping in an issue.
- Do not keep branches without a PR. Open a draft PR to share work in progress.
- Mark released versions with tags and GitHub Releases, not per-version branches. The release workflow creates the tag and release on a `main` commit ([Release](release-signing.md#4-配布する)).

### 4. Review

- PRs authored by anyone other than the owner require approval from at least one member other than the author.
- The owner's own PRs may omit human review. They still require a PR, all required checks and the merge conditions below.
- A change made by an agent belongs to the person who requested it. An agent running under the owner's account on another member's behalf still requires review.
- Review focuses first on two points:
  1. the change matches its purpose, is reasonable and contains no unrelated edits;
  2. its effects on production (public site, Windows release, Docker release, AI services) and on pixel values, masks, measurements, statistics and figures are tested.
- Problems, designs and PRs are always reviewed from two starting points: a user-first UX and a maintainable SaaS infrastructure (owner's instruction, 2027-01-01; [the two points of view](development-principles.md#レビューの-2-つの観点), Japanese).
- Reviewers also check that:
  - causes are identified from evidence and fixed through general rules or structure rather than case-specific patches ([Development principles](development-principles.md#問題への対処), Japanese);
  - no private data or credentials are included;
  - validation results are reported accurately and unrun checks are stated.

**Merge conditions.** Separately from human review, run the AI reviews below and record the results in the PR's review section (レビュー) (owner's decision, 2026-12-25).

| Change | Review (Claude Code skill) | Findings that block the merge |
|---|---|---|
| Every PR except those that change only documents or wording | Code (`/code-review high`) | important |
| Authentication and authorization, upload acceptance, update signing, workflow permissions and secrets | Security (`/security-review`) | High |
| Screens, except wording-only changes | Design (`design:design-critique`) | Critical |
| Screens, except wording-only changes | Accessibility (`design:accessibility-review`) | Critical |

- Only findings the change itself introduced block the merge. List problems that predate it under remaining issues.
- Do not merge a PR while a blocking finding remains. The only exception is a finding the owner accepts.
- Fix a Medium security finding or a Major accessibility finding, or state in one line of the PR why it stays. Acting on lighter findings is optional.
- A finding shown to be wrong by reproduction or by the code does not count.
- After fixing a blocking finding, or when a review returned five or more findings, review only the fixing diff again. Repeat at most twice; if blocking findings still appear, report to the owner.
- Tools without these skills review from the same viewpoints with the same severities.

### 5. Working with AI agents

- Give agents a clear purpose, scope and completion criteria.
- Assign each concurrent agent its own branch and worktree, and do not let two agents edit the same files.
- The requester reviews an agent's output before requesting review from others.
- Keep the `Co-Authored-By` lines that agent tools add to commits.
- Agents merge only when the owner explicitly instructs them to for that PR. Permission to merge also covers the production deployment and distribution of the merged content ([7](#7-production-release-and-distribution)).
- Record handoffs in the PR description and the [roadmap](roadmap.md). Do not create new per-session handoff documents.

### 6. Research data

Research data falls into these categories.

| Category | Examples | Storage | Git, CI and development AI |
|---|---|---|---|
| Private data | Unpublished lab images, ground-truth contours, measurement tables, manuscript drafts, file names and paths, participant information | Lab-managed storage outside the checkout. Also the web application that the laboratory uses ([implementation plan](drafts/cloud-migration/plan.md), Japanese). When and what to place there is that laboratory's decision | Not permitted (development AI only under the isolated local environment exception below) |
| Public data | Published images with confirmed source and license, collected across many kinds | A catalog and fixtures with recorded source, stain metadata, redistribution terms and hashes | Permitted (only redistributable assets in the repository) |
| Synthetic data | Minimal numeric or label arrays for checking calculations (not images imitating cells) | Repository | Permitted only under the conditions in [Development principles](development-principles.md#研究データと検証) |
| Credentials | API keys, tokens, invitation links | Each service's secret store | The value is written nowhere. Development AI may use a key without seeing its value ("Using keys" below) |

- Keep private data out of code, logs, issues, PRs, screenshots, CI and development AI, including pasting into chat. The only exception for development AI is the isolated local environment below.
- **Isolated local environment exception.** Only in an isolated local area the owner designates, and only the development AI the owner designates together with its model provider, may handle private data, and only for the designated purposes (owner's decision, 2026-11-09). The area, AI and recipient, purposes and conditions are in [Local research data](drafts/research-measurements/local-data.md#隔離ローカル環境での-ai-の利用); the exception never extends to cloud development, Git, PRs, CI, public demos or other AI.
- **Using keys.** In the [owner's environment](../CONTRIBUTING.md#オーナーの環境), development AI may use the keys its work needs. What matters is that keys are managed safely, not that AI is kept from using them (owner's decision, 2026-12-29).
  - Choose a form in which the value does not enter the AI's working environment: it is added on the way (network secrets), the other side holds it (connectors), or a GitHub Actions environment holds it and the AI starts the run and reads the result. Device tokens and connection keys that are issued per development environment and can be revoked one by one may also be environment variables ([external services](../CONTRIBUTING.md#外部サービス), Japanese).
  - Give a key only the scope its use needs, and only read permission where reading is enough.
  - Reading needs no permission. Deployments, deletions and operations that incur cost follow section 7.
- **Reading the staging environment.** While the staging environment of the web application holds only public images, development AI may read its storage, database, logs and screens to investigate and verify (owner's decision, 2026-12-29). E-mail addresses, key values and identifiers read there are not copied into Git, issues, PRs or CI. Unpublished images that a laboratory places there are private data. Placing them is subject to no condition; how they are kept apart from what AI can read is the owner's decision at that time.
- The product's analysis assistance (proposals and discussions) shows the LLM the [defined research data](../SECURITY.en.md#51-information-transmitted-from-the-pc) (the goal, channel labels, field names and records, the name of the folder chosen when files were added and the folder and file names inside it, run and group names, display-scaled previews of a representative field, saved results) with the user's consent. It does not permit handling private data during development.
- **Collect widely.** Design, tests, evaluation and training use images that differ in subject, stain, imaging, file format and quality, and never a convenient selection. Report the results by kind, failures included (owner's decision, 2026-12-25; [Development principles](development-principles.md#研究データと検証)).
- **Separate evaluation data.** Evaluate detection accuracy on images from experimental runs that were not used for training or parameter tuning. Split by experimental run and record which images were used for which purpose. Do not tune thresholds or models against evaluation data.
- **Manage trained models.** Cytellect does not publish its own fine-tuned weights (owner decision, 2026-12-20). Publishing or distributing weights trained on private data requires approval from the owner and the data provider. Version training data, weights and inference settings together.
- **Collaborator data.** Use data from partner labs only within the agreed purpose, storage location and retention period.
- **Publishing results.** Publish results from private-data validation only as anonymized aggregates approved by the owner.
- **Accidental exposure.** If private data or credentials are committed or sent, notify the owner immediately. A follow-up commit does not remove them from history, so agree on the remedy instead of rewriting history alone. Revoke and reissue exposed credentials at once.

### 7. Production release and distribution

- **Permission to merge into `main` is also permission for every production deployment and distribution of the merged content** (owner's decision, 2026-11-27). This covers the public site (Vercel), rebuilding the public demo, the AI relay Worker, the Cellpose GPU server (Modal) and its image, the Docker version, the Windows EXE, the Microsoft Store submission, and the staging and production environments of the web application once they exist ([implementation plan](drafts/cloud-migration/plan.md), Japanese). No deployment or distribution asks for another approval after the merge. The policy built into automatic EXE distribution ([#261](https://github.com/genellect/cytellect/issues/261), [#263](https://github.com/genellect/cytellect/pull/263)) applies to every route.
- **Automatic routes proceed from the merge.** Vercel deploys the production site. [Automatic EXE distribution](release-signing.md#exe-の自動配布) and the [Microsoft Store submission](windows-msix.md#main-から提出する) take only the newest `main` commit that passed CI, and never a commit that failed CI. The staging environment of the web application is updated automatically as well once it exists. The safeguards that replace an approval are review and required CI before the merge, and CI and distribution tests on `main`.
- **Routes with manual steps are approved as well for the version merged into `main`.** The relay Worker, Modal, rebuilding the public demo and the production environment of the web application follow the procedure and checks of their documents, and record the versions before and after. [Manual EXE distribution](release-signing.md#手動配布) is a route the owner starts with a chosen version or commit, and the owner who started it confirms it in the `release` environment. Automatic distribution already distributes the merged version, so this is not an approval asked for after the merge.
- **Permission to merge does not cover the following.** The owner names the target: the merge into `main` itself, deploying or distributing content that is not merged into `main` (such as a PR head) to production, rollbacks, use of paid services (such as evaluation through a paid API), paid subscriptions, new external services and settings that incur costs.
- **An operation that incurs cost needs permission for its target, with an estimate** (owner's decision, 2026-12-19). Before calling a model API, starting the GPU, or changing a limit, a budget or a subscription plan, state which service is charged, the unit it charges by, the estimated number of calls and amount, and which limit or budget it stays within. Permission is given per target: permission to call a model does not cover changing a limit, a budget or a plan. Acceptance that belongs to deploying the version merged into `main` (such as the check after deploying the GPU server) is covered by the permission to merge. The costs and limits of each service, and the current allowance, are in [costs and limits](hosting-costs.ja.md).
- Windows distribution requires installed-copy acceptance.

### 8. Changing these rules

Propose changes in a PR and obtain the owner's approval. Update the Japanese and English sections in the same PR and keep [AGENTS.md](../AGENTS.md) consistent.

If you find a contradiction between documents, treat one of them as wrong and do not fix it on your own. Check the facts against the code, settings and records, then ask the owner immediately.
