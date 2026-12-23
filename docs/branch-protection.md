# `main` の取り込み必須を外す手順

`main` のブランチ保護で「マージの前に最新の `main` を取り込むこと」を必須にしている設定を外す。リポジトリの管理者（オーナー）が行う。所要は数分で、公開サイトや Windows 版には影響しない。

外す理由は [CI の構成](ci.md)にある。1 件マージするたびに、残りの PR すべてで取り込みと CI のやり直しが必要になり、並行して進めるほどマージが詰まるため。

| 設定 | 変更後 |
|---|---|
| Require status checks to pass before merging（必須 CI） | オンのまま |
| 必須チェックの一覧 | 変えない |
| **Require branches to be up to date before merging** | **オフ** |
| ルールセット（マージできるのはオーナーだけ） | 変えない |

方法は 2 つあり、結果は同じ。どちらか一方だけを行う。

## 方法 1：画面で変更する

1. [Settings → Branches](https://github.com/genellect/cytellect/settings/branches) を開く。
2. Branch protection rules にある `main` の **Edit** を押す。
3. **Require status checks to pass before merging** がオンであることを確かめる。必須チェックの一覧を控える。
4. その下の **Require branches to be up to date before merging** のチェックを外す。
5. ページの下の **Save changes** を押す。
6. もう一度 **Edit** で開き、4 のチェックが外れ、必須チェックの一覧が 3 と同じであることを確かめる。

## 方法 2：コマンドで変更する

管理者のアカウントでログインした `gh` を使い、自分の PC で実行する。Claude Code のクラウドセッションには、この設定を読み書きする権限がない。

1. いまの設定を表示し、`strict` の値と必須チェックの一覧を控える。`strict` が、取り込みを必須にする設定にあたる。

   ```bash
   gh api repos/genellect/cytellect/branches/main/protection/required_status_checks --jq '{strict, checks: [.checks[] | {context, app_id}]}'
   ```

   `strict` がすでに `false` なら、変更は要らない。

2. `strict` だけを `false` にする。必須チェックの一覧は、いまの値を読んでそのまま送り直す（`strict` だけを送ったときに一覧が残るかどうかは、GitHub の文書に書かれていないため）。

   ```bash
   gh api repos/genellect/cytellect/branches/main/protection/required_status_checks --jq '{strict: false, checks: [.checks[] | {context, app_id}]}' | gh api -X PATCH repos/genellect/cytellect/branches/main/protection/required_status_checks --input -
   ```

3. 1 のコマンドをもう一度実行し、`strict` が `false` で、必須チェックの一覧が 1 と同じであることを確かめる。

## 動作を確かめる

`main` より遅れていて、競合のない PR を 1 つ選び、番号を入れて実行する。

```bash
gh api repos/genellect/cytellect/pulls/<番号> --jq .mergeable_state
```

`behind` でなければ、設定が効いている。`blocked` は、ルールセットでマージをオーナーに限っているためで、問題ではない。`unknown` は GitHub が計算中なので、少し待って実行し直す。PR の画面では、「This branch is out-of-date with the base branch」を理由にマージが止まらなくなる。

以後のマージの手順は[チーム開発ルール](team-development.md)の「開発の流れ」に従う。

## 元に戻す

方法 1 の 4 でチェックを付け直すか、方法 2 の 2 で `strict: false` を `strict: true` に変えて実行する。戻すと、遅れている PR は、取り込みと CI のやり直しが済むまでマージできなくなる。

## 参考

- [Managing a branch protection rule](https://docs.github.com/en/repositories/configuring-branches-and-merges-in-your-repository/managing-protected-branches/managing-a-branch-protection-rule)（GitHub の公式文書）
- [REST API：Update status check protection](https://docs.github.com/en/rest/branches/branch-protection#update-status-check-protection)（GitHub の公式文書）
