---
name: cytellect-verify
description: Cytellect でコード・設定・依存パッケージ・文書を変えたあと、変更に関係する検証だけを手元で実行する。実装を終えたとき、または「テストして」「検証して」と頼まれたときに使う。
---

# 変更に対応する検証

```bash
git fetch origin main
python3 scripts/dev.py check --related
```

`origin/main` との差分から、関係する lint・型・試験・契約・文書の検査を選んで実行する。全体の試験は PR の CI が行う。手元で全体を実行する（`python3 scripts/dev.py check --changed`）のは、CI の失敗を再現するときと、頼まれたときだけ。

変更によって足すもの：

| 変更 | 足すもの |
|---|---|
| API | `python3 scripts/dev.py contracts`。生成したファイルを同じコミットに入れる |
| 依存パッケージ・lockfile | `python3 scripts/dev.py audit` |
| 解析エンジン | `python3 scripts/dev.py check --fiji` |
| 画面 | `cytellect-screen-check` |

## 失敗したとき

原因を出力・ソース・再現で特定して直す。試験を消す・飛ばす、期待値を書き換える、閾値を緩める、評価データに合わせて調整する、のどれもしない。期待値のほうが誤っていると判断したら、根拠を示して依頼者に確認する。

## 報告

通ったら、コマンドとコミットを 1 行で書く。詳しく書くのは、失敗したものと、必要なのに実行できなかったものだけ。それぞれに原因か理由を付ける。
