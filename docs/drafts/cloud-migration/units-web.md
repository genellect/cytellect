# クラウド移行：作業の仕様（画面、入口、ログイン、画像の送信）

[実装計画](plan.md)の作業のうち、画面の作り方、入口の Worker、ログインと研究室、画像の送信、一覧、メンバー、使用量、請求の仕様。1 つの節が 1 つの PR になる。進め方の決まりは[計画 §4](plan.md#4-進め方の決まり)、名前・値・形は[契約](contracts.md)、試験の番号は[試験](tests.md)、環境の操作は[手順書](runbooks.md)にある。

行番号は `757d2f60`。ずれていたら、書いてある関数か文で探す。

画面を変える作業は、種類の違う公開の実画像で実際に表示して確かめる（`cytellect-screen-check`、[試験 §1.1](tests.md#11-試す画像の決まり)）。画面の文は、[UI の文言の決まり](../results-and-demo-story/requirements.md#e-ui-の文言uc)に従って決めてある。変える時は、PR に理由を書く。

画面のフォントは、使う文字だけを入れてある。新しい文字が入る作業（W10-2 の「ミ」、W11-2 の「抜」、W26 の「求」と「刷」など）では、`uv run --with brotli==1.2.1 python scripts/build_marketing_media.py --fonts-only` で作り直す（引数はファイルの先頭の説明にある）。足りない文字は `tests/test_web_font_subset.py` が見つける。

### W02 Web サービス用の画面の作り方

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-9 | 小 | なし | 画面の中身は変わらない |

**目的** `apps/web` から、解析、ログイン、アカウントだけの画面を静的なファイルに書き出す。テスト環境と本番環境は、同じファイルを使う。

**いまの動き**
- 作り方は 2 つ。`CYTELLECT_WEB_MODE=local` は静的な書き出し（`apps/web/next.config.ts:4`、`:19-21`）、それ以外はサーバーで動く形。後者は API の住所を作る時に決めるので（`web/lib/api.ts:4`）、環境ごとに作り直しが要る。
- API の住所がない作りは、公開デモになる（`web/lib/api.ts:9` の `PUBLIC_SHOWCASE`）。
- `web/app/` の画面は、どの作り方にも入る。静的な書き出しでは、`notFound()` を呼ぶ画面（`web/app/demo/page.tsx:21`、`web/app/legacy/page.tsx:8`）も `out/` に HTML が残る。

**変えるもの**
- `apps/web/next.config.ts`：3 つ目の作り方 `cloud`。
- `web/lib/api.ts`：`CLOUD_MODE`。
- `web/app/page.tsx` と、`demo`、`download`、`legacy`、`plan`、`privacy`、`product` の `page.tsx`：名前を `page.site.tsx` に変える。中身は変えない。`layout.tsx`、`workspace/page.tsx`、`robots.ts`、`sitemap.ts`、`icon.svg` はそのまま。
- `web/app/page.cloud.tsx`（新規）：`WorkspaceScreen` を出す（W10 が解析の一覧に替える）。
- `apps/web/scripts/build-cloud.mjs`、`build-cloud.test.mjs`（新規）、`apps/web/package.json` の `build:cloud`。
- `web/lib/workspace/api-adapter.ts:155`、`web/components/workspace/review/ConnectedWorkspace.tsx:925`：下の表のとおり。
- `web/lib/site.ts`（`SITE_URL`）、`web/lib/showcase/engine.ts`（デモの計算の部品を、書き出しに入れない）、`web/components/workspace/WorkspaceAccess.tsx`（左上のリンクを `<a>` にする）：1 行ずつ。
- `.github/workflows/ci.yml` の `web`（`:278-281` の後）と `scripts/dev.py:106-109`：`build:cloud` と、その試験。`tests/test_dev_commands.py` が、両方が同じであることを確かめる。
- `tests/test_ci_changes.py:28`、`:76`、`tests/test_related_tests.py:49`：新しいファイル名。`docs/web.md:403-411`：3 つ目の作り方の節。

**仕様**

```ts
// apps/web/next.config.ts
const mode = process.env.CYTELLECT_WEB_MODE, cloud = mode === "cloud", local = mode === "local";
const exported = local || cloud;            // どちらも静的な書き出しで、API は同じ住所の /v1
const showcase = !exported && !api;
output: exported ? "export" : "standalone", trailingSlash: exported,
pageExtensions: [...(cloud ? ["cloud.tsx", "cloud.ts"] : ["site.tsx", "site.ts"]), "tsx", "ts"],
generateBuildId: async () => cloud ? build : null,   // build = CYTELLECT_BUILD_ID、なければ "development"
env: { NEXT_PUBLIC_CYTELLECT_WEB_MODE: exported ? mode : "web", NEXT_PUBLIC_CYTELLECT_BUILD: cloud ? build : "" },
```

`redirects` と `headers` は、`exported` の時は付けない（静的な書き出しでは働かない。応答のヘッダーは W03-2 が付ける）。`web/lib/api.ts` は `CLOUD_MODE = process.env.NEXT_PUBLIC_CYTELLECT_WEB_MODE === "cloud"`、`API = LOCAL_MODE || CLOUD_MODE ? "" : …`、`API_CONFIGURED = LOCAL_MODE || CLOUD_MODE || !!API` にする。

| 値 | `cloud` | その結果 |
|---|---|---|
| `LOCAL_MODE`、`LOOPBACK_API`、`OWN_COMPUTER` | 偽 | `/v1/local/*` を呼ばない。PC のアカウント、更新、接続の表示（`CloudAccountProvider`、`ConnectionNotice`）は出ない |
| `API` / `API_CONFIGURED` | 空 / 真 | 同じ住所の `/v1` を呼ぶ |
| `PUBLIC_SHOWCASE`、`WINDOWS_RELEASE_URL` | 偽、空 | デモと配布の案内は出ない |
| `SITE_URL` | 空 | `robots.txt` はすべての巡回を断る |
| `RUN_POLL_MS` | 1000 | 解析が動いている間だけ、1 秒ごとに状態を読む。ほかの作り方は 500 のまま |
| `comparisonPollDelay` | 変えない | 比較の結果は、始めの 6 秒は 150 ミリ秒ごと、その後は 500 ミリ秒ごとに読む。待ち時間を短くするため。入口の 1 日の回数への影響は W24-1 で数える |
| 左上の `cytellect` のリンク先 | `/` | ほかは `/workspace` のまま |

`build-cloud.mjs` は、`CYTELLECT_WEB_MODE=cloud` で `next build` を動かし（ほかの作り方が環境から読む `NEXT_PUBLIC_*` は、すべて空にする。残った値が、どの環境でも使うファイルに焼き込まれないように）、`out/` を次の一覧だけに減らす：`_next`、`fonts`、`samples`、`workspace`、`404`、`_not-found`、`index.html`、`404.html`、`index.txt`、`__next.*.txt`、`icon.svg`、`robots.txt`、`sitemap.xml`（W09-1 が `login` と `account` を足す）。`public/` から写る `showcase`、`marketing`、`lp-metrics.*` は消す。一覧にも消す側にもない名前があれば `cloud_export_unexpected: <名前>` で止める。25 MiB を超えるファイルがあれば `cloud_export_too_large: <名前>` で止める。最後に `version.json`（`{"commit": "<CYTELLECT_BUILD_ID>"}`）を書く。`CYTELLECT_BUILD_ID` には、API の `CYTELLECT_CODE_REVISION` と同じ 40 桁のコミットを渡す（W16-2 が、API の版と比べる）。検証と本番は、1 回作った同じ `out/` を使う。

**手順**
1. 画面のファイルの名前を変え、`next.config.ts` に `pageExtensions` を足す。`pnpm build` と `pnpm --filter @cytellect/web build:local` の画面の一覧が、変える前と同じことを確かめる。
2. `cloud` の作り方、`CLOUD_MODE`、`page.cloud.tsx` を足す。
3. `build-cloud.mjs` と試験を作り、CI と `dev.py` に足す。
4. 文書を直す。

**試験**
- `apps/web/scripts/build-cloud.test.mjs`：小さな偽の `out/` で、一覧の外を消す、知らない名前で止まる、25 MiB を超えると止まる、`version.json` を書く。
- `web/lib/api.test.ts` に追加：`cloud` では API の住所が空で、`/v1` へ相対の住所で送る。
- 作った後の確認（`build-cloud.mjs` の中）：`out/` に `demo`、`legacy`、`plan`、`product`、`privacy`、`download` がない。
- コマンド：`node --test apps/web/scripts/build-cloud.test.mjs`、`pnpm --filter @cytellect/web build:cloud`、`uv run pytest tests/test_dev_commands.py tests/test_ci_changes.py tests/test_related_tests.py`

**完了の条件** 同じファイルが、住所を作り直さずに検証と本番で動く。PC 版と公開サイトの画面の一覧が変わらない。

**戻し方** RB-5。前のコミットの `out/` を置き直す。

**注意**
- `sitemap.ts` と `robots.ts` の名前は変えない。`sitemap.site.ts`、`robots.site.ts` にすると、公開サイトから `sitemap.xml` と `robots.txt` が消える（作って確かめた）。
- `build:local` は `finalize-local-export.mjs` で Windows のファイル名を直す。`cloud` は Linux で作るので使わない。
- 画面どうしのリンクは、ふつうの `<a>` にする。新しい版が置かれた後も、前の版の部品を探しに行かない。

### W03-1 入口の Worker

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-9 | 中 | W02。つなぐ相手の W05-1 がまだなら、試験の代わりのものにつなぐ | なし。新しいパッケージだけ |

**目的** 画面と `/v1` を 1 つの住所で受け、ログインを確かめてから、東京の API へ渡す。API は、入口からの依頼だけを受ける。

**いまの動き** 入口はない。公開サイトは `next.config.ts:30-60` のヘッダーを付けて別の場所で動き、PC 版は `api/local.py` が画面と `/v1` を同じ住所で配る。

**変えるもの**
- `services/app-worker/`（新規）：`package.json`、`tsconfig.json`、`.gitignore`（`wrangler.toml`、`dist`、`.wrangler`、`.dev.vars`）、`wrangler.toml.example`、`src/index.ts`、`src/route.ts`、`src/google-token.ts`、`src/kept.ts`（メモリーに置く答え）、`src/index.test.ts`。道具は `services/proposal-worker` と同じ版（`typescript`、`vitest`、`wrangler`）で、依存を増やさない。中継サービスの関数の型は、`WebSessions` から型だけを読み込む。名前や答えの形が食い違うと、`check` が失敗する。`package.json` に、`services/proposal-worker` と同じ命令 `cf` を置く（手順書が使う）。
- `pnpm-workspace.yaml`、`pnpm-lock.yaml`：パッケージを足す（lockfile は 12 行増えるだけ）。
- `.github/workflows/ci.yml:246` と `scripts/dev.py:79`、`:104`、`:239-248`：`check` と `test`。`scripts/ci_changes.py:61` の次：`services/app-worker/*` は `web`（ここで足すので、W20-2 では足さない）。`tests/test_ci_changes.py`、`tests/test_dev_environment.py`：その試験。
- `README.md` の構成、`docs/web.md`：1 行ずつ。

**仕様**

```toml
# services/app-worker/wrangler.toml.example（テスト環境の名前。本番の名前は W20-1 の front が作る。住所は書かない）
name = "cytellect-app-staging"
main = "src/index.ts"
compatibility_date = "2026-09-25"
workers_dev = false
preview_urls = false
[assets]
directory = "dist"
binding = "ASSETS"
html_handling = "auto-trailing-slash"
not_found_handling = "404-page"
run_worker_first = ["/v1", "/v1/*", "/", "/workspace/", "/account/", "/login/", "/_next/static/*"]
[placement]
region = "gcp:asia-northeast1"
[[services]]
binding = "RELAY"
service = "cytellect-proposal-staging"
entrypoint = "WebSessions"
[observability]
enabled = false
```

`API_ORIGIN`（Cloud Run の住所。ID トークンの宛先にも使う）は、公開する時に `--var` で渡す。`GOOGLE_SERVICE_ACCOUNT_KEY`（サービスアカウントの鍵の JSON）は Worker の秘密に置く。画面のファイルと、`/v1` の外にない道の 404 は、Worker を通らないので、無料で、回数に数えられない。

`route(method, path, headers)` が行き先を決める。[契約 §8.2](contracts.md#82-入口servicesapp-workerの振り分け)の表に、次を足す。

| 道 | すること |
|---|---|
| `/v1`、`//`、`/./`、`/../`、`%2f`、`%5c`、`\`、終わりの `/`、そのまま書ける文字の `%` の形（`%69nternal` など）を含む `/v1` の道 | 404 `not_found`。別の書き方で `/v1/internal` に届かせない（API は、道の `%` を戻してから読む）。`..` と `\` は、住所を読む時に解決される。行き先は、解決した後の、API へそのまま送る道で決める |
| `GET /v1/ready` | ログインなしで API へ。答えは 10 秒だけメモリーで使い回す（監視と公開の手順が呼ぶ） |
| `/v1/auth/` で表にないもの、方法が違うもの | 404 `not_found`、405 `method_not_allowed` |
| `Content-Length` が 32 MiB を超える | 413 `upload_body_limit` |
| 方法が `GET`、`HEAD`、`POST`、`PUT`、`PATCH`、`DELETE` のどれでもない | 405 `method_not_allowed`（`TRACE` は、受けた依頼をそのまま返させる方法で、入口が付けたトークンが見えるおそれがある） |

- **API へ渡すヘッダー**は、`accept`、`content-type`、`content-length`、`origin`、`x-cytellect-request`、`if-none-match`、`range` だけ。Cookie も、外から来た `X-Cytellect-Identity`、`X-Serverless-Authorization`、`X-Forwarded-*` も渡らない。入口は `X-Cytellect-Identity`、`X-Serverless-Authorization`、`X-Request-Id`（依頼ごとの新しい UUID。K7 が応答と記録に使う）を付ける。台の窓口（`/v1/internal/worker/*`）だけは `authorization` も渡す（票が入っている）。ほかの道では渡さない。
- **ログインの窓口**：`code`、`verify`、`logout` は、`Origin` がこの住所で `X-Cytellect-Request: 1` がある時だけ受ける（違えば 403 `origin_or_csrf_invalid`）。本文は 4,096 バイトまで（超えたら 413 `upload_body_limit`、JSON でなければ 422 `invalid_request_parameters`）。`verify` の答えに `session` がある時に Cookie を書き（`verify` は、研究室から外れた人に、`session` なしの 200 を返す）、`logout` で消す。`me` は Cookie に触らない（別のタブのログインと行き違うと、新しい Cookie を、前の人の値で上書きするか、消すため。Cookie の期限は、ブラウザーが許す最長の 400 日にし、使わなくなって 90 日で終わらせるのは中継サービス。終わったログイン状態の Cookie は、残っていても何も開けない）。`verify` が成功した時、そのブラウザーに前のログイン状態があれば、中継サービスの `logout` で終わらせる（答えを返した後に続ける。前の Cookie は上書きされ、後から終わらせる人がいなくなるため。終わらせられなくても、新しいログインは成功する）。中継サービスが答えない時は、Cookie を消さずに 503 `busy_try_again` を返す。中継サービスへ渡す IP アドレスは `cf-connecting-ip`。
- **身元の書類**は、Cookie の値ごとにメモリーに置き、切れる 60 秒前まで使う。500 件を超えたら古いものから捨てる。`logout` と、`me` の 401 でも捨て、その時に取りに行っている分も残さない。Workers は入口を同時にいくつも動かすので、ほかの入口には最長 4 分残る。中継サービスの答えが `session_required` なら 401、それ以外の失敗は 503 `busy_try_again`。
- **ID トークン**は、鍵で署名した JWT を `https://oauth2.googleapis.com/token` で 1 時間のトークンに替え、切れる 5 分前まで使う。同時に何件来ても、替えるのは 1 回にする。`API_ORIGIN` が `http://127.0.0.1:<番号>` か `http://localhost:<番号>` の時だけ、トークンを付けない（手元と CI の試験のため）。
- **同時の依頼**：トークン、書類、`/v1/ready` の答えは、最初の依頼が取りに行き、ほかの依頼は一緒に待つ。画面を閉じて依頼が切れると、その依頼が始めた通信も消え、待っている依頼が終わらなくなる（手元の `workerd` で確かめた）。取りに行く処理は `waitUntil` に渡して続けさせ、待つのは 30 秒までにする。
- **応答**：`Set-Cookie`、`Server`、`Via`、`Alt-Svc`、`X-Cloud-Trace-Context` を消す。`Cache-Control` に `no-store` か `private` がなければ `no-store` にする。`fetch` には `cache: "no-store"` を付ける。
- **失敗**：API の断りは JSON なので、そのまま返す。API の 401 は、書類を断ったという意味なので、返さない（W09-1 で足した）：書類を捨てて中継サービスから取り直し、本文のない依頼だけを 1 回やり直す。中継サービスがログインの終わりを告げれば 401、それでも断られるか、本文のある依頼なら 503 `busy_try_again`（次の依頼は、新しい書類で通る）。JSON でない 401 と 403 は Cloud Run の断りなので、トークンを捨て、本文のない依頼だけを 1 回やり直し、だめなら 503 `busy_try_again`。JSON でない 429 と 5xx、つながらない時も 503 `busy_try_again`。
- **鍵が使えない時**：`GOOGLE_SERVICE_ACCOUNT_KEY` が空か `{}` なら、API に何も送らず、ログインの窓口を除くすべての `/v1/*` が 503 `busy_try_again` になる（`API_ORIGIN` が `https://` の住所でない時も同じ）。ログインと画面のファイルは動く。事故の時に、[手順書](runbooks.md)がこれを使って入口を閉じる。
- 依頼の本文、Cookie、書類、トークンを記録に書かない。入口の記録は W22 で足す。

**手順**
1. パッケージ、`route.ts` と試験を作り、CI に足す。
2. `google-token.ts`、`index.ts` を作る。
3. 手元で、W02 の `out/`、中継サービス、代わりの API と一緒に `wrangler dev` で動かす（中継サービスの設定も `-c` で渡すと、Service Binding がつながる）。

**試験** `services/app-worker/src/index.test.ts`（代わりの `fetch` と中継サービスを渡す）
- 同時の 41 件の依頼で、トークンの交換と身元の確認が 1 回ずつ。期限の前にだけ取り直す。取りに行った依頼が切れても、ほかの依頼は終わる。
- TN-04：2 人が同じ住所を交互に開いても、書類が入れ替わらない。API が `public` と答えても `no-store` になる。
- Cloud Run の断りは 1 回だけやり直す。API の 404 はそのまま返る。Cookie がなければ、API にも中継サービスにも届かない。
- 鍵が `{}`、空、JSON でない時は、`/v1/ready` を含む API の道が 503 になり、外への通信が 0 回。ログインの窓口は答える。
- 台の窓口では `Authorization: Bearer v1.…` が API に届き、`/v1/workspaces` では届かない。
- 中継サービスの失敗と、API が書類を断った時に、ログアウトしない。中継サービスの答えごとに、Cookie を書く、消す、触らないのどれか。ログアウトの後に、前の書類を使わない。`/v1/ready` は 10 秒に 1 回だけ API に届く。振り分けの表の全部の行。
- 中継サービスの本物の `WebSessions` につなぎ、コードの送信からログアウトまでを通す。
- TN-12：テスト環境で、API の住所をトークンなしで呼ぶ（W20-1 の `cloud_check.py closed`）。
- コマンド：`pnpm --filter @cytellect/app-worker check`、`pnpm --filter @cytellect/app-worker test`

**完了の条件** トークンのない依頼は Cloud Run が断る。別の人の応答が返らない。`/v1/internal/maintenance/tick` は入口から届かない。

**戻し方** RB-5。

**注意**
- 無料プランは、1 回の依頼の計算が 10 ミリ秒、1 日 10 万回まで。回数はアカウント全体のもので、PC 版の中継サービスと分け合う。1 日の合計が 5 万回を超えたら、その日のうちに手順 4-8 を行う。トークンの署名を含む依頼の計算時間を、テスト環境で測る。10 ミリ秒を超えて断られるなら、有料プランへの切り替え（手順 4-8）を早めるようオーナーに示す。
- `placement` は `/v1` の処理だけに効く。中継サービスの呼び出しと画面のファイルには効かない。効いたかは、応答の `cf-placement` で見る。
- Google の組織の設定が、サービスアカウントの鍵の作成を禁じていることがある。その時は作業を止め、オーナーに知らせる。

### W03-2 画面のファイルとヘッダー、前の版の部品

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-9 | 小 | W03-1 | なし |

**目的** 画面のファイルに安全のためのヘッダーを付ける。公開の前から開いていた画面が、前の版の部品を読めるようにする。

**いまの動き** ヘッダーは `apps/web/next.config.ts:30-60` が付けるが、静的な書き出しでは働かない。部品の名前は中身から決まり、新しい版のフォルダーには前の版の部品がない。画面が後から読む部品（選んだ画像を調べる `tiff-header` など）は、開いている間に新しい版が置かれると 404 になる（手元の Chromium で確かめた）。

**変えるもの**
- `services/app-worker/scripts/assets.mjs`、`assets.test.mjs`（新規）、`package.json` の `assets` と `test`、`.gitignore`（作りかけの `dist.partial/`）、`wrangler.toml.example` の説明。
- `docs/web.md`：使い方と、止まる理由の表。
- 公開の手順（W20-2 の `front`）は、W02 の `out/` を渡してこれを呼び、できた `dist/` を置く。答えの `first` が `true` なら、そのことを Summary に書く。

**仕様** `node scripts/assets.mjs --out <W02 の out> --dist dist --object-origin https://<保管先の住所> --live https://<app の住所>`
1. 前に作った `dist/` を消し、`out/` を `dist.partial/` に写す。全部が終わってから `dist/` に名前を替えるので、途中で止まると `dist/` はない。`dist/` が画面のフォルダーでない時（`index.html` がない）と、`out/` と同じか、一方が他方の中にある時、`out/` が作業用の `dist.partial/` の中にある時は、何も消さずに `dist_is_another_folder` で止める。引数の誤りは `arguments_invalid`（Node.js の文は、引数の住所を表示するため）。`out/` に、書き出しの最後に作る `version.json` がなければ `export_unfinished`。2 つの住所は、`https://` とホストの名前だけを受ける（違えば `object_origin_invalid`、`live_address_invalid`）。
2. いま動いている版の `/_next/static/kept.json` を読む。形は `{"files": {"<名前>": {"until": null か "2027-02-15", "sha256": "…"}}}`。`until` が `null` のものは、いまの版が使っている部品。404 なら初めての公開とみなす。ほかの失敗は、1 秒後と 4 秒後にもう一度試し、それでもだめなら `previous_list_unavailable_<状態>` で止める（気づかないうちに前の部品を落とさないため）。状態は、HTTP の番号（転送は追わない）か、つながらない理由（`ENOTFOUND` など。30 秒で終わらなければ `unreachable`）。中身がこの形でなければ `previous_list_invalid`。名前は外から来た値なので、`/_next/static/` の下の、英数字と `.` `_` `~` `-` だけのファイル名を受ける（`..`、絶対の道、`%` の形、`\`、クエリーを断る）。新しい版の部品にほかの字があれば、次の公開が読めない一覧になるので、`part_name_unsupported_<名前>` で止める。
3. 新しい版にない部品は、`until` が `null` なら今日 + 14 日、日付があればその日まで残す（日付は UTC）。中身を取り寄せ（テスト環境ではマージのたびに公開するので、数百個になることがある。1 つの失敗で止めないよう、一覧と同じく 3 回まで試す）、取れなければ `previous_file_unavailable_<状態>_<名前>`、SHA-256 が一覧と違えば `previous_file_changed_<名前>` で止める。
4. 新しい `kept.json` と `_headers` を書く。
5. 25 MiB を超えるファイル（`file_too_large_<名前>`）、2 万個を超えるファイル（`too_many_files_<数>`）があれば止める。1 回の公開で残す部品は、手元で作った版どうしで 4〜6 個だった。
6. 終わると `{"assets": {"files": 53, "kept": 5, "first": false}}` の形の 1 行を出す。`kept` は残した前の部品の数、`first` は初めての公開とみなしたかどうか。失敗の文は、名前と状態だけにし、住所を出さない（公開の記録は、だれでも読める）。`pnpm` は命令の行を住所ごと表示するので、公開の手順では、上のとおり `node` で呼ぶ。
7. `--live none` を渡すと、どこにも尋ねず、前の版から何も引き継がない（`first` は `true`）。動いている版の一覧か部品を読めない時と、その版を信用できない時に、人が選ぶ。開いたままの画面は、読み直しが要る。

`_headers` の中身は次のとおり。`/_next/static/kept.json` だけ `Cache-Control: no-store` を足す。

```text
/*
  Referrer-Policy: no-referrer
  X-Content-Type-Options: nosniff
  X-Frame-Options: DENY
  Permissions-Policy: camera=(), microphone=(), geolocation=()
  Content-Security-Policy: default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; connect-src 'self' <保管先の住所>; img-src 'self' blob: data:; font-src 'self'; object-src 'none'; base-uri 'self'; frame-ancestors 'none'; form-action 'self'
```

部品の `immutable` は、`_headers` には書かない。Cloudflare は、同じ道の 404 の応答にも `_headers` を付けるため（手元の `wrangler dev` で確かめた）、広がる途中の一瞬の 404 が、ブラウザーに 1 年残る。入口が、200 と 304 の応答にだけ付ける（2026-12-31、`services/app-worker/src/index.ts` の `file`）。前は、開くたびに約 15 の部品を確かめ直していた。

**手順** 1. `assets.mjs` と試験を作る。2. W02 の `out/` で動かし、`wrangler dev` で 200、404、ヘッダーを見る。Chromium で、画面がこのヘッダーの下で動くことを確かめる。3. W20-2 の手順から呼ぶ。

**試験** `services/app-worker/scripts/assets.test.mjs`（4 回の公開を、日付を変えて順に行う。時計と通信は使わない）
- 1 か月動いた版の部品が、次の公開の後 14 日残り、15 日目の公開で消える。前の版へ戻すと、その版の部品は `null` に戻り、取り下げた版の部品が 14 日残る。
- 一覧か部品が 3 回とも読めない時、形か中身が違う時に止まる。2 回目か 3 回目に読めれば続く。`--live none` では、どこにも尋ねず、何も引き継がない。ふつうのファイル名でない名前を断り、取りに行かない。`https` でない住所を断る。止まった時は、前に作ったものも含めて `dist/` がない。`--out` と `--dist` の取り違えと、引数の誤りでは、何も消えない。
- 25 MiB と 2 万個は、ちょうどなら通り、1 つ超えると止まる。失敗の文に住所が出ない。
- 実装の時に手元で確かめた結果（`wrangler dev` と Chromium）：画面、部品、404、転送のどの応答にも 5 つのヘッダーが付き、`no-store` は `kept.json` だけ。公開画像 2 視野の登録、検出、測定、図、書き出しまでの間に、`Content-Security-Policy` が断ったものはない。保管先への PUT は通り、ほかの住所への通信は断られる。前の版の画面を開いたまま次の版を置き、そこで画像を選ぶと、前の版の部品を読んで続く。
- RL-02 の半分：W16-2 が、開いたままの画面で確かめる。
- コマンド：`pnpm --filter @cytellect/app-worker test`

**完了の条件** 公開の前から開いていた画面が、14 日の間は部品を読める。

**戻し方** RB-5。前のコミットの `out/` で、もう一度これを動かして置く。戻された版の部品も 14 日残る。

**注意** 公開が全部の場所に広がるまでの数秒は、新しい画面が古い版の場所へ部品を取りに行き、404 になることがある。W16-2 の「新しい版」の知らせが、読み直しを案内する。一覧か前の部品を読めないと、切り戻しもここで止まる（画面のファイルは入口のコードを通らずに配られるので、入口の不具合では止まらない）。その時は `--live none` で進める（手順書の「切り戻す」）。

### W05-1 利用者の番号、研究室、Web のログイン状態

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-11 | 中 | なし | 変わらない。列と表を足すだけで、いまの値、窓口、90 日のログインに触らない |

**目的** 中継サービスに、研究室、メンバー、Web のログイン状態を足し、入口の Worker だけが呼べる窓口 `WebSessions` を作る。

**いまの動き**
- 利用者はメールアドレスで表す（表 `users` の主キー。`migrations/0004_cloud_access.sql`）。研究室の考えはない。
- コードの送信、確認、回数の制限は `relay/cloud.ts:156-270` にあり、期限と回数は `:53-85` の `AUTH` と `RATE` が決める。端末のトークンは 90 日で、使うたびに延びる（`:373-382`）。
- `login_codes` の `purpose` は `device` と `admin` だけを許す（`CHECK`）。SQLite は `CHECK` を後から変えられない。

**変えるもの**
- `services/proposal-worker/migrations/0006_web_access.sql`（新規）：下の SQL。足すだけで、いまの表とトリガー `settle_reservation` を変えない。
- `relay/auth-store.ts`：`CodePurpose` に `web`。コードの 5 つの文は、`web` の時だけ表 `web_login_codes` を使う。Web のログイン状態と研究室の読み書き（下の表）。
- `relay/cloud.ts`：`authConfig`、`limited`、`currentUser`、`resendWait`、`sendCode`、`verifyCode`、`adminOrigin`、`AuthConfig` を `export` する。中身は変えない。
- `relay/identity.ts`、`relay/web-sessions.ts`、`relay/web-entrypoint.ts`、`relay/worker.ts`、`relay/cloudflare-workers.d.ts`、`relay/web-sessions.test.ts`、`relay/web-migration.test.ts`、`services/proposal-worker/scripts/identity-key.mjs`（新規）。
- `relay/index.ts:34-49` の `Env`：`WEB_ENVIRONMENT`、`IDENTITY_SIGNING_KEY`。
- `relay/mail.ts`：`MAIL_ENDPOINT` が `http://127.0.0.1:<番号>/` か `http://localhost:<番号>/` の時だけ、そこへ送る（手元と CI の通しの試験がコードを読むため）。ほかの値は無視する。
- `relay/test-support.ts:8` の `MIGRATIONS`、`wrangler.toml.example`、`services/proposal-worker/scripts/prepare-disabled.mjs:13` の `main`、`SECURITY.md` と `SECURITY.en.md` の保存する項目、`docs/proposal-deployment.md`（0006 を先に当てること、`main` を `src/worker.ts` にすること、足す設定）。

**仕様**

```sql
-- 0006_web_access.sql。UUID は SQLite の中で作る
ALTER TABLE users ADD COLUMN id TEXT;
UPDATE users SET id = lower(hex(randomblob(4))) || '-' || lower(hex(randomblob(2))) || '-4'
  || substr(lower(hex(randomblob(2))), 2) || '-' || substr('89ab', 1 + (random() & 3), 1)
  || substr(lower(hex(randomblob(2))), 2) || '-' || lower(hex(randomblob(6))) WHERE id IS NULL;
CREATE UNIQUE INDEX users_id ON users (id);
-- 前の版に戻しても、新しい利用者に番号が付く
CREATE TRIGGER users_number AFTER INSERT ON users WHEN NEW.id IS NULL BEGIN
  UPDATE users SET id = lower(hex(randomblob(4))) || '-' || lower(hex(randomblob(2))) || '-4'
    || substr(lower(hex(randomblob(2))), 2) || '-' || substr('89ab', 1 + (random() & 3), 1)
    || substr(lower(hex(randomblob(2))), 2) || '-' || lower(hex(randomblob(6))) WHERE email = NEW.email;
END;
ALTER TABLE users ADD COLUMN web_requested_at INTEGER;
ALTER TABLE users ADD COLUMN web_notified_at INTEGER;   -- オーナーへ知らせた時。送れるまで空

CREATE TABLE labs (
  id TEXT PRIMARY KEY CHECK (length(id) = 36),
  name TEXT NOT NULL CHECK (length(name) BETWEEN 1 AND 80),
  state TEXT NOT NULL DEFAULT 'active' CHECK (state IN ('active', 'closed')),
  proposal_usd_month REAL CHECK (proposal_usd_month IS NULL OR proposal_usd_month >= 0),
  created_at INTEGER NOT NULL,
  closed_at INTEGER
);
CREATE TABLE lab_members (
  lab_id TEXT NOT NULL REFERENCES labs (id),
  user_id TEXT NOT NULL REFERENCES users (id),
  role TEXT NOT NULL CHECK (role IN ('owner', 'admin', 'member')),
  joined_at INTEGER NOT NULL,
  removed_at INTEGER,
  PRIMARY KEY (lab_id, user_id)
);
-- 1 人が同時に入れる研究室は 1 つ。抜けた記録は残る
CREATE UNIQUE INDEX lab_members_current ON lab_members (user_id) WHERE removed_at IS NULL;
CREATE TABLE web_login_codes (
  email TEXT NOT NULL,
  purpose TEXT NOT NULL CHECK (purpose = 'web'),
  code_hash TEXT NOT NULL,
  sent_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  attempts INTEGER NOT NULL DEFAULT 0,
  PRIMARY KEY (email, purpose)
);
CREATE TABLE web_sessions (
  hash TEXT PRIMARY KEY,
  user_id TEXT NOT NULL REFERENCES users (id),
  created_at INTEGER NOT NULL,
  last_used_at INTEGER NOT NULL,
  expires_at INTEGER NOT NULL,
  revoked_at INTEGER
);
CREATE INDEX web_sessions_user ON web_sessions (user_id);

ALTER TABLE reservations ADD COLUMN lab_id TEXT;
ALTER TABLE settlements ADD COLUMN lab_id TEXT;
CREATE INDEX reservations_lab ON reservations (lab_id, month);
CREATE TABLE lab_ai_usage (
  lab_id TEXT NOT NULL,
  month TEXT NOT NULL,
  proposal_usd REAL NOT NULL DEFAULT 0 CHECK (proposal_usd >= 0),
  requests INTEGER NOT NULL DEFAULT 0 CHECK (requests >= 0),
  PRIMARY KEY (lab_id, month)
);
-- settle_reservation と並ぶ 2 つ目のトリガー。足した行だけを読むので、2 つの順番に左右されない
CREATE TRIGGER settle_lab AFTER INSERT ON settlements WHEN NEW.lab_id IS NOT NULL BEGIN
  INSERT INTO lab_ai_usage (lab_id, month, proposal_usd, requests) VALUES (NEW.lab_id, NEW.month, NEW.spent_usd, 1)
    ON CONFLICT (lab_id, month) DO UPDATE SET proposal_usd = proposal_usd + excluded.proposal_usd, requests = requests + 1;
END;
```

`WebSessions`（`relay/web-entrypoint.ts`）は `WorkerEntrypoint` を継ぎ、次の 5 つだけを持つ（下の `code` と `verify` は、[W29](#w29-google-のログイン)で `googleStart` と `googleFinish` に替わり、`end` が加わった）。補助の関数は `#` で始まる名前にする（ふつうの `private` は、外の Worker から呼べてしまう）。

| 関数 | 答え |
|---|---|
| `code({email, lab?}, {ip})` | 研究室に入っている人：コードを送り `{"state": "code_sent", "email", "retry_after_seconds": 60}`。入っていない人：まだ申請していなければ、何も記録せずに `{"state": "lab_required", "email"}` を返す。研究室の名前 `lab` を付けて呼ぶと、申請を記録し `{"state": "pending_approval", "email"}`（`lab` は W05-2 が足した）。停止した人と、閉じた研究室の人：`{"state": "revoked"}`（申請にせず、オーナーにも知らせない） |
| `verify({email, code}, {ip})` | `{"state": "allowed", "user", "email", "role", "lab": {"id", "name"}, "environment"}` と、Cookie に入れる `session`。コードは合ったが、その間に研究室から外れた人と停止した人には、`code` と同じ答え（`session` はない） |
| `me(session)` | 上と同じ本文。なければ 401 `session_required` |
| `logout(session)` | ログイン状態の行を消す。答えは 204 |
| `identity(session)` | `{"statement", "expires_at"}`（書類の `exp` と同じ UNIX 秒）か `{"detail"}`。形は[契約 §7.3](contracts.md#73-身元の書類) |

- 答えの形は `{status, body}`。失敗のコードは、PC 版のアカウントの画面と同じ名前にする：`account_email_invalid`、`account_lab_invalid`（422）、`account_rate_limited`（429、`retry_after_seconds`）、`account_code_invalid`（400、`attempts_left`）、`account_code_expired`、`account_code_attempts_exhausted`（400）、`account_mail_failed`（502）、`account_cloud_unavailable`（503）。
- コードは 6 桁、10 分、5 回まで、送り直しは 60 秒後。回数の制限は PC 版と同じ `RATE` を使い、IP アドレスは入口が渡した値で数える。
- Web を使えるのは、研究室に入っていて、`users.state` が `revoked` でない人。PC 版のクラウド機能の許可（`state = 'allowed'`）とは分ける。Web の申請は、日時を `web_requested_at`、研究室の名前を `web_requested_lab` に、初めての時だけ書く（メールアドレスは誰でも入力できるので、後の入力で書き換えない）。オーナーへのメールは 1 回送り、その中の承認のリンクの期限（7 日）が切れた後の申請で、もう一度送る。`RATE.ownerNotices` の回数を使い切ったか、メールを送れなかった時は、その人の次の申請で送り直す（`web_notified_at`）。許可の取り消し（`revoke`）は、その人の Web のログイン状態も終わらせる。許可し直した時に、前のログインが生き返らないようにするため。
- ログイン状態は、`last_used_at` から 1 時間たった時だけ延ばす。D1 への書き込みを減らすため（いまの `AUTH.deviceTouch` と同じ）。
- `IDENTITY_SIGNING_KEY` は Ed25519 の秘密鍵の JWK（`kid` を含む）、`WEB_ENVIRONMENT` は `staging` か `production`。`WEB_ENVIRONMENT` がなければ、`code`、`verify`、`me` も 503 `account_cloud_unavailable` を返す（401 は「ログインが終わった」という意味で、画面がログインへ移ってしまう）。鍵がなければ、書類を出さない。鍵は `node services/proposal-worker/scripts/identity-key.mjs --kid <名前> --out <checkout の外のフォルダー>` で作る。フォルダーに 2 つのファイルを書く。`identity-private.json` は `IDENTITY_SIGNING_KEY` の値で、所有者だけが読める権限（0600）にする。`identity-public.json` は `CYTELLECT_IDENTITY_KEYS` の値。Git の checkout の中のフォルダー（別の worktree や複製も）を断り、同じ名前のファイルがあれば上書きせずに止まる。値は画面に出さない。
- `relay/worker.ts` は、`export { default } from "./index"` と `export { WebSessions } from "./web-entrypoint"` だけを書き、設定の `main` はこのファイルにする。`index.ts` は数も `export` していて、`main` にすると `wrangler dev` が起動しないため（いまの `main` でも起動しない。手元で確かめた）。

**手順** 1. 移行のファイルと試験を足す。2. `auth-store.ts`、`cloud.ts` の `export`、`identity.ts`、`web-sessions.ts` を作る。3. 入口のクラスと `worker.ts` を作り、W03-1 の Worker と手元でつなぐ。4. 文書を直す。D1 への適用は、コードを置く前に行う（足すだけなので、前の版も動く）。

**試験**
- `relay/web-migration.test.ts`（新規）：0001 から 0005 に行を入れてから 0006 を当てる。古い行と `settle_reservation` が変わらない。全員に番号が付く。前の版の `INSERT` が通る。研究室の精算が 1 回だけ数えられる。同じ人の 2 つ目の研究室を断る。
- `relay/web-sessions.test.ts`：申請は 1 回だけ知らせる。コードで入り、最後に使ってから 90 日で切れる。抜けた人、停止した人、閉じた研究室は、次の確認で 401。書類の署名と中身。
- `services/proposal-worker/scripts/deployment.test.mjs` に追加：`identity-key.mjs` が、どの checkout の中にも書かない、上書きしない、秘密鍵の権限が 0600、公開鍵のファイルに秘密の値（`d`）が入らない。
- 既存の試験（283 件）が、0006 を足した DB でもすべて通る。
- コマンド：`pnpm --filter @cytellect/proposal-worker check`、`pnpm --filter @cytellect/proposal-worker test`、`pnpm --filter @cytellect/proposal-worker test:deployment`

**完了の条件** 配布済みの PC 版が、これまでどおり動く。`/v1/auth/web/*` を中継サービスの公開の住所に送ると 404 が返る。

**戻し方** RB-5。前の版の Worker に戻す。0006 の列と表は残す。

**注意** D1 の `meta.changes` は、トリガーが変えた行も数える。`users` と `settlements` に書いた後は、`changes === 1` で成功を判断しない。

### W05-2 オーナーの承認で研究室を作る

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-11 | 中 | W05-1 | 動きは変わらない。管理ページの画面と、承認のページが新しくなる |

**目的** 申請した人を、オーナーがボタン 1 回で使えるようにする。研究室とメンバーの管理も、段階 4 の招待（W11）までは管理ページ `/admin` で行う。

**考え方** オーナーが最初の版の画面を「操作が複雑で、誰も操作できない」と退けた（2026-12-24）。そこで、次の 3 つを守って作り直した。1 つの画面で決めることは 1 つ。オーナーに入力させない（研究室の名前は、申請する人が書く）。めったに使わない操作は、開いた時だけ出す。W09-1 と W11-2 の画面も、同じ考え方で作る。

**変えるもの** `services/proposal-worker/migrations/0007_web_request_lab.sql`（新規。`users.web_requested_lab`）、`relay/auth-store.ts`（研究室の読み書き、`restore`）、`relay/web-sessions.ts`（`lab`、申請のメール）、`relay/cloud.ts`（`GET` と `POST /v1/admin/labs`、承認のリンク、メール）、`relay/admin-page.ts`（全体）、`relay/test-support.ts`（管理ページのスクリプトを試験で動かすための、小さな DOM の代わり）、それぞれの試験、`docs/proposal-service.md`、`docs/proposal-deployment.md`、`docs/security.md`、`SECURITY.md` と `SECURITY.en.md`、`wrangler.toml.example`（`WEB_APP_ORIGIN`）。

**仕様：申請と承認**（Web アプリの申請は、2026-12-26 のオーナーの判断でなくなった。はじめての人は、お問い合わせから連絡し、オーナーが「研究室」で登録する。下の Web の申請の部分は、[W29](#w29-google-のログイン)で消す。PC 版の申請は変わらない）
- 申請する人は、ログインの画面（W09-1）で研究室の名前を書く（`code` の `lab`）。1 から 80 文字の 1 行で、文字か数字を 1 つは含む。`://` と `www.`、制御文字、並びを変える文字は断る（オーナーへのメールと管理ページに出るため）。メールでは、名前の中の「.」の後に見えない印を入れ、リンクにならないようにする。
- オーナーへのメール：件名「Cytellect の Web アプリの利用申請」、本文「{メールアドレス} から、Web アプリの利用申請がありました。申請した人が書いた研究室の名前: {名前}」と、承認のリンク（7 日間、1 回だけ有効）。リンクを開くと、相手、研究室、ボタン「承認」だけのページが出る。開いただけでは承認にならない。押すと、ページが見せた内容だけを承認する。開いている間に、申請か、同じ名前の研究室が変わっていたら、新しい内容でもう一度尋ねる。PC 版の承認のリンクとは、別の用途の署名にする（片方のリンクで、もう片方を許可できないように）。
- 承認すると、その名前の研究室を作り、申請した人を代表にして、本人にメールで知らせる。
- 利用中の研究室に同じ名前（全角と半角、大文字と小文字、空白の違いを除く）があれば、承認の代わりに「この研究室に加える」と「別の研究室として登録」を出し、「同じ名前の研究室が、もうあります（代表：{メールアドレス}）。加えると、この研究室の画像と結果を見られます。」と書く。名前は誰でも書けるので、黙って加えない。同じ名前の研究室が 2 つ以上ある時は、代表のメールアドレスを付けたボタンを、研究室ごとに出す。
- 断る時は、その申請だけを消す（`decline`）。申請は誰のメールアドレスでも送れるので、その人の PC 版の利用、研究室、もう 1 つの申請には触らない。断った申請は、そのメールのリンクからも承認できない。PC 版の申請なら、その PC の「承認待ち」も終わり、申請し直せる。ほかに何もない人だけを、申請し直せないように `revoked` にする。オーナーのアドレスで送られた申請も、これで消せる。

**仕様：窓口**
- `GET /v1/admin/labs`：`{"month", "labs": [{"id", "name", "state", "created_at", "limit_usd", "usage_usd", "requests", "members": [{"email", "role", "joined_at"}]}], "waiting": [{"email", "lab", "same_labs", "requested_at"}]}`。`limit_usd` は、その研究室だけの上限で、既定なら `null`。`usage_usd` は、いまの利用者と同じく、精算済みと確保中の合計。`waiting` は、申請したがどの研究室にも入っていない人（停止した人は除く）で、`same_labs` は同じ名前の利用中の研究室の番号（書き方までまったく同じものを先に）。
- `POST /v1/admin/labs` の本文と動き。どれも、いまの `/v1/admin/users` と同じ確認（Cloudflare Access かログイン、同じ住所からの JSON）を通す。成功の答えは `{"lab": "<番号>"}` で、`create` と `add_member` は `notified` を足す。

| `action` | 本文 | 動き |
|---|---|---|
| `create` | `name`、`email`、`same`（なくてもよい） | 1 つの `db.batch` で、利用者の行（なければ `pending` で作る）、研究室、代表の行を足す。1 つでも失敗すれば何も残らない。`same` は、画面が見せた `same_labs`。いまの番号と違えば、何もせずに 409 `name_taken`（同じ研究室の 2 人が申請した時に、2 つ目の研究室を黙って作らないため） |
| `add_member` | `lab`、`email` | メンバーとして足す。誰もいない研究室では代表になる。利用者の行がなければ、`create` と同じく `pending` で作る。前に抜けた人は、同じ行を新しい日時で戻す。閉じた研究室には足せない（誰もログインできず、メールの文が誤りになるため。W07-3 で見直す） |
| `remove_member` | `lab`、`email` | `removed_at` を書き、その人の `web_sessions` を消す（足し直した時に、前のログインが生き返らないように）。申請の記録（`web_requested_at`、`web_requested_lab`、`web_notified_at`）も空にする（外した人が `waiting` に戻らず、もう一度申請した時に、新しい申請としてオーナーに知らせるため）。利用中の研究室の最後の代表は外せない（停止した代表は数えない）。閉じた研究室からは、最後の代表も外せる（間違えて作った研究室の代表を、別の研究室に移せるように） |
| `representative` | `lab`、`email` | 1 つの文で、その人を代表に、前の代表をメンバーにする |
| `rename`、`limits` | `lab` と `name`、または `limit_usd`（空は既定） | — |
| `close` | `lab` | `state = 'closed'` と `closed_at` を書く（すでに閉じていれば、最初の `closed_at` を残す）。ログインが止まる。画像と結果は消えない。段階 4 からは、W07-3 が、90 日の間は見ることと書き出しができる形に替える |
| `reopen` | `lab` | `state = 'active'` にし、`closed_at` を空にする |

- 失敗：`name_invalid`、`email_invalid`（400）、`lab_not_found`、`member_not_found`（404）、`already_in_lab`、`last_owner`、`lab_closed`、`user_revoked`（409）。上限の値と `action` の誤りは、いまの窓口と同じ `limits_invalid` と `action_invalid`（400）。形も、いまの管理の窓口と同じ `{"error": "<コード>"}`。
- `POST /v1/admin/users` に、`decline`（`request` は `pc` か `web`。もう処理されていれば 409 `request_not_found`）と `restore` を足す。`restore` は、停止を取り消し、許可していた人は使える状態に、断った申請は承認待ちに戻す（`allow` で戻すと、Web だけを申請した人に、PC 版のクラウド機能まで許可してしまうため）。停止していない人には 409 `not_revoked`。
- `create` と `add_member` が成功したら、本人にメールを送る（送れなくても操作は成功し、答えの `notified` を偽にする）。件名「Cytellect を利用できるようになりました」。本文「研究室「{研究室名}」に登録されました。次のページで、このメールアドレスを使ってログインしてください。{WEB_APP_ORIGIN}」。`WEB_APP_ORIGIN` が空か、`https://` の住所でなければ、送らずに `notified` を偽にする。

**仕様：画面**
- 4 つの画面を上の並びで切り替える。最初に「承認待ち」を開く。

| 画面 | 出すもの |
|---|---|
| 承認待ち（件数） | 申請を古い順に 1 件ずつ。メールアドレス、「Web アプリ」か「PC 版」、研究室、申請の日時、ボタン「承認」と「断る」。申請した人が、別の名前で登録済みの研究室の人なら、「変更」で研究室を選べる。承認した申請は、その場所に「{メールアドレス} を承認しました。本人にメールで知らせました。」と残す。申請し直せなくなった人は、下の「断った申請」に畳み、「元に戻す」で戻せる |
| 研究室 | 研究室ごとに 1 行（名前、人数、停止中の印）。開くと、メンバーと「外す」、欄「メンバーを加える」。その下の「設定」を開くと、代表、研究室の名前、AI の上限、「利用を停止」 |
| PC 版 | PC 版のクラウド機能を許可した人と、停止した人。開くと、今月の利用と上限、「利用を停止」か「利用を再開」。下に、欄「申請のない人を加える」 |
| 費用 | 今月の AI の額と予算、GPU の秒数。「内訳」を開くと、モデルごとと、招待コードの端末ごと |

- 断る、外す、停止するは、押すと、その場所に何が起きるかの 1 文と、同じ名前のボタンと「やめる」を出す。フォーカスは「やめる」に置く（ブラウザーの確認の窓は使わない）。
- 停止は、すぐに止めるための操作なので、最後の代表でも断らない。利用中の研究室に、ログインできる代表がいなければ、その研究室に「ログインできる代表がいません。「設定」で代表を選んでください。」と出す。選べる人もいなければ「ログインできる人がいません。「メンバーを加える」で加えてください。」と出す。
- 研究室と Web アプリの申請を読めなかった時は、その場所にそう書き、「もう一度読み込む」を出す（「ありません」とは書かない）。操作が成功して一覧だけを読み直せなかった時は、成功したことを消さない。答えが「もう処理されている」などだった時は、一覧を描き直す。
- 画面に出す値は、すべて文字として入れる（`textContent`）。操作の結果は、画面の下端に出し、読み上げにも伝える。変更の後のフォーカスは、変えたものの行に置く。失敗した時は、押したボタンに戻す。
- WCAG 2.2 の AA：すべての操作がキーボードだけでできる、押す所の高さは 44 px 以上、同じ名前のボタンには誰のものかの説明を付ける、色だけで伝えない、幅 320 px でも横に動かさずに読める。

**試験** `relay/cloud.test.ts`：`create` が途中で失敗したら、利用者も研究室も増えない。別の研究室にいる人を断る。最後の代表を外せない。同時に届いた依頼は 1 つだけが通る。未ログインと別の住所からの依頼を断る。承認のリンクは 1 回だけ使え、もう片方の許可を与えず、ページが見せた内容のほかは承認しない。断っても、その人のほかの利用と申請が残る。管理ページのスクリプトを DOM の代わりの上で動かし、送る本文、出す文、フォーカスを確かめる。`relay/web-sessions.test.ts`：名前がなければ何も記録しない。後の入力で申請を書き換えない。申請から承認、ログインまでを `WebSessions` を通して確かめる。`relay/web-migration.test.ts`：0007 は空の列を足すだけ。画面は、手元の中継サービスにつないだブラウザーで、キーボードだけの操作、幅 320 px と 390 px、暗い配色、アクセシビリティの検査（axe）を通す。コマンド：`pnpm --filter @cytellect/proposal-worker check`、`pnpm --filter @cytellect/proposal-worker test`

**完了の条件** 申請した人が、オーナーがボタンを 1 回押すだけでログインできる。オーナーは何も入力しない。

**戻し方** RB-5。作った研究室の行は残る。

### W05-3 東京の API からの AI の依頼を、研究室ごとに数える

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-11 | 中 | W05-1、W06-1 | 変わらない |

**目的** 東京の API が、中継サービスのいまの AI の窓口（`/v1/proposals`、`/v1/discussions`）を使えるようにし、金額を研究室ごとに記録する。

**いまの動き** AI の窓口は、利用者の端末のトークンか、招待で作った端末のトークンを受ける。1 時間の回数、依頼の番号、金額の予約は、端末と利用者ごとに数える。API は `CYTELLECT_PROPOSAL_URL` と `CYTELLECT_PROPOSAL_TOKEN` で呼ぶ（`api/proposals.py` の `post_to_service`）。接続の確認（`POST /v1/ai/check`）も、同じ 2 つの窓口に中身のない依頼を送る。

**変えるもの** `relay/index.ts`、`relay/store.ts`（`reserveForLab`、`settle`）、`relay/auth-store.ts`（使っている研究室と、その上限を読む `labInUse`）、`relay/lab-requests.test.ts`（新規）、`wrangler.toml.example`、`wrangler.staging.json`（鍵は空、2 つの上限は 0）、`api/config.py`（`Settings.proposal_lab: str | None = None`。環境変数はない）、`api/proposals.py`（`effective_settings`、`post_to_service`、`ai_check` の `probe`）と、`effective_settings` を呼ぶ 4 か所（`api/proposals.py` の 3 つと `api/discussions.py`）、`tests/test_proposals.py`、`tests/test_ai_status.py`。

**仕様**
- 中継サービスの設定：`HOSTED_API_TOKEN_SHA256`（API の鍵の SHA-256。鍵を替える間だけ、カンマで 2 つ書ける。空なら閉じる）、`LAB_PROPOSAL_USD_MONTH`（研究室ごとの月の上限。値は別紙。空なら利用者の既定と同じ値、書き方の誤りは 0）、`LAB_HOURLY_REQUESTS`（1 時間の回数。空なら 240）。
- API の側：`cloud` では、`CYTELLECT_PROPOSAL_TOKEN` に 32 バイト以上の乱数を入れる。`effective_settings(settings, credentials, owner)` が、`cloud` の時だけ `proposal_lab = lab_of(owner)`（W06-1 の `api/principal.py`）を入れた設定を返し、`post_to_service` と `probe` は、その値があればヘッダー `X-Cytellect-Lab` を付ける。番号を本文やブラウザーの値から取らない。関数の引数の並びは変えない（いまの試験が、この関数を差し替えているため）。
- 中継サービスの側：トークンのハッシュが `HOSTED_API_TOKEN_SHA256` と一致した時だけ、`X-Cytellect-Lab` を読む。番号がない、閉じた研究室なら 403 `lab_unknown`。端末のトークンの依頼では、このヘッダーを無視する。
- 数える名前は `lab:<番号>`。1 時間の回数と、依頼の番号（`Idempotency-Key`）の 1 回だけの受け付けに使う。
- `reserveForLab(id, month, amount, budget, now, lab, limit)` は、全体の予算と研究室の上限の両方に入る時だけ、1 つの文で `reservations` に書く。上限は `labs.proposal_usd_month`、なければ `LAB_PROPOSAL_USD_MONTH`。入らなければ、研究室の上限なら 429 `quota_exceeded` と `resets_at`、全体の予算なら、いまの利用者の時と同じ答え。
- `reservations` と `settlements` には `lab_id` だけを書き、`user_email` と端末の列は空にする。中継サービスは、どの利用者の依頼かを知らない。`settle` が `lab_id` を書くのは、研究室の依頼の時だけ。PC 版の依頼の文は、0006 の前と同じままで、0006 のない DB でも動く。
- API は、403 `lab_unknown` を `proposal_service_unauthorized` として扱い、`X-Cytellect-Lab` の値を記録に残さない。
- 支払った答えを失わない決まり（提案と考察の両方。K2-2 で入れた）を保つ：答えが届いた後の読み取りと保存は、DB が混み合う間、貸し出しの期限までやり直す（`while_busy`）。混み合いを、文脈の変更（409 `proposal_context_changed`）と読まない。答えの文の NUL は、受け取る所で除く。

**試験** `relay/lab-requests.test.ts`（モデルは代わりのもの）：研究室と全体の両方で数え、利用者と端末には数えない。上限に達したら 429 と再開日。端末のトークンが研究室を名乗っても、何も変わらない。鍵を 2 つ書いた時は両方が通る。PC 版の依頼は、研究室の設定とヘッダーがあってもなくても、答え、DB への文、台帳、モデルへ送る中身が同じ。`tests/test_proposals.py`：`cloud` の時だけ、解析の持ち主の研究室をヘッダーに付ける（提案、考察、接続の確認）。PC の依頼のヘッダーは、いままでと同じ。`tests/test_postgres.py`：PostgreSQL で、答えの直後に DB が 2 秒使えなくても、NUL を含む答えでも、答えが保存され、モデルの呼び出しは 1 回。コマンド：`pnpm --filter @cytellect/proposal-worker test`、`uv run pytest tests/test_proposals.py tests/test_ai_status.py tests/test_result_discussion_api.py`。`tests/test_postgres.py` は [PostgreSQL で](../../../CONTRIBUTING.md#postgresql-で試験する)。

**完了の条件** 同じ依頼を 2 回送っても、支払いは 1 回。PC 版の依頼の答えと数え方が変わらない。

**戻し方** `HOSTED_API_TOKEN_SHA256` を空にすると、API からの依頼だけが止まる。

**注意** テスト環境では、AI の上限を 0 のままにする。試すのは、オーナーの許可を得て上限を入れた時だけ。その時は、検証用の中継サービスに、API から届く住所が 1 つ要る（値は別紙）。

### W06-1 身元の書類と、持ち主を決める 1 つの関数

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-11 | 中 | K2-2（`lab_id`、`created_by` の列）、K7、W05-1 | 動きは変わらない |

**目的** API が、誰からの依頼かを 1 つの関数だけで決める。`cloud` では身元の書類、`local` ではいまの Cookie を使う。

**いまの動き** Cookie を読む所と、持ち主を比べる所が分かれている。

| 場所 | すること |
|---|---|
| `api/app.py` の `owner()`、`api/upload_guard.py` の `__call__` | Cookie から持ち主を決める。同じ処理が 2 つある |
| `api/local.py` の `local_session`、`probe`、`bootstrap`、`api/desktop.py` の `connect` | PC の持ち主の Cookie が生きているかを見る |
| `api/app.py` の `workspace()` と `list_workspaces`、`api/upload_guard.py`、`api/proposals.py` の `draft_proposal`、`api/discussions.py` の `draft_discussion`、`api/region_cohorts.py` の `assemble` | `workspaces.owner` と比べる |
| `api/app.py` の `redeem`、`logout`、`new_workspace`、`api/local.py` の `bootstrap`、`api/desktop.py` の `connect` | 持ち主を書く |

**変えるもの**
- `api/principal.py`（新規）、`api/cloud/identity.py`（新規）、`tests/test_cloud_identity.py`（新規）、`tests/statements.py`（新規。試験の中で鍵を作り、書類に署名する）。
- `fixtures/identity-statement.json`（新規）：中継サービスのコードが署名した書類の見本。中継サービス（`relay/web-sessions.test.ts`）は同じ書類をもう一度作り、入口（`services/app-worker/src/index.test.ts`）はそれを渡し、API（`tests/test_cloud_identity.py`）はそれを読む。片方だけを変えると、試験が落ちる。
- `api/app.py`、`api/upload_guard.py`、`api/local.py`、`api/desktop.py`：上の表の 1 行目と 2 行目を、新しい関数に替える。比べる 6 か所は、文字列の比較のまま変えない。
- `api/cloud/app.py`：K7 の `install` で、身元を確かめる層を付ける。
- `api/config.py`：`identity_keys`。K7 の `CLOUD_REQUIRED` に `CYTELLECT_IDENTITY_KEYS` を足す。鍵の形は、`load_keys` でここから確かめる（使えない鍵を、`cytellect cloud check` でも見つけるため）。

**仕様**

```python
# api/principal.py
@dataclass(frozen=True)
class Principal:
    owner: str                 # workspaces.owner に入れる値。cloud では "lab:<番号>"
    user: str | None = None    # 次の 3 つは cloud だけ
    lab: str | None = None
    role: str | None = None

PRINCIPAL = "cytellect.principal"                    # 層が、依頼の scope に Principal を置く名前
def lab_of(owner: str) -> str | None: ...            # "lab:" で始まる時だけ番号を返す
def session_owner(store, settings, request) -> str | None: ...   # いまの Cookie と sessions の行
def make_principal(store, settings) -> Callable[[Request], Principal]: ...  # いなければ 401 session_required
```

- `cloud` では、ASGI の層 `IdentityLayer` が、依頼ごとに 1 回だけ書類を確かめ、`scope[PRINCIPAL]` に `Principal` を置く。書類がないか、正しくなければ、何も置かずに通す（`/v1/health`、`/v1/ready`、`/v1/internal/*` は、書類なしで届くため）。`make_principal` が返す関数は、置かれた値を読むだけにする。ヘッダーが 2 つ以上あれば、ないものとして扱う。
- 層は、`security`、CORS、`UploadGuardMiddleware` の外側、K7 の版と番号を付ける層の内側に置く。K17-1 からは、この層が `with as_lab(<研究室>)` で後の処理を包む。
- `create_app` は `principal = make_principal(store, settings)` を 1 回だけ作り、`owner()` と `UploadGuardMiddleware(…, principal=principal)` に渡す。`UploadGuardMiddleware` の `principal` は省けるようにし（既存の試験が、直接作っているため）、省いたら同じ `make_principal` で作る。渡し忘れても、`cloud` で Cookie を読まないようにするため。
- `api/cloud/identity.py` は、`load_keys(jwks)` と `read_identity(statement, keys, environment, now)` も持つ。確かめることは[契約 §7.3](contracts.md#73-身元の書類)のとおり。どれが違ったかは、答えにも記録にも出さない。加えて、次を断る。
  - 2,048 文字を超える書類。UUID の形でない `sub` と `lab`（大文字など、中継サービスが書かない書き方も。別の持ち主になるため）。整数でない `iat` と `exp`。
  - 300 秒より長く続く書類。研究室から外した人が見られる時間を、中継サービスの誤りで延ばさないため。
  - `access` がある書類。見ることだけを許す印（W07-3）で、読み飛ばすと、書き込みまで許す。W07-3 がこの決まりを替えるまで、何も開かない。
  - base64url の別の書き方。Python は、余分な文字と、最後の文字の使わないビットを読み飛ばすので、署名の最後の 1 文字を変えても、同じ署名として通る。
- `CYTELLECT_IDENTITY_KEYS` が、秘密鍵を含むか、Ed25519 でないか、空か、同じ名前の鍵を 2 つ含むなら、`cloud_setting_invalid: CYTELLECT_IDENTITY_KEYS` で起動を止める。
- `new_workspace` は、`Principal` を受け取り、`lab_id` と `created_by` も書く。`local` では空のまま。
- 解析はあるのに持ち主が違う依頼は、`app.py` の `workspace()` と `upload_guard.py` で、答え（404）を変えずに `api.state.refused(<解析の番号>)` を呼ぶ。消した解析でも、持ち主が違えば呼ぶ。`local` では何もしない関数。W22 が、`cloud` の時に `event = "cross_lab_refused"` を残す関数へ替える（`create_app` の後で替えてよい。呼ぶたびに読む）。

**手順** 1. `principal.py` を作り、いまの 6 か所を置き換える。既存の試験がそのまま通ることを確かめる。2. `identity.py` と試験を作る。3. 層を付け、研究室の番号を書く。

**試験**
- `tests/test_cloud_identity.py`：中継サービスが書いた見本で開き、研究室と利用者の番号が残る。次のどれも 401：署名のどの 1 文字の違い、`alg` が `none` か `HS256`、知らない `kid`、別の環境の `aud`、違う `iss`、31 秒過ぎた期限、31 秒先の `iat`、知らない役割、形の違う番号、2 つのヘッダーなど。どれも、違う 1 点のほかは正しく署名し、答えはヘッダーと本文まで、書類がない時と同じ。公開鍵が 2 つある時は、どちらの署名も通る。1 回の依頼で、書類を確かめるのは 1 回。
- 同じファイル：ログインなしで答える窓口の一覧を、`cloud`、自分のサーバー、PC、Docker のそれぞれで固定する。`cloud` では、生きている Cookie があっても、書類がないか誤っていれば、一覧のほかはすべて 401。`local` では、正しい書類があっても、Cookie がなければ 401。Cookie を読む関数の一覧も固定する。
- 既存：`tests/test_upload_guard.py`、`tests/test_region_upload_idempotency.py`、`tests/test_analysis_sessions.py`、`tests/test_desktop_owner.py`、`tests/test_local.py`、`tests/test_cloud_boundary.py`（K2-2。`local` が `api/cloud/` を読み込まない）。変える前と後で、同じ依頼への答えが、ヘッダーと本文まで同じことも確かめる。
- 中継サービスと入口：`pnpm --filter @cytellect/proposal-worker test`、`pnpm --filter @cytellect/app-worker test`（見本の書類）。
- コマンド：`uv run --extra cloud pytest tests/test_cloud_identity.py tests/test_upload_guard.py tests/test_desktop_owner.py tests/test_local.py tests/test_cloud_boundary.py`

**完了の条件** 同じ研究室の人は開け、別の研究室には 404 `workspace_not_found` が返る。PC 版の起動、ログイン、更新が変わらない。

**戻し方** RB-5。

### W06-2 すべての窓口で、別の研究室を断る試験

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1（合格の判定は 2） | 1-11、2-7 | 中 | W06-1 | なし。試験と、断る順番 1 か所だけ |

**目的** 窓口が増えた時に、分離の試験がなければ CI が失敗するようにする（TN-01）。

**いまの動き** 2182ba24 の API には、`cloud` で、道と方法の組が 106 ある。32 の窓口は、道ではなく本文か問い合わせの中で、ほかの番号（画像、解析の版、仕事、メッセージ）を、合わせて 64 か所で受ける。

**変えるもの** `tests/route_access_cases.py`（新規。表だけ）、`tests/test_route_access.py`（新規）、`api/region_enqueue.py` の `enqueue_region`（答えをそろえる）、`docs/ci.md`。

**仕様**
- アプリを `cloud` の設定で作る（`Settings(…, runtime="cloud")` を直接作る。DB は SQLite でよい。`tests/test_cloud_app.py` の `service()` と `signed_in()` が使える）。鍵は試験の中で作る（`tests/statements.py`）。ログインなしで答える窓口の一覧は、W06-1 の `tests/test_cloud_identity.py` にもあり、増やす時は両方を直す。K7 が外した窓口は、一覧に出ないので、表にも書かない。解析（公開画像 BBBC039 の 4 枚と、公開された輪郭）、解析の版、仕事、数値表、AI へのメッセージ、画像の取り込みと、初期の版の解析（BBBC013 の 1 枚）を、作業プロセスの処理で 1 度だけ作る。別の研究室には、番号だけが違う同じものを置く。依頼のたびに、DB の行を元へ戻す。
- 表 `CASES` は `(方法, 道の型)` から、本文、問い合わせ、期待を引く。型の一覧は `app.routes` から作り、表と 1 つでも違えば失敗する（足りない行と、なくなった行の両方）。表は、標準ライブラリーのほかは読み込まない。番号は `"{field}"` のような名前で書き、試験が入れる（W23 が同じ表を使えるように）。
- 4 人で依頼する。

| 依頼する人 | 期待 |
|---|---|
| 作った本人 | 401、403、404 以外（中身の足りない版への依頼は 409 や 422 でよい） |
| 同じ研究室の人 | 本人と同じ状態 |
| 別の研究室の人 | 404。本文は `{"detail": "…_not_found"}` だけ |
| ログインなし | 401 `session_required` |

- 別の研究室の人の試験では、本文を正しい形にする。形の誤りは持ち主の確認より先に 422 になり、分離を確かめたことにならないため。422 が返ったら失敗にする。別の研究室の人とログインなしの人の後で、DB の行が 1 つも変わっていないことも見る（ファイルは比べない）。本人と同じ研究室の人の答えには、別の研究室の番号が 1 つもない。
- 番号のない窓口（`/v1/session`、`/v1/workspaces`、`/v1/ai/*`、`/v1/plans/preview`、`/v1/intake/inspect`）は、別の表 `OPEN` に理由と期待を書く。`GET /v1/workspaces` は、自分の研究室の解析だけを返す。`/v1/health` と `/v1/ready` はログインなしで開く。
- `/v1/internal/*` は、別の表 `INTERNAL` に置く。票か ID トークンがなければ、401 か 403 になる。いまは、この道の窓口がないので空。
- 道に番号が 2 つ以上ある窓口（いまは 15）：自分の解析の番号の後ろに、別の研究室の実在する番号、でたらめな番号、自分の番号を入れる。前の 2 つは 404、自分の番号は 404 以外になる。窓口は表から選ぶので、足すものはない。
- 本文と問い合わせの番号：`app.openapi()` から、名前が `id`、`ids`、`…_id(s)`、`…_fields`、`reuse_revision`、`target_revisions`、`left_out` の項目と、番号の形（型 `Id`）の項目を集め、表 `FOREIGN` と照らす。色、領域、依頼の番号のように行の番号ではない名前は、理由とともに `NO_NUMBERS` に書く。`id`、`ids`、`run_id`、`parent_id` は、行の番号の名前にもなるので、名前の全体か、窓口と名前で書く。どちらにもない名前が増えると、失敗する。別の名前のただの文字列と、辞書のキーになる画像の番号（`backgrounds`、`metadata` など）は、集まらない。
- 契約に出ない窓口（`include_in_schema=False`）は、番号を集められないので、`OPEN` か `INTERNAL` になければ失敗する。
- `FOREIGN` の項目ごとに、自分の解析への依頼に、別の研究室の実在する番号を入れた時と、でたらめな番号を入れた時で、状態が同じになる。どちらも成功しない。自分の番号を入れた時は、答えが違う（番号が確かめられている証拠）。`detail` のコードの違いは許す（番号は、推測できない UUID のため）。
- 送った時には誰も見ない番号（道の版が使われる `reuse_revision` など）は、`unread` に理由を書く。3 つの番号で答えが同じで、仕事ができる時は、その終わり方も、別の研究室の番号とでたらめな番号で同じになる。計算機が見る番号（`recipe.nucleolar_revision_id`）は `later` に書き、自分の番号の時だけ終わり方が違うことも見る。持ち主のほかはすべて合う核小体を断ることは、`test_a_job_takes_no_nucleoli_of_another_laboratory_that_fit_in_every_other_point` で見る。
- 本文の番号をすべて別の研究室のものにした依頼（画像と、その画像の結果の組）も、でたらめな番号の時と同じ状態で断られ、何も変えない。
- `reuse_revision` の答えも、この決まりに合わせる（持ち主の違う番号は、ない番号と同じ 409 `parent_revision_unavailable`）。

**手順** 1. 表を作り、`cloud` の窓口の行をすべて埋める（106。番号のある 97 と、`OPEN` の 9）。2. 4 人の試験を通す。3. `FOREIGN` の 32 の窓口を埋め、違いが出た所を直す。4. `docs/ci.md` に、窓口を足した時の手順を 1 行書く。

**試験** `tests/test_route_access.py` の `test_every_route_has_a_case`、`test_four_callers`、`test_a_second_number_in_a_path_belongs_to_the_first`、`test_ids_in_bodies_answer_like_unknown_ids`、`test_a_body_that_is_all_about_another_laboratory_answers_like_unknown_ids`。コマンド：`uv run --extra cloud pytest tests/test_route_access.py`。TN-01 の本番の分は、W23 が同じ表を使い、2 つの試験用の研究室で行う。

**完了の条件** 別の研究室からの依頼が、すべての窓口で断られる。表にない窓口を足すと、CI が失敗する。

**戻し方** 試験だけなので、いらない。

### W09-1 ログイン、最初の画面、アカウント

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-11 | 中 | W02、W03-1、W05-1、W06-1 | なし。PC 版の画面は変えない |

**目的** 研究者が、説明を読まずに Web サービスに入り、画像を入れるか、前の解析を開けるようにする。

**決まり**（2026-12-26、オーナーの判断）
- ログインは Google だけ。メールアドレスの欄、番号のメール、利用の申請、招待は置かない。はじめての人は、お問い合わせ（`web/lib/contact.ts`）からオーナーへ連絡し、オーナーが管理ページで登録する。
- 登録のない Google アカウントは、そのことだけを画面に出す。人を作らず、オーナーにも知らせない。
- ログインの画面は、白地に「Google でログイン」を 1 つと、下に 4 つの色素の蛍光の色（案 2）。顕微鏡の写真は使わず、LP の見た目にも合わせない。

**変えるもの**
- `web/lib/web-session.ts`（新規）：このタブが誰のものか。ほかのタブへの知らせ、残した記録の消し方。`web/lib/web-account.ts`（新規）：誰がログインしているか、ログインの入口の住所、失敗の文、行き先。`web/lib/analyses.ts`（新規）：解析のカードに出すもの。それぞれの試験。
- `web/components/workspace/entry/`（新規）：`LoginScreen`、`HomeScreen`、`AnalysisCard`、`NewAnalysis`、`AccountScreen`、門の `CloudScreen` と、どの画面を開くかを決める `CloudWorkspace`。`web/app/{login,account,workspace}/page.cloud.tsx`、`web/app/page.cloud.tsx`。
- `web/components/workspace/review/ConnectedWorkspace.tsx`：最初の画面で選んだ画像を受け取る。`cloud` では、右上に「アカウント」、テスト環境では「テスト環境」を出す。
- `web/lib/api.ts`、`services/app-worker/src/index.ts`：依頼に、このタブの人と研究室を付け、入口が比べる。中継サービスの `me` は、人の番号 `user` も返す。
- `scripts/cloud_stack.py`、`apps/web/playwright.cloud.config.ts`、`apps/web/cloud-tests/entry.spec.ts`（新規）、`test:cloud`、CI の `web`。

**仕様**

| 画面 | 住所 | 出すもの |
|---|---|---|
| ログイン | `/login/?next=` | 見出し「ログイン」、「Google でログイン」、「はじめての方は お問い合わせ」。下に、395 から 770 nm の DAPI、GFP、mCherry、Cy5 の蛍光を、波長の目盛りの上に図として出す（極大の上に、色素の名前と波長。飾りなので、読み上げに出さない） |
| 登録がない | `/login/#unknown=` | 「ログインできません」、メールアドレス、「このアカウントは登録されていません。」、「Google でログイン」、「利用の登録は お問い合わせ」 |
| 最初 | `/` と `/workspace/`（解析が 1 件もない時） | 枠の中に「新しい解析」、1 文の説明、「フォルダーを選ぶ」、「画像を選ぶ」、読める形式。上の帯は、名前とアカウントだけ |
| 解析 | `/` と `/workspace/` | 上の帯に「解析を検索」、「新しい解析」（メニュー：フォルダーを選ぶ、画像を選ぶ）、アカウント（メールアドレスの 1 文字目の丸。1 台を何人かで使う時に、誰がログインしているかが分かる）。下に解析のカード。最後に使った順に、「今日」「今週」（日曜日から）「12 月」「2025 年 11 月」の見出しで分ける |
| アカウント | `/account/?next=` | メールアドレス、研究室、役割、AI への送信、「ログアウト」 |

- **毎日の入口**（2026-12-30、オーナーの判断。前の「画像をここに入れる」の画面と、できあがりの例は、宣伝やデモに見えるため、なくした）：宣伝の言葉、顕微鏡の写真、例の図、確認や注意書きを置かない。表にはしない。
  - 上の帯は高さ 64 px（スマートフォンは 2 段で、1 段目が 56 px）。名前は 20 px。解析の画面の帯も同じ高さと位置にし、解析を開いても名前が動かない。文字は 14 px、青は `#1f5fd0`、地は白。
  - カード：図（16:10 の枠）、名前（1 行。長ければ「…」）、「4 群・実験 3 回・画像 60 枚」（動物なら「6 匹」。1 回だけなら書かない）、時刻（今日は 15:02、今週は曜日、ほかは日付）。
  - 図がまだない時は、群の名前を並べた空の軸。名前が入らなければ 2 行、それでも入らなければ斜めにして縮め、とても多い時は間を抜く。動いている時は、段階と数を解析の画面の言葉で、棒と一緒に出す（15 秒ごとに読み直す）。何も動いていない時は、同じ所に、図がない理由を灰色の文字で書く：「画像：なし」「核の検出：未実行」「核の検出：失敗」（一部なら「失敗 2 / 9 視野」）「核の検出：中止」「核：未採用」（見つかった核を、まだ採用していない）「図：未作成」「図の作成：失敗」「図：なし」。状態だけを書き、注意も指示もしない。図がある解析では、動いているもの（「核を検出中 3 / 9」）と、図より後の検出の失敗を、群と画像の数の代わりに書く。このページが送っている画像は「ファイルを取り込み中 2 / 6」。ほかの画面が送り始めて終わっていない取り込みは「画像の取り込み：途中」（いま送っているかは、サービスには分からない）。
  - 名前の左の青い点：この人がまだ見ていない図。開いて見えている解析が持つ、終わった図のうち最も新しいものの番号を、このブラウザーに人ごとに残し（`cytellect.seen`）、ログアウトで消す。それより新しい図があれば点を出す。記録がなければ出さない。時刻は比べない：離れる前に頼み、後で終わった図も、新しい図である。
  - 「戻る」と再読み込み：検索と、一覧を動かした所を元に戻す。履歴に残すのは番号だけで、言葉はこのタブの記録に人ごとに置き、ログアウトと、別の人が入る時に消す。検索の言葉を変えたら、一覧の先頭に戻る。
  - 一覧に画像を入れて始めた解析は、履歴に自分の項目を持つ。「戻る」で一覧が出て、画像の送信は裏で続く。その間は、名前、カードのリンク、「新しいワークスペース」も、ページを離れずに開く。裏の解析は、画像を送り、読み終わり、核の検出がサービスの待ち行列に入るまで残す。研究者の答えが要る時（核の染色が分からない、失敗した）は、検出を始めずに閉じる。決めるのは、解析の画面が持つ状態だけ。ほかの画像を入れれば、別の解析が始まる。ページを閉じるか再読み込みすれば、送信は止まる（前と同じ）。
  - ブラウザーのタブの名前は「{解析の名前} | Cytellect」（PC 版も同じ）。
  - 枠を先に出し、カードの中身は、窓に近づいて 0.15 秒とどまった時だけ読む（最初に見えているものは待たない）。読んだものは、一覧がある間は `updated` が変わるまで使う。なくなった解析（404）は、読み直さない。図が来ても、何も動かない。同じ図は取り直さない。画面に戻った時に、一覧を読み直す。
  - 群と実験回は、「実験」の設計があればそこから、なければ「統計」で付けた群から数える。名前から読んだだけで、まだ保存していない案は出さない。
- **段階的な読み込み**（2026-12-31、オーナーの判断。目標は [PF-09](tests.md#速さ)）：
  - 書き出したページが、帯、「新しい解析」、カード 6 枚分の置き場所を持つ。スクリプトもサービスも待たずに見え、名前と図は、その場所に入る。動く飾り、割合、待つことの説明は出さない。5 秒たっても答えがなければ、上の余白に「サービスに接続中…」とだけ書く。何も動かさない。
  - `me`、一覧、最初の 15 件のカード（`GET /v1/workspace-cards?newest=15`）は、ページの先頭の `<link rel="preload">` が、スクリプトと同時に頼む。人が分かるまで、研究室のものは何も見せない。入口は、API の答えに、誰のものかを `X-Cytellect-Account` で書く。人が分かる前に頼んだ答えは、`me` が言った人のものと同じ時だけ使い、違えば捨てて頼み直す。残りのカードは、同じ時に近づいたものを 1 回で頼む。
  - 待つ間の操作は、答えが来ても失わない：打った検索の言葉と焦点、開いたメニュー、選んでいる途中のファイル（入力欄を、入れ替わる部分の外に置く）、送った位置、押した「再接続」の焦点。
  - 前に見せた一覧をブラウザーに残し、次に開いた時に先に出す形も作って試し、採らなかった。別の人の一覧を見せないためには、`me` を待つ必要がある。API が起きていれば、一覧は `me` とほぼ同時に届くので、名前は早くならない。早くなるのは、図と、API が止まっている時だけで、研究の内容をブラウザーに残すことに見合わない。
  - ログインしていない人は、入口が、ページを出さずに `/login/` へ移す。前は、`/` のスクリプトを全部読んでから移っていた。ほかのサイトのリンクから来た時は、ブラウザーがログインの Cookie を送らないので、印（`__Host-cytellect-here`）だけがあれば画面を出す。
  - 入口が、ページと一緒に `me` と一覧を流し込む形も比べた。早くなるのは、往復 1 回分まで。API が起きていれば、スクリプトが動き始めるほうが遅いので、手元で約 0.05〜0.1 秒。小さいので、仕組みの少ない `preload` にした。
  - 字形も、組み立ての時に、中身で変わる名前になる（`fonts.css` が、リポジトリの中の場所で指す）。入口の字だけの小さいファイル（595 kB を 128 kB に）も試した。枠も名前も早くならず（7 回の中央値で差がない）、はじめての時の字形が 0.2〜0.4 秒早く揃うだけなので、採らなかった。
  - DB の接続は 5 分で古くなる（`pool_recycle`）ので、10 分ごとの定期処理の間に開いた人は、新しい接続を待つ。増えるのは約 0.02 秒（手元。往復 0〜5 ms、暗号化なし）なので、変えない。

  手元で測った値（ミリ秒。50 Mbps、1440 × 900、解析 200 件。左が直す前、右が後）：

  | 開き方 | 往復 | 枠 | 押せる | 名前 | 最初の図 | 依頼 | 量 |
  |---|---|---|---|---|---|---|---|
  | はじめて、API は起きている | 40 | 604 → 153 | 604 → 481 | 604 → 576 | 1,838 → 1,059 | 63 → 29 | 1,227 → 1,176 kB |
  | 同じ | 150 | 1,143 → 383 | 1,143 → 710 | 1,143 → 747 | 2,771 → 1,340 | 63 → 29 | 1,227 → 1,176 kB |
  | 2 回目、API は起きている | 40 | 381 → 107 | 381 → 120 | 381 → 219 | 1,612 → 674 | 63 → 16 | 173 → 113 kB |
  | はじめて、API の起動に 8 秒 | 150 | 8,926 → 365 | 8,926 → 866 | 8,926 → 8,065 | 10,458 → 8,577 | 63 → 29 | 1,227 → 1,176 kB |
  | ログインしていない、はじめて | 150 | 1,301 → 548 | 1,553 → 733 | — | — | 31 → 15 | 837 → 779 kB |

  起動の直後の「名前」は、API の起動の時間がそのまま残る。1 回ずつの値で、ほかの作業も動いている計算機なので、0.3 秒ほど揺れる。サービスの上では、まだ測っていない。
- **解析の画面の開き方（提案。まだ変えていない）**：手元で 2 視野の解析を開くと、最初の画像は、往復 40 ms で 0.88 秒、150 ms で 1.89 秒に出た。待っているのは、1 つずつ順に出す 8 回の依頼：`me` → `ai/status` と `analysis-spec` → `session` → 解析、`region-fields`、`adopted-results` → `selection` → `channel-assignments` → `field-links` → 最初の画像。中身が前の答えによるのは、最後の画像だけ。
  1. 住所の番号が分かった時点で、`me` と、上の読み出しの全部を同時に頼む。往復は 8 回から 3 回になり、最初の画像は、往復 40 ms で約 0.6 秒、150 ms で約 1.1 秒と見込む（計算。測っていない）。
  2. 枠（帯、左の一覧、画像の場所）をすぐに出し、`region-fields` が来たら、左の一覧と最初の画像を出す。染色、採用した結果、右の設定は、来た順に、その場所に入れる。
  3. それでも足りなければ、上の読み出しを 1 つの答えにまとめる窓口を作る。`selection` と `analysis-spec` は、いま 2 回ずつ読んでいるので、先に 1 回にする。
- ログインは、見出し 28 px、Google のボタンの高さ 68 px と文字 20 px、下の文 16 px。蛍光は、波長の目盛りの上の図。
- **ログインの入口は 1 か所**：画面は `signInAddress(next)`（`GET /v1/auth/web/google/start?next=`）を開くだけで、方法を知らない。サービスは、入れたら `next` へ、入れなければ `/login/?next=…#unknown=<メールアドレス>` か `#failed=<コード>` へ戻す。`#` の後ろはサーバーにも記録にも届かず、画面は読んだらすぐ住所から消す。中継サービスの側は [W29](#w29-google-のログイン)。
- 戻る先 `next` は、この住所の `/workspace/` と `/account/`（問い合わせ文字列を含む）、`/login/?done` だけを受ける。ほかの値は `/` にする。
- 新しい解析の名前は、画像の入っていたフォルダーの名前。フォルダーが 1 つに決まらなければ「{YYYY-MM-DD} の解析」。
- **1 つのブラウザーを何人かで使う時**：ログインは、ブラウザーのすべてのタブで 1 つ。
  - ログインとログアウトを、ほかのタブに知らせる。見えるようになったタブは `me` を読み直す。人か研究室が替わっていたら、中身を捨ててから開き直す。
  - 画面からの依頼には `X-Cytellect-Account: <人の番号>.<研究室の番号>` を付ける。いまのログインと違えば、入口が 409 `account_changed` で断り、API に送らない。
  - ログアウトした時と、別の人が入った時に、ブラウザーに残した記録（選んだ画像の名前、書いた目的）を消す。AI へ縮小画像を送るかどうかは、人ごとに残す。
  - ブラウザーの「戻る」で前のままの画面が戻る時は、隠してから空で出し、`me` の答えを待つ。
- 作業の途中でログインが切れたら、選んだ画像と保存していない輪郭ごと画面を残し、いちばん上の 1 行に「ログインの期限が切れました。」と「ログイン」を出す。「ログイン」は別のタブで開き、`/login/?done` に戻って、そのタブを閉じる。ブラウザーが閉じさせない時は「ログインしました」「このタブを閉じると、元の画面で続けられます。」と「解析の一覧」を出す。同じ人が入り直すと、1 行は消え、元のタブで続けられる。
- 画像は、答えを待っている間も、解析の一覧でも受け取り、解析の画面に渡す。解析の画面を読み込めない時は、画像を持ったまま「再接続」を出す。ログインとアカウントの画面では、何も起こさない。
- 読めなかったカードは空けておいて、自分で読み直す。
- `me` の答えを待つのは 15 秒まで。届かなければ、置き場所の代わりに、理由と「再接続」を出す。Cookie を受け取らないブラウザーでは、そのことを書く。
- WCAG 2.2 の AA。押す所の高さは、スマートフォンで 44 px 以上、上の帯はほかで 40 px 以上。幅 320 px でも、横に動かさずに読める。動く飾りは置かない。
- 蛍光の形の出典は、[オープンソースの表示](../../oss.md#web-サイトの部品と素材)。
- `scripts/cloud_stack.py` は、画面、入口、中継サービス、API、保管先、取り込みを読む台を手元でつなぐ。解析は動かさない。Google の代わりのページ（`http://127.0.0.1:8972`）で人を選ぶ。研究室 2 つ、人 3 人と、登録のない人 1 人。
- W09-2 が残した文を、`cloud` の時だけ替える：AI へ送り直す時の「課金される場合があります」は「今月の枠を使う場合があります」。「お問い合わせください」で終わる文の横に、リンク「お問い合わせ」。`waitJob` の「作業の保存期限を確認してください」は「処理が見つかりません。画面を再読み込みしてください。」。

**試験**
- `web-session.test.ts`、`web-account.test.ts`、`analyses.test.ts`、`services/app-worker/src/index.test.ts`（別の人のタブからの依頼を断る）。
- `apps/web/cloud-tests/entry.spec.ts`：`cloud_stack.py` の上で、キーボードだけでログインして元の住所へ戻る、登録のない人、フォルダーを落として解析を作りカードで開く、ログアウトでほかのタブも空になる、眠っていたタブが別の人の研究室に登録できない、「戻る」、期限切れ（選んだ画像、描いた範囲、開きかけの解析が残る）、待っている間に落とした画像、解析の画面を読み込めない時、解析を開いても名前が動かないこと。`home.spec.ts`：順と見出し（夜中の 0 時、年の変わり目）、カードの中身（新しい図、検出中、多い群、長い名前、読めなかった図）、検索、メニュー、200 件、「戻る」と再読み込み、強制カラー、答えが来る前の枠（使えること、5 秒後の 1 行、何も動かないこと、人が分かるまで何も見せないこと、スクリプトの前に打った検索の言葉が残ること）、先に届いた一覧を、後から分かった別の人に見せないこと、ログインしていない時の移り先と、2 回目に部品を取り直さないこと。`tests/test_workspace_cards.py`：カードの答え（件数によらない問い合わせの数、別の研究室、実行の選び方。SQLite と PostgreSQL）。どの幅でも、押す所が重ならない。画面ごとに、幅 1920、1440、1100、390、320 px と拡大 200 % で、axe、押す所の高さ、横にはみ出さないことを確かめる。
- コマンド：`pnpm --filter @cytellect/web build:cloud`、`pnpm --filter @cytellect/web test:cloud`

**完了の条件** 5 つの画面を、実際の入口、中継サービス、API の上で通した。キーボードだけで操作できる。オーナーが画面を見て、この形でよいと答えた。

**戻し方** RB-5。

**注意** `Secure` の Cookie は、`http://localhost` では Chromium が受け取る。`http://127.0.0.1` やほかのブラウザーでは確かめていないので、手元の試験は `localhost` と Chromium に限る。

### W09-2 Web サービスの文言

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-11 | 小 | W02 | なし。`cloud` の時だけ別の文を使う |

**目的** Web サービスの画面に、「この PC での解析は続けて使えます」のような、PC 版だけに当てはまる文を出さない。

**いまの動き** 失敗の文は `web/lib/api.ts:115-440` の 1 つの表にあり、PC 版と、自分のサーバーの版の 2 通りしかない。PC、管理者、オーナー、招待、インストーラーなどを含む文が、この表に 36 ある。AI の状態の文は `web/components/workspace/AiSettings.tsx:46-62`、`:80-84`。

**変えるもの** `web/lib/cloud-messages.ts`（新規）、`web/lib/api.ts`（`errorCodeMessage`、`aiLimitMessage`、`errorMessage`）、`web/components/workspace/AiSettings.tsx`、`web/lib/workspace/run-progress.ts`（工程に `waiting` があれば、進み具合にその文を出す）、`web/lib/cloud-messages.test.ts`（新規）、`docs/web.md`。画面のフォント（「ぱ」が入る）。`scripts/ci_changes.py`、`tests/test_ci_changes.py`、`docs/ci.md`（契約だけを変える PR でも、この試験を動かす）。

**仕様** `cloud` では、`errorCodeMessage` と `errorMessage` が、いまの表より先に `CLOUD_MESSAGES[code]` を見る。`{日付}` を埋めて返す `cloudMessage(code, date)` を通して読む。`ApiError` でない失敗は `api_unreachable` の文にする。文の置き場所は 2 つに分ける。PC 版でも起きる失敗は、いまの `web/lib/api.ts`。Web サービスだけの失敗は、`cloud-messages.ts`。[契約 §8.3](contracts.md#83-失敗のコード)の文のうち Web サービスだけのものと、後の作業が足すコードの文も、後者に入れる。PC 版でも起きる `worker_interrupted`、`job_time_limit`、`region_exclusion_requires_ids_and_reason` は、いまの表に文がない。PC 版の表示を変えないように、ここでは `cloud-messages.ts` にだけ入れる。公開デモの案内（`showcase_*`）は、`cloud` の表から外す。`cloud-messages.ts` の表は、ほかの作り方では空になり、文は PC 版と公開サイトのファイルに入らない。

| コード | 文 |
|---|---|
| `api_unreachable` | サーバーに接続できません。通信の状態を確認してください。 |
| `origin_or_csrf_invalid`、`local_host_required`、`local_origin_required`、`invitation_invalid` | 依頼を確認できませんでした。画面を再読み込みしてください。 |
| `proposal_service_disabled` | AI（解析提案・考察）：停止中 |
| `proposal_budget_reconciliation_required` | AI（解析提案・考察）：点検中 |
| `proposal_access_revoked` | AI（解析提案・考察）：利用停止。お問い合わせください。 |
| `proposal_quota_exhausted`、`proposal_allowance_exhausted` | 今月の AI（解析提案・考察）の枠を使い切りました。再開日：{日付} |
| `proposal_service_budget_exhausted` | 今月の AI（解析提案・考察）は、サービス全体の上限に達しました。再開日：{日付} |
| `proposal_provider_context_length_exceeded` | AI への入力が長さの上限を超えました。指示を短くしてください。 |
| `proposal_service_unauthorized`、`_misconfigured`、`_version_mismatch`、`_request_incompatible`、`_unavailable`、`proposal_response_invalid`、`proposal_model_unavailable`、`proposal_provider_*` のうち上にないもの | AI のサービスに問題があります。続く場合は、お問い合わせください。 |
| `cellpose_remote_failed`、`_output_invalid`、`_unreachable` | 核小体・細胞の検出に失敗しました。もう一度実行してください。 |
| `cellpose_remote_disabled` | 核小体・細胞の検出：停止中 |
| `upload_body_limit` | 送る内容が大きいため、受け付けられません。 |
| 待っている工程の理由（`jobs.waiting`） | `budget`「待機中：今月の計算枠（全利用者の合計）を使い切りました。枠が戻ると、自動で始まります（遅くとも {日付}）。」、`paused`「待機中：点検中です。終わると、自動で始まります。」、`large`「待機中：ほかの大きい画像の解析が終わると、自動で始まります。」、`workers`「待機中：解析の計算機に接続できません。つながると、自動で始まります。」、`storage`「待機中：画像の保管先に接続できません。つながると、自動で始まります。」。上の行と視野の一覧には始めの部分だけを出す：「待機中：今月の計算枠」「待機中：点検」「待機中：ほかの大きい画像の解析」「待機中：解析の計算機に接続できません」「待機中：画像の保管先に接続できません」 |
| `stored_file_damaged` | 保存した画像か結果を読めませんでした。お問い合わせください。 |
| `image_reader_changed`（K5-1） | この画像は、いまの版では開けません。画像は保存されています。お問い合わせください。 |
| `cellpose_runtime_missing`、`cellpose_model_missing`、`_identity_mismatch`、`_integrity_failed`、`cellpose_gpu_unavailable`、`cellpose_remote_url_invalid`、`_rejected`、`_version_mismatch`、`_revoked`、`_quota_exceeded`、`_auth_required`、`fiji_not_configured`、`fiji_temporary_path_invalid`、`_too_long` | 検出を実行できませんでした。続く場合は、お問い合わせください。 |
| `japanese_font_not_installed`、`sans_serif_font_not_installed` | 図を作成できませんでした。続く場合は、お問い合わせください。 |
| `figure_font_glyphs_unavailable` | 選択した書体では図中の一部の文字を表示できません。図の言語とラベルを確認してください。 |

- 日付がない時は「再開日：来月 1 日」にする。`lab_closing` の断りには日付がないので、「この研究室の利用は終わりました。見ることと書き出しができます。」にする（日付は W07-3 が足す）。
- `aiStatusText` は `cloud` では 3 つだけ：使える「解析提案・考察：利用可」、使えない「AI（解析提案・考察）：停止中」、確かめられない「AI（解析提案・考察）：確認できません」。状態を読んでいる間は、何も出さない。Docker とトークンファイルの説明、「利用状態を確認」「サービスの対応を確認」のボタンは出さない。確かめられない時の「接続を確認」は残す。
- 待っている工程の理由は、画面の上の行と、視野ごとの表示に出す。上の行では、動いている工程がなければ先頭に（例：「待機中：点検 · 核 · 0/18 視野」）、あれば最後に置く。検出の後に続ける操作を選んでいる間は、上の行はいまの「核の検出が終わりしだい…」のままで、理由は視野ごとの表示だけに出る。`waiting` がない工程と、文のない値の工程は、いまの表示のままにする。

**試験** `web/lib/cloud-messages.test.ts`（`NEXT_PUBLIC_CYTELLECT_WEB_MODE` を `cloud` にして読み込む）：`messages`、`CLOUD_MESSAGES`、契約 §8.3 の表の全部のコードと、どの表にもないコードについて、出る文に「この PC」「このPC」「管理者」「オーナー」「Docker」「Windows」「招待」「インストーラー」「デスクトップ」「端末」「ローカル」と、導入した人だけができる操作の言葉（「セットアップ」「接続先」「フォント環境」など）が含まれない。契約の表のコードは、契約の文のとおりに出る。`aiStatusText` の全部の状態も同じ。待っている理由の 4 つの値と、値がない時、知らない値の時の表示。ほかの作り方では、どの文も変わらない。コマンド：`pnpm --filter @cytellect/web test`、`uv run pytest tests/test_web_font_subset.py`

**完了の条件** 「PC で続けられます」という文が、Web サービスの画面に出ない。

**戻し方** RB-5。

### W13-1 登録の処理を 1 つの関数にまとめる

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-12 | 中 | K2-2、K4-3 | 動きは変わらない |

**目的** 画像 1 視野を登録する処理を、PC 版の窓口と、保管先から受け取る窓口（W13-3）で共有する。

**前の動き** 同じ手順が 2 つあった。`api/regions.py` の `upload_region_field`（チャンネルごとの TIFF）と、`api/region_ome.py` の `upload_ome`（1 つの OME-TIFF）。どちらも、受信、ハッシュ値、同じ依頼の確認、読み取り、上限の確認、DB への登録を、別々に書いていた。

**登録する所と、まとめる範囲**（2026-12-28 のコードで確かめた）

| 所 | 登録 | 理由 |
|---|---|---|
| 染色ごとの TIFF（`upload_region_field`）、OME-TIFF（`upload_ome`） | `register_field` | 受け取るものと読み方のほかは、同じ手順 |
| 旧形式の 3 染色（`api/app.py` の `upload_field`） | 受信（`receive`）と失敗の答え（`refusing`）だけを共有する | 行の中身と確認の順番が違い、同じ依頼を見分ける番号がない。Web サービスでは登録しない窓口 |
| 作り物の画像（`api/app.py` の `synthetic`） | なし | N4 で、窓口ごと消した |
| 取り込み（`worker/imports.py`。どの形式のファイルも読む） | 別のまま | 解析の台が、読み終えたファイルと行を持っている。容量は受け取る時に数え終わっていて、台が仕事をまだ持っているかを同じ取引で確かめ、前の画像との入れ替えもまとめて行う。共有するのは `next_position` だけ |

**変えるもの** `api/registration.py`（新規）、`api/regions.py`（2 つの窓口。受け取って渡すだけ）、`api/region_ome.py`（読み取りと画素の大きさの窓口が残る）、`api/app.py`（旧形式の画像と CSV の窓口）、`api/upload_guard.py`、`tests/test_registration.py`（新規）、差し替える先の名前が変わる試験。

**仕様**

```python
FIELD_LIMIT = 256 * 1024**2          # 1 視野のファイルの合計

@dataclass(frozen=True)
class OmeInput: client_upload_id: str | None = None; display_name: str | None = None      # 染色ごとの画像では RegionFieldInput

def receive(folder, uploads) -> dict: ...            # <スロット>.tif に書き、書いたファイルから {"sha256", "bytes"} を測る
def refusing(store, unreadable): ...                 # with で囲む。失敗を、決まった答え（413、422）に替える
def register_field(store, settings, touch, wid, fid, draft, sent, inputs) -> dict: ...    # draft は store.files.draft(...)（K4-3）
def receive_field(store, settings, touch, wid, sent, uploads) -> dict: ...                # PC 版の 2 つの窓口
```

順番は、前と同じ：(1) 受け取りながら数え、合計が 256 MiB を超えたら 413 `field_upload_limit`。(2) `client_upload_id` があれば、取引の中で、同じ番号の行を探す。指紋が同じならその行を返し、違えば 409 `region_upload_id_conflict`。(3) 取引の外で読み取り、`image_info` を作る。(4) `draft.publish()` を 1 回呼び、ファイルを最後の場所に置く。(5) 取引の中で (2) をもう一度確かめ、上限（413 `workspace_limit`）と種類（409 `workflow_kind_mismatch`）を見て、行を足す。`position` は、`next_position(conn, wid)`（K2-2）で決める。(6) 行を足した時だけ `draft.keep()` を呼ぶ。

- `inputs` は、手元のファイルから測った値。送り手の申告は入れない。
- 新しく作ったかどうかは、`draft.kept` でわかる。
- 指紋の作り方は、染色ごとと OME で違う。どちらも、前の文字列のまま変えない（保存済みの行と比べるため）。
- `workspaces.bytes` は `bytes = bytes + <合計>` と SQL の中で足す（DB-03）。
- 染色ごとの画像では、中身と名前が同じで `identity_source` だけが違う画像も、前と同じく、既存の画像を返す。
- 確定の答えが届かず、成否がわからない時（`CommitUnanswered`。K2-2）は、ファイルを消さない。行のないファイルは、夜間の掃除（K16-2）が消す。
- 受け取る前の確認（`upload_guard.py`）と、受け取った後の読み書き（CSV の取り込みを含む）は、スレッドで行う。前はイベントループの中で待ったので、画像を読む間とロックを待つ間、ほかの依頼も止まった。始めた登録は、依頼が取り消されても終わりまで進む。
- `draft.publish()` の戻り値を、`fields.storage` に入れる（PC 版では `null`）。保管先の失敗（`files.STORAGE_FAULTS`）は、読めない画像（422）に替えずに通す（K5-2）。
- 配列を書かない引数 `keep_arrays` と、行を足す直前に呼ぶ `confirm` は、使う所と一緒に W13-3 が足す。

**試験** `tests/test_registration.py`：登録済みの公開画像 7 通り（8・16 ビット、1 色から 4 色、輪郭、OME、大きさ）で、保存したファイル、ハッシュ値、行。窓口を通した時と、手元のファイルから直接登録した時で同じ。各段の失敗で何も残らず、同じ依頼をやり直せる。同じ依頼を 2 つ同時に送ると 1 件。18 件を同時に登録して、`workspaces.bytes` と `position` が合う。画像を読む間も、ほかの依頼に答える。取り消した依頼が、行だけ、ファイルだけを残さない。既存の `tests/test_region_upload_idempotency.py`、`tests/test_upload_guard.py`、`tests/test_region_ome.py`、`tests/test_files.py`、`tests/test_capacity.py`。SQLite と PostgreSQL の両方で行う。コマンド：`uv run pytest tests/test_registration.py tests/test_region_upload_idempotency.py tests/test_upload_guard.py`

**完了の条件** PC 版の答え、保存するファイル、DB の行が変わらない。

**戻し方** RB-1（PC 版は、直した新しい版を出す）。

### W13-2 選んだファイルを保管先へ直接受け取る

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-12 | 中 | K5-1、K7、W06-1、R2 | 答えと動きは変わらない。ファイルを置く所を 1 つの部品に分ける |

**2026-12-29：[どんな画像も開く設計](../open-any-image/plan.md)の R4 から、画面はどのファイルも取り込みで送る。画像ごとの受け付け（`uploads`、`complete`）は、呼ぶ画面がないので作らない。** 取り込みの窓口を Web サービスでも開き、ファイルの中身だけを保管先へ直接受け取る。読むのは W13-3、画面は W14-2。

**目的** 研究者が選んだファイルを、形式も大きさも問わず、API を通さずに保管先へ受け取る。

**いまの動き** `PUT …/imports/{iid}/files/{number}?offset=` が、ファイルを 64 MiB ずつ API で受け、`workspaces/<解析>/imports/` に書く（`api/imports.py`）。クラウドでは、入口と Cloud Run を通せる本文が 32 MiB までで、コンテナのディスクも残らない。`POST …/imports` は `REMOVED_ROUTES` にある。

**変えるもの** `api/imports.py`（届いたファイルの置き場所を `Arrivals` に分ける。PC 版の分は `LocalArrivals`）、`api/cloud/arrivals.py`（新規）、`api/cloud/objects.py`（分けて送る形、`incoming_key`）、`api/cloud/files.py` の `connect_files`、`api/cloud/app.py`、`tests/fake_s3.py`、`tests/test_cloud_arrivals.py`（新規）、`tests/route_access_cases.py`、`packages/contracts`、`web/lib/generated.ts`、`web/lib/cloud-messages.ts`（使わない `upload_*` のコードを消す）。移行は足さない。

**仕様**

1. 次の窓口は、PC 版と同じ関数で動き、答えと断り方も同じ：`POST`・`GET …/imports`、`GET`・`DELETE …/imports/{iid}`、`GET`・`POST …/files`、`DELETE …/files/{number}`、`start`、`arrangement`、`PUT …/reading`。`PUT …/files/{number}` は `cloud` では登録しない。量は、いまと同じに、告げた大きさを `workspaces.bytes` に足して `check_room` で比べる。`cloud` では、ディスクの空き（`disk_full`）を見ない。
2. `cloud` だけの窓口は 2 つ。どちらも、解析の持ち主と、取り込みがその解析のものであることを、いまの窓口と同じ順に確かめる。ファイルが一覧にないか外してあれば 404 `import_file_not_found`。

   | 窓口 | 依頼 | 答え |
   |---|---|---|
   | `POST …/imports/{iid}/addresses` | `{"numbers": [0, 1, …]}`（1 から 100 個） | 200 `[{"number", "received", "url_expires", "parts": [{"offset", "bytes", "url", "headers"}]}]` |
   | `POST …/imports/{iid}/arrived` | `{"numbers": [0, 1, …], "contents": ["…", null, …]}`（1 から 1,000 個。`contents` は、送った中身の SHA-256。[W14-3](#w14-3-中身で見分けて続きから送る)。なくてもよい） | 200 `[{"number", "received", "bytes"}]`（いまの `ReceivedView`） |

   - `parts` は、まだ届いていない分だけ。1 つのファイルにつき、始めの 32 個まで。送り終えたら、また尋ねる。何も残っていなければ空。
   - 1 回で送る大きさ（取り込みの答えの `piece_bytes`）は、`cloud` では 16 MiB。それ以下のファイルは 1 回の PUT（`if-none-match: *` と `content-type` を付ける）、大きいファイルは、分けて送る形（マルチパート）の 1 つずつ。分けた 1 つの `headers` は空。64 MiB より小さくするのは、遅い回線で進み具合が止まって見えず、切れた時に送り直す分も減るため。
   - `received` は、届いた大きさ。`arrived` の後に `received` が `bytes` より小さければ、足りない分がある。画面は、もう一度 `addresses` を尋ねる。失敗のコードにはしない。
   - 同じ依頼は、何度しても同じ答えになる。
3. 名前は `incoming/<研究室>/<取り込み>/<番号>`。同じ番号のファイルをもう一度送る時（読めなかったファイルの選び直し）は、後ろに `-<何回目か>` を付ける。1 つの名前には 1 回しか書けないため。ファイル名は入れない。
4. `arrived` がすること。大きいファイルは、部分がそろっていれば 1 つにまとめる。まとまったものの大きさを保管先に尋ね、告げた大きさと同じなら `imports.storage["<番号>"]` に書く：`{"key", "codec": "none", "bytes", "stored_bytes", "sha256": null}`（選び直したものは `"copy"` も）。同じ回のものがもう記録されていれば、書き換えない（別の窓が先に記録し、台が読んで圧縮していることがある。K5-3）。違えば、保管先から消し、届いていないものとして答える。前に送ったものがあれば、記録を替えた後に消す。1 回の依頼の分を、1 つの取引でまとめて書く。
   - まとめるのは、大きさを確かめた部分だけ（番号と `ETag` で指す）。その間に部分が替わったか失われれば（R2 は、送り直した部分が途中で切れると、前のものも失う）、保管先が `InvalidPart` で断る。届いていないものとして答え、送った分は残す。
   - 記録したもの以外は、`received` を `bytes` より小さく答える。保管先が 1 つのファイルだけ断った時（429 など）も同じで、ほかのファイルは記録する。全部断られた時は 503。
   - `files` と `storage` は、ファイルが 1 万個あると 1.6 MB と 0.9 MB になる。`addresses` と `arrived` は、尋ねられた番号の分だけを SQL の中で取り出し、書き込む。DB から API への量は、1 万個の取り込みで `arrived` 1 回（4 個）が 4.9 MB から 4 kB、`addresses` 1 回（16 個）が 2.4 MB から 4 kB になった（PostgreSQL で測った）。読む仕事（W13-3）も `note()` で書く。
   - 大きさの違うものを消すのは、保険。消す直前に別の窓が正しいものを送ると、それを消す余地が残る。R2 の `DeleteObject` には条件を付けられないので、閉じ切れない。大きさを署名に含め、確かめた部分だけをまとめるので、違う大きさのものは、ふつうは生まれない。
   - `sha256` は、読む時（W13-3）に分かる。それまで `null`。
   - 分けて送る形の番号（`UploadId`）は DB に置かず、保管先に尋ねる。2 つの窓が同時に始めたら、先に始まった方を使う。
5. 取り込みやファイルを外した時は、保管先のものも消す。消せなくても成功にする（残りは K16-2 が消す）。
6. `received`（`GET …/files`）は `imports.storage` から答える。16 MiB を超えて届いていないファイルがある時だけ、保管先に、届いた部分を尋ねる。ほかの計算機の窓が、続いているかを見るため。全部の部分が届いていても、`arrived` で記録するまでは `bytes` より小さく答える。最後の部分を送った窓が閉じても、次に同じファイルを選んだ窓が `arrived` を呼べる。
7. 置き場所の部品（`Arrivals`）が持つのは、場所を用意する、届いた大きさ、もう一度受け取る、外す、全部を消す、の 5 つ。PC 版は、いまのフォルダーをそのまま使う。

**手順** 1. `Arrivals` に分ける（PC 版の試験を変えずに通す）。2. `fake_s3.py` に分けて送る形。3. `objects.py`。4. 2 つの窓口。5. 型を作り直し、分離の表に 2 行足す。

**試験** `tests/test_cloud_arrivals.py`（SQLite と PostgreSQL）
- 告げる、住所、PUT、`arrived`、`start` まで。0 バイト、16 MiB ちょうど、それより 1 バイト大きいもの、3 つに分かれるもの。保管先の中身が、送ったものと 1 バイトも違わない。
- 途中で止め、もう一度尋ねると、届いた分の住所は出ない。同じ `arrived` を 4 つ同時に呼んでも、記録は 1 つ。
- 大きさの違うものは、届いたことにならず、消える。選び直したファイルは新しい名前になり、前のものは届いた後に消える。
- TN-03：住所は、その 1 つのファイル（部分）にだけ使え、15 分で切れる。名前に、ファイル名と研究室の名前が入らない。別の研究室の取り込みの住所は出ない。
- `cloud` に `PUT …/files/{number}` がない。PC 版に 2 つの窓口がない。いまの `tests/test_imports.py` が、変えずに通る。
- コマンド：`uv run --extra cloud pytest tests/test_cloud_arrivals.py tests/test_imports.py tests/test_cloud_app.py tests/test_route_access.py`

**完了の条件** 選んだファイルが、API を通らずに、1 バイトも違わずに保管先に届く。通信が切れても、送り直すのは 1 つの部分まで。

**戻し方** RB-5。

**注意** 画像を本文で受ける 3 つの窓口（`POST` の `/v1/intake/inspect`、`…/region-fields`、`…/region-fields/ome`）は、W13-3 が `cloud` から外した（`api/cloud/app.py` の `REGISTRATION`）。ブラウザーの試験（W09-1）も、画像を本物の道で入れる：`cloud_stack.py` が、保管先（`tests/fake_s3.py`）と、取り込みを読む台を持つ。

### W13-3 取り込みを解析の台で読む

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-12 | 大 | W13-2、K12-3、K5-2 | コードを 2 つに分ける。動きは変わらない |

2026-12-29 に書き直した。前の形（1 視野ずつの受け付けを、東京で読んで登録する）は、取り込み（R4、#424）の前に書いたもので、呼ぶ画面がないので作らない。

**目的** 保管先に届いたファイルを、CPU の台で読み、PC 版と同じ画像にする。読めた画像から、順に画面に出る。

**いまの動き** `worker/imports.py` の `Pass` が、DB の読み書き、画像のファイルの置き場所、ファイルを開くプロセス（`cytellect_analysis.importing`）の見張りを、1 つのクラスで行う。台は DB の住所を持たないので、このままでは動かない。束は種類 `import` を断る（`api/cloud/bundle.py`）。

**変えるもの**
- 移行 `0021_cloud_imports`：`jobs.run_seconds`（取り込みの 1 回の上限。ほかの仕事では空）と、表 `waiting_fields`（終わりを待つ画像。PC 版では空）。
- `api/import_book.py`（新規）：`Pass` のうち、DB を知る半分。何を読むかを決める、見つかった画像を足す、進み具合を書く、終わりの入れ替え。
- `worker/imports.py`：ファイルを開くプロセスを見張る半分が残る。
- `api/cloud/reading.py`（新規）：台の窓口 `reading` と、画像のファイルの置き場所。`api/cloud/worker_routes.py`、`bundle.py`、`outputs.py`、`job_queue.py`、`objects.py`。
- `worker/cloud/reading.py`（新規）、`worker/cloud/runner.py`。
- `analysis/import_words.py`：「このパソコンのメモリー」のように PC 版だけに当てはまる文の、Web サービスの言い方。
- `tests/test_cloud_reading.py`（新規）と、名前の一覧を持つ試験。

**分け方** 1 つのコードを、両方の版で使う。

| 半分 | すること | PC 版 | Web サービス |
|---|---|---|---|
| 帳簿（`Book`） | 決める：読む物の一覧、どの画像がどれと入れ替わるか。書く：取引、画像の行、進み具合、入れ替え、仕事の終わり | 同じプロセス | 決めるのは台、書くのは API |
| 読み取り（`Pass`） | プロセスを起こす、見張る、上限、時間とメモリーを増やしたやり直し、見えたものを集める | 同じプロセス | 台 |

- 2 つの間を通るのは、JSON にできる値だけ。帳簿は、呼び出しの間に何も覚えない。1 回の読み取りの始めに分かっていたこと（`base`：`revised`、`choices`、`forms`）は、読み取りの側が持ち、終わりに返す。
- 画像の番号は、読み取りの側が決める（ファイルを送る前に要るため）。戻ってきた画像は、前の番号のまま。帳簿は、番号がその解析の、その取り込みのものかを確かめる。
- 画像のファイルの置き方だけが、2 つの版で違う。PC 版は、いまのとおり、行を書く直前に置き場所へ動かす。Web サービスは、先に保管先へ送り、届いたことを確かめてから行を書く。

**仕様**
1. 仕事の種類は `import`、`pool` は `cpu`。1 つの解析では、同時に 1 件だけ渡す（`claim_import` と同じ。新しい画像の色の名前は、前の画像から決まるため）。順番は、その場で頼んだ仕事と同じ。`accept_analysis` が偽でも渡す。
2. `start` の答えは、ほかの仕事と同じ形で、行は `jobs` と `workspaces` だけ、`files` は空。読む物は `reading` で聞く（[契約 §6.4](contracts.md#64-台が呼ぶ窓口)）。
3. 台は、届いたファイルを、手元の作業フォルダーへ全部取ってから、プロセスを起こす。プロセスは、どの読み方でも、すべてのファイルの頭を見て、名前と隣のファイルから組を決めるので、一部だけでは、PC 版と違う答えになる。取る間に大きさを確かめ、SHA-256 を測って、次の知らせで伝える（`imports.storage` の `sha256`。もう入っていれば比べ、違えば 500 `stored_file_damaged` と同じに扱う）。
4. 手元に入り切らないファイルは、一覧の順に入る分だけを読み、残りは、名前と理由（1 回に読める大きさを超えた）を画面に出す。壊れたファイルとは言わない。
5. 画像が 1 つ見つかるたびに：(1) `outputs` で、ファイルの名前、大きさ、ハッシュ値を伝え、住所をもらう。(2) 送る。(3) `reading` で伝える。API は、全部のファイルが届いていることを確かめ、1 つの取引で行を足す。同じ番号の画像がもうあれば、何も変えない。ほかの画像と入れ替わるものは、`waiting_fields` で終わりを待つ。台が替わっても、読み方と組み合わせが同じなら（ファイルを足しても、外しても）、次の台はそれを使い、読み直しも送り直しもしない。
6. 進み具合、組ごとに見えたもの、使わなかったものは、PC 版と同じ間隔（0.5、2、15 秒）で伝える。ただし、`cloud` では 0.5 秒を 2 秒にする（1 回ごとに、サービス全体の書き込みの順番を待つため）。
7. 答えの `continue` が偽なら、台は止まる（取り消した、解析を消した、別の試行に替わった）。`now` の `revised` か `listed` が変わっていれば、PC 版の `_look_out` と同じに決める：やり直しの読み取りは譲り、外されたファイルを読んでいる時は、読み取りを始めからにする。
8. 終わりは、PC 版の `finish` と同じ中身を 1 つの取引で行い、最後の読み取りなら、同じ取引で仕事も終える（後に来た依頼が、終わった仕事に付かないように）。どの画像がどれと入れ替わるかは、台が先に決め、番号だけを送る。取引の中では、保管先に聞かず、行は DB の中で移す。そのため、費用に使う秒数も、この知らせに入れる。台は、この答えだけを長く待つ（10 分を 5 回）。台は、続けて `finish` を呼び、API は、もう終わっているので `accepted` だけを返す。
9. 1 回の実行の上限は、取り込みごとに決める：1,500 秒 + 告げた大きさ ÷ 毎秒 10 MB + ファイル 1 つにつき 2 秒。4 時間まで。ほかの仕事の上限は変えない。1,500 秒は、1 つのファイルに、PC 版と同じ時間（2 回目は、応答のないまま 1,200 秒）を渡せるように取った。大きさに比例させるのは、全部のファイルを取り、読み、面を送るため。毎秒 10 MB は、遅い時でも足りるように小さく取った値で、測って直す。値は、仕事を作る時、待つ間にファイルが増えた時、途中で返した時に、`jobs.run_seconds` に入れる（`claim` は、この列だけを読む）。残り 60 秒で、いま開いているものを止め、`finish` に `error: "import_paused"` と `carried`（足りなかったものなど）を入れて返す。仕事は待ち行列へ戻り、回数は数えない。`carried` は `jobs.payload` に置き、次の台が続ける。
10. 時間が来た時に開いていたファイルを「時間が足りない」とするのは、そのファイルだけで、台の時間の 9 割を使った時だけ（次の台でも同じになる）。そうでなければ印を付けず、次の台が早いうちに読む。続けて 3 台で何も進まないか、ファイルを取り終える前に 2 回続けて時間が来たら、仕事を失敗（`job_time_limit`）にし、分けて選ぶことを文で勧める。保管先につながらない時は、定期処理の試しを待って続け、続けて 20 回（およそ 3 時間）で失敗にし、もう一度読むことを勧める。
11. ファイルを開くプロセスの上限と、渡す環境変数は、PC 版と同じ決まり。時間とメモリーを増やしたやり直しも、台の 4 GiB の中で行う（計算機の空きメモリーからは決めない。台の中からは、計算機全体の量が見えるため）。
12. 使わなくなった画像のファイル（PC 版の `_without_pixels`）は、`cloud` では消さない。`labs/` は 14 日間消せず、行がある間は `storage` が指しているので、同じ画像がまた要る時は、そのまま使う。解析を消す時に、一緒に消える。

**止まった時** どれも試験にする。

| 場面 | 起きること |
|---|---|
| 台が、2 つの知らせの間に消える | 期限（240 秒）の後、待ち行列へ戻る。足した画像は残り、次の台が続きを読む。送っただけで行のないファイルは、名前のないものとして残り、夜間の掃除が消す |
| 答えだけが失われ、同じ知らせがもう一度届く | 画像、進み具合、終わりのどれも、1 回分のまま |
| 読む間に、ファイルを外す | 開いている時は、読み取りを始めからにする。ほかの画像は残る |
| 読む間に、組み合わせか読み方を変える | 終わりの取引で気づき、`more` を返す。台は、新しい一覧をもらって続ける |
| 読む間に、解析を消す | 次の知らせで止まる。行は足されない |
| 1 つの試行に、2 つの台が答える | 2 つ目の `start` は断る（K12-2）。期限が切れた後の古い試行の知らせは 409 で、何も変えない |
| 保管先につながらない | `storage_unavailable` で戻し、回数は数えない |

**手順** 1. この節と契約。2. `Pass` を分ける。PC 版の試験を変えずに通す。3. API の側（`Book` と窓口）。4. 台の側。5. 試験。

**試験** `tests/test_cloud_reading.py`（保管先は `tests/fake_s3.py`）
- 登録済みの公開画像（`fixtures/public/formats` の 6 つの形式、TIFF、組になるファイル）を、台のプロセスで読み、PC 版と、行と画素が 1 つも違わない。
- 上の表のすべての場面。保存した画像のうち、開けないものがない。
- 台は、束と票のほかに何も持たない。別の研究室の画像の番号を送っても、行は変わらない。
- PC 版：`tests/test_import_worker.py`、`test_import_steps.py`、`test_import_rules.py`、`test_import_answers.py`、`test_imports.py` を、変えずに通す。
- コマンド：`uv run --extra cloud pytest tests/test_cloud_reading.py tests/test_import_worker.py tests/test_import_steps.py`

**完了の条件** 同じファイルから、PC 版と同じ画像が、読めた順に出る。どこで止まっても、画像が欠けず、2 つにならず、続きから終わる。

**公開の途中と、記録**
- 公開は、API を台より前に置く。数分の間は、前の版の台が新しい API に話しかける。台は `start` で、話せる `reading` の版を伝える。版が違う台には取り込みを渡さず、失敗にもしない。定期処理の試しで、新しい台が読む。読んでいる途中で API が替わった時も同じ。
- 約束（`reading` の依頼と答えの形）を変える時は、`api/cloud/reading.py` の `VERSION` を増やす。
- 入口がまだ `reading` を通さない時（404）は、保管先につながらない時と同じに待つ。
- 失敗の理由は、API の記録に、仕事の番号、コード、例外の型、止まったコードの場所で残す。ファイルの名前と例外の文は、台も API も書かない。画像にならなかったファイルは、理由ごとの件数だけを残す（`import_left`）。

**戻し方** RB-5。`("POST", "/v1/workspaces/{wid}/imports")` を `REMOVED_ROUTES` に戻すと、新しい取り込みを受け付けない。

**注意**
- 最初の画像は、全部のファイルを取り終えるまで出ない。組ごとに取れば早くなるが、読み取りは、どの読み方でも全部のファイルの頭を見て、隣のファイルも自分で開く。そのためには、頭とハッシュ値を外から渡せるように、`cytellect_analysis.importing` を変える（別の作業）。
- DB から出る量（手元の PostgreSQL、2026-12-29、合成の 3 色の重ね撮り）：新しい画像は 1 枚に約 8 KB、読み方を変えて全部を読み直すと 1 枚に約 20 KB。10,000 枚の読み直しでは、始めに約 80 MB、終わりに約 77 MB。`ask` の答えは 1 つ 10 MB まで、`end` の依頼は 2.3 MB、API のメモリーは終わりに約 230 MB 増える。入れ替えの取引は 7〜9 秒で、その間、ほかの書き込みは待つ。およそ 2,000 枚までは、だれも気づかない。4,000〜7,000 枚を一度に入れ替えると、ほかの書き込みが 10 秒の待ちの上限に届き、もう一度試すよう答える。テスト環境で、1,000 枚の入れ替えの時間を測る。
- 1 つの取り込みは、組ごとに見えたもの（`seen`、1 組に約 0.8 KB）を 1 回の依頼で送るので、およそ 35,000 組を超えると、本文の上限（30 MiB）で止まる。
- 台のディスクは、Modal の文書では、指定しなければ 1 台につき 512 GiB まで（[公式の説明](https://modal.com/docs/guide/resources)、2026-12-29 に確かめた）。東京の保管先からの速さは、まだ測っていない。台の側の手間（取りながら SHA-256 を測って書く）は、手元の計算機の中だけの通信で、1 GB に 1〜2 秒だった（2026-12-29、1 GB を 1 つ、125 MB を 8 つ、2 MB を 500）。実際の時間は、ほぼ、保管先からの通信で決まる。
- 長い取り込みのために、`Cpu` の `timeout` を最長の取り込みに合わせる。ほかの仕事は、台のプログラムが、仕事ごとの上限を 60 秒過ぎたら自分で終わる。止まった仕事が、台を何時間も使わないようにするため。
- 送られた元のファイルは、読み終えた後に、同じ台が圧縮して移す（K5-3）。

### W14-1 画像の確認をブラウザーで行う

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-12 | 中 | W02 | なし。PC 版は、いまの `POST /v1/intake/inspect` を使い続ける |

**2026-12-25：この作業で作ったブラウザーの判定は、[どんな画像も開く設計](../open-any-image/plan.md)の R4 でなくした。** 選んだファイルは、文書など画像ではないと名前で言い切れるものを除き、判定せずに送る。下は、作った時の記録。

**目的** 選んだ画像の種類、大きさ、チャンネル、縮小画像を、送らずにブラウザーの中で調べる。いまは確認のために 1 回、登録のためにもう 1 回送っている。

**いまの動き** `web/lib/workspace/intake-list.ts:80-98` の `judge` が、1 枚ずつ `POST /v1/intake/inspect` へ送る（同時に 1 枚。`:58`）。答えは `api/intake.py:92-113` の `inspect_region_file` が、登録と同じ読み取り処理で作る。ブラウザーで見ているのは、OME の印と、RGB かどうかだけ（`web/lib/workspace/tiff-intake.ts`）。

**変えるもの** `web/lib/workspace/tiff-header.ts`、`tiff-header.test.ts`（新規）、`web/components/workspace/review/ConnectedWorkspace.tsx:159`（`cloud` の時だけ `inspect` を差し替え、`import()` で部品を読み込む）、`web/lib/workspace/intake-list.ts:58` と `intake-list.test.ts`（同時の数を引数にする。`cloud` は 4）、`tests/test_browser_intake.py`（新規）、`.github/workflows/ci.yml` の `web` と `scripts/dev.py` の `web`（この試験を足す）、`scripts/ci_changes.py` と `tests/test_ci_changes.py`（この試験だけを変えた PR でも `web` を動かす）。

**仕様**
- `inspectInBrowser(file, kind): Promise<Inspection>`。いまの `Inspection` と同じ形を返すので、一覧の見せ方は変えない。
- 同時に 4 つまで読む。ハッシュ値のためにファイル全体を読むので、同時に読む合計は 256 MiB まで（1 つなら、これまでどおり 1 ファイルの上限まで）。同じ中身のファイルは、読み終わる順ではなく、一覧の順で先のものを元とする。
- ヘッダーは、BigTIFF を含む TIFF のすべての頁の、幅、高さ、画素あたりの数、ビット数、型、圧縮、色の種類を読む。調べる条件とコードの名前は、`api/region_inputs.py`、`api/region_ome.py`、`packages/analysis` の `images.py` と同じにする：種類、2 次元、1 辺 4,096 画素、8 ビットか 16 ビット、チャンネル 4 つまで、OME の Z と T が 1。32 ビットの整数は `label`、ほかの理由は `unreadable` と、いまのコード。登録が使う tifffile の読み方（切れた表、ImageJ と tifffile の説明文など）にも合わせる。真似るのは、研究者が選ぶファイルに要る分だけにする。tifffile の版が変わるたびに、直す所になるため。
- 縮小画像は、圧縮なし、LZW、Deflate（差分の前処理を含む）の 8、16、32 ビットを、行の帯ごとに読んで作る。大きさと明るさの合わせ方は `api/intake.py` の `_thumbnail` と同じ。タイル、詰めたビット、ほかの圧縮（zstd など）は作らず、欄を空けておく（登録はできる）。
- 画素がファイルの終わりまでに足りない時は `unsupported_or_invalid_region_image`。値の位置がファイルの外にあるタグは、API と同じく、ないものとして読む。
- ブラウザーの判定は案内で、最後に決めるのは API（W13-3）。ヘッダーが正しくても中が壊れているもの（圧縮した画素、メーカー独自の記録）は、登録の時に断られ、その行に理由が出る。
- ブラウザーで答えを決められないファイルは、断らずに登録に任せる。`role` は `image`、`code`、`shape`、`channel_names`、縮小画像は `null` で、一覧では「追加待ち」になる。メーカー独自の形式、違う種類の頁が並ぶファイル（縮小版の頁を含む）、頁の並びが前へ戻るファイル、頁と合わない説明文、2 MiB を超える説明文（OME の XML を含む）、文書型の宣言がある OME、ブラウザーの部品が読めない XML（Python の部品より厳しいので、断る理由にしない）、終わりが切れた圧縮など。
- ヘッダーの数字をそのまま信じない。読む頁は 10,000、タグの値は合計 16 MiB まで。圧縮は 4 KB ずつ渡し、画像に要る大きさまで開いたら止める（Chromium は、渡した分を全部開いてから返すため）。8 ミリ秒ごとに画面へ手を返す。
- `cloud` では `/v1/intake/inspect` を呼ばない。

**試験**
- `tests/test_browser_intake.py`：登録済みの公開画像、`fixtures/public` の TIFF、小さな配列から作った TIFF（BigTIFF、上下の順、RGB、32 ビット、4,097 画素、Z が 2 など）を、API の `inspect_region_file` と、`node` 24 で動かした `tiff-header.ts` の両方で調べ、`role`、`code`、`shape`、`channel_names` が同じ。縮小画像は、画素ごとの差が 1 以下。`node` 24 か `jsdom` がない所（CI の `python-tests`）では飛ばし、`web` の仕事と `dev.py check web` で動かす。この 2 つはファイルを名指しで動かし、`node` 24 か `jsdom` がなければ失敗にする（飛ばしたまま合格にしない）。登録に任せるファイルは、試験の中に名前を書き、それ以外で任せたら失敗にする。動かすのは本物のブラウザーではないので、ブラウザーの XML と圧縮の部品だけに出る違いは、この試験では見つからない（`tiff-header.ts` を変えた時は、Chromium でも比べる）。
- 実装の時に Chromium で比べた結果：公開画像 93 枚は、判定がすべて同じで、縮小画像 87 枚は差がない。手で作った 5,077 ファイル（3 通りの読み方で 15,231 件）は、14,588 件が同じ。ほかは、決めずに登録に任せたものが 500 件、圧縮した画素が壊れていて登録だけが断るものが 142 件、タグの値があり得ないものが 1 件。
- `web/lib/workspace/tiff-header.test.ts`：途中で切れたファイル、位置が輪になった頁の並び、あり得ない数で止まらない。読む量と開く量が決めた範囲に収まる。大きな圧縮を開く間も、画面に手を返す。
- 速さ：42 MB の OME-TIFF で、判定は 5 ミリ秒、縮小画像は 100 ミリ秒以内を目安にする。手元の Chromium（4 枚を 40 回ずつ）では、判定の中央値が 7 ミリ秒で、うち 6 ミリ秒はファイルを 6 か所読む時間。縮小画像まで合わせた中央値は 50〜57 ミリ秒。
- コマンド：`uv run pytest tests/test_browser_intake.py`、`pnpm --filter @cytellect/web test`

**完了の条件** 画像を選んでから「追加」までに、画像を 1 バイトも送らない。

**戻し方** RB-5。

**注意** API の判定の規則か、tifffile の版を変える PR は、`tiff-header.ts` も同じ PR で直す。`tests/test_browser_intake.py` が、食い違いを CI で止める（上に書いた、ブラウザーの部品だけに出る違いを除く）。

### W14-2 保管先へ直接送る

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-12 | 小 | W13-2、W09-1 | なし。同じ依頼を同じ順に送る |

**2026-12-29：書き直した。** 送る順番、同時の数、続きから送ること、届いた画像から出すこと、読めなかったファイルの説明は、いまの画面（`web/lib/workspace/imports.ts`、R4）にもうある。替えるのは、1 つのファイルの中身を運ぶ所だけ。

**目的** いまの画面のまま、Web サービスでは、選んだファイルを保管先へ直接送る。

**いまの動き** `imports.ts` の `sendFile` が、ファイルを `piece_bytes` ずつ `PUT …/files/{number}?offset=` へ送り、答えの `received` から続ける。小さいファイルから、同時に 4 つ。答えがなければ、1、2、4、8 秒待って 5 回まで試し、だめなら理由とともに止まり、つながると続きから始める。

**変えるもの** `web/lib/workspace/file-ways.ts`、`file-ways.test.ts`、`imports-to-storage.test.ts`（新規）、`web/lib/workspace/imports.ts` の `sendFile` と `sendAll`、`import-service.fixture.ts`、`apps/web/cloud-tests/imports.ts`、`imports.spec.ts`（新規）、`docs/web.md`。

**仕様**

1. ファイルの中身の運び方を、1 つの関数にする：`carry(file, at, signal) -> 届いた大きさ`。PC 版は、いまの 1 回の PUT。`cloud` は次の 2 から 4。`sendFile` の繰り返し、開けないファイルの扱い、失敗の分け方、進み具合は、そのまま使う。
2. `cloud`：保管先へ送るのは、いまと同じく同時に 4 つ。ほかに 12 個までのファイルが、住所を尋ねるか、届いたことを伝えている間も、4 つが途切れないようにする。住所は、前の答えを待つ間に要るようになった分をまとめて尋ねる。部分を 1 つ送るたびに、進み具合を足す。
3. 保管先への PUT の失敗は、理由を読めないことがある（切れた住所への答えには CORS のヘッダーがない）。失敗したら、住所を尋ね直す。届いていれば送らない。届いていなければ、新しい住所ですぐに送る。続けて失敗したら、いまの待ち方（1、2、4、8 秒）で待つ。それでもだめな時に、その間もほかのファイルが届いていれば、そのファイルだけを止める。受け取ってから 14 分を過ぎた住所は、使わずに尋ね直す（遅い回線で、断られるだけの送信をしない）。時間は受け取った時から数え、`url_expires` を手元の時計とは比べない。住所が切れたことは、画面に出さない。412 は「もう届いている」とみなす。
4. 送り終えたファイルの番号は、ためて `arrived` に渡す（前の `arrived` の答えを待つ間に終わった分をまとめる）。届いたとみなすのは、`arrived` の `received` が `bytes` と同じ時だけ。足りなければ、少し待って（1、2、4、8 秒と延ばす）、足りない分を尋ねて送り直す。続けて足りないファイルは、それだけを止め、ほかは続ける。
5. 保管先につながらないまま止まった時の文は「画像の保管先に接続できません。通信の状態を確認してください。」（`upload_storage_unreachable`。画面だけのコード）。いまの行に出し、「続ける」で残りを送る。ほかの文は変えない。

**手順** 1. `carry` に分け、PC 版の依頼が前と同じことを、記録と比べる試験で確かめる。2. `cloud` の運び方。3. `cloud_stack.py` の上で、公開画像を送る。

**試験**
- `file-ways.test.ts`：PC 版の依頼の順番、住所、ヘッダー、本文の大きさが、変える前の記録と同じ。`cloud`：切れた住所、答えだけが失われた時、412、途中で変わったファイル、中止、1,000 個のファイル（`addresses` と `arrived` の回数）。
- 取り込みの試験（`imports.test.ts`、`import-orders.test.ts`）を、2 つの運び方の両方で動かす（`imports-to-storage.test.ts`）。
- `apps/web/cloud-tests/imports.spec.ts`：`cloud_stack.py` の保管先（CORS は[契約 §5.3](contracts.md#53-一時的な住所)と同じ）へ、公開画像 18 枚を送り、台が読んで、視野の一覧に 9 枚出る（W13-3）。API への依頼に、画像の本文が 1 つもない。通信を切って画面を開き直し、同じファイルを選ぶと、届いた分を送らない（OS-02）。
- コマンド：`pnpm --filter @cytellect/web test`、`CYTELLECT_WEB_URL=http://localhost:8970 pnpm --dir apps/web test:cloud`

**完了の条件** 同じ画面、同じ文で、選んだファイルが保管先へ 1 回だけ届く。

**戻し方** RB-5。前の版の画面と API を一緒に戻す。

### W14-3 中身で見分けて、続きから送る

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-12 | 小（約 200 行） | W14-2 | あり。選び直したファイルを、中身で見分ける |

**2026-12-31：書き直した。** 前の仕様は、取り込みの設計（[どんな画像も開く設計](../open-any-image/plan.md)の R4）より前のもの。次のことは、どちらの版にも、もうある：届いた分を送らない、足りないファイルの名前を出して「フォルダーを選ぶ」「ファイルを選ぶ」「届いた分だけ読む」「やめる」を並べる、全部届いていれば尋ねずに読む、止まった取り込みの「続ける」、2 つのタブが同じ取り込みを送らない。「核の染色を先に決める」は、作らない。核の色は推して、画像の横で変えるようにした（#498）。

**目的** 送信が途中で切れても、フォルダーを選び直すだけで、届いていないファイルだけを送って終えられる。同じ名前の別の実験や、1 バイトでも違うファイルは、続きにしない。

**いまの動き** 選び直したファイルを、パス、大きさ、更新日時で照らす（`imports.ts` の `signOf`）。1 つ上のフォルダーから選ぶと、届いた分も新しい取り込みとしてもう一度送る。中身だけが違うファイルは、届いたものとみなす。

**変えるもの** `web/lib/workspace/file-content.ts`、`file-content.test.ts`（新規）、`imports.ts`、`file-ways.ts`、`api/imports.py`、`api/views.py`、`api/cloud/arrivals.py`、`apps/web/cloud-tests/resume.spec.ts`（新規）、`cloud-tests/imports.ts`、`docs/generic-regions.md`、`docs/web.md`、[契約 §5.1](contracts.md#51-名前)。

**仕様**

1. 中身は、SHA-256 で表す（`content`）。16 MiB を超えるファイルは、16 MiB ごとの SHA-256 を並べたものの SHA-256。ブラウザーは、ファイル全体をメモリーに置かずに 1 つの SHA-256 を計算できないため。
2. `cloud`：画面は、送るために読んだ中身から計算し、`arrived` の `contents` で伝える。API は `imports.storage` に置く。API はファイルを読まない。`local`：API が、手元のファイルから計算する。同じファイルは 1 回だけ読む。
3. `POST …/imports/{iid}/files/known`（どちらの版にもある）：`{"files": [{"bytes", "content", "number"}]}`（1 から 1,000 個）に、中身が同じ、届いているファイルの番号を、すべて（1,000 個まで）、同じ順に答える。`number` は、パス、大きさ、更新日時が同じファイルの番号。その中身が同じか、中身を誰も伝えていない時は、この番号だけを答える。台がファイルを読んだ後は、16 MiB までなら、台の `sha256` を使う。ブラウザーが伝えた値と違えば、伝えた値を消す。
4. 選び直したファイルを、取り込みのファイルと、フォルダー名とファイル名で対応させる。いくつもあれば、パスの終わりが最も長く同じもの。フォルダーから取り出して選んだファイル（「ファイルを選ぶ」）は、名前、大きさ、更新日時が同じものが 1 つだけある時、それ。決まらないものには、対応がない。
5. 選んだもの全体を、続きとみなすのは、対応するファイルが 1 つ以上あり、そのすべてが同じ時だけ。届いているファイルは中身が同じこと、足りないファイルは大きさと更新日時が同じこと。1 つでも違えば、全体を新しい取り込みにし、足りないファイルは名前を残したまま足りないままにする。次の日の実験は、同じフォルダー名とファイル名が並び、空のチャンネルは中身まで同じになる。推測で足りない場所に入れると、別の画像でも気づけない。2 回届いた画像は、見えて、外せる。
   - 続きになる：同じフォルダー、1 つ上か下のフォルダー、更新日時を保った写し（Windows のエクスプローラー、macOS の Finder）。足りないと書かれた 1 つのファイルを、フォルダーから取り出して選んだ時。
   - もう一度、全部を送る：更新日時が変わった写し、名前を変えたフォルダー、1 つでも変わったファイルを含むフォルダー。更新日時は、ブラウザーが答えるミリ秒のまま比べる。FAT の USB メモリーや ZIP を通ると 2 秒の単位に丸められるので、変わったとみなす。
   - 対応のないファイルは新しいファイル。止まった取り込みの行から選んだ時は、その取り込みに加える。
   - 画像にならなかったファイル（途中で切れたものなど）は、違っていてもよい。写し直したものが代わりになる。
   - 見分けられないもの：フォルダーの名前を入れ替え、大きさも更新日時も同じで（ZIP から取り出したものなど）、対応する届いたファイルが 1 つもない時。前の版と同じに、足りない場所に入る。
6. 中身を照らしている間に「中止」した時は、渡したファイルを「続ける」で送れるように残す。照らすのに時間がかかる時（合わせて 200 MB から）は、いまの行に「届いたファイルと照合中：3 / 36」と出す。
7. 期限はない。住所は切れたら尋ね直す（W14-2）。分けて送った部分は保管先に 7 日残る。検証環境では、解析が 24 時間で消えるので、取り込みも一緒に消える。
8. ハッシュ値を計算できないブラウザー（HTTPS でない住所の PC 版）では、届いているファイルも更新日時で比べる。

**手順** 1. 契約と API。2. 取り込みの試験に、仕様 5 の場合を足す。3. 画面。4. `cloud_stack.py` の上で OS-02。

**試験**
- OS-02：`apps/web/cloud-tests/resume.spec.ts` で、公開画像 18 視野、36 個の途中（20 回目の PUT の後）に保管先への通信を切り、画面を開き直し、フォルダーを選び直す。届いていたファイルへの PUT が 0 回、視野が 18、保管先が受け取った中身の SHA-256 が元のファイルと一致する。
- 同じ所で：更新日時を保った写しを、1 つ上のフォルダーから選ぶ。1 バイト違うファイルを含むフォルダー。全部届いてから画面を閉じた時。2 つのタブ。どの取り込みにも属さないファイル。
- `imports.test.ts`、`import-orders.test.ts` を、2 つの運び方で（W14-2）。その中で、写し、集めたフォルダー、名前を入れ替えたフォルダー、次の日の実験などを乱数で選び、別のファイルの場所に入らないことと、足りないファイルが黙って失われないことを確かめる。`tests/test_imports.py`、`tests/test_cloud_arrivals.py` で `files/known`。
- コマンド：W14-2 と同じ。

**完了の条件** 通信を途中で切っても、足りないファイルだけを送り直して完了する。

**戻し方** RB-5。`imports.storage` の `content` は、前の版が読まない。

### K13-3 編集を 1 回の依頼で送る画面

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-13 | 中 | K13-2 | 切り替えを切ったままマージする。PC 版で有効にするのは P1-1 |

**目的** 輪郭を直してから新しい輪郭が見えるまでを 0.1 秒以内、数字が変わるまでを 1 秒以内にする。

**いまの動き** 1 回の修正（`web/lib/workspace/use-workspace-runtime.ts:1152` の `editMask`）で、24 回以上の依頼を送る。

| 順 | いまの依頼 | 替わるもの |
|---|---|---|
| 1 | `checkCurrent`（`:421`）：採用状態と染色設定を読む（2 回） | 依頼の `selection_version` と `channel_assignment_version` を、API が取引の中で確かめる |
| 2 | `assertSelection`：採用状態をもう一度読む | 同上 |
| 3 | `POST …/current`：採用中の版を直す | API が同じ取引で行う |
| 4 | `POST …/region-edits`：解析の仕事を作る | 依頼の中で、触った部分だけ測り直す |
| 5 | `GET …/jobs` を 1.2 秒ごとに読む | 応答を待つだけ |
| 6 | `GET …/region-result`：測定値と、画像全体の輪郭を読む | 応答の測定値と、変わった輪郭 |
| 7 | `POST …/selection`：新しい版を採用する | API が同じ取引で行い、応答に入れる |
| 8 | `refresh`（`:331`）：解析全体の読み直し（15 回以上） | 手元の 1 視野だけを直す |

**変えるもの**
- `web/lib/workspace/corrections.ts`、`corrections.test.ts`（新規）：応答を手元の表示に反映する関数。
- `web/lib/workspace/api-adapter.ts`：`correctRegions`。いまの `editMask`（`:439`）と `correct`（`:420`）は、切り替えが切れている時のために残す。
- `web/lib/workspace/use-workspace-runtime.ts`：`editMask`、`correct`、`travel`（元に戻す、やり直す）。
- `web/components/workspace/review/ReviewImageCanvas.tsx`、`ConnectedWorkspace.tsx:1138-1139`、`PairStage.tsx:189-190`：保存中の輪郭の表示。
- `api/views.py` の `SessionView` と `api/app.py:292`、`api/local.py:220-228`：`corrections`（真偽。`fast("corrections")` の値）。`web/lib/api.ts`：`busy_try_again` の文（いまは Web サービスの `cloud-messages.ts` だけにある）。`channel_assignments_changed` の文は、もうある。

**仕様**
1. 切り替え。解析を開く時に読む `GET /v1/session` の `corrections` が真の時だけ、新しい道を使う。偽か、項目がなければ、いまの道を使う。
2. 依頼は `POST /v1/revisions/{rid}/region-corrections` の 1 回。形は K13-2 が決める。使う項目は、`field_id`、`region_set_id`、`operation`（`add`、`replace`、`split`、`merge`、`delete`、`exclude`）、`ids`、`polygon`、`reason`（`exclude` だけ。いまの文）、`expected_mask_revision_id`、`selection_version`、`channel_assignment_version`。
3. 応答の `results`（対象ごとの新しい版、測定値 `report`、測定の設定 `config`、変わった輪郭、消えた番号）、`selection`、`dropped`（親が変わって使えなくなった結果）を、次のように反映する。
   - 輪郭：いまの一覧から `changed` と `removed_ids` の番号を除き、`changed` を足して、番号順に並べる。ほかの輪郭は同じ配列を使い回す。
   - 測定値：`report` と `config` は、いまの `region-result` と同じ値なので、`readResult`（`api-adapter.ts:261-275`）と同じ形に組み立てる。読んだ結果の控え（`resultCache`）にも入れる。
   - 採用状態：アダプターの `selection` を応答の値に替える。`dropped` の対象は「未測定」にする。
   - 画像、ほかの視野、設定は読み直さない。`refresh` を呼ばない。
4. 保存を押したら、描いた線をすぐ手放し、閉じた輪郭として見せる（線の種類は、採用済みと区別する破線）。`delete`、`merge`、`replace` は、対象の輪郭を薄くする。変わる視野の数字の横（一覧、表、画像の下の「測定値」）に「更新中」を出し、画像の上の値は、答えが来るまで消す（別の視野を開いて戻った時も同じ）。開いている核ごとの表は、新しい値が届くまで前の行を残し、そう示す。
5. 応答が来たら 4 を実際の輪郭に替える。断られたら、描いた線を編集中の状態に戻し、理由を画像の上の 1 か所だけに出す（「保存できませんでした。ほかの領域と重なっています。…」）。画面の上の赤い行は出さず、画像を動かさない。Backspace と Escape はすぐ効く。理由の枠は、ボタンのほかは押しても画像に届く。戻った線は、はじめの 0.5 秒は点を足さない。409 の時は「保存されている内容が、画面と違います。」と「再読み込み」のボタンを出す（だれが変えたかは分からないので、言わない）。ほかの理由の時は、このボタンを出さない。描いた線は、読み直した後もそのまま保存できる。ただし、直す輪郭が変わっていれば、描き直しを求める。その画像が画面に出ていない時と、候補や前の版を見ていて直せない時は、画面の上の 1 行で知らせ、「開く」で画像に戻るか、「描画を破棄」で捨てる。画像が解析からなくなった時は、その線も消す。
6. 応答が届かなかった時と 503 の時は、同じ依頼をそのまま、もう一度送る。1 回目が保存できていれば、API は何も増やさず、同じ応答を返す（K13-2）。
   - 前の道で受け付けた修正が枠を待っている間（K6-2 の画面）は、同じ輪郭の修正と、元に戻す、やり直すを、いまのとおり断る。待っていた修正をサービスが採用したために 409 になった時は、読み直してから、もう一度だけ送る。ほかに変わったものがあれば、5 の文を出す。
7. 元に戻す、やり直す：控えてある前の結果を使い、`POST …/selection` を 1 回だけ送る。直した領域と一緒に、それから作られていた領域（核なら核小体と核質、核小体なら核質）も、その時に採用していた版を `target_revisions` に入れ、直す前にあったものをすべて戻す。保存の間は、変わる輪郭を薄くし、戻る輪郭を破線で見せる。応答の採用状態に残らない対象は「未測定」にする。
8. 1 つの保存が終わるまで、次の保存は送らない。その間も、次の輪郭を描き、削除し、保存を押せる。押した分は順番を待ち、前の答えの後に、その時の輪郭に対して送る。保存中か、順番を待っている領域は、答えが来るまで、描き直し、分割、結合、削除をできなくし、押したら「この領域は保存中です。」と出す。ほかの理由で直す輪郭が変わっていれば、送らずに 5 のとおり戻す。元に戻す、やり直すは、続けて押した分だけ順番に行う。修正の保存が終わるまでは押せない。測定も、終わるまで押せない。ほかの画像、統計などの画面、染色、色分けは使える。保存の間に別の解析を開いても、修正は終わりまで進む。待つ分は、間をあけずに続けて保存し、その間に統計や測定を始めない。まだ保存していないもの（待っている修正と、断られた線）がある間だけ、画面を閉じる前にブラウザーが確かめる。

**手順** 1. `corrections.ts` と試験。2. `SessionView` の項目と型。3. ランタイムの 3 つの操作。4. 画面の表示。5. 切り替えを入れて、いまの道と結果を比べる。

**試験**
- `corrections.test.ts`：6 つの操作と、核、核小体、核質、細胞の組み合わせで、反映した後の表示用のデータが、同じ版を読み直した時（いまの `refresh`）と同じになる。
- `apps/web/cloud-tests/edit.spec.ts`（新規。公開画像 1 視野）：1 回の修正で `/v1/` への依頼が 1 回だけ。PF-05：保存を押してから輪郭が見えるまで 100 ミリ秒以内、数字が替わるまで 1 秒以内（テスト環境で 20 回測り、95% の値）。断られた時に、描いた線が残る。応答を落とした時に、二重に修正しない。
- 既存の `ReviewImageCanvas.*.test.ts` と、PC 版の作り方での編集の試験。
- コマンド：`pnpm --filter @cytellect/web test`、`CYTELLECT_WEB_URL=http://localhost:8970 pnpm --dir apps/web test:cloud cloud-tests/edit.spec.ts`

**完了の条件** PF-05 を満たす。切り替えを切った時の依頼と動きが、いまと同じ。

**戻し方** RB-5。`CYTELLECT_FAST_PATHS` から `corrections` を外すと、画面も前の道に戻る。

### W16-1 通信の切断とログイン切れ

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-5 | 小 | W09-1、W14-2 | なし。PC 版の知らせは変えない |

**目的** 作業の途中で通信かログインが切れても、描いた輪郭と選んだ画像を残し、その場で続けられるようにする。

**いまの動き** 接続の知らせ（`web/components/workspace/review/ConnectionNotice.tsx`、`web/lib/local-connection.ts`）は PC 版だけで動く。ほかの版では、`web/lib/api.ts:50-53` が失敗を投げるだけで、画面に知らせが出ない。

**変えるもの** `web/lib/api.ts`（`cloudExchange`）、`web/lib/cloud-connection.ts`、`cloud-connection.test.ts`（新規）、`ConnectionNotice.tsx`（中身を `local` と `cloud` で分ける）、`web/lib/workspace/use-workspace-runtime.ts`（`recoverRun`）、`web/lib/workspace/api-adapter.ts`（読む間隔）、`apps/web/cloud-tests/connection.spec.ts`（新規）。

**仕様**
- `cloud` の依頼は、`localExchange` と同じ場所で、答えから状態を決める。答えがない：`unreachable`。401 `session_required`：`session`。ほかの答え：`connected`。依頼した処理には、いまと同じ失敗を投げる。

| 状態 | 知らせ | 理由 | ボタン |
|---|---|---|---|
| `unreachable` | 接続：なし（確認中は「接続：確認中」） | 描いた輪郭と選んだ画像は、この画面に残っています。 | 再接続 |
| `session` | ログイン：期限切れ | 続けるには、ログインが必要です。描いた輪郭は、この画面に残っています。 | ログイン |

- `unreachable` の間は、5 秒ごとに `GET /v1/session` で確かめる（いまの `RECONNECT_INTERVAL_MS`）。見えていないタブでは止める。`session` の間は確かめない。
- 「ログイン」は、新しいタブでログインの入口（W09-1 の `signInAddress`）を開く。Google の画面は、窓の中に出せない。ログインが終わると、W09-1 のタブどうしの知らせが元のタブに届くので、同じ人なら、いまの `onReconnected`（保存状態の読み直し）を呼ぶ。別の人が入った時は、W09-1 のとおり中身を捨てる。W09-1 が上に出す「ログインの期限が切れました。」は、この知らせに置き換える。
- 切れている間も、画像を見る、拡大する、輪郭を描くことはできる。保存を押すと失敗し、描いた線は残る。
- 解析は、切れている間も進む。つながったら、いまの追い方で続きを読む。画像の送信は、W14-2 のやり直しで続く。
- 解析が待っている間に画面を開き直しても、操作できるようにする。いまの `recoverRun` は、解析が終わるまで `busy` のままなので、測定、画像の追加、AI への送信が無効で、中止のボタンも出ない。PC 版では数分で終わるが、Web サービスでは、枠（K6-2）や点検（K20-1）で何時間も待つことがある。`cloud` では、開き直した後も、実行を始めた時と同じように「実行を中止」を出し、保存した結果を見ることと書き出しを使えるようにする。
- 動いている工程がなく、`waiting` の理由で止まっている間は、状態を読む間隔を 30 秒にする。ふだんの 1 秒（`RUN_POLL_MS`）のままだと、1 つのタブで 1 日 86,400 回になり、入口の無料の回数（W03-1 の「注意」）に近づく。

**試験** `cloud-connection.test.ts`：答えと状態の対応。`connection.spec.ts`：RL-02 の一部。輪郭を 3 点まで描き、通信を切り、保存し、つなぎ直すと、同じ線のまま保存できる。Cookie を消してから保存し、新しいタブでログインすると、同じ線のまま保存できる。すべての工程が枠で待っている解析を開き直し、中止できる。その間に状態を読む回数が、1 分に 3 回以下。コマンド：`pnpm --filter @cytellect/web test`、`CYTELLECT_WEB_URL=http://localhost:8970 pnpm --dir apps/web test:cloud cloud-tests/connection.spec.ts`

**完了の条件** 通信とログインが切れても、描いた輪郭が失われない。待っている解析を、開き直した画面から中止できる。

**戻し方** RB-5。

### W16-2 新しい版の知らせと、描きかけの輪郭

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-5 | 小 | W16-1、W03-2、K7 | なし |

**目的** 公開の後も開いたままの古い画面を、作業を失わずに新しい版へ移す（[契約 §10](contracts.md#10-版と互換)）。

**いまの動き** 描きかけの輪郭は、`ReviewImageCanvas.tsx:166` の状態にだけある。読み直すと消える。

**変えるもの** `web/lib/workspace/outline-draft.ts`、`outline-draft.test.ts`（新規）、`web/lib/cloud-version.ts`、`cloud-version.test.ts`（新規）、`web/lib/api.ts`（応答のヘッダーを渡す）、`ReviewImageCanvas.tsx`、`ConnectionNotice.tsx`、`apps/web/cloud-tests/version.spec.ts`（新規）。

**仕様：新しい版**
- API の応答の `X-Cytellect-Version` が、画面の `NEXT_PUBLIC_CYTELLECT_BUILD`（W02）と違う値で 3 回続いたら、`/version.json` を `no-store` で読む。それも画面の版と違う時だけ、知らせを出す。同じなら、60 秒後にもう一度読む。API は画面より先に替わるので（W20-2 の順番）、API の版だけで知らせると、読み直しても古い画面のままになるため。
- `/_next/static/` の部品が読めなかった時（`window` の `error` を、伝わる途中で受ける）も、すぐに `/version.json` を読む。
- 知らせ：「新しい版：あり」。理由「続けるには、画面の再読み込みが必要です。描きかけの輪郭は引き継ぎます。」。ボタン「再読み込み」「後で」。「後で」は 30 分間出さない。勝手には読み直さない。
- 画面の版が `development` の時は、何もしない。

**仕様：描きかけの輪郭**
- 頂点を足すたびに（250 ミリ秒に 1 回まで）、`sessionStorage` の `cytellect.outline.v1` に、解析、画像、対象、版、操作、番号、頂点の列、時刻を書く。1 つだけ持つ。保存できた時と「取消」で消す。画像、名前、測定値は書かない。タブを閉じると消える。
- 同じ解析を開いた時、その画像の、同じ対象と同じ版が採用中なら、描いていた画像を開き、編集中の状態に戻す。画像の上に「描きかけの輪郭：復元済み」、ボタン「保存」「破棄」。
- 版が変わっていたら、線だけを薄く見せ、「描きかけの輪郭：元の輪郭が更新されています」とし、「破棄」だけを出す。古い版への修正を、新しい版に当てないため。
- `sessionStorage` が使えない時は、書かずに続ける。
- `cloud` だけで動かす。

**試験**
- `cloud-version.test.ts`：違う版が 2 回では出ない、3 回で `/version.json` を読む、API だけが新しい時は出ない。
- RL-02（CI）：`version.spec.ts` で、輪郭を 4 点描き、API の代わりが別の版を返し、`/version.json` も替える。知らせが出て、「再読み込み」の後に、同じ 4 点が編集中に戻り、保存できる。W03-2 の、前の版の部品が残っていることも、同じ試験で確かめる。
- RL-02（テスト環境）：W21 の手順で、画面を開いたまま次の版を置く。

**完了の条件** 公開の後も、開いたままの画面が動くか、読み直しを促す。描いた輪郭が失われない。

**戻し方** RB-5。

### W10-2 解析の一覧の画面

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 2 | 2-4 | 中 | W10-1、W09-1 | なし。`cloud` の画面だけ |

**目的** 解析を選んで開き、名前を変え、ゴミ箱に移し、期間内に戻せるようにする。

**いまの動き** 一覧、`/` と `/workspace/` の使い分け、新しい解析の名前は、W09-1 がカードの形で作った（2026-12-26、オーナーの判断。表にはしない。いまの形は 2026-12-30、オーナーの判断）。検索と、最後に使った順もある。名前の変更とゴミ箱がない。

**変えるもの** `web/components/workspace/entry/HomeScreen.tsx`、`AnalysisCard.tsx`、`CloudWorkspace.tsx`、`entry.module.css`、`web/lib/analyses.ts` と試験、`apps/web/cloud-tests/workspaces.spec.ts`（新規）、`docs/web.md`。

**仕様**
- `/?view=trash` はゴミ箱。ほかの住所は [W09-1](#w09-1-ログイン最初の画面アカウント)のまま。

| 画面 | 見出し | 出すもの | 1 件ごとの操作 | ほか |
|---|---|---|---|---|
| 一覧 | 解析 | W09-1 のカード | 名前を変更、ゴミ箱に移動 | リンク「ゴミ箱」 |
| ゴミ箱 | ゴミ箱 | 名前、移動日、消去日 | 復元 | 「消去日を過ぎた解析は、画像と結果を含めて完全に消えます。」。リンク「解析」。空の時は「ゴミ箱：空」 |

- 並びは `updated`（なければ `created`）の新しい順、検索はいつも上の帯に置く（どちらも W09-1 で済み）。
- 名前を変更：そのカードの名前が欄「名前」になり、「保存」「取消」。Enter で保存、Esc で取消。1〜100 文字でなければ「名前は 1〜100 文字で入力してください。」。
- ゴミ箱に移動：尋ねずに移し、「「{名前}」をゴミ箱に移動しました。」と、ボタン「元に戻す」を、次の操作まで出す。`DELETE /v1/workspaces/{wid}` を使う。動いている解析は API が取り消す（K16-1）。
- 復元：`POST …/restore`。成功したら「「{名前}」を復元しました。」とリンク「開く」。404 なら「保存期間を過ぎたため、復元できません。」とし、一覧を読み直す。
- 開いている解析が、ほかの画面でゴミ箱に入った時は、次の依頼が 404 になる。「解析が見つかりません。」と、リンク「解析」を出す。
- ゴミ箱からすぐに完全に消す操作は置かない（保管先の 14 日の削除の防止があるため）。

**試験** `workspaces.spec.ts`：名前を変えて読み直す、移して元に戻す、ゴミ箱から復元して画像が開く、2 つの画面の片方で移すともう片方に案内が出る、キーボードだけで全部できる。画面は `design:ux-copy` と `cytellect-screen-check` で確かめる。コマンド：`pnpm --filter @cytellect/web test`、`CYTELLECT_WEB_URL=http://localhost:8970 pnpm --dir apps/web test:cloud cloud-tests/workspaces.spec.ts`

**完了の条件** 期間内なら、画面から元に戻せる。

**戻し方** RB-5。

### W11-1 メンバーと招待（中継サービスと入口）

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-6 | 中 | W05-2、W06-1 | 変わらない |

**目的** 研究室の代表と管理が、メンバーを招き、外し、役割を変えられるようにする。いまは、オーナーが `/admin` で行うしかない（W05-2）。2026-12-26 のオーナーの判断では、ログインの画面に招待を置かない。研究室の中の招待を作るかどうかは、この作業を始める前に確かめる。

**変えるもの** `services/proposal-worker/migrations/0009_lab_invitations.sql`（新規）、`relay/auth-store.ts`、`relay/lab-members.ts`、`lab-members.test.ts`（新規）、`relay/web-entrypoint.ts`、`relay/web-sessions.ts`、`services/app-worker/src/route.ts`、`src/index.ts` と試験。

**仕様**

```sql
CREATE TABLE lab_invitations (
  id TEXT PRIMARY KEY CHECK (length(id) = 36),
  lab_id TEXT NOT NULL REFERENCES labs (id),
  email TEXT NOT NULL,
  role TEXT NOT NULL CHECK (role IN ('admin', 'member')),
  invited_by TEXT NOT NULL REFERENCES users (id),
  created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
  accepted_at INTEGER, cancelled_at INTEGER
);
CREATE UNIQUE INDEX lab_invitations_open ON lab_invitations (lab_id, email) WHERE accepted_at IS NULL AND cancelled_at IS NULL;
CREATE INDEX lab_invitations_email ON lab_invitations (email);
```

- 入口の道を 2 つ足す：`GET /v1/auth/web/members`（`{"members": [{"user", "email", "role", "joined_at", "you"}], "invitations": [{"id", "email", "role", "expires_at"}]}`）と、`POST /v1/auth/web/members`（`{"action", …}`）。どちらも `WebSessions` の新しい関数へ渡す。役割は、身元の書類ではなく、その時の D1 の行で確かめる。

| `action` | 代表 | 管理 | メンバー | 動き |
|---|---|---|---|---|
| `invite`（`email`、`role`） | できる | できる | — | 前の招待を取り消し、新しい招待を作る。期限は 14 日。メールを送る |
| `cancel`（`invitation`） | できる | できる | — | 招待を取り消す |
| `remove`（`user`） | できる | メンバーだけ外せる | — | W05-2 の `leaveLab` を使う（`removed_at` を書き、その人の `web_sessions` を消し、申請の記録を空にする） |
| `role`（`user`、`role`） | できる | — | — | 代表を増やすこともできる |
| `leave` | できる | できる | できる | 自分が抜ける。同じ `leaveLab` を使う |
| `move`（`invitation`） | できる | できる | できる | 1 つの `db.batch` で、いまの研究室から抜け、招待された研究室に入る |

- **確認用の利用者**（アドレスが `@cytellect.invalid`。[W23](units-operations.md#w23-2-つの研究室での通しの試験)）は、代表でも、上の 6 つの操作のどれもできない（403 `role_required`）。このアドレスへの招待も作れない（422 `account_email_invalid`）。招かれた人は自分のセッションを持つので `check-person --revoke` では終わらず、確認用の利用者がほかの研究室へ移れば、その研究室の解析が見えるため。
- 最後の代表は、外す、抜ける、移る、役割を下げる、のどれもできない（409 `last_owner`）。権限がない操作は 403 `role_required`。研究室のメンバーでない番号は 404 `member_not_found`。
- W05-2 の `joinLab` は、最初の人を代表、あとの人をメンバーにする。招待から入る時のために、役割を渡せるようにする。
- 招待は、メールアドレスに結び付く。住所に鍵を入れない（転送されたメールで、ほかの人が入れないように）。どの研究室にも入っていない人が、招待されたメールアドレスの Google アカウントでログインした時に（アドレスの確かめ方は [W29](#w29-google-のログイン)と同じ）、期限内の最も新しい招待で研究室に入る。招待があれば、オーナーの登録は要らない。`me` の答えに `"invitation": {"id", "lab", "expires_at"} | null` を足す（`lab` は研究室の名前。`move` に使う）。
- 招待のメール：件名「Cytellect への招待」。本文「研究室「{研究室名}」に招待されました。次のページで、このメールアドレスを使ってログインしてください。招待の期限：{日付}。{WEB_APP_ORIGIN}/login/」。
- 回数：研究室ごとに 1 日 20 通まで、期限内の招待は 30 件まで（429 `account_rate_limited`、409 `invitation_limit`）。
- 招かれた人にも、PC 版のクラウド機能の許可（`users.state`）は与えない。

**試験** `lab-members.test.ts`：上の表の全部の組（役割 3 つ × 操作 6 つ）。確認用の利用者は、代表でも 6 つとも断られ、そのアドレスへの招待も作れず、どの行も変わらない。抜けた人の `me` がすぐ 401 になる。同じ人が 2 つの研究室に同時に入れない（2 つの `move` を同時に送る）。期限切れと取り消した招待では入れない。別の研究室の代表が、番号を知っていても操作できない。コマンド：`pnpm --filter @cytellect/proposal-worker test`、`pnpm --filter @cytellect/app-worker test`

**完了の条件** 確認用の利用者が、自分の研究室に人を入れることも、ほかの研究室に移ることもできない。抜けた人は、5 分以内にすべての窓口で断られる（入口が使い回す身元の書類が、最長 5 分で切れるため）。その人が作った解析は、研究室に残る。

**戻し方** RB-5。招待だけを止める時は、D1 の `lab_invitations` の期限内の行を取り消す（RB-12）。

### W11-2 メンバーの画面

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-6 | 小 | W11-1、W10-2 | なし |

**目的** 研究室の代表と管理が、画面からメンバーを招き、外し、役割を変えられるようにする。

**変えるもの** `web/app/members/page.cloud.tsx`、`web/components/workspace/MembersScreen.tsx`（新規）、`web/lib/web-account.ts`、`WebAccountScreen.tsx`、`build-cloud.mjs`（残す一覧に `members`）、`apps/web/cloud-tests/members.spec.ts`（新規）。

**仕様**
- 見出し「メンバー」。表の列は、メールアドレス、役割、参加日。代表と管理には、欄「メールアドレス」、選択「役割」（管理、メンバー）、ボタン「招待」を出す。招待中の人は、下の表「招待中」に、期限とボタン「取り消す」で示す。
- 「外す」を押すと、行の中で「{メールアドレス} を外す：この人は、研究室の解析を見られなくなります。解析は残ります。」と、ボタン「外す」「やめる」を出す（[W05-2](#w05-2-オーナーの承認で研究室を作る)と同じ形）。
- メンバーの役割の人には、一覧だけを見せる。押せない操作は出さない。
- アカウントの画面に「研究室を抜ける」と、招待がある時は「招待：{研究室名}（期限：{日付}）」とボタン「移る」を足す。「移る」の確認は「いまの研究室の解析は見られなくなります。」。
- 失敗の文：`last_owner`「代表が 1 人だけのため、変更できません。」、`role_required`「この操作には、代表か管理の役割が必要です。」、`invitation_limit`「招待中の人が上限に達しました。」、`member_not_found`「メンバーが見つかりません。画面を再読み込みしてください。」。

**試験** `members.spec.ts`：代表が招き、招かれた人が Google で入り、一覧に出る。外すと、開いている画面が 5 分以内にログインへ移る。

**完了の条件** 抜けた人は、5 分以内に見られなくなる。解析は研究室に残る。

**戻し方** RB-5。

### W12-2 使用量の画面

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-3 | 小 | W12-1、W07-2、W10-2 | なし |

**目的** 研究室の枚数、容量、AI の使用量と、再開日を見せる。

**変えるもの** `web/components/workspace/UsageSection.tsx`、`web/lib/usage.ts`、`usage.test.ts`（新規）、`WebAccountScreen.tsx`、`WorkspaceList.tsx`、`web/lib/cloud-messages.ts`（`lab_limit_reached` の文）、実行の進み具合の表示（`web/lib/workspace/run-progress.ts`）。

**仕様**
- アカウントの画面の見出し「今月の使用量」に、`GET /v1/usage`（W12-1）と `GET /v1/auth/web/usage`（W07-2）の値を並べる。片方が読めなくても、もう片方は出す。

| 項目 | 表示 |
|---|---|
| 画像 | {使った数} / {上限} 枚。上限が `null` なら {使った数} 枚 |
| 保管 | {使った量} / {上限} GB。ゴミ箱の分があれば「うちゴミ箱：{量} GB」 |
| AI（解析提案・考察） | 枠の {割合}%（{回数} 回） |
| 再開日 | {月日}。画像と AI で日が違う時は、それぞれに付ける |

- 量は 10 億バイトを 1 GB とし、小数 1 桁。金額は出さない（料金が決まる段階 5 で W26 が足す）。
- 枠の 80% を超えた項目があれば、解析の一覧の上に「画像の枠：{割合}% を使用。使い切ると、{月日} まで新しい解析が待ちます。」のように 1 行出す。100% なら「画像の枠：使い切り。再開日：{月日}」。
- 待っている工程の理由（`jobs.waiting`）に、`lab_images`「待機中：今月の画像の枠。再開日：{月日}」を足す（ほかの理由は W09-2 が作った）。
- 429 `lab_limit_reached` の `{日付}` は、`GET /v1/usage` の `resets` で埋める。

**試験** `usage.test.ts`：上限が `null`、0、使い切り、月の境目。画面の数が、2 つの窓口の答えと同じ。コマンド：`pnpm --filter @cytellect/web test`

**完了の条件** 台帳と一致する。待つ時と断る時に、理由と日付が出る。

**戻し方** RB-5。

### W07-2 研究室ごとの AI の枠（中継サービスの側）

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-3 | 小 | W05-3、W07-1 | 変わらない |

**目的** AI の金額の枠を研究室ごとに決め、使った割合を画面に渡す。止めるしくみは W05-3 で動いている。ここでは、枠を決めて見せる。

**変えるもの** `relay/web-entrypoint.ts`、`relay/web-sessions.ts`（`usage`）、`relay/auth-store.ts`、`relay/admin-page.ts`、`services/app-worker/src/route.ts`、それぞれの試験、`docs/proposal-service.md`。

**仕様**
- `WebSessions.usage(session)`：`{"month": "2027-04", "resets_at": "2027-05-01T00:00:00.000Z", "requests": 18, "percent": 42}`。割合は、`lab_ai_usage` の精算済みと、`reservations` の確保中の合計を、研究室の上限で割り、切り捨てる。100 で止める。上限が 0 なら 100。金額は返さない。入口の道は `GET /v1/auth/web/usage`。
- 月の区切りは、いまの中継サービスと同じ UTC の月。画面に出す再開日は、日本時間に直した月日（1 日の 9 時なので、日付は同じ）。
- 既定の枠 `LAB_PROPOSAL_USD_MONTH` は、段階 3 の最初の研究室の、月の最大の 2 倍にする（W07-1 と同じ決め方。値は別紙）。研究室ごとの値は `/admin` の `limits`（W05-2）で変える。
- 全体の予算は、これまでどおり `MONTHLY_BUDGET_USD` で止まる。研究室の枠の合計が全体の予算を超えていたら、`/admin` に「研究室の枠の合計：全体の予算を超過」と出す。
- `/admin` の「研究室」の行に、80% を超えた印を、その「設定」に、今月の割合を足す。
- 指示文の使い回しを、5 分から 1 時間に替える。いまは `relay/anthropic.ts` の `toMessages` が、指示文に `cache_control: {type: "ephemeral"}`（5 分）を付けている。`ttl: "1h"` を足し、`CLAUDE` と `CLAUDE_WHEN_DECLINED` の `cacheWrite` を、入力の単価の 1.25 倍から 2 倍に直す（読み出しの単価は同じ）。本番の `PRICE_CACHE_WRITE_USD_PER_MTOK` も同じ値にする。依頼の中身と答えの形は変えない。
  - 替えるのは、段階 3 の記録で得になる時だけ。前の依頼から 5〜60 分後に来た依頼の数が、60 分より後に来た依頼の数の 0.63 倍より多ければ替える（書き込みが 1.25 倍と 2 倍、読み出しが 0.05 倍の時の、費用の分かれ目）。少なければ、5 分のまま残し、ほかの研究室が増えた後にもう一度数える。

**試験** 指示文に `ttl: "1h"` が付き、台帳の計算が新しい単価になる（`relay/anthropic.test.ts`、`relay/cost-controls.test.ts` を直す）。割合の境目（0、上限ちょうど、上限が 0）、別の研究室の分が混ざらない、枠を上げるとすぐ次の依頼が通る、月が替わると 0 に戻る。

**完了の条件** 断る時に、理由と日付が画面に出る（文は W09-2）。

**戻し方** RB-11。`/admin` で枠を直すと、すぐ使える。

### W07-3 研究室が利用を終える時

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-10 | 中 | W05-2、W07-1、K19-1、K20-1 | なし |

**目的** 利用を終えた研究室が、90 日の間は見ることと書き出しができ、その後は、画像、結果、バックアップのすべてが消えるようにする。消したことを、番号と日時で示せるようにする。

**いまの動き** W05-2 の `close` は、ログインを止めるだけ。

**変えるもの** `relay/web-sessions.ts`、`relay/identity.ts`、`relay/auth-store.ts`、`relay/cloud.ts`（`erase`）、`relay/admin-page.ts`、`api/principal.py`、`api/cloud/identity.py`、`api/cloud/flags.py`（K20-1 の、見るだけの状態を守る処理）、新規 `api/cloud/closing.py`、`api/cloud/cli.py`、`web/lib/cloud-messages.ts`、`web/components/workspace/WorkspaceList.tsx`、それぞれの試験、新規 `tests/test_cloud_closing.py`。

**仕様**
1. 中継サービス：`labs.closed_at` から 90 日の間は、その研究室の人のログインを受け付け、身元の書類に `"access": "read"` を足す（ふだんは項目を付けない）。`me` の答えに `"closes": "<日付>"` を足す。90 日を過ぎたら 401 `session_required`。すぐに止める時は、`remove_member` を使う。
2. API：`Principal` に `access`（`full` か `read`）を足す。`read` の人の依頼は、K20-1 の「見るだけ」で許す窓口だけを通し、ほかは 403 `lab_closing` で断る。W06-1 の API は、`access` のある書類を断るので、API を先に公開し、その後で中継サービスを替える。
3. 画面：解析の一覧の上に「この研究室の利用は終わりました。{日付} まで、見ることと書き出しができます。」。403 `lab_closing` の文も同じ。
4. 消す：90 日を過ぎたら、オーナーが `cytellect cloud close-lab --lab <番号> --confirm` を動かす。その研究室のすべての解析を、K16-1 の「消す」でゴミ箱に移す。以後は、夜間の処理が、14 日後に本体と DB、30 日以内にバックアップから消す。`--confirm` がなければ、数と大きさだけを出す。自動では動かさない。
5. 示す：`cytellect cloud purge-report --lab <番号>` は、`purges` から、解析の番号、ゴミ箱に入れた日時、本体から消えた日時、バックアップから消えた日時を JSON で出す。全部に `backup_deleted` があれば `"complete": true`。研究室へ渡す書類の形は、別紙。
6. 中継サービスの側の利用者の行は、最後の解析が消えた後に、`/admin` の新しいボタン「利用者の記録を消す」で消す。`POST /v1/admin/labs` の新しい `action` の `erase`（`lab`）が、その研究室にいた人のうち、PC 版のクラウド機能の許可（`users.state` が `allowed`）も端末の行もない人の `email` を `removed:<利用者の番号>` に替え（`email` は主キーなので、空にできない）、申請に書いた研究室の名前（`web_requested_lab`）を空にし、ログイン状態とコードの行を消す。番号と日時は残す。

**試験** `tests/test_cloud_closing.py`：`read` の人が、すべての書き込みの窓口で 403、見ることと書き出しは通る（窓口の一覧は、K20-1 の試験と同じ集め方）。ほかの研究室に影響しない。`close-lab` を 2 回動かしても同じ。`purge-report` が、途中では `complete` が偽、31 日進めると真。`relay/web-sessions.test.ts`：90 日の境目。`relay/cloud.test.ts`：`erase` の後に、その人のメールアドレスがどの表にも残らない。PC 版を使っている人は残る。コマンド：`uv run --extra cloud pytest tests/test_cloud_closing.py`、`pnpm --filter @cytellect/proposal-worker test`

**完了の条件** 利用を終えた研究室の画像と結果が、本体、DB、バックアップのどこにも残らず、消した番号と日時を示せる。

**戻し方** 90 日の間なら、`/admin` で利用を再開すると、元の状態に戻る。ゴミ箱に移した後は 14 日の間、K16-1 の復元で戻せる。

### W17 解析が終わった時のメール

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-7 | 小 | K12-3、W05-3 | なし |

**目的** 画面を閉じて待つ人に、解析が終わったことだけを知らせる。

**変えるもの** `api/cloud/notices.py`（新規）、`api/workspace_runs.py`（始めた人の番号を記録）、移行（次の空いている番号）で `workspace_analysis_runs.requested_by`、`relay/index.ts`、`relay/run-notices.ts`、`run-notices.test.ts`（新規）、`services/proposal-worker/migrations/0008_run_notices.sql`（新規）、`relay/web-entrypoint.ts`、`services/app-worker/src/route.ts`、`WebAccountScreen.tsx`、`tests/test_cloud_notices.py`（新規）。

**仕様**
- 送るのは、本人がアカウントの画面で「解析の完了をメールで通知（3 分以上の解析）」を選んだ時だけ。はじめは切っておく。値は中継サービスの `users.run_mail` に置き、`POST /v1/auth/web/settings`（`{"run_mail": true}`）で変える。`me` の答えにも `run_mail` を足す。
- 実行が `succeeded` か `failed` になった取引が終わった後に、始めてから 180 秒以上たっていれば、API が `POST /v1/service/notices` を呼ぶ。鍵は W05-3 と同じ。本文は `{"id": <実行の番号>, "user", "lab", "workspace"}` だけ。3 秒で切り、失敗しても解析の結果に影響させない。本人が取り消した実行では呼ばない。
- 中継サービスは、その人がその研究室にいて、通知を選んでいる時だけ送る。同じ `id` は 1 回だけ（表 `run_notices` に番号と時刻を残し、30 日で消す）。1 人に 1 日 20 通まで。答えは、どの場合も 202。
- 件名「解析が終わりました」。本文「解析が終わりました。次のページで結果を開けます。{WEB_APP_ORIGIN}/workspace/?id=<番号>」と「通知の設定：{WEB_APP_ORIGIN}/account/」。解析の名前、画像の数、成功か失敗か、条件は書かない。

**試験** 同じ実行で 2 回呼んでも 1 通。選んでいない人、抜けた人、別の研究室の番号では送らない。メールの全文を固定し、番号と住所のほかに何も入らないことを確かめる。中継サービスが止まっていても、`finish` が成功する。コマンド：`pnpm --filter @cytellect/proposal-worker test`、`uv run --extra cloud pytest tests/test_cloud_notices.py`

**完了の条件** メールには、開くための住所だけがある。

**戻し方** RB-5。`HOSTED_API_TOKEN_SHA256` を替えずに止める時は、設定 `RUN_NOTICES=off`（中継サービス）を入れる。

### W29 Google のログイン

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 1 | 1-11 | 中 | W05-1、W06-1、W09-1 | なし。PC 版のログイン（メールのコード）は変えない |

**目的** Web サービスのログインを、Google に替える（2026-12-26、オーナーの判断。段階 4 から移した）。メールのコードによる Web のログインと、Web の利用申請はなくす。同じ人を 2 つに分けない。

**変えるもの** `services/proposal-worker/migrations/0008_identities.sql`（新規）、`relay/google-login.ts`、`google-login.test.ts`（新規）、`relay/web-entrypoint.ts`（`code` と `verify` の入口をなくす）、`relay/access.ts`（署名の確かめ方を共有する）、`services/app-worker/src/route.ts`、`src/index.ts`、`scripts/cloud_stack.py`（Google の代わりを、本物と同じ窓口にする）、`SECURITY.md` と `SECURITY.en.md`。

**仕様**
- 表 `user_identities (provider TEXT CHECK (provider = 'google'), subject TEXT, user_id TEXT REFERENCES users (id), created_at INTEGER, PRIMARY KEY (provider, subject), UNIQUE (provider, user_id))`。人を見分けるのは、Google の `sub` だけ。メールアドレスでは見分けない（[Google の説明](https://developers.google.com/identity/gsi/web/guides/verify-google-id-token)）。
- 流れ：`GET /v1/auth/web/google/start?next=` が、`state`、`nonce`、PKCE（戻りの `code` を横取りされても使えなくするしくみ。S256）を作り、10 分の Cookie `__Host-cytellect-google-<state>`（`HttpOnly`、`SameSite=Lax`。2 つのタブで始めても、どちらも入れる。新しいものから 5 つまで残す）に入れて、Google へ移す。求める範囲は `openid email` だけ。共用の PC で前の人のまま入らないように、いつもアカウントを選ばせる（`prompt=select_account`）。`GET /v1/auth/web/google/callback` は、`state` を比べ、`code` を中継サービスへ渡す。中継サービスが Google とトークンを交換し、署名（Google の公開鍵、RS256）、`iss`、`aud`、`exp`、`nonce` を確かめる。
- 戻りの答えは、転送ではなく、200 の小さなページで Cookie を書き、そのページから `next` へ移る。Google から続く転送では、`SameSite=Strict` の Cookie が次の依頼に付かないため。入れなかった時の戻り方は [W09-1](#w09-1-ログイン最初の画面アカウント)。
- ログインすると、同じブラウザーの前のログイン状態を終わらせる（中継サービスの `end(hash)`）。Google からの戻りには `Strict` の Cookie が付かないため、ログイン状態のハッシュを、`Lax` の Cookie `__Host-cytellect-here` に置く。ハッシュでは、だれも入れない。やめた時と入れなかった時は、前のログイン状態を残す。
- `next` は、画面の住所（`/workspace/` と `/account/`、その問い合わせ文字列、`/login/?done`）だけを受ける。ほかは `/` にする。

| 場合 | すること |
|---|---|
| `sub` が登録済み | その人としてログインする。メールアドレスが変わっていてもよい |
| `sub` は初めてで、`email` が、まだ Google と結び付いていない登録済みの人と一致し、Google が本人のものと確かめている（`email_verified` が真）。大学のアドレスで作った Google アカウントでも入れる | その人に `sub` を結び付けてログインする |
| そのほか（登録がない、停止した人、研究室に入っていない人、Google が確かめていないアドレス） | `#unknown=<メールアドレス>` へ戻す。人を作らず、何も記録せず、だれにも知らせない |

- 使えるのは、W05-1 と同じく、研究室に入っていて、停止していない人だけ。研究室と人は、オーナーが管理ページの「研究室」（[W05-2](#w05-2-オーナーの承認で研究室を作る)）で登録する。
- 失敗のコード：`sign_in_cancelled`（Google でやめた。画面には出さない）、`sign_in_failed`（`state` の違い、10 分の期限切れ、そのほか）、`account_rate_limited`、`account_cloud_unavailable`。
- 鍵 `GOOGLE_LOGIN_CLIENT_ID` と `GOOGLE_LOGIN_CLIENT_SECRET` は、中継サービスの秘密に置く。なければ `#failed=account_cloud_unavailable` へ戻す。検証と本番で別のクライアントにする。Google の画面での登録は、オーナーが行う。

**試験** `google-login.test.ts`（鍵の組を試験の中で作る）：表の 3 行。同じ人がメールアドレスを変えた後の Google で入っても、`users` は 1 行。`state` の違い、`nonce` の違い、期限切れ、別の `aud`、`email_verified` が偽を断る。`next` にほかの住所を入れても移らない。`cloud-tests/entry.spec.ts` を、Google の代わりの窓口で通す。

- 入口のなくなった `webCode` と `webVerify`、管理ページの Web の申請、使わなくなった列は、次の PR でまとめて消す。

**完了の条件** 同じ人が 2 つに分かれない。登録のないアカウントで、利用者、研究室、アカウントの行が 1 つも増えない（回数の制限は、IP アドレスのハッシュだけを数える）。

**戻し方** RB-5。鍵を消すと、だれも新しくログインできない（ログイン中の人は、そのまま使える）。

### K18 AI への依頼を裏で動かす

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 5 | 5-4 | 中 | K23、W05-3、W06-1 | なし。PC 版は、いまの待つ形のまま |

**目的** AI の答え（最長 5 分）を待つ間に、画面を閉じても続くようにする。

**いまの動き** `api/proposals.py:843-981` と `api/discussions.py:141-214` が、依頼の中で中継サービスを呼び、答えを待つ。二重の支払いは、`cache_key` の行の状態（`pending`、`complete`、`failed`、`unbilled`）と、中継サービスが 1 回だけ受ける `Idempotency-Key` で防いでいる。Cloud Run は、応答を返した後に計算を続けない。

**変えるもの** `api/proposals.py`、`api/discussions.py`（受け付けと実行を 2 つの関数に分ける）、`api/cloud/ai_tasks.py`（新規）、`api/cloud/maintenance.py`、移行で `assistant_messages.request`、`result_discussions.request`（JSON）と `started`、`web/lib/workspace/api-adapter.ts`、会話と考察の画面、`tests/test_cloud_ai_tasks.py`（新規）。

**仕様**
- 本文に `background: true` がある時だけ裏で動かす。`cloud` の画面だけが付ける。`local` では 422。
- 受け付け：いまの確認と取引（重複の確認、`request_id` の決定、`pending` の行）をそのまま行い、本文を `request` に入れ、200 と、会話の行（または考察の番号）を返す（202 にすると、K6-1 の層が解析の台を起こすため）。確定の後に、Google Cloud の Cloud Tasks の列 `cytellect-ai` へ、番号だけを入れた仕事を 1 つ足す。足せなければ、行を `unbilled` にし、503 `busy_try_again`。
- 実行：Cloud Tasks が `POST /v1/internal/ai/run`（`{"message": <番号>}` か `{"discussion": <番号>}`）を呼ぶ。確かめ方は `tick` と同じ（K23 の `caller`）。取引で `started` を書いてから、中継サービスを呼ぶ。`started` がある行への 2 回目は、何もせず 200 を返す。答えの確認と保存は、いまの処理をそのまま使う。研究室の番号は、行の解析から取る。
- 列の設定：東京、同時 10、試みは 3 回まで（間隔 10 秒）、1 回の期限 330 秒。やり直しは、API が起きられなかった時のためのもの。モデルを 2 回呼ぶことはない。
- 途中で台が止まった行は、貸し出しの期限（いまの 330 秒）が過ぎたら、`tick` が `failed` と `proposal_request_interrupted` にする。もう一度送る時は、いまの「再送の確認」を通る（支払い済みかもしれないため）。
- 画面：`pending` の行を受けたら、2 秒ごとに会話の一覧（いまの `GET …/assistant-messages`）を読む。考察は、`GET …/discussion-history` の答えに `pending` と `error` を足して読む。開き直しても `pending` の行があれば続きを読む。文は「回答を生成中。画面を閉じても続きます。」。
- 設定 `CYTELLECT_AI_QUEUE`（列の名前。値は別紙）。なければ `background` を断る。Cloud Tasks の呼び出しは標準ライブラリで行い、依存を足さない。

**試験** `tests/test_cloud_ai_tasks.py`（中継サービスと列は代わりのもの）：同じ依頼を 2 回送っても、モデルの呼び出しは 1 回。同じ仕事を 3 回届けても 1 回。`started` の後に止めると、期限の後に `failed` になり、確認なしには送り直さない。画面を閉じて開くと答えがある。既存の AI の試験が、`background` なしで変わらず通る。コマンド：`uv run --extra cloud pytest tests/test_cloud_ai_tasks.py tests/test_proposals.py tests/test_result_discussion_api.py`

**完了の条件** 同じ依頼を 2 回送っても、支払いは 1 回。

**戻し方** `CYTELLECT_AI_QUEUE` を消し、前の版の画面に戻す。

### W26 料金、明細、請求書

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 5 | 5-4 | 中 | W07-1、W12-2。料金と請求の方法のオーナーの決定 | なし |

**目的** 月ごとの明細を使用の記録から作り、請求書は契約の期間ごとに出す。料金、税、請求の期間の決まりは、この文書に書かない（値は別紙）。

**変えるもの** 移行で 3 つの表、`api/cloud/billing.py`、`api/cloud/cli.py`（`billing`）、`web/app/billing/page.cloud.tsx`、`BillingScreen.tsx`、`tests/test_cloud_billing.py`（すべて新規か追加）。

**仕様**

| 表 | 列 |
|---|---|
| `billing_accounts` | `lab_id`（主キー）、`plan`、`name`、`address`、`starts`、`ends`、`updated`、`updated_by` |
| `invoices` | `id`、`number`（連番。発行した時だけ）、`lab_id`、`period_start`、`period_end`、`state`（`draft`、`issued`、`paid`、`void`）、`price_version`、`subtotal_yen`、`tax_yen`、`total_yen`、`issued`、`due`、`paid` |
| `invoice_lines` | `invoice_id`、`position`、`kind`（`base`、`images`、`storage`、`ai`、`adjustment`）、`quantity`、`unit`、`unit_yen`、`amount_yen` |

- 金額は円の整数で持つ。行ごとに `quantity × unit_yen` を切り捨て、税は請求書 1 枚につき税率ごとに 1 回だけ計算する。税の扱いは、発行を始める前にオーナーが専門家に確かめる。
- 料金表は設定 `CYTELLECT_PRICE_LIST`（JSON。版の名前を含む。値は別紙）。明細には、使った版を残す。
- 数える元：枚数は `lab_usage`、容量は月の最後の日の `workspaces.bytes` の合計、AI は、中継サービスに足す `GET /v1/service/usage?month=`（API の鍵で呼ぶ。`{"labs": [{"lab", "proposal_usd", "requests"}]}`）。費用の台帳（`usage_ledger`）は、原価を見るためだけに使い、請求には使わない。
- `cytellect cloud billing draft --month 2027-10`：全部の研究室の `draft` を作る。同じ月をもう一度作ると、`draft` だけを作り直す。`billing issue --lab <番号> --from <YYYY-MM> --to <YYYY-MM> --confirm`：契約の期間の請求書に番号を付けて `issued` にする。発行した請求書は変えられない。直す時は `void` にして、新しい番号で作る。`billing paid --number …`：入金を記録する。
- 設定 `CYTELLECT_BILLING`（`draft` が既定、`issue`）。`draft` の間は発行できず、画面の上に「試用中の明細：請求なし」と出す。
- 窓口：`GET /v1/billing/invoices`、`GET /v1/billing/invoices/{id}`。メンバーの役割は 403 `role_required`、別の研究室は 404 `invoice_not_found`。`build-cloud.mjs` の残す一覧に `billing` を足す。
- 画面 `/billing/`：代表と管理だけが見られる。月の一覧、明細、ボタン「印刷」。請求書は、印刷用の 1 枚のページにする（PDF を作る部品を足さない）。
- 支払いを受け取る機能は作らない。入金は、上のコマンドで記録するだけにする（受け取り方は別紙）。

**試験** 台帳の決まった行から、決まった明細ができる（数と金額は試験用の値）。2 回作っても同じ。発行の後に台帳が変わっても、請求書が変わらない。別の研究室の番号では 404。メンバーの役割では 403。

**完了の条件** 1 か月、請求せずに明細を作り、使用量の画面と一致する。

**戻し方** `CYTELLECT_BILLING=draft` に戻す。発行した請求書は `void` にする。

### W19 PC の作業をクラウドへ写す（求めがあった時だけ）

| 段階 | 手順 | 大きさ | 先に必要なもの | PC 版への影響 |
|---|---|---|---|---|
| 4 | 4-12 | 大（1 つ目の PR は仕様 1、2 つ目は仕様 2 から 5） | W13-3、W18。写したい研究室があること | 書き出しのボタンが 1 つ増える |

**目的** PC 版の 1 つの解析を、画像、輪郭、測定値のまま Web サービスへ写す。PC のデータは変えない。招いた研究室が、PC 版の解析を続けたいと求めた時だけ作る。求めがなければ作らず、新しい解析から始めてもらう。

**変えるもの** `worker/archive.py`（W18。`manifest.json` を足す）、`api/app.py`（`local` の書き出しの窓口）、`api/cloud/imports.py`、`tests/test_cloud_imports.py`（新規）、`web/lib/workspace/cloud-upload.ts`、取り込みの画面（新規。`cloud` だけ）、移行（次の空いている番号）で `workspaces.import_id`。

**仕様**
1. 書き出し（PC 版）：W18 の `workspace-archive` を `local` でも動かす。W18 の ZIP に、取り込みに要る `manifest.json`（形の版、画像と版の番号、すべてのファイルの SHA-256、画像の `image_info` と実験の情報、採用の記録）を足す。AI との会話と、PC の場所は入れない。
2. 送る（Web の画面）：ZIP をブラウザーで開き、次の順に送る。
   1. `POST /v1/workspaces/imports` に `{"request_id", "title", "manifest"}` を送る。API は `manifest` の形を確かめ、新しい番号の空の解析を作る（201 `{"workspace_id"}`。同じ `request_id` には同じ答え。元の番号は `import_id` に残す）。
   2. 画像を、その解析の取り込み（W13-2 の `addresses`、PUT、`arrived`）で送る。
   3. 残りのファイルを 1 つにまとめ、同じ形で送る（終わりを告げる窓口は、始める時に決める）。
3. 取り込む（API）：終わりを告げる窓口が、すべてのハッシュ値と JSON の形を確かめ、版と結果を 1 つの取引で登録する。1 つでも違えば、422 `import_file_mismatch` とし、その解析をゴミ箱に入れる。
4. 確かめる：取り込んだ輪郭から測り直し（K12 の仕事）、保存した測定値と比べる。個数と面積が同じ、測定値の相対差が 10⁻¹² 以下（[試験 §1](tests.md)の A と B）。合わない版は「測り直しが必要」とし、採用しない。
5. 古い形式の解析、完了していない実行、公開デモの解析は写さない。写さなかったものの一覧を出す。

**試験** 公開画像で作った PC 版の解析を写し、すべてのファイルのハッシュ値と、測定値、採用した版、群の割り当てが一致する。1 バイト変えた ZIP を断る。同じ ZIP を 2 回送ると、「取り込み済み」と示す。

**完了の条件** ハッシュ値と数値が一致する。

**戻し方** RB-8。`import_id` の解析をゴミ箱に移す。PC のデータはそのまま。
