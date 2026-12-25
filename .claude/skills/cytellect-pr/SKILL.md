---
name: cytellect-pr
description: Cytellect の PR を作る・更新する・マージする手順。検証とレビューを済ませ、マージの条件を満たした PR にする。作業の区切りで PR を作るとき、または「PR を作って」「マージして」と頼まれたときに使う。
---

# PR

1. **競合**：`git fetch origin main` のあと `git merge-tree --write-tree HEAD origin/main` で確かめ、競合したときだけ `main` を取り込む。
2. **検証**：`cytellect-verify`。画面を変えたら `cytellect-screen-check` も行う。
3. **レビュー**：`/code-review high`。`CLAUDE.md` の表に当てはまれば `/security-review` も行う。[マージの条件](../../../docs/team-development.md#4-レビュー)を満たすまで、直して見直す。
4. **差分**：`git diff --stat origin/main...HEAD` を見て、認証情報、研究データ、無関係な変更がなく、関係する文書を更新したことを確かめる。
5. **PR**：[テンプレート](../../../.github/pull_request_template.md)で書く。すでに PR があれば、説明を更新する。

マージは、オーナーがその PR について指示したときだけ行う。直前に、PR の head で必須 CI とマージの条件を確かめる。満たしていなければマージせず、足りないものを報告する。
