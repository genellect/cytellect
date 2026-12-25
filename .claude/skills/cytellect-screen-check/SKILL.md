---
name: cytellect-screen-check
description: Cytellect の画面（解析ワークスペース、公開デモ /demo、LP）を変えたあと、実際に動かして撮影し、design:design-critique と design:accessibility-review のレビューを受ける。画面を実装・修正したとき、または「画面を確認して」「スクリーンショットを撮って」と頼まれたときに使う。
---

# 画面の確認

変えた画面を実際に動かし、評価はデザインとアクセシビリティの専用スキルに任せる。

## 1. 起動する

| 画面 | 起動 |
|---|---|
| LP、公開デモ | `NEXT_PUBLIC_API_ORIGIN` を設定していないシェルで `pnpm build`、続けて `pnpm --filter @cytellect/web start` |
| ワークスペース | `python3 scripts/dev.py doctor`、続けて `python3 scripts/dev.py serve`。表示された招待コードで `http://localhost:3000/workspace` に入る（`127.0.0.1` では入れない）。画像は `python3 scripts/dev.py public-inputs bbbc013` で取得する。ほかの公開画像は `CONTRIBUTING.md` の表にある |

- 2 つの起動はビルドが違う。切り替えるときはビルドし直す。
- `doctor --live` は GPU の費用が出るため、許可なく実行しない。

## 2. 動かして撮る

変えた操作を、始めから結果が出るまで通す。関係のない画面は回らない。

- 幅 1440 と 390 で、変更前と変更後を撮る。保存先は scratchpad。
- ブラウザのコンソールのエラーと、失敗した通信を拾う。
- PR に貼るのは、公開画像の画面だけ。

文言だけの変更は、ここまででよい。

## 3. レビューを受ける

撮った画面と動いている画面を渡して、2 つとも実行する。

- `design:design-critique`：使うのは画像解析に詳しくない Wet 研究者、段階は公開の直前、と伝える。
- `design:accessibility-review`：コントラスト、キーボード操作、押せる範囲、200% の拡大は、画像から推測せず、動いている画面で測る。

原画像・ファイル名・測定値を隠す提案と、注意書きを足す提案は採らない。研究者が自分のデータを見て判断できることを優先する。

## 4. 直す

指摘は[マージの条件](../../../docs/team-development.md#4-レビュー)に従って直し、直した画面を撮り直す。結果は PR の「レビュー」に書く。これは研究者による評価の代わりにはならない。
