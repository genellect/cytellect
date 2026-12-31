# クラウド移行：手順書

環境の用意、鍵、公開、切り戻し、復元、費用の歯止め、事故の対応、最初の測定の手順。作業の仕様は[計画 §2](plan.md#2-文書の構成)の文書、名前と値は[契約](contracts.md)、試験の番号は[試験](tests.md)にある。

## 0. 読み方

- 「担当：オーナー」は、契約、支払い、アカウント、鍵、住所、公開の承認にかかわる操作。エージェントは、その手前までを用意し、結果の確かめ方を示す。
- コマンドの横に「オーナーの許可が要る」と書いたものは、費用が出るか、アカウントや有料の資源を作る。対象ごとに、見積もりを示して許可を得てから動かす。
- 大文字の名前（`"$PROJECT"` など）は、始める時に自分の端末だけで決める値。値は別紙。コマンドの履歴、ファイル、Issue、PR、CI の記録に残さない。
- コマンドは、公式の文書で 2026-12-24 に確かめた書き方。実際の環境では、まだ 1 つも動かしていない。動かして違いが見つかったら、この文書を直す。
- 秘密の値は、メモリーの上の場所（`/dev/shm`）だけに書き、使ったらすぐ消す。Linux の bash で動かす（Windows では WSL）。

始めに、端末で次を決める。

```sh
read -rp "プロジェクト: " PROJECT; read -rp "環境（staging か production）: " ENVIRONMENT; read -rp "画面の住所（https://…）: " APP_ORIGIN
read -rp "保管先の名前: " BUCKET; read -rp "リポジトリ（所有者/名前）: " REPO; read -rp "コミット（40 文字）: " COMMIT
export CLOUDSDK_CORE_PROJECT="$PROJECT" CLOUDSDK_RUN_REGION=asia-northeast1 REGION=asia-northeast1
umask 077; W=$(mktemp -d /dev/shm/cytellect.XXXXXX); trap 'rm -rf "$W"' EXIT
account() { echo "cytellect-$1@$PROJECT.iam.gserviceaccount.com"; }
```

API と同じ設定で `cytellect cloud` のコマンドを動かす時は、次の関数を使う。ジョブを 1 回動かし、その 1 回の記録を、古い順に出す。

```sh
job_output() {   # 文字の行と JSON の行の両方（`gcloud beta run jobs executions logs read` は、文字の行だけを出す）
  gcloud logging read "resource.type=cloud_run_job AND labels.\"run.googleapis.com/execution_name\"=$1" --order=asc --limit=1000 --format=json \
    | jq -r '.[] | .textPayload // (.jsonPayload // empty | tojson)'
}
cloud() {   # 例：cloud flag accept_analysis false --reason=cost
  local arguments name result=0
  arguments=$(IFS=,; echo "cytellect,cloud,$*")
  gcloud run jobs execute cytellect-migrate --region="$REGION" --args="$arguments" --task-timeout="${CLOUD_TIMEOUT:-600}" --wait || result=$?
  name=$(gcloud run jobs executions list --job=cytellect-migrate --region="$REGION" --limit=1 --format='value(metadata.name)')
  sleep 10; job_output "$name"
  return "$result"
}
```

| コマンド | 使う時 | 作る作業 |
|---|---|---|
| `cloud flag accept_analysis false --reason=<文>` | 新しい解析を止める。`true` で戻す | K20-1 |
| `cloud flag read_only true --reason=<文>` | 見るだけにする。`false` で戻す | K20-1 |
| `cloud flag purge false --reason=<文>` | 夜間の、ゴミ箱を空にする処理を止める（次の夜から）。`sweep_delete` は使われないファイルを消す処理、`originals_compress` は、取り込みの後の、選ばれたファイルの圧縮 | K16-2、K5-3 |
| `cloud flag workers_on_cloudrun true --reason=<文>` | 解析を、Modal の代わりに予備の台で動かす（段階 4 から）。`false` で戻す | K21 |
| `cloud check` | 鍵や設定を替えた後の確認。新しい値で API が起動できるか、API とジョブの 2 つの住所が同じ DB につながり、書けるか | W20-1 |
| `cloud ledger --month=<YYYY-MM>` | 台帳の合計を、CPU と GPU、研究室ごとに見る（月は協定世界時） | K6-2 |
| `cloud limits show`、`cloud limits set --lab=<番号> --images=<数>` | 研究室ごとの枠（段階 4 から） | W07-1 |
| `cloud close-lab --lab=<番号> --confirm`、`cloud purge-report --lab=<番号>` | 利用を終えた研究室の解析を消す、消した記録を出す（段階 4 から） | W07-3 |
| `cloud verify`、`restore-database`、`restore-workspace`、`restore-files`、`replay-deletions` | 「DB と画像を戻す」 | K19-2、K16-1 |

`--reason` の文に、空白、カンマ、研究室の名前を入れない。新しい資源を足す作業（K18 の Cloud Tasks の列、K21 の 2 つのジョブなど）は、作り方と戻し方を、同じ PR でこの文書に足す。

## 1. テスト環境を用意する

**目的** 本番と同じに動くテスト環境を、上限を先に付けて作る（手順 1-2、1-9）。違ってよいものは[契約 §1.1](contracts.md#11-テスト環境と本番の違い)の表だけ。

**担当** オーナー（契約、上限、鍵）。エージェントは、ファイルの用意と確認。

**始める前に** 0-1 と 0-4 の決定がある。別紙の「テスト環境」の行を手元に開く。次の 2 つを、請求先の画面で確かめる。

- **つなげる数** 1 つの請求先につなげるプロジェクトの数には、アカウントごとの上限がある。プロジェクトを作れる数とは別（[説明](https://support.google.com/cloud/answer/6330231)）。上限で断られたら、くり返さずに止まり、請求先の要らないプロジェクトがないかを見る。Google のログインだけに使うプロジェクトなら、外せる見込みがある（請求先のないプロジェクトでログインを試してから外し、入り直せることを確かめてから、空いた枠を使う）。上限を避けるために請求先を増やすことはしない（[規約](https://cloud.google.com/terms)）。
- **無料の分の残り** Secret Manager の無料の 6 版と、Cloud Scheduler の無料の 3 件は、請求先のすべてのプロジェクトで分け合う。使い切っていれば、置いた時から費用が出るので、オーナーの許可を得てから置く。鍵（14 から 17）は、最初の配置（G）の直前に置く。

**道具** 命令で行う所は `scripts/cloud_setup.py` が行う。1 から 17 は、Google の Cloud Shell（ブラウザーの端末）に、この 1 つのファイルを送って動かす。19、20、22 は、リポジトリの写しの中で動かす（作り方は G）。どの命令も、もう一度動かしてよい。読めなかったものを「ない」とは扱わず、そこで止まる。Secret Manager に何があるかは、一覧でなく、版を番号 1 から順に読んで決める。保存の応答が失われても、届いていれば同じ鍵で続き、まだ決まらない時は 10 分止まる。`--new-signing-keys` が途中で止まった時は、もう一度同じ命令を動かす。

| 命令 | 下の番号 | すること |
|---|---|---|
| `python3 cloud_setup.py google` | 1 の後半、3、4、5 | 使う機能、サービスアカウント、GitHub からの入り方、記録の設定 |
| `… modal` | 13 の前半 | Modal の環境。設定は一時的な場所（`MODAL_CONFIG_PATH`）に置き、その人の `~/.modal.toml` には触らない |
| `… keys` | 14、15 | 鍵を作り、API とジョブの値を Secret Manager に置く。2 回目からは同じ鍵を使う。作り直すのは `--new-signing-keys` を付けた時だけ |
| `… github` | 16、17 | GitHub の環境 `cloud-staging` と、そのシークレットと変数 |
| `… show` | — | 置いたものの名前と、Secret Manager の読める版の番号 |
| `… place-api` | 19 | DB の表と API を置き、呼べる相手を 2 つにする |
| `… place-entry` | 20 | 中継サービスと入口を置き、それぞれの鍵を渡す |
| `… release`、`… release --stop` | 18、21 | 自動の反映を動かして 1 回始める、止める |
| `… person` | 20 の後 | ログインできる人を、研究室に登録する |
| `… check-person`、`… check-person --revoke` | 21 の後 | 開発用の Claude がテスト環境に入るための、確認用の利用者のセッションを作る、終わらせる |
| `… tick` | 22 | 10 分ごとの定期処理 |
| `… relay <services/proposal-worker>` | — | 署名の鍵だけを中継サービスへ渡す（`place-entry` が中で行う）。送り先がテスト環境の中継サービスと、その保管先のアカウントでなければ、何も送らない |
| `… forget --sign-in-works` | 20 の後 | ログインを確かめた後に、中継サービスへ渡した署名の鍵の版だけを、Secret Manager から消す。渡した記録がなければ消さない。ほかの鍵の版は残し、番号を表示する |

**日を分ける時** 端末を開き直したら、「読み方」の始めの値を、もう一度決める。1 から 8、13 から 17 は、道具と画面だけでできる。18 から 22 は、道具と、G にある短い命令でできる（始めの値は要らない）。9 から 11 を命令で行う時は、このリポジトリの写しと `pnpm install --frozen-lockfile`、`jq` が要り、Cloudflare には 12 の鍵で入る（`read -rsp "鍵: " CLOUDFLARE_API_TOKEN; export CLOUDFLARE_API_TOKEN`）。`place-entry` と `forget` は、`keys` と同じ Cloud Shell で動かす（渡した記録が、その端末のホームにある）。

画面で行うのは、プロジェクトと請求先（1）、費用の上限（2）、Google のログイン（下）、Supabase（6 から 8）、Cloudflare（9 から 12。命令でもよい）、Modal のサービスユーザー（13）。下の命令は、道具が使えない時と、道具が何をするかを確かめる時のために残す。

**Google のログイン** 同じプロジェクトの Google Auth Platform で、対象を External にし、種類が Web application のクライアントを 1 つ作る。戻り先は `<画面の住所>/v1/auth/web/google/callback`。公開の状態は Testing のままでよい。求めるのは `openid email` だけなので、試験の利用者の登録、警告、7 日の期限は当てはまらない（[説明](https://support.google.com/cloud/answer/15549945)）。

**手順**

A. Google Cloud。上限を、ほかの何よりも先に付ける。

1. プロジェクトを作り、使う機能を有効にする（[プロジェクト](https://docs.cloud.google.com/sdk/gcloud/reference/projects/create)、[請求先](https://docs.cloud.google.com/sdk/gcloud/reference/billing/projects/link)）。

   ```sh
   read -rp "請求先アカウント: " BILLING
   gcloud projects create "$PROJECT"                                       # オーナーの許可が要る
   gcloud billing projects link "$PROJECT" --billing-account="$BILLING"    # オーナーの許可が要る
   gcloud services enable run.googleapis.com secretmanager.googleapis.com cloudscheduler.googleapis.com \
     monitoring.googleapis.com logging.googleapis.com iam.googleapis.com iamcredentials.googleapis.com sts.googleapis.com
   ```

2. Cloud Run の費用の上限を付ける。画面で行う：請求、「予算とアラート」、「予算を作成」、「Spend cap enforcement」、このプロジェクトと Cloud Run、額（値は別紙）（[説明](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps)）。オーナーの許可が要る。上限は月ごとで、サービスとジョブの両方が止まる。
3. サービスアカウントを 5 つ作る。役割は、名前のとおり 1 つずつ。

   ```sh
   for name in api jobs front tick deploy; do gcloud iam service-accounts create "cytellect-$name"; done
   for role in roles/run.developer roles/logging.viewer; do
     gcloud projects add-iam-policy-binding "$PROJECT" --member="serviceAccount:$(account deploy)" --role="$role" --condition=None > /dev/null
   done
   for name in api jobs; do
     gcloud iam service-accounts add-iam-policy-binding "$(account "$name")" --member="serviceAccount:$(account deploy)" --role=roles/iam.serviceAccountUser > /dev/null
   done
   ```

4. GitHub から鍵なしで入れるようにする（[説明](https://docs.cloud.google.com/iam/docs/workload-identity-federation-with-deployment-pipelines)）。リポジトリは名前ではなく番号で縛る。

   ```sh
   REPOSITORY_ID=$(gh api "repos/$REPO" --jq .id); PROJECT_NUMBER=$(gcloud projects describe "$PROJECT" --format='value(projectNumber)')
   gcloud iam workload-identity-pools create github --location=global
   gcloud iam workload-identity-pools providers create-oidc cytellect --location=global --workload-identity-pool=github \
     --issuer-uri="https://token.actions.githubusercontent.com/" \
     --attribute-mapping="google.subject=assertion.sub,attribute.environment=assertion.environment" \
     --attribute-condition="assertion.repository_id == '$REPOSITORY_ID' && assertion.ref == 'refs/heads/main' && assertion.environment == 'cloud-$ENVIRONMENT'"
   gcloud iam service-accounts add-iam-policy-binding "$(account deploy)" --role=roles/iam.workloadIdentityUser \
     --member="principalSet://iam.googleapis.com/projects/$PROJECT_NUMBER/locations/global/workloadIdentityPools/github/attribute.environment/cloud-$ENVIRONMENT"
   ```

5. Cloud Run が自動で残す依頼の記録（住所と問い合わせ文字列を含む）を除く（[説明](https://docs.cloud.google.com/sdk/gcloud/reference/logging/sinks/update)）。

   ```sh
   gcloud logging sinks update _Default --add-exclusion=name=run-requests,filter='log_id("run.googleapis.com/requests")'
   ```

B. DB。段階 1 は Supabase の無料の枠、段階 2 からは、使う時だけ PlanetScale（「本番環境を用意する」の B と同じ書き方で、名前だけを変える）。

6. 画面で、東京（`ap-northeast-1`）にプロジェクトを作る。オーナーの許可が要る。
7. [Data API を切る](https://supabase.com/docs/guides/api/securing-your-api#disable-the-data-api)（Data API の画面の「Enable Data API」を切る）。
8. 「Connect」の画面から、2 つの住所を写す（[説明](https://supabase.com/docs/guides/database/connecting-to-postgres)）。`CYTELLECT_DATABASE_URL` は「Transaction pooler」（ポート 6543）、`CYTELLECT_DATABASE_DIRECT_URL` は「Session pooler」（ポート 5432）。直接の接続は IPv6 だけなので使わない。先頭を `postgresql+psycopg://` に替え、末尾に `?sslmode=require` を付ける。

C. Cloudflare。`services/app-worker` で行う。

9. 保管先を作る。`labs/` と `ledger/` は 14 日のあいだ消せないようにし、`incoming/` には付けない（[説明](https://developers.cloudflare.com/r2/buckets/bucket-locks/)）。

   ```sh
   cd services/app-worker
   pnpm cf r2 bucket create "$BUCKET" --location apac                      # オーナーの許可が要る
   pnpm cf r2 bucket lock add "$BUCKET" labs-14d labs/ --retention-days 14 --force
   pnpm cf r2 bucket lock add "$BUCKET" ledger-14d ledger/ --retention-days 14 --force
   jq -n --arg origin "$APP_ORIGIN" '{rules: [{allowed: {origins: [$origin], methods: ["PUT", "GET", "HEAD"],
     headers: ["content-type", "if-none-match"]}, exposeHeaders: ["etag"], maxAgeSeconds: 3600}]}' > "$W/cors.json"
   pnpm cf r2 bucket cors set "$BUCKET" --file "$W/cors.json" --force
   ```

10. 保管先の鍵を、画面で作る。種類は「Object Read & Write」、範囲はこの保管先だけ（[説明](https://developers.cloudflare.com/r2/api/tokens/)）。
    保管先の量の知らせも、Cloudflare の画面の通知で作る（本番だけ。量は別紙。画面の名前は、作る時に確かめる）。保管先には、支払いを止める上限がないため。
11. ログインの記録の DB を作る。番号を控える。道具の `github`（17）で使う（`place-entry` は、名前から自分で読む）。

    ```sh
    pnpm cf d1 create cytellect-proposal-staging --location apac           # オーナーの許可が要る
    ```

12. 反映のための鍵を、画面で作る。「Account API tokens」で、ひな型の「Edit Cloudflare Workers」をそのまま選び、**D1 の編集を足す**（ひな型には入っていない）。範囲は、このアカウントと `cytellect.app`（[説明](https://developers.cloudflare.com/workers/ci-cd/external-cicd/github-actions/)）。使うのは Workers と D1 の編集だけで、ひな型のほかの権限（R2、Pages、KV など）は使わない。絞ると手順が増えるので、ひな型のまま使う（2026-12-29、オーナーの判断）。

D. Modal。

13. 環境と、2 つのサービスユーザーを作る（[環境](https://modal.com/docs/guide/environments)、[サービスユーザー](https://modal.com/docs/guide/service-users)）。上限は変えない。表示された値は、パスワード管理ソフトに保存する。`api` のものは 15、`deploy` のものは 17 で使う。

    ```sh
    modal environment create "$ENVIRONMENT"
    for name in deploy api; do
      modal workspace service-users create "cytellect-$name-$ENVIRONMENT"          # 表示された 2 つの値は、この 1 回しか見られない
      modal workspace service-users set-role "cytellect-$name-$ENVIRONMENT" "$ENVIRONMENT" contributor
    done
    ```

E. 秘密の値を置く。

14. 身元の書類の鍵の組と、票の鍵を作る。秘密の側（`identity-private.json`）は中継サービスへ、公開の側（`identity-public.json`）は API へ渡す。2 つの側が組でないと、だれもログインできない。
    `$W` は端末を閉じると消えるので、道具の `keys` は、秘密の側も `cytellect-identity` として Secret Manager に置き、20 で中継サービスへ渡した後に消す。

    ```sh
    cd "$(git rev-parse --show-toplevel)"
    node services/proposal-worker/scripts/identity-key.mjs --kid "$ENVIRONMENT-$(date +%Y%m%d)" --out "$W"          # W05-1
    python3 -c 'import base64, secrets; print(base64.urlsafe_b64encode(secrets.token_bytes(32)).rstrip(b"=").decode())' > "$W/ticket"
    ```

15. API とジョブの値を、それぞれ 1 つにまとめて置く。無料は、請求先ごとに 6 版まで（無効にしただけの版も数える）。値を直した時は、新しい版を番号で読み戻して確かめてから、前の版を `gcloud secrets versions destroy` で消す。一覧と `latest` は、反映に数時間かかることがある（[説明](https://docs.cloud.google.com/secret-manager/docs/consistency)）。中の名前は、「鍵の一覧と交換」の表と、その下の「鍵ではない値」にあるもの。

    ```sh
    cp /dev/null "$W/api.json"; "${EDITOR:-vi}" "$W/api.json"      # {"CYTELLECT_DATABASE_URL": "…", …}
    cp /dev/null "$W/jobs.json"; "${EDITOR:-vi}" "$W/jobs.json"    # {"CYTELLECT_DATABASE_DIRECT_URL": "…"}
    jq -e 'type == "object" and all(.[]; type == "string" and length > 0)' "$W/api.json" "$W/jobs.json" > /dev/null
    for name in api jobs; do
      gcloud secrets create "cytellect-$name" --replication-policy=user-managed --locations="$REGION" --data-file="$W/$name.json"
      gcloud secrets add-iam-policy-binding "cytellect-$name" --member="serviceAccount:$(account jobs)" --role=roles/secretmanager.secretAccessor > /dev/null
    done
    gcloud secrets add-iam-policy-binding cytellect-api --member="serviceAccount:$(account api)" --role=roles/secretmanager.secretAccessor > /dev/null
    ```

F. GitHub。

16. 環境を作り、`main` だけに限る。`cloud-synthetic` を使うのは段階 2 の自動の利用（手順 2-9、作業 K20-3）からなので、テスト環境の用意では作らない（[説明](https://docs.github.com/en/rest/deployments/environments)）。

    ```sh
    for name in "cloud-$ENVIRONMENT"; do                                   # 段階 2 の手順 2-9 で、cloud-synthetic も同じに作る
      gh api -X PUT "repos/$REPO/environments/$name" --input - > /dev/null <<'JSON'
    {"deployment_branch_policy": {"protected_branches": false, "custom_branch_policies": true}}
    JSON
      gh api -X POST "repos/$REPO/environments/$name/deployment-branch-policies" -f name=main -f type=branch > /dev/null
    done
    ```

17. W20-2 の表のシークレットと変数を入れる。シークレットは、名前だけを書いて値を後から入れる：`gh secret set GOOGLE_PROJECT --env "cloud-$ENVIRONMENT"`。画面の住所もシークレットに入れる：`printf %s "$APP_ORIGIN" | gh secret set APP_ORIGIN --env "cloud-$ENVIRONMENT"`。変数は `gh variable set DISPATCH_MODE --env "cloud-$ENVIRONMENT" --body push` の形。`GOOGLE_PROVIDER` は `projects/<番号>/locations/global/workloadIdentityPools/github/providers/cytellect`、`API_ORIGIN` は次の手順の後に分かる。

G. 最初の 1 回だけ、手で置く。

道具の 5 つの命令（`release`、`place-api`、`place-entry`、`person`、`tick`）で行う。1 つずつ、別の日に、新しい端末で動かしてもよい。途中で止まったら、書かれた理由を直して、同じ命令をもう一度動かす。もう置かれているものは置き直さない（後の公開が、新しい版に替えていることがあるため）。始めに、することと、費用が出るサービスを 1 行で表示する。止めるなら Ctrl-C。

始める前に、Cloud Shell で 1 回だけ、リポジトリの写しを作る（履歴の中身は取らないので、小さい）。

```sh
git clone --filter=blob:none --sparse https://github.com/genellect/cytellect.git ~/cytellect
git -C ~/cytellect sparse-checkout set infra scripts services packages engines
```

別の日には、`git -C ~/cytellect pull --ff-only` の後に始める。Node.js、pnpm、`gh` は、リポジトリが決めた版が端末になければ、道具がホームに取る（合わせて 1 GB まで。Cloud Shell のホームは 5 GB）。

- GitHub には `gh auth login --hostname github.com --git-protocol https --web` で入る。表示された 8 文字を、手元のブラウザーで `https://github.com/login/device` に入れる。Cloud Shell の側でブラウザーを開く必要はない。`gh` がない端末では、先に下の `release` を動かすと、道具が `gh` を取り、その場所を付けた命令を表示して止まる。入ってから、もう一度 `release` を動かす。
- Cloudflare には、12 の API トークンで入る。`place-entry` が尋ね、画面にもディスクにも残さない。`wrangler login` は使わない。アカウントの番号は、Secret Manager の保管先の住所から読む。

| 番号 | 命令 | 変わるもの | 費用が出るサービス（値は別紙） |
|---|---|---|---|
| 18 | `release`、組み立てが始まったら `release --stop` | GitHub の変数、公開のパッケージ 3 つ、成果物。続けて、DB の表、Cloud Run のジョブと API、解析の台、中継サービスとその D1 の表 | 組み立てはなし（公開のリポジトリの Actions）。置く所は Cloud Run、Cloudflare の Workers と D1、Modal（置く時の確かめだけ） |
| 19 | `place-api` | DB の表、Cloud Run のジョブ 2 つと API、呼べる相手 2 つ、GitHub の `API_ORIGIN` | Cloud Run |
| 20 | `place-entry` | D1 の表、中継サービスとそのシークレット 5 つ、入口とその鍵、画面の住所の DNS、GitHub の `RELAY_DATABASE_ID` | Cloudflare の Workers と D1 |
| 20 の後 | `person` | D1 の、使う人と研究室の行 | Cloudflare の D1（数行の読み書き） |
| 21 | `release` | 自動の反映が動き始める。解析の台も置く | 上のすべて。台は、解析を頼んだ時に Modal |
| 22 | `tick` | 定期処理 `cytellect-tick` | Cloud Scheduler（無料は、請求先ごとに月 3 件まで。止めただけのものも数える。[料金](https://cloud.google.com/scheduler/pricing)）、呼ばれた API の Cloud Run |

Cloud Run の上限（手順 2）は、使った量の集計が遅れる分だけ、遅れて効く。止まるまでに使った分も請求される（[説明](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps)）。

18. `main` の `Verify` が終わっていることを確かめて、組み立てる。

    ```sh
    cd ~/cytellect && python3 scripts/cloud_setup.py release
    ```

    `release` を途中の段で動かしても、API か入口がまだなら、足りないものを示して始めない（この最初の組み立てを除く）。始める所で失敗した時は、自動の反映が動くようになっていることがある。表示に従い、もう一度動かすか、`release --stop` で止める。

    Actions の画面で組み立て（`build`）が動き始めたら、すぐに自動の反映を止める。始まった組み立ては、終わりまで続く。止めておくと、次のマージが、手で置く途中のものに重ねて置くことも、Modal に台を置くこともない。21 まで止めたままにする（道具は、動くようになっている間は止まる）。

      ```sh
      cd ~/cytellect && python3 scripts/cloud_setup.py release --stop
      ```

    パッケージ `cytellect-cloud-api`、`-check`、`-worker` は、初めて置かれた時から公開になる（ワークフローが作るパッケージは、リポジトリの公開の範囲を受け継ぐ。[説明](https://docs.github.com/en/packages/managing-github-packages-using-github-actions-workflows/publishing-and-installing-a-package-with-github-actions)）。画面ですることはない。**公開のパッケージは、非公開に戻せない**（[説明](https://docs.github.com/en/packages/learn-github-packages/configuring-a-packages-access-control-and-visibility)）。GPL などの部品のソースは、組み立てが、イメージより先に同じパッケージに置く（[docs/oss.md](../../oss.md#イメージの横に公開するソース)）。段 `cloud-list` がない古いコミットは、ソースを置けないので、新しくは組み立てられない（組み立て済みの版に戻すことはできる）。

    組み立てが終わると、同じ実行の `place` が、DB、API、解析の台、中継サービスの順に置く。入口の所で、API の住所（`API_ORIGIN`）がまだないので、失敗と出る。最初はこれでよい。途中の段で止まっても、直してから 19 を動かせばよい。残りは次の 2 つで行う：19 が API を呼べる相手と API の住所を、20 が中継サービスのシークレットと入口を置く。

19. DB と API を置く。

    ```sh
    cd ~/cytellect && python3 scripts/cloud_setup.py place-api
    ```

    18 が API まで置いていれば、置き直さずに、呼べる相手と API の住所だけを決める。まだなら、組み立てが済んだ最も新しい版を選び、だれでもイメージを読めることを確かめてから、DB と API を置く。DB の段で止まった時は、ジョブが書いた理由（`cloud_check_failed: …`）を表示する。

20. 中継サービスと入口を置く。手元に用意する値：12 の API トークン、管理者のメール、メールの差出人、Resend の API キー、Google のログインのクライアント ID とシークレット（上の「Google のログイン」）。

    ```sh
    cd ~/cytellect && python3 scripts/cloud_setup.py place-entry
    ```

    - 中継サービスにもうあるシークレットは替えない。`ADMIN_SIGNING_KEY` は道具が作り、だれにも見せない。
    - 入力を誤った値は、名前を 1 つ付けて入れ直す：`python3 scripts/cloud_setup.py place-entry --replace RESEND_API_KEY`（ほかに `GOOGLE_LOGIN_CLIENT_ID`、`GOOGLE_LOGIN_CLIENT_SECRET`）。Cloudflare の画面で消した時は、10 分たってから `place-entry` を動かすと、もう一度尋ねる。
    - 画面の住所を付ける前に、ほかで使っていないかを、名前の引き当てと、Cloudflare への問い合わせ（DNS の記録と、ほかの Worker）で確かめ、使っていれば付けずに止まる。Wrangler は、尋ねる相手がいない時、その住所と DNS の記録を黙って奪うため。本番の住所（`cytellect.app` と、その `www`、`app`、`api`、`send`）は、名前で断る。動かす前に、Cloudflare の画面の DNS で、使う名前の記録がないことを見ておくと確か。
    - 入口の鍵は、メモリーの上（`/dev/shm`）だけに置き、渡したら消す。どの鍵を送ったかの番号と時刻だけを、端末に控える。
    - 入口がどの鍵を持つかは、その鍵を送った時の Cloudflare の答えだけで決める。シークレットの一覧は、鍵を区別せず、古いこともある。答えが失われたら、10 分待ってから、新しい鍵を作って入れ替える。
    - 使っていない鍵が Google に残っていれば、番号と、消す命令を表示する。表示するのは、それより後に作った鍵が入口に届いたと分かっている時だけ。それまでは、鍵を手で消さない。
    - 端末の控えをなくした時は、どの鍵が使われているかを言えない。`place-entry --new-entry-key` で新しい鍵に替えると、前の鍵を消せるようになる。
    - 鍵を作れない（`Key creation is not allowed`）時は、組織の決まり `iam.disableServiceAccountKeyCreation` が効いている。このプロジェクトだけ外すかを決めてから、続ける。

    続けて、使う人を登録する（21 のログインの前に。別の日でもよい）。テスト環境の中継サービスには管理ページの住所がなく、登録していない人はログインできない。

    ```sh
    cd ~/cytellect && python3 scripts/cloud_setup.py person
    ```

    Google のアカウントのメールアドレス（画面に出ない。確かめのため 2 回）と、研究室の名前（Enter だけなら「検証」）を尋ねる。その名前の研究室の最初の人は代表、次からはメンバーになる。もう入っている人には何もしない。ほかの研究室にいる人は移さず、利用を止めた人は戻さない。本番では使えない（管理ページで登録する）。

    違う人を登録した時は、ログインの画面で Google のアカウントを選んでも入れない。その時は `python3 scripts/cloud_setup.py person --remove` を動かす。いま入っている人の一覧（研究室、役割、登録した日本時間、縮めたアドレス）が出るので、外す人の番号を選ぶ（Enter だけなら何も変えない）。それから、正しい人を `person` で登録する。研究室は残り、だれもいなくなった研究室に次に登録した人が代表になる。

21. 自動の反映を動かす。今度は最後まで通る。ここで中継サービスも、GitHub に入れた管理者のメールで置き直されるので、`person` がない道具で `github`（17）を動かした時は、始める前に、いまの道具の `github` をもう一度動かす（形の違うアドレスが入っていると、だれもログインできなくなる）。

    ```sh
    cd ~/cytellect && python3 scripts/cloud_setup.py release
    ```

    Web アプリにログインできることを確かめたら、`cd ~/cytellect && python3 scripts/cloud_setup.py forget --sign-in-works` で、Secret Manager に残した署名の鍵を消す。

    **開発用の Claude を入れる時**（要る時だけ。最初の用意では行わない） ログインした後の画面を Claude に確かめさせる時は、ご本人のセッションを渡さず、確認用の利用者（`check-a@cytellect.invalid`、研究室「確認用 A」の代表）のセッションを作る。

    ```sh
    cd ~/cytellect && python3 scripts/cloud_setup.py check-person
    ```

    - 値は、最後に 1 回だけ表示する。Claude の環境の設定 → Network secrets に、表示のとおり登録する：接続先は画面の住所のホスト、ヘッダーは `Cookie`、接頭辞はなし、値は `__Host-cytellect-session=<値>`。チャット、ファイル、GitHub には書かない。D1 に残るのはハッシュ値だけ。登録したら `clear` で画面から消す。
    - 登録している間、その Claude の環境のすべてのセッションが、テスト環境ではこの利用者として動く。見るだけではなく、解析を作ることも、消すこともできる。届くのは「確認用 A」だけなので、`person` は、この名前の研究室にだれも登録しない。
    - **費用** 利用者の登録は、D1 の数行の読み書きだけで、それだけの料金は出ない。この利用者で画像を取り込み、解析すると、Modal の計算の時間に応じた料金がかかる。取り込みと解析は、見積もりを示して、その都度オーナーの許可を得てから行う。
    - 期限は、最後に使ってから 90 日。使うたびに延びるので、使い終わったら `check-person --revoke` で終わらせ、Network secrets の登録も消す。中継サービスは、その時から断る。開いていた画面は、入口が覚えている身元の書類で、4 分までは動くことがある（道具は、余裕を見て 5 分と表示する）。それまでに渡した画像の住所は、渡してから 15 分で切れる。始めた解析は、終わりまで動く。利用者、研究室、その解析は残る。
    - 値をなくした時、画面でログアウトした時（そのセッションが終わる）は、`check-person` をもう一度動かす。生きている値はいつも 1 つで、前の値は使えなくなる。
    - ほかの人が一度でも使った「確認用 A」（いまの `person` ができる前に作ったもの）は、その人の解析が残っているので、`check-person` は何も変えずに止まる。Cloudflare の画面の D1 → `cytellect-proposal-staging` → Console で、`SELECT id, name FROM labs;` で番号を見て、`UPDATE labs SET name = '前の研究室' WHERE id = '<番号>';` で名前を変える。もう一度 `check-person` を動かすと、新しい研究室ができる。前の研究室と、その人と解析は、そのまま残る。確認用の利用者がいま入っている研究室の名前は、変えない。
    - `check-person` は端末だけで動く。出力をファイルやほかの命令に渡すと、何も変えずに止まる。
    - `person --remove` の一覧には、`c***@cytellect.invalid` と出る。

22. 定期処理を作る。`cytellect-nightly` のほうは、K16-2 が入ってから作る（[説明](https://docs.cloud.google.com/run/docs/triggering/using-scheduler)）。

    ```sh
    cd ~/cytellect && python3 scripts/cloud_setup.py tick
    ```

    これが最後。この端末から GitHub を使わないなら、`gh auth logout --hostname github.com` で出る（`gh` がない端末では、`tick` が、場所を付けた命令を最後に表示する）。

**手で行う時** 18 は `gh variable set CLOUD_STAGING_ENABLED --body true --repo "$REPO"` と `gh workflow run cloud-staging.yml --repo "$REPO"`、止めるのは `gh variable delete CLOUD_STAGING_ENABLED --repo "$REPO"`。19、20、22 は下のとおり。道具が使えない時と、道具が何をするかを確かめる時のために残す。「読み方」の始めの値を決めてから、リポジトリの写しの一番上で動かす。`$COMMIT` は、18 で組み立てた版。別の日には、始めの段をもう一度動かす。

```sh
# 始めに。別の日にも、もう一度
git fetch origin main                                       # 成果物が main のものかを、手元の履歴で確かめる
CLOUD_API_ACCOUNT=$(account api) CLOUD_JOBS_ACCOUNT=$(account jobs)
export CLOUD_FOLDER="$HOME/.cache/cytellect-cloud"          # 取ったものを、コミットごとに残す。checkout の外に置く
export GITHUB_REPOSITORY="$REPO" CLOUD_ENVIRONMENT="$ENVIRONMENT" CLOUD_APP_ORIGIN="$APP_ORIGIN" CLOUD_API_ACCOUNT CLOUD_JOBS_ACCOUNT \
  CLOUD_DISPATCH_MODE=push CLOUD_CPU_CONTAINERS=9 CLOUD_GPU_CONTAINERS=4
scripts/cloud_place.sh fetch "$COMMIT"
wrangler() { node node_modules/wrangler/bin/wrangler.js "$@"; }

# 19
for part in database api; do scripts/cloud_place.sh "$part" "$COMMIT"; done          # オーナーの許可が要る
for name in front tick; do
  gcloud run services add-iam-policy-binding cytellect-api --region="$REGION" --member="serviceAccount:$(account "$name")" --role=roles/run.invoker > /dev/null
done
API_ORIGIN=$(gcloud run services describe cytellect-api --region="$REGION" --format='value(status.url)')
printf %s "$API_ORIGIN" | gh secret set API_ORIGIN --env "cloud-$ENVIRONMENT" --repo "$REPO"

# 20。本番では、中継サービスの段を飛ばす
API_ORIGIN=$(gcloud run services describe cytellect-api --region="$REGION" --format='value(status.url)')
read -rsp "Cloudflare のアカウント ID: " CLOUDFLARE_ACCOUNT_ID; read -rsp "API トークン（12）: " CLOUDFLARE_API_TOKEN
export CLOUDFLARE_ACCOUNT_ID CLOUDFLARE_API_TOKEN WRANGLER_WRITE_LOGS=false
read -rp "ログインの記録の DB の番号（11。テスト環境のもの）: " RELAY_DATABASE_ID
read -rp "管理者のメール（別紙）: " RELAY_OWNER_EMAIL; read -rp "メールの差出人（別紙）: " RELAY_MAIL_FROM
export CLOUD_RELAY_DATABASE_ID="$RELAY_DATABASE_ID" CLOUD_RELAY_OWNER_EMAIL="$RELAY_OWNER_EMAIL" CLOUD_RELAY_MAIL_FROM="$RELAY_MAIL_FROM"
scripts/cloud_place.sh relay "$COMMIT"                      # D1 の移行と、中継サービス。オーナーの許可が要る
python3 scripts/cloud_setup.py relay "$CLOUD_FOLDER/$COMMIT/tree/services/proposal-worker"   # 署名の鍵。道具を使わなかった時は、14 の identity-private.json を渡す
( cd "$CLOUD_FOLDER/$COMMIT/tree/services/proposal-worker"
  openssl rand -base64 48 | wrangler secret put ADMIN_SIGNING_KEY --config wrangler.generated.json
  for name in RESEND_API_KEY GOOGLE_LOGIN_CLIENT_ID GOOGLE_LOGIN_CLIENT_SECRET; do
    wrangler secret put "$name" --config wrangler.generated.json              # 値は、尋ねられた時に入れる
  done
  # 使う人。値を入れた SQL を /dev/shm に作る（join-lab.sql）。:email（小文字）、:name、:lab（uuidgen の値）は ' で囲み、中の ' は 2 つ重ねる：'O''Brien'。:now は、囲まずにミリ秒の時刻（date +%s%3N）
  cp ~/cytellect/services/proposal-worker/scripts/join-lab.sql "$W/person.sql"; "${EDITOR:-vi}" "$W/person.sql"
  wrangler d1 execute cytellect-proposal-staging --remote --file "$W/person.sql"
  rm wrangler.generated.json )
gcloud iam service-accounts keys list --iam-account="$(account front)" --managed-by=user     # 前に作ったもの。下の secret put が成功したと表示されるまで、消さない
gcloud iam service-accounts keys create "$W/front.json" --iam-account="$(account front)"
scripts/cloud_place.sh front-settings "$COMMIT"
( cd "$CLOUD_FOLDER/$COMMIT/tree/services/app-worker"                         # そのコミットのファイル
  mkdir -p dist && echo preparing > dist/index.html                           # 仮の画面。21 で替わる
  wrangler deploy --var "API_ORIGIN:$API_ORIGIN" --domain "${APP_ORIGIN#https://}"     # オーナーの許可が要る。住所をほかで使っていないかを、先に確かめる
  wrangler secret put GOOGLE_SERVICE_ACCOUNT_KEY < "$W/front.json" )

# 22
API_ORIGIN=$(gcloud run services describe cytellect-api --region="$REGION" --format='value(status.url)')
gcloud scheduler jobs create http cytellect-tick --location="$REGION" --schedule="*/10 * * * *" --time-zone=Asia/Tokyo \
  --uri="$API_ORIGIN/v1/internal/maintenance/tick" --http-method=POST --attempt-deadline=120s --max-retry-attempts=1 \
  --oidc-service-account-email="$(account tick)" --oidc-token-audience="$API_ORIGIN"
# K16-2 が入ってから
gcloud run jobs add-iam-policy-binding cytellect-nightly --region="$REGION" --member="serviceAccount:$(account tick)" --role=roles/run.invoker > /dev/null
gcloud scheduler jobs create http cytellect-nightly --location="$REGION" --schedule="0 3 * * *" --time-zone=Asia/Tokyo \
  --uri="https://run.googleapis.com/v2/projects/$PROJECT/locations/$REGION/jobs/cytellect-nightly:run" --http-method=POST \
  --max-retry-attempts=0 --oauth-service-account-email="$(account tick)"
```

**確かめ方**
- `python3 scripts/cloud_check.py page --origin "$APP_ORIGIN"` と `python3 scripts/cloud_check.py closed --api "$API_ORIGIN"` が、どちらも `"ok": true`。
- E2-1 の幅広い画像から 10 点を送り、受け付けるか断るかと、断る理由が、PC 版と同じ（IM-05）。
- `GET /v1/session` の `retention_hours` が 720（30 日）。
- 一覧にない相手が API を呼べない：`gcloud run services get-iam-policy cytellect-api --region="$REGION"` に、`cytellect-front` と `cytellect-tick` だけがある。
- 費用の上限が効くことは、「費用の歯止めを試す」の CO-04 で確かめる。

**研究室の画像を使う時** いつでも使える。いつ、どの画像から使うかは、オーナーが決める。知っておくこと：テスト環境の解析は、最後に使ってから 30 日で消え、バックアップは取らない。

**エージェントが読めるもの** 公開画像だけを置いている間は、保管先、DB、記録、画面を読み、不具合の調査と確認に使ってよい。鍵は、値を見ない形で使う（2026-12-29、オーナーの判断。[チーム開発ルール §6](../../team-development.md#6-研究データの扱い)、[使い方](../../../CONTRIBUTING.md#オーナーの環境)）。研究室が未公開の画像を置いたら、その画像、ファイル名、結果、画面の写真は見ない。どう分けるか（例：未公開の画像だけの保管先と DB を別に作る、AI の鍵の範囲を替える）は、置く時にオーナーが決める。エージェントは、その時に読める範囲の一覧と、分け方の案を示す。

**戻し方** 使うのをやめる時は、`gh variable delete CLOUD_STAGING_ENABLED`、`gcloud scheduler jobs pause cytellect-tick --location="$REGION"`（`cytellect-nightly` も）、続けて `gcloud projects delete "$PROJECT"`（番号と ID がテスト環境のものと同じことを確かめてから。ほかのログインに使うプロジェクトは消さない）。Supabase、保管先、ログインの記録の DB、Modal の環境は、それぞれの画面で消す。保管先は、14 日の保護が切れるまで消せない。

**注意**
- 無料で動かせる定期処理は、請求先ごとに 3 件まで。本番と合わせると 4 件になる。テスト環境を使わない間は消す（`gcloud scheduler jobs delete`。止めただけの処理も、数に入る）。
- 移行が `cloud_migrate_failed: the database records the retention mode …` で止まったら、つなぐ先（`CYTELLECT_DATABASE_DIRECT_URL`）が、別の環境の DB。住所を直してから、もう一度動かす。
  - つなぐ先が正しく、解析がまだ 1 件もない時（`SELECT count(*) FROM workspaces` が 0）は、前に別の環境の設定で移行した DB。`DELETE FROM retention_policy` で記録を消してから、もう一度動かす。
  - 解析がある DB の記録は、消さず、書き換えない。`ttl` に替えると、作ってから 24 時間を過ぎた解析が、次の掃除で消える（本番の解析にも、この期限は書いてある。`manual` の間は使わない）。
- 段階 2 からは、検証用の DB を消したら、変数 `CLOUD_STAGING_ENABLED` も消す。次に使う時は、DB を作り、`cytellect-api` と `cytellect-jobs` の値を新しい版で置き、変数を戻してから、`cloud-staging.yml` を手動で動かす。

## 2. 本番環境を用意する

**目的** テスト環境と鍵も置き場所も分けて、本番環境とバックアップの置き場所を作る（手順 2-1）。

**担当** オーナー。エージェントは、値の一覧と確認。

**始める前に** 段階 1 の判定が済んでいる。「テスト環境を用意する」を 1 回通している。別紙の「本番環境」の行を開く。端末は、テスト環境とは別に開き直す（値を取り違えないため）。開発用 AI が使う Cloudflare の API トークンに R2 の読み取りがあれば、本番の保管先を作る前に外す（この権限は、アカウントのすべての保管先に及ぶ）。

**手順**

本番とバックアップの 2 つを、テスト環境を残したまま請求先につなげることを、作る前に確かめる（[§1](#1-テスト環境を用意する) の「始める前に」）。片方しかつなげない時は、どちらも作らずに止まる。

A. Google Cloud。

1. 「テスト環境を用意する」の A の 1、3、4、5 を、`ENVIRONMENT=production` と本番のプロジェクトで行う。プロジェクトは新しく作り、テスト環境のものを使わない。
2. 費用の上限（Spend cap）は付けない。使っている研究室の操作が、月の途中で止まるため。代わりに、知らせだけの予算を付ける（[説明](https://docs.cloud.google.com/sdk/gcloud/reference/billing/budgets/create)）。額は別紙。

   ```sh
   read -rp "予算の額と通貨（別紙）: " AMOUNT
   gcloud billing budgets create --billing-account="$BILLING" --display-name="cytellect-production" --budget-amount="$AMOUNT" \
     --filter-projects="projects/$PROJECT" --threshold-rule=percent=0.5 --threshold-rule=percent=0.8 --threshold-rule=percent=1.0
   ```

3. バックアップのプロジェクトを作り、置き場所を 1 つ作る。本番の API からは読めない（[説明](https://docs.cloud.google.com/sdk/gcloud/reference/storage/buckets/create)）。

   ```sh
   read -rp "バックアップのプロジェクト: " BACKUP_PROJECT; read -rp "バックアップの置き場所の名前: " BACKUP_BUCKET
   gcloud projects create "$BACKUP_PROJECT"                                       # オーナーの許可が要る
   gcloud billing projects link "$BACKUP_PROJECT" --billing-account="$BILLING"    # オーナーの許可が要る
   gcloud storage buckets create "gs://$BACKUP_BUCKET" --project="$BACKUP_PROJECT" --location=asia-northeast1 \
     --uniform-bucket-level-access --public-access-prevention --soft-delete-duration=0 --retention-period=14d    # オーナーの許可が要る
   gcloud storage buckets update "gs://$BACKUP_BUCKET" --lifecycle-file=infra/cloud/backup-lifecycle.json         # K19-1 が作る
   gcloud storage buckets add-iam-policy-binding "gs://$BACKUP_BUCKET" --member="serviceAccount:$(account jobs)" --role=roles/storage.objectUser
   ```

   書けるのはジョブのサービスアカウントだけ。API のサービスアカウントには、何の役割も付けない。置き場所の名前は、`cytellect-jobs` の中に `CYTELLECT_BACKUP_BUCKET` として入れる。確認用の研究室（W23）を作ったら、その番号を同じ所の `CYTELLECT_BACKUP_SKIP_LABS` に入れ、バックアップから外す。保持の設定を取り消せなくする操作（`--lock-retention-period`）は、復元の練習が 2 回終わってから、オーナーが決める。

B. DB（[作り方](https://planetscale.com/docs/cli/database)、[役割](https://planetscale.com/docs/cli/role)）。

4. 本番の DB を、東京に作る。台の大きさは別紙。

   ```sh
   read -rp "組織: " PLANETSCALE_ORG; read -rp "大きさ: " SIZE; export PLANETSCALE_ORG
   pscale database create cytellect --engine postgresql --region ap-northeast --major-version 17 --cluster-size "$SIZE" --replicas 0 --wait   # オーナーの許可が要る
   pscale role create cytellect main cytellect-api --inherited-roles pg_read_all_data,pg_write_all_data
   pscale role reset-default cytellect main          # 既定の役割 postgres の新しいパスワードが出る
   ```

   API の役割は、表の持ち主ではなく、研究室ごとの見える範囲（K17-2）の制限を受ける。ジョブは既定の役割 `postgres` を使う。表を作り、全体を書き出すため。`postgres` を受け継いだ別の役割では、代わりにならない。制限を受けない性質（`BYPASSRLS`）は受け継がれず、K17-2 の後に書き出しが失敗する（手元の PostgreSQL 16 で確かめた）。

5. 住所を作る（[説明](https://planetscale.com/docs/postgres/connecting/pgbouncer)）。API は中継（ポート 6432）と `cytellect-api` の役割、ジョブは直接（ポート 5432）と既定の役割。末尾は、どちらも `?sslmode=verify-full&sslrootcert=/etc/ssl/certs/ca-certificates.crt`（K7 が確かめる）。

C. Cloudflare、Modal、秘密の値、GitHub。

6. 「テスト環境を用意する」の C（保管先と鍵）、D、E、F を、本番の名前で行う。ログインの記録の DB（11）は作らず、いまの中継サービスのものを使う。鍵は、1 つもテスト環境と共用しない。
7. AI の鍵を分ける。中継サービスの本番と検証用に、別の鍵を作る（オーナーの許可が要る）。検証用の上限は 0 のままにする。
8. 中継サービスの本番に、W05 の移行と設定を入れる。`docs/proposal-deployment.md` の手順で、先に 0006 から 0008 を当てる。`wrangler.enabled.json` の `main` を `src/worker.ts` にし、`WEB_ENVIRONMENT`、`WEB_APP_ORIGIN`、`HOSTED_API_TOKEN_SHA256`、`LAB_PROPOSAL_USD_MONTH` を足して、コードを置く。続けて `IDENTITY_SIGNING_KEY` と、本番用の `GOOGLE_LOGIN_CLIENT_ID`、`GOOGLE_LOGIN_CLIENT_SECRET` を入れ、配布済みの PC 版でログインできることを確かめる。
9. 「テスト環境を用意する」の G の、手で行う時の 19、20（入口だけ）、22 を行う（道具はテスト環境だけに使える）。`scripts/cloud_place.sh fetch` には、テスト環境で通ったコミットを渡す。`CPU_CONTAINERS` の値は別紙。
10. 監視を当てる（K20-2 のファイル）。通知の条件には、将来、費用がかかることがあるので、オーナーの許可が要る。宛先のアプリは、[Google Cloud のアプリ](https://docs.cloud.google.com/monitoring/support/notification-options#mobile-app)を入れて、このプロジェクトを選ぶと一覧に出る。

    ```sh
    read -rp "知らせるメールアドレス: " MAIL; APP_HOST=${APP_ORIGIN#https://}
    gcloud beta monitoring channels create --display-name="mail" --type=email --channel-labels="email_address=$MAIL"
    CHANNELS=$(gcloud beta monitoring channels list --format='value(name)' | paste -sd, -)
    for path in / /v1/ready; do
      gcloud monitoring uptime create "cytellect $path" --resource-type=uptime-url --resource-labels="host=$APP_HOST,project_id=$PROJECT" \
        --protocol=https --validate-ssl=true --path="$path" --period=1 --timeout=10 --regions=asia-pacific,europe,usa-oregon
    done
    gcloud logging metrics create cytellect_tick --description="tick" --log-filter='resource.type="cloud_run_revision" AND jsonPayload.event="tick"'
    for name in outage cross-lab cost backup waiting; do
      CLOUD_APP_HOST="$APP_HOST" python3 scripts/cloud_release.py render "infra/cloud/monitoring/$name.json" > "$W/$name.json"
      gcloud monitoring policies create --policy-from-file="$W/$name.json" --notification-channels="$CHANNELS"
    done
    ```

11. `gh variable set CLOUD_PRODUCTION_ENABLED --body true` の後、「公開する」の手順で初めて置く。

**確かめ方**
- 「テスト環境を用意する」の確かめ方と同じ 3 つ。
- 検証用の鍵で本番に触れない：テスト環境の保管先の鍵で本番の保管先を読む、検証用の DB の役割で本番の DB に入る、検証用のサービスアカウントで本番の API を呼ぶ。3 つとも断られる。
- K20-2 の 5 つの通知を、わざと起こして届くことを確かめる。

**最初の研究室で使い始める** 使い始める日は、オーナーが決める。エージェントは、それまでにバックアップ（K19-2）と、利用者向けの説明（W25-1）を用意する。間に合わない時は、まだできていないものをオーナーに伝える。ほかの研究室は、段階 2 と 3 の判定の後に招く。

**戻し方** `gh variable delete CLOUD_PRODUCTION_ENABLED`。研究室の画像を置く前なら、作った物を消して作り直せる。置いた後は、消さない。

## 3. 住所とメールの設定

**目的** アプリの住所を入口につなぎ、PC 版のログインのコードと、サービスからのメールが届くようにする（手順 2-2）。公開サイトを移す時（W27）にも使う。

**担当** オーナー。

**始める前に** いまの DNS の記録を書き出して、手元に残す。公開サイトと `api.cytellect.app` の記録には触らない。

**手順**
1. 住所は、最初に入口を置く時の `--domain` で決まる（「テスト環境を用意する」の 20。[説明](https://developers.cloudflare.com/workers/configuration/routing/custom-domains/)）。DNS の記録と証明書は、その時に作られる。リポジトリのファイルには書かない。
2. 住所は 1 つだけ使える（API と保管先が、1 つの送り元だけを許すため）。替える時は、オーナーの許可を得て、続けて行う：保管先の CORS に新しい住所を足す、GitHub の `APP_ORIGIN` と中継サービスの `WEB_APP_ORIGIN` を替える、`scripts/cloud_place.sh front-settings "$COMMIT"` の後に `pnpm cf deploy … --domain <新しい住所>` を 1 回動かす、同じコミットを「公開する」で置き直す（API の設定が替わるまで、書き込みは 403）、監視と自動の利用の住所を替える、古い住所を CORS から外す。全員がログインし直す。以後の公開（`versions deploy`）は、住所を変えない。
3. メールの差出人を確かめる。中継サービスの本番の `MAIL_FROM` と、Resend の画面の、そのドメインの状態を見る。
4. 差出人のドメインがまだなら、サブドメインで足す（[説明](https://resend.com/docs/dashboard/domains/introduction)）。画面が示す 3 つの記録（`send` の MX と TXT、`resend._domainkey` の TXT）を、DNS に足す。オーナーの許可が要る。`cytellect.app` 自体の SPF（`-all`）と DMARC（`p=reject`）は変えない。差出人のドメインと署名のドメインが同じサブドメインなので、そのまま通る。
5. 開封とクリックの記録は切る。
6. PC 版の利用者には、コードのメールが届くかを確かめる。研究機関では、隔離されることがある。Web サービスのログイン（Google）は、メールを使わない。

**確かめ方**
- `curl -sSI "$APP_ORIGIN/" | head -n 1` が 200。`python3 scripts/cloud_check.py page --origin "$APP_ORIGIN"` が通る。
- 届いたメールの詳しい情報に、`spf=pass`、`dkim=pass`、`dmarc=pass` の 3 つがある。
- 配布済みの PC 版で、ログインと状態の確認が、これまでどおり動く。

**戻し方** 住所：Cloudflare の Workers の画面で、`cytellect-app` の住所を外す。メール：足した 3 つの記録を消し、`MAIL_FROM` を前の値に戻す。

## 4. 鍵の一覧と交換

**目的** どの鍵がどこにあり、どう替えるかを 1 つの表にする。90 日ごとと、漏れた疑いがある時に、1 つ 15 分以内で替える（手順 2-2、CO-07）。

**担当** オーナー。

**始める前に** 1 つずつ替える。2 つを同時に替えない。テスト環境で先に試す。

| 鍵（設定の名前） | 置き場所 | できること | 替え方 |
|---|---|---|---|
| `GOOGLE_SERVICE_ACCOUNT_KEY` | 入口の Worker のシークレット | API を呼ぶことだけ | A |
| `IDENTITY_SIGNING_KEY` と `CYTELLECT_IDENTITY_KEYS` | 中継サービスのシークレットと、`cytellect-api` | 利用者と研究室を示す書類の署名と、確かめ | B |
| `CYTELLECT_TICKET_KEY` | `cytellect-api` | 解析の台に渡す票の署名 | C |
| `CYTELLECT_DATABASE_URL` | `cytellect-api` | DB の行の読み書き | D |
| `CYTELLECT_DATABASE_DIRECT_URL` | `cytellect-jobs` | 既定の役割。DB の構造の変更と、全体の書き出し | D |
| `CYTELLECT_OBJECT_ACCESS_KEY_ID`、`CYTELLECT_OBJECT_SECRET_ACCESS_KEY` | `cytellect-api` | 保管先 1 つの中の読み書き | E |
| `MODAL_TOKEN_ID`、`MODAL_TOKEN_SECRET`（API 用） | `cytellect-api` | その環境の Modal の読み書き（呼ぶだけの役割はない） | E |
| `MODAL_TOKEN_ID`、`MODAL_TOKEN_SECRET`（反映用） | GitHub の `cloud-staging`、`cloud-production` | 同上 | F |
| `CLOUDFLARE_API_TOKEN` | GitHub の `cloud-staging`、`cloud-production` | Workers と D1 の編集 | F |
| `CYTELLECT_PROPOSAL_TOKEN` と `HOSTED_API_TOKEN_SHA256` | `cytellect-api` と、中継サービスの変数 | API から中継サービスを呼ぶこと | B と同じ順（新しいハッシュ値を足す、API の値を替える、古いハッシュ値を消す） |
| `ANTHROPIC_API_KEY`、`OPENAI_API_KEY`、`RESEND_API_KEY`、`MODAL_PROXY_TOKEN`、`ADMIN_TOKEN`、`ADMIN_SIGNING_KEY` | 中継サービスのシークレット | AI、メール、PC 版の GPU、管理の画面 | G |
| `CHECK_SESSION`、`CHECK_SESSION_A`、`CHECK_SESSION_B` | GitHub の `cloud-staging`、`cloud-production`、`cloud-synthetic`。テスト環境の「確認用 A」の値は、Claude の環境の Network secrets にも | 確認用の研究室だけ | H |
| `CYTELLECT_ERROR_DSN` | `cytellect-api` | エラーの連絡を送ること | E |

鍵ではないが、同じ入れ物に置く値：`cytellect-api` に `CYTELLECT_OBJECT_ENDPOINT`、`CYTELLECT_OBJECT_BUCKET`、`CYTELLECT_MAINTENANCE_CALLERS`（`cytellect-tick` のサービスアカウント）、`CYTELLECT_BUDGET_USD`、`CYTELLECT_DAILY_PLAN_USD`（K20-2 から）、`CYTELLECT_LAB_LIMITS`（W07-1 から）、`CYTELLECT_PROPOSAL_URL`（AI を使う時だけ）。`cytellect-jobs` に `CYTELLECT_BACKUP_BUCKET` と `CYTELLECT_BACKUP_SKIP_LABS`（K19-1 から）。`MODAL_ENVIRONMENT` は、環境の名前から、設定のファイルに入れる。

GitHub から Google Cloud へ入る所と、バックアップの置き場所には、鍵がない。PC 版の更新の署名鍵と、Store の鍵は、[リリースの署名](../../release-signing.md)と [Store への提出](../../windows-msix.md)の手順で替える。鍵を足す作業は、同じ PR でこの表に 1 行足す。

**手順**

まず、`cytellect-api` の中の値を替える関数を用意する。新しい版を足し、API に新しい台を作らせる。

```sh
change() {   # change <入れ物> <名前> < 新しい値。空の値を渡すと、その名前を消す
  gcloud secrets versions access latest --secret="$1" > "$W/old.json"
  jq --arg name "$2" --rawfile value /dev/stdin '($value | rtrimstr("\n")) as $new | if $new == "" then del(.[$name]) else .[$name] = $new end' \
    "$W/old.json" > "$W/new.json"
  gcloud secrets versions add "$1" --data-file="$W/new.json" && rm "$W/old.json" "$W/new.json"
}
restart() {  # 新しい版を作り、動いたことを確かめてから、すべての通信を向ける
  name="key-$(date +%Y%m%d%H%M)"
  gcloud run services update cytellect-api --region="$REGION" --revision-suffix="$name" --no-traffic > /dev/null
  gcloud run services update-traffic cytellect-api --region="$REGION" --to-revisions="cytellect-api-$name=100" > /dev/null
}
```

- A. 入口の鍵：`gcloud iam service-accounts keys create "$W/front.json" --iam-account="cytellect-front@$PROJECT.iam.gserviceaccount.com"`、`services/app-worker` で `pnpm cf secret put GOOGLE_SERVICE_ACCOUNT_KEY --name <入口の Worker の名前> < "$W/front.json"`、`page` を確かめる、`gcloud iam service-accounts keys delete <古い番号> --iam-account=…`。
- B. 身元の書類：「テスト環境を用意する」の 14 で新しい組を作る。名前（`--kid`）は、いまの鍵と違うものにする（同じ名前が 2 つあると、API は起動しない）。公開の側を、いまの一覧に足して（`jq -s '{keys: map(.keys[])}' <いまの一覧> "$W/identity-public.json"`）`change cytellect-api CYTELLECT_IDENTITY_KEYS`、`restart`。次に、中継サービスの `IDENTITY_SIGNING_KEY` を替える。10 分待ち（漏れた疑いの時は待たずに）、古い公開の側を消して、もう一度 `change` と `restart`。API が書類を断っても（順番を誤った時など）、入口は書類を取り直して 1 回だけ送り直し、だめなら 503 `busy_try_again` を返すので、ログイン中の人がログインの画面へ移ることはない。
- C. 票：`cloud flag accept_analysis false --reason=key` で新しい解析を止め、動いている解析が終わるのを待つ（最長 15 分。急ぐ時は待たない。動いていた解析は、やり直しになる）。`change cytellect-api CYTELLECT_TICKET_KEY`、`restart`、`cloud flag accept_analysis true --reason=key`。
- D. DB。API の役割は、新しい名前の役割を `pscale role create` で作り、`change`、`cloud check`（新しい住所と権限を、API に渡る前に確かめる）、`restart`。`page` と、解析の一覧が開くことを確かめてから、古い役割を `pscale role delete` で消す。ジョブの既定の役割は、`pscale role reset-default cytellect main` で新しいパスワードにし、すぐ `change cytellect-jobs CYTELLECT_DATABASE_DIRECT_URL`、`cloud check`。替えた時から古いパスワードは使えないので、公開の途中と、夜間の処理の時間（3 時から 4 時）を避ける。Supabase では、画面でパスワードを替える（その間、つながっている依頼は切れる）。
- E. 画面か CLI で新しい鍵を作り、`change`（組の鍵は 2 回続けて）、最後に `restart` を 1 回。確かめてから、古い鍵を消す。Modal は `modal workspace service-users create` で新しいサービスユーザーを作り、替えた後に古いほうを `delete`。
- F. 新しい鍵を作り、`gh secret set <名前> --env cloud-<環境>`。テスト環境は `gh workflow run cloud-staging.yml` で確かめる。古い鍵を消す。
- G. 提供元で新しい鍵を作り、`pnpm cf secret put <名前> --config wrangler.enabled.json`（`docs/proposal-deployment.md`）。古い鍵を消す。
- H. テスト環境の「確認用 A」は、`python3 scripts/cloud_setup.py check-person` をもう一度動かす。新しい値ができ、古い値は止まる。止めるだけなら `--revoke`。ほかは、W23 の `create-web-session.mjs` で、先に `--revoke` で古い値を止め、次に新しい値を作る。

替えた後の片付け：7 日たって問題がなければ、古い版を `gcloud secrets versions destroy <番号> --secret=<入れ物>` で消す。無効にしただけの版は、数に入る（無料は、請求先ごとに 6 版まで）。

**確かめ方** 替えた鍵ごとに、始めた時刻、`page` と `cpu` の確認が通った時刻、古い鍵が使えないことを記録する。15 分を超えたものは、手順を直して、もう一度行う。テスト環境で、すべてを 1 回ずつ行う（CO-07）。

**戻し方** 古い鍵を消す前なら、`gcloud secrets versions access <前の番号> --secret=<入れ物>` の中身を新しい版として足し、`restart`。

**注意** Workers の版は、その時の鍵を含む。鍵を替えた後に、替える前の版へ `wrangler rollback` で戻すと、古い鍵に戻る。前の版へ戻す時は、「切り戻す」の手順だけを使う。

## 5. 公開する

**目的** テスト環境で動いた版を、本番に置く（手順 2-5）。

**担当** エージェントかオーナー。マージの許可は、本番への反映の許可を兼ねる。切り戻しと、マージしていない版の公開は、別の指示が要る。

**始める前に**
- テスト環境の `cloud-staging.yml` が、そのコミットで最後まで成功している。
- `cytellect-tick` の記録に、待ちの行列がない。研究室が大きな解析を流している時は、終わるのを待つ。
- 列を消す移行がある時は、`REMOVES_SINCE` のコミットが、いまの本番の版に含まれている。

**手順**
1. 段階 2 からは、検証用の DB と変数 `CLOUD_STAGING_ENABLED` を用意し、`gh workflow run cloud-staging.yml` を動かす。
2. 中継サービスに変更があれば、先に `docs/proposal-deployment.md` の手順で置く。
3. `gh workflow run cloud-production.yml -f commit="$COMMIT"`。GraphQL を使えない所では `gh api -X POST "repos/$REPO/actions/workflows/cloud-production.yml/dispatches" -f ref=main -f "inputs[commit]=$COMMIT"`。
4. 進み具合を見る。順番は、DB、API、解析の台、画面と入口、確認。どこかで落ちると、そこで止まる。変数 `CLOUD_PRODUCTION_RETURN` が `true` の時だけ、自動で前の版へ戻る。
5. 終わったら、30 分の間、待ちと失敗の数を見る。

   ```sh
   gcloud logging read 'resource.type="cloud_run_revision" AND jsonPayload.event="request"' --freshness=30m --format=json \
     | python3 scripts/cloud_release.py failures
   ```

6. 検証用の DB を使わなければ、消して変数を外す。

**確かめ方** 実行の Summary に、前の版、置いた版、決めた理由がある。`curl -sS "$APP_ORIGIN/v1/ready" | jq -r .version` が、置いたコミットと同じ。成果物 `cloud-<コミット>-production` に、イメージの digest と時刻が残っている。PR に、実行の番号を書く。

**戻し方** 「切り戻す」。

## 6. 切り戻す

**目的** 前の版に、10 分以内に戻す（RB-5、RB-6、RL-01）。DB は戻さない（RB-4）。

**担当** オーナーの指示が要る。テスト環境と、許可された自動の切り戻しは、指示なしで行ってよい。

**始める前に** 戻すきっかけを確かめる：5xx が 5 分間 2% を超える、自動の利用が 2 回続けて失敗、参照の画像の基準から外れる、1 枚の時間が 1.5 倍になる。数値が変わった疑いなら、先に「解析を止める、再開する」で止める。

**手順**
1. 戻す先を決める。前の版は、実行の Summary か、成果物の `before` にある。
2. `gh workflow run cloud-return.yml -f environment=production -f commit=<前のコミット>`。画面と入口、解析の台、API の順に戻る。いまの版の部品を読めずに止まったら（`previous_list_…`、`previous_file_…`）、`-f live=none` を足して、もう一度動かす。開いたままの画面は、読み直しが要る。
3. GitHub が使えない時は、手元で同じことをする。本番の鍵を持つ端末だけで行える。W20-2 の表の値を、環境変数に入れてから動かす（名前は `scripts/cloud_place.sh` と `cloud-place.yml` にある。足りない値は、`cloud_place_value_missing: <名前>` で分かる。プロジェクトは `CLOUDSDK_CORE_PROJECT`）。成果物は GitHub にあるので、本番に置くたびに、置いた版と 1 つ前の版を、手元の、checkout の外のフォルダーに `fetch` しておく。`containers` には、GitHub の名前と、パッケージを読むだけの短い期限のトークンを `REGISTRY_USERNAME` と `REGISTRY_PASSWORD` に入れる。上の `live=none` は、`CLOUD_LIVE=none` で渡す。

   ```sh
   git fetch origin main                                    # 成果物が main のものかを、手元の履歴で確かめる
   scripts/cloud_place.sh fetch "$COMMIT" && scripts/cloud_place.sh back "$COMMIT"
   ```

   途中で落ちた部分があっても、残りは続く。最後の行 `not done: …` に、できなかった部分が出る。その時は、同じ `back` をもう一度動かす。部分を 1 つずつ動かさない（`front` だけを動かすと、壊れた API も確かめて止まる）。画面（`front`）が戻らないと、API は新しい版のまま残る。API だけを急いで戻すなら、次の 4。

   テスト環境の自動の `back` が落ちた時も、上の 2 つのコマンドを手元で動かす。GitHub の「失敗した仕事だけをやり直す」では戻らない。落ちた版を置く仕事からやり直しになり、API が始めの版でなければ、そこで止まって `back` は動かない。

4. API だけを急いで戻す時は、`scripts/cloud_place.sh api-kept "$COMMIT"`（数秒）。その後 30 分以内に、台も戻すか、直した版を置く。新しい台と古い API の組み合わせを、長く残さない。
5. GPU の結果が変わった時は、戻した後に、影響した解析に印を付け、計算し直しを案内する。使ったコンテナの版は、結果に残っている。

**確かめ方** `/v1/ready` の版が、前のコミット。`cloud_check.py cpu` が通る。始めた時刻と、通った時刻を記録する（10 分以内）。

**戻し方** 直した版を「公開する」で置く。

**練習** 段階 2 で 2 回、その後は四半期ごとに 1 回。1 回目は全部、2 回目は画面、API、解析（CPU）、GPU を 1 つずつ戻し、それぞれの時間を書く。

## 7. DB と画像を戻す

**目的** 誤った変更や、壊れた時に、ある時点の状態を別の場所に戻し、必要な分だけ写し戻す（RB-3、RB-10、RS-01、RS-08）。使う道具は K19-2 と K16-1 が作る。

**担当** オーナーと、手を動かす 1 人。

**始める前に**
- 14 日以内に消した解析を戻すだけなら、画面のゴミ箱から戻す。この手順は使わない。
- 夜間の処理を止める：`gcloud scheduler jobs pause cytellect-nightly --location="$REGION"`。戻す間に、消す処理を進めないため。
- 見るだけにする：`cloud flag read_only true --reason=restore`。
- 「鍵の一覧と交換」の `change` と `restart` を、この端末に貼る。
- `SINCE` は、書き出しから戻す時は、その書き出しを始めた時刻（名前に入っている）にする。
- 本番では `--yes-production` を付ける。`restore-workspace`、`restore-files`、`verify` は、「見るだけ」の間しか動かない（K19-2）。テスト環境では付けない。

| 起きたこと | すること |
|---|---|
| 1 つの解析の中身を誤って変えた | A、B、D |
| DB の全体が壊れた | A、C、D |
| 保管先のファイルが足りない | `cloud restore-files --workspace=<番号> --yes-production`、`cloud verify --workspace=<番号> --yes-production`、D |

**手順**

A. 別の場所に戻す。いまの DB の上には戻さない。

1. 戻す時点を決めて控える：`SINCE=2027-01-15T02:55:00+09:00`。2 日以内なら提供元の[時刻を指定した復元](https://planetscale.com/docs/postgres/backups/point-in-time-recovery)（5 分前まで）、3〜14 日前なら毎晩の書き出し。14 日より前には戻せない。
2. 時刻を指定する時は、画面で新しい枝に戻す（オーナーの許可が要る）。枝では役割のパスワードが新しくなるので、`pscale role reset-default cytellect <枝>` で既定の役割の住所を作る。
3. 書き出しを使う時は、空の DB を作って戻す。同じ DB のサーバーの中に作れば、新しい資源は要らない。

   ```sh
   read -rp "ホスト: " PGHOST; read -rp "既定の役割: " PGUSER; read -rsp "パスワード: " PGPASSWORD; echo
   export PGHOST PGUSER PGPASSWORD PGPORT=5432 PGDATABASE=postgres PGSSLMODE=verify-full PGSSLROOTCERT=system
   psql -X -c 'CREATE DATABASE cytellect_restore'
   read -rsp "その DB の住所（postgresql+psycopg://…/cytellect_restore?…）: " RESTORED; echo
   printf %s "$RESTORED" | change cytellect-jobs CYTELLECT_RESTORE_DATABASE_URL
   read -rp "書き出しの名前（database/ の下）: " DUMP
   CLOUD_TIMEOUT=3600 cloud restore-database --dump="$DUMP" --yes-production
   ```

   2 の枝を使う時は、枝の住所を同じ `CYTELLECT_RESTORE_DATABASE_URL` に入れ、`cloud restore-database --prepared --yes-production` を動かす。戻った依頼が勝手に動き出さず、後から圧縮した画像も見つかるようにするため。

B. 1 つの解析だけを写し戻す。

4. その解析の行を、いまの DB へ写し、画像との食い違いを確かめる。

   ```sh
   read -rp "解析の番号: " ANALYSIS
   cloud restore-workspace --workspace="$ANALYSIS" --replace --yes-production
   cloud verify --workspace="$ANALYSIS" --yes-production
   ```

C. DB の全体を替える。戻した時点より後の編集は失われる。失われる範囲を、替える前に研究室へ知らせる。

5. 枝へ替える時は、先に `pscale role create cytellect <枝> cytellect-api --inherited-roles pg_read_all_data,pg_write_all_data` で、API の役割を作る。新しい住所を入れる：`change cytellect-api CYTELLECT_DATABASE_URL`、`change cytellect-jobs CYTELLECT_DATABASE_DIRECT_URL`。まだ `restart` しない。ジョブは次の実行から、新しい DB を使う。
6. 間を空けずに `cloud flag read_only true --reason=restore`。戻した DB には、いまの「見るだけ」の値が入っていないため。ここまで済めば、API の新しい台がどちらの DB につながっても、書き込みは受け付けない。
7. 控えた時点より後に消した解析を、消し直す。先に数を見て、合っていれば `--apply` を付ける。最後に、画像との食い違いを確かめる。

   ```sh
   cloud replay-deletions --since="$SINCE"
   cloud replay-deletions --since="$SINCE" --apply
   cloud verify --yes-production
   ```

8. `restart`。解析の一覧と、参照の解析が開くことを確かめる。

D. 片付ける。

9. `change cytellect-jobs CYTELLECT_RESTORE_DATABASE_URL < /dev/null`、`gcloud scheduler jobs resume cytellect-nightly --location="$REGION"`、`cloud flag read_only false --reason=restore`。

**確かめ方** `cloud verify` の食い違いが 0。参照の解析のハッシュ値がすべて一致する。戻した時点より後に消した解析が、一覧に出ない。かかった時間と、失われた範囲を記録する。

**戻し方** C で替えただけなら、前の住所を入れ直して `restart`。元の DB は、確かめが終わるまで消さない。

**行ごとの見える範囲を外す（K17-2 を戻す時。RB-4）** 表の持ち主である既定の役割で動かす。A の 3 と同じ書き方で、つなぐ先を環境変数に入れてから行う。その後、同じ中身の移行を次の番号で出す。

```sh
psql -X -v ON_ERROR_STOP=1 --single-transaction <<'SQL'
DO $$
DECLARE t text;
BEGIN
  FOR t IN SELECT format('%I.%I', schemaname, tablename) FROM pg_policies WHERE policyname = 'lab' LOOP
    EXECUTE format('ALTER TABLE %s NO FORCE ROW LEVEL SECURITY', t);
    EXECUTE format('ALTER TABLE %s DISABLE ROW LEVEL SECURITY', t);
  END LOOP;
END $$;
SELECT count(*) AS still_limited FROM pg_class WHERE relrowsecurity;
SQL
```

`still_limited` が 0 なら終わり。手元の PostgreSQL 16 で、外した後に API の役割からすべての行が見えることを確かめた。

**ログインの記録（Cloudflare の D1）** 30 日前まで（無料プランでは 7 日前まで）の時刻に戻せる：`pnpm cf d1 time-travel restore DB --timestamp=<時刻> --config wrangler.enabled.json`。その場で上書きするので、先に `pnpm cf d1 time-travel info DB` で、いまの位置を控える。止めたログインや、使った額の記録も戻ってしまう。ほかに手がない時だけ、オーナーが決める。

## 8. 費用の歯止めを試す

**目的** 上限と枠が、書いたとおりに止めることを、ほかの研究室を招く前に確かめる（CO-04、CO-05、CO-06、CO-09）。

**担当** オーナー（上限の変更）と、手を動かす 1 人。4 つとも、始める前にオーナーの許可が要る。見積もりは別紙。

**始める前に** 本番と PC 版が動いていることを確かめる。ワークスペース全体の Modal の上限は、PC 版も止めるので、試さない。

**手順**

CO-04（段階 1。Cloud Run の上限）
1. 検証用の予算の額を、画面で小さい額（値は別紙）に下げる。始めた時刻を書く。
2. 何もしないジョブを並べて、台の時間を使う。1 回で 5 台 × 550 秒。回数は、別紙の見積もりから決める。その間、別の端末で `page` の確認を 1 分ごとに動かす。

   ```sh
   gcloud run jobs execute cytellect-migrate --region="$REGION" --tasks=5 --args=sleep,550 --wait          # オーナーの許可が要る
   python3 scripts/cloud_check.py page --origin "$APP_ORIGIN" --tries 1
   ```

3. 止まった時刻、画面の表示、`tick` と `cytellect-nightly` が動くかを書く。上限は、サービスだけでなくジョブも止める。動いている依頼は、最後まで終わる。
4. 予算の画面で「Lift spend cap」を押す。戻るまでの時間を書く（公式の説明では、最大 1 時間）。
5. 額を元に戻す。同じ月は、額を上げない限り、もう止まらない。月が替わるまで、毎日 1 回、請求の画面を見る。

CO-05（段階 2。止まらない解析）
1. `CYTELLECT_DAILY_PLAN_USD` を、別紙の小さい値にして `restart`。
2. `uv run python scripts/cloud_load.py --origin "$APP_ORIGIN" --sessions <ファイル> --labs 1 --images 18 --repeat 20 --engine gpu --state warm --limit-images 360 --json /dev/null` を始める。オーナーの許可が要る。
3. スマートフォンに「費用が予定の 2 倍」が届いた時刻を書く。始めてから 10 分以内。
4. 届いたら `cloud flag accept_analysis false --reason=cost`。最後の解析が始まった時刻を書く。使った額（`cloud ledger`）が、別紙の基準の内か。
5. 値を戻し、`cloud flag accept_analysis true --reason=cost`、残った解析を消す。

CO-06（段階 1。48 時間、誰も使わない）
1. 解析が 0 件なのを確かめ、`gh variable delete CLOUD_SYNTHETIC_ENABLED` で自動の利用を止め（終わったら `gh variable set CLOUD_SYNTHETIC_ENABLED --body true` で戻す）、`main` へのマージがない 48 時間を選ぶ。
2. 48 時間の後、`modal container list --env staging` が空か、`modal environment billing report staging --for yesterday` の額、Google Cloud の請求の画面、R2 の画面を書く。
3. 0 でない所があれば、何が動かしたかを記録から調べる。

CO-09（段階 2。枠を使い切る）
1. テスト環境の `CYTELLECT_BUDGET_USD` を、別紙の小さい額にして `restart`。
2. 18 枚の解析を続けて流す。待っている解析に、枠の理由と再開の日が画面に出ること、`jobs.waiting` が `budget` になることを確かめる。
3. その間に、PC 版の細胞の検出と、本番の `cpu` の確認が、どちらも通ることを確かめる。
4. 枠を元に戻す。待っていた解析が、頼み直さなくても動き出す（RB-11）。

**確かめ方** 4 つの記録（時刻、止まったもの、戻るまでの時間）が、非公開の記録にある。PR には、額を書かず、合格か不合格かと、時間だけを書く。

**戻し方** それぞれの最後の手順。戻し忘れを防ぐため、終わりに、別紙の値と、`gcloud secrets versions access latest --secret=cytellect-api | jq -r .CYTELLECT_BUDGET_USD` を見比べる。

## 9. 解析を止める、再開する

**目的** 費用、不具合、外部の障害の時に、新しい解析を 60 秒以内に止める。見る、書き出すは続ける（CO-03）。

**担当** 気づいた人。止めるのに許可は要らない。再開はオーナーが決める。

**始める前に** 理由を一言にする（例：`cost`、`wrong-result`、`modal-down`）。研究室の名前や、結果の中身を書かない。

**手順**

| 強さ | すること | 止まるもの |
|---|---|---|
| 1 | `cloud flag accept_analysis false --reason=cost` | 新しい解析。待っている解析は残る |
| 2 | `cloud flag read_only true --reason=cost` | 変更のすべて（新しい解析、統計、輪郭の修正、削除）。見る、書き出すは続く |
| 3 | 全部を止める（下） | 動いている解析も、書き出しも |

関数 `cloud`（「読み方」）がない端末では、同じことを次の 1 行で行う。

```sh
gcloud run jobs execute cytellect-migrate --region="$REGION" --args=cytellect,cloud,flag,accept_analysis,false,--reason=cost --wait
```

強さ 3。上の 1 か 2 の後に行う。

```sh
name="off-$(date +%Y%m%d%H%M)"
gcloud run services update cytellect-api --region="$REGION" --update-env-vars=CYTELLECT_DISPATCH_MODE=off --revision-suffix="$name" --no-traffic
gcloud run services update-traffic cytellect-api --region="$REGION" --to-revisions="cytellect-api-$name=100"
modal container list --env "$ENVIRONMENT" | grep -oE 'ta-[A-Za-z0-9]+' | sort -u | xargs -r -n 1 modal container stop --yes
```

テスト環境では、先に `gh variable delete CLOUD_STAGING_ENABLED`。次のマージが新しい版を置き、`CYTELLECT_DISPATCH_MODE` が元に戻るため。

`modal app stop` は使わない。止めたアプリは元に戻せず、置き直しになる。

再開する時は、`cloud flag accept_analysis true --reason=<文>`（強さ 2 では `cloud flag read_only false --reason=<文>`）。強さ 3 の後は、先に「公開する」で同じコミットを置き直す（`CYTELLECT_DISPATCH_MODE` が元に戻る）。

**確かめ方** 記録に `flag_changed` が出る。その後に `job_started` が増えない。画面に「点検のため、新しい解析を止めています。」が出る。保存した結果が開き、書き出しが終わる。

**戻し方** 上の「再開する時」。15 分以内に始まらない解析は、10 分ごとの `tick` が待ち行列へ戻す。

## 10. 14 日間の自動の利用の見方

**目的** 14 日間の成功の割合と費用を、同じ数え方で出す（RL-03、CO-01。数え方は K20-3）。

**担当** エージェント。判定はオーナー。

**始める前に** 最初の 3 日で、`page` の間隔の中央値を見た。20 分を超えていたら、K20-3 の 4 の形に替えてから数え始める。始めた日時を書く。動かし始める時は `gh variable set CLOUD_SYNTHETIC_ENABLED --body true`。

**手順**
1. 実行の一覧を、1 日ずつ集める。1 回の検索で返るのは 1,000 件までのため。

   ```sh
   for day in $(seq 0 14); do
     gh api --paginate "repos/$REPO/actions/workflows/cloud-synthetic.yml/runs?event=schedule&per_page=100&created=$(date -u -d "-$day day" +%F)" \
       --jq '.workflow_runs[] | select(.conclusion == "success" or .conclusion == "failure" or .conclusion == "timed_out") | {level: .display_title, at: .run_started_at, ok: (.conclusion == "success")}'
   done | jq -s 'unique_by([.level, .at])' > "$W/runs.json"
   python3 scripts/cloud_check.py report --runs "$W/runs.json" --days 14
   ```

2. 同じ期間の死活監視の割合を、Google Cloud の「Uptime checks」の画面で見る。
3. 失敗した実行を 1 つずつ開き、`code` ごとに数える。GitHub の側の失敗（実行環境が用意できない、取り出しの失敗）は、理由を書いて別に数える。ただし、割合からは除かない。
4. 費用を比べる。台帳は、始める日と終わる日の `cloud ledger --month=<YYYY-MM>` の差、各社は `modal environment billing report production --start <始めの日> --end <終わりの日>` と、請求の画面。
5. DB の順番待ちの長さを見る。95% の値が 0.5 秒（500 ミリ秒）を超えていたら、ロックを解析ごとに分ける作業を起こす（K2-3）。出るのは 100 ミリ秒以上待った分だけ。

   ```sh
   gcloud logging read 'jsonPayload.event="db_lock_wait"' --freshness=14d --format=json \
     | jq '[.[].jsonPayload.ms] | sort | {count: length, p95: .[(length * 0.95 | floor)], longest: last}'
   ```

**確かめ方** `passed` が `true`。死活監視も 99.5% 以上。台帳と明細の差が 10% 以内、予測との差が 20% 以内。

**戻し方** 不合格なら、直した日から数え直す。途中の日を除いて足し合わせない。

## 11. 事故の時の最初の 30 分

**目的** 被害を広げずに止め、何が起きたかを後から調べられるように残す。

**担当** 気づいた人が始める。オーナーに、電話かスマートフォンですぐ知らせる（連絡先と対応の時間は別紙）。

**始める前に** 開くもの：この手順書、記録の画面、別紙の連絡先。すべての場合で、最初に時刻を書き、以後、したことと時刻を 1 行ずつ残す。画面の写真に、研究データを写さない。

**手順**

A. ほかの研究室のデータが見える（疑いも含む）
1. 0〜5 分：「見るだけ」ではなく、入口を閉じる。見ること自体が被害になるため。`services/app-worker` で `echo '{}' | pnpm cf secret put GOOGLE_SERVICE_ACCOUNT_KEY --name cytellect-app`（使えない値を入れる）。これが断られたら（置きかけの版がある時）、すぐ下の `remove-iam-policy-binding` に替える。画面は開くが、すべての `/v1/` が 503 になり、「停止」の通知も届く。Cloudflare に入れない時は、`gcloud run services remove-iam-policy-binding cytellect-api --region="$REGION" --member="serviceAccount:cytellect-front@$PROJECT.iam.gserviceaccount.com" --role=roles/run.invoker`（効くまで数分かかる）。閉じたことは、`python3 scripts/cloud_check.py page --closed --origin "$APP_ORIGIN"` で確かめる（約 1 分）。`remove-iam-policy-binding` で閉じた時は、入口は開いたまま、API だけが断るので、これは `internal_404_not_found` になる。代わりに、`gcloud run services get-iam-policy cytellect-api --region="$REGION"` に `cytellect-front` がないことを見る。
2. 5〜15 分：残す。`gcloud logging read '(jsonPayload.event="cross_lab_refused" OR jsonPayload.event="lab_mismatch" OR jsonPayload.event="request")' --freshness=7d --format=json > "$W/records.json"`。Cloudflare の画面で、入口の版の一覧も残す。
3. 15〜30 分：範囲を調べる。どの版から、どの窓口で、どの研究室の、どの解析が、誰に見えたか。番号だけで書く。1 つ前の版で起きなければ「切り戻す」。
4. オーナーが、該当する研究室へ知らせる。分かっていること、分かっていないこと、次に知らせる時刻を書く。
5. 直した版で TN-01、TN-03、TN-04 が通るまで、開けない。閉じている間は、変数 `CLOUD_PRODUCTION_RETURN` を `false` にし、`cloud_place.sh` の `fetch`、`database`、`api`、`containers` を手で動かす。入口も直す時は、`cloud_check.py page --closed` で確かめて `front` を置く。置いてある画面のファイルを信用できない時は、`CLOUD_LIVE=none` を付け、前の版の部品を引き継がない。

B. データが失われた、壊れた
1. 0〜5 分：夜間の処理を止め（`gcloud scheduler jobs pause cytellect-nightly --location="$REGION"`）、`cloud flag read_only true --reason=data-loss`。
2. 5〜15 分：何が、いつまで正しかったかを調べる。`service_flags` の `nightly_done` の時刻と、`purges` の表を見る。
3. 15〜30 分：「DB と画像を戻す」の 1 と 2。いまの DB の上には、書かない。
4. 失われた範囲を、研究室へ知らせる。

C. 費用が急に増える
1. 0〜5 分：`cloud flag accept_analysis false --reason=cost`。5 分たっても増えれば、「解析を止める、再開する」の強さ 3。
2. 5〜15 分：どこで増えたかを見る。`modal environment billing report production --for today`、Google Cloud の請求、Cloudflare の画面。どの研究室かは、`cloud ledger --month=<YYYY-MM>` で見る。
3. 15〜30 分：原因（同じ仕事の繰り返し、大量の依頼、台が終わらない）を直すか、その研究室の枠を 0 にする（段階 4 から。`cloud limits set --lab=<番号> --images=0`）。
4. 再開はオーナーが決める。誤って止めた場合は RB-11。

D. 外部の会社が止まる

| 止まった所 | 起きること | すること |
|---|---|---|
| Modal | 新しい解析が待つ。見る、直すは続く | 待つ。待っている解析は残り、戻れば続く。段階 4 からは、統計、図、書き出しは東京で続き（K22）、1 時間を超えたら `cloud flag workers_on_cloudrun true --reason=modal-down` で予備へ切り替える（K21） |
| PlanetScale | `/v1/ready` が 503。画面は開くが、操作できない | 待つ。長引く時は「DB と画像を戻す」で別の会社に戻すかを、オーナーが決める |
| DB への書き込み | `/v1/ready` が 503 `database_read_only`。見ることだけできる | DB の会社の画面で、空きの容量と、API がつなぐ台と役割を確かめる |
| Cloudflare | 画面も開かない | 待つ。PC 版は動く。配布済みの PC 版のログインと AI も止まる |
| Google Cloud | 操作できない。通知も届かない。GitHub の失敗のメールで気づく | 待つ |

各社の状態のページを見て、時刻と番号を書く。15 分を超えたら、使っている研究室へ知らせる。

E. データを、バックアップからも消すように求められた
1. 0〜5 分：その解析をゴミ箱に移す。ファイルの名前と中身を、記録や連絡に写さない。
2. 5〜30 分：解析の番号、置いた時刻、開いた人を、番号だけで控える。本体、DB、バックアップから消える日（30 日以内）を計算して、求めた人へ知らせる。
3. 消える日の翌日に、番号で探して（OS-08 と同じ方法）、残っていないことを確かめ、もう一度知らせる。

**確かめ方** 30 分の終わりに、次の 4 つが書けている：いま止めているもの、被害の範囲（分からない所は「未確認」）、次にすること、次に知らせる時刻。

**戻し方** 止めたものを 1 つずつ戻し、そのたびに `page`、`closed`、`cpu` の確認を通す。A の後は、入口の鍵を、「鍵の一覧と交換」の A で新しく作り直す。外した権限は、「テスト環境を用意する」の 19 の `add-iam-policy-binding`（`front`）で戻す。

**終わった後** 3 日以内に、起きたこと、気づいた方法、かかった時間、直したこと、次に防ぐことを、非公開の記録に書く。公開の PR には、直した内容だけを書く。原因が直るまでは、弱い所を公開の場所に書かない。

## 12. 段階の判定の記録の様式

**目的** 合格の基準ごとの証拠をそろえ、オーナーが判定する（手順 1-15、2-10、3-6、4-13）。

**担当** 証拠はエージェント、判定はオーナー。

**始める前に** その段階の作業がすべて `main` に入っている。基準は[試験 §3](tests.md#3-段階の合格の基準)。

**手順**
1. 基準ごとに 1 行を埋める。証拠のない行は「未実施」と書く。推測で埋めない。
2. 不合格と未実施が 1 つでもあれば、原因と直す作業を書き、判定に出さない。
3. 額は「別紙の基準の内／外」とだけ書き、数は非公開の記録に置く。
4. オーナーが、結果、日付、理由を書く。

```markdown
## 段階 <n> の判定

- 対象の版：<コミット 40 文字>　環境：<検証／本番>　期間：<始め>〜<終わり>（日本時間）
- 使った画像：<「見た画像」の点数>、<「まだ見ていない画像」のくじの種と点数>、研究室の画像（使った時だけ。点数だけで、名前は書かない）
- 種類ごとの結果：<対象と染色、撮り方、ファイル、写りの表。期待した答え、違った答え、不合格の数。外した画像とその理由>

| 基準 | 試験 | 結果 | 証拠（コマンド、実行の番号、記録の場所） | 確かめた所 |
|---|---|---|---|---|
| <試験 §3 の文> | <番号> | 合格／不合格／未実施 | <例：Actions の実行 …、`report` の出力> | 手元／CI／検証／本番 |

- 数値：<表。時間、個数、割合だけ>
- 決め直した値と理由：<M1 の後の秒数など。なければ「なし」>
- 残る課題：<次の段階へ持ち越すもの>
- 判定（オーナー）：<合格／不合格>　日付：<>　理由：<>
```

**確かめ方** すべての行に、開ける証拠がある。別の人が、書いてあるコマンドだけで同じ結果を見られる。

**戻し方** 判定の後に誤りが見つかったら、記録を消さずに、日付と訂正を足す。

## 13. マージの前に Fiji と Windows の試験を動かす

**目的** `main` にマージした変更は、CI に成功すると、Windows 版（EXE と Microsoft Store）へ自動で配布される。配布は取り消せないので、PR の CI が動かさない Fiji と Windows の試験を、マージの前にブランチで動かす。対象は、PC 版でも動く作業（K2-1、K2-2、K4、K6-1、K15、K16-1、W06-1、W13-1、W14-2、K13-3）、P1-1、`packages/analysis`・`services`・`engines` を大きく変える PR。

**担当** エージェントかオーナー。費用は出ない（公開リポジトリの標準の実行環境）。

**始める前に** PR の CI が通っている。競合がある時だけ、`main` を取り込む。手動の実行は、`main` と合わせた結果ではなく、ブランチの先頭そのものを調べる。

**手順**
1. ブランチで `Verify` を動かす。

   ```sh
   BRANCH=feat/cloud-k2-1
   gh workflow run ci.yml --ref "$BRANCH"
   ```

   GraphQL を使えない所では、REST で同じことをする。

   ```sh
   gh api -X POST "repos/$REPO/actions/workflows/ci.yml/dispatches" -f ref="$BRANCH"
   ```

   手動の実行では、`lp` のほかのすべてのジョブが動く（`scripts/ci_changes.py` が、手動の時に `lp` を除く全部の区分を選ぶ）。PR では動かない次のジョブも動く：`fiji-browser`、`cellpose-gpu-image`、`local-windows`、`windows-tests` と `python-windows-314`、`windows-installed`、`windows-installer`、`windows-sac-audit`。約 55 分かかる。
2. PC 版でも動く変更（K2-1、K2-2、K4、K6-1、K15、K16-1、W06-1、W13-1、W14-2、K13-3、P1-1）では、`gh workflow run windows-msix.yml --ref "$BRANCH"` も動かす。
3. 終わるのを待つ。繰り返し見に行かず、PR の通知か、終わる頃に 1 回だけ見る。

   ```sh
   RUN=$(gh api "repos/$REPO/actions/workflows/ci.yml/runs?branch=$BRANCH&event=workflow_dispatch&per_page=1" --jq '.workflow_runs[0].id')
   gh api "repos/$REPO/actions/runs/$RUN" --jq '{head_sha, status, conclusion}'
   gh api --paginate "repos/$REPO/actions/runs/$RUN/jobs?per_page=100" --jq '.jobs[] | "\(.conclusion)\t\(.name)"' | sort
   ```

4. 計算にかかわる変更では、E1 の基準との比較（EQ-02）も動かす。

**確かめ方** `head_sha` が、いまのブランチの先頭と同じ。次の 9 つがすべて `success`：`python`、`web`、`fiji-browser`、`browser-e2e`、`cellpose-gpu-image`、`local-windows`、`windows-installed`、`windows-installer`、`python-windows-314`（[配布の条件](../../ci.md#配布の条件)と同じ）。実行の番号と結果を PR の「検証」に書く。`skipped` は成功ではない。

**戻し方** なし。マージの後に誤りが見つかったら、オーナーが変数 `WINDOWS_EXE_AUTO_RELEASE` と `STORE_SUBMISSIONS_ENABLED` を止め、直した新しい版を出す（RB-1）。

**注意**
- 同じブランチで 2 回目の手動の実行を始めると、1 回目は取り消される。PR の CI とは、互いに取り消さない。
- 実行の後にコミットを足したら、結果は古い。足した変更が文書だけの場合を除いて、もう一度動かす。
- 新しい計算の道すじ（K8、K10、K13）は、`CYTELLECT_FAST_PATHS` を空のままマージする。その場合も、いまの道すじが変わっていないことを、この手順で確かめる。

## 14. 本物の DB で、同時の試験を動かす

**目的** 書き込みの順番待ちと、研究室ごとの見える範囲が、本物の DB でも効くことを確かめる（DB-02、DB-03、DB-04、TN-06。手順 1-8、2-7、4-6）。試験は K2-3 と K17-2 が作る。

**担当** 用意はエージェント、動かすのはオーナー（DB の鍵を使うため）。

**始める前に** 試験用のイメージ `cytellect-cloud-check` が、そのコミットで組み立て済み（成果物 `cloud-<コミット>-check`）。本番の DB で動かす時は、研究室が使わない時間を選ぶ。試験は別の DB の中で動き、順番待ちのロックも DB ごとに別なので、本番の処理は止まらない。計算とつながりの数だけを分け合う。

**手順**
1. 端末で、試す DB と同じ環境のプロジェクトを選ぶ。本番の DB は、本番用のプロジェクトの台で、ほかの研究室を招く前にだけ試す。本番の DB の鍵を、検証用のプロジェクトに置かない。
2. 試験だけの DB を作る。つなぐ先は、「DB と画像を戻す」の A の 3 と同じ書き方で、環境変数に入れる。

   ```sh
   psql -X -c 'CREATE DATABASE cytellect_test'
   ```

3. 住所を入れ物に置く。中継のポートと既定の役割を使い、DB の名前を `cytellect_test` にする。既定の役割を使うのは、試験が役割を作るため（`postgres` を受け継いだ役割では作れない）。

   ```sh
   read -rsp "試験の DB の住所（postgresql+psycopg://…）: " TEST_DATABASE; echo
   printf %s "$TEST_DATABASE" | gcloud secrets create cytellect-check --replication-policy=user-managed --locations="$REGION" --data-file=-
   gcloud secrets add-iam-policy-binding cytellect-check --member="serviceAccount:$(account jobs)" --role=roles/secretmanager.secretAccessor > /dev/null
   ```

4. 試験を動かす。成果物の中の `check.txt` に、イメージの名前がある。

   ```sh
   read -rp "イメージ（…/cytellect-cloud-check@sha256:…）: " IMAGE
   gcloud run jobs deploy cytellect-check --region="$REGION" --image="$IMAGE" --service-account="$(account jobs)" --cpu=2 --memory=4Gi \
     --set-secrets=CYTELLECT_TEST_DATABASE_URL=cytellect-check:latest --set-env-vars=CYTELLECT_TEST_DATABASE_SCHEMA=transaction,CYTELLECT_TEST_STAGE=1 \
     --task-timeout=1800 --max-retries=0 --args=pytest,-q,tests/test_concurrent_actions.py,tests/test_cloud_job_queue.py --execute-now --wait          # オーナーの許可が要る
   NAME=$(gcloud run jobs executions list --job=cytellect-check --region="$REGION" --limit=1 --format='value(metadata.name)')
   job_output "$NAME"
   ```

   手順 4-6 では、テスト環境の DB（段階 2 からは、本番と同じ会社）で、`tests/test_row_security.py` に替えて動かす。本番では動かさない。この試験が使う既定の役割は、研究室ごとの制限を受けないため。本番の設定は、`cloud check`（K17-2 が足す確認）が、API の役割で確かめる。

**確かめ方** 21 通りと 54 件が、すべて合格（`CYTELLECT_TEST_STAGE=1` で、54 件は、0.5 秒の作業を 8 個と 24 個で 5 回ずつ）。54 件の試験が出す、ロックを待った時間の中央値と 95% の値を記録し、24 個の作業の 95% が 0.5 秒を超えたら、解析ごとのロックに分ける作業を起こす（比べ方の理由は [K2-3](units-database.md#k2-3-同時に起きる場面と-54-件の試験)）。

**戻し方** `gcloud run jobs delete cytellect-check --region="$REGION"`、`gcloud secrets delete cytellect-check`、`psql -X -c 'DROP DATABASE cytellect_test'`。続けて、「鍵の一覧と交換」の D で、既定の役割のパスワードを替える。終わったら毎回行う。

**注意** Supabase の中継から、`cytellect_test` へつながらない時は、DB の名前を `postgres` のままにする。試験は自分のスキーマを作り、終わりに消す。検証用の DB だけで行い、本番ではしない。

## 15. PC 版と並べて使い、実績で費用を直す

**目的** 最初の研究室で、PC 版と 4 週間、10 実験以上を並べて使い、説明できない差がないことを確かめる。続けて、費用の見込みを実績に替える（手順 3-4、3-5）。

**担当** オーナー。非公開の画像、輪郭、測定値を扱うので、エージェントには渡さない。渡してよいのは、判定と、名前と値を含まない集計だけ（[チーム開発ルール §6](../../team-development.md#6-研究データの扱い)）。

**始める前に** 「本番環境を用意する」の「最初の研究室で使い始める」を済ませた。オーナーのほかの人が使い始める前に、W25-1 の説明が公開されている。PC 版は、いまの版のまま残す。

**手順**
1. 1 つの実験を、同じ画像、同じ条件（染色の役割、しきい値、群、実験回）で、PC 版と Web アプリの両方で解析する。条件は、片方から写さず、画面でそれぞれ入れる。
2. 両方から、測定値の CSV と、統計の CSV を保存する。
3. 自分の PC で、E1-1 の比べる道具に、2 つの CSV（またはフォルダー）を渡す。出るのは、数と最大の差だけで、値、群の名前、ファイル名は出ない。差は[試験 §1](tests.md#1-数値の差の基準)の A から E で分ける。

   ```sh
   python3 scripts/baseline.py csv <PC 版で保存した CSV> <Web アプリで保存した CSV>
   ```

4. 実験ごとに、視野の数、差の段（A から E）、理由、かかった時間、困ったことを、非公開の記録に 1 行ずつ残す。名前と値は書かない。
5. C か D から外れた時は、両方の画面で輪郭を見て、理由を書く。B から外れたか、理由が書けない時は、[解析を止める](#9-解析を止める再開する)。原因が分かるまで、次の実験へ進まない。
6. 週に 1 回、費用と量を写す：`cloud ledger --month=<YYYY-MM>`、記録 `nightly_step` の `stored_bytes`、中継サービスの管理の画面の AI の額と回数、各社の請求の画面。
7. 1 か月分がそろったら、設計資料の「資料A」の前提（画像の枚数、GPU の秒数、1 枚あたりの保存量、AI の回数）を実績に替える。計算し直した値で、別紙の見込みと枠を直す。

**確かめ方** 10 実験以上で、すべての差に理由がある。データの損失がない。1 つの実験を、画像から論文の図まで Web アプリだけで終えた。

**戻し方** データの損失か、説明できない差が 1 つでもあれば、PC 版に戻す。原因を直した後に、4 週間を始めからやり直す。PC 版のデータは変えていないので、そのまま続けられる。

## 16. 段階 4 から先の、オーナーの操作

**目的** 契約、台数、招待のように、コードの作業にならない手順をまとめる。どれも、始める前に見積もりを見て、オーナーが決める。額は別紙。

| 手順 | する時 | すること | 確かめ方 | 戻し方 |
|---|---|---|---|---|
| 4-8 入口を有料プランにする | ほかの研究室を招く前。または、入口の計算の時間（1 回 10 ミリ秒）が制限に近づいた時。アカウントの合計が 1 日 5 万回を超えた日は、その日のうちに行う（PC 版の中継サービスと、1 日 10 万回を分け合うため） | Cloudflare の画面で、アカウントを Workers Paid にする（[料金](https://developers.cloudflare.com/workers/platform/pricing/)）。コードと設定は変えない | 画面のプランの表示。ログインの記録の DB を、30 日前まで戻せるようになる（[説明](https://developers.cloudflare.com/d1/reference/time-travel/)） | 画面で無料プランへ戻す |
| 4-12 週に 1 研究室ずつ招く | 段階 4 の始めに、解析の会社の月の上限をいくらまで上げられるかを、画面で確かめておく。W25-2 が公開され、前の週に、データの損失、分離の疑い、直っていない重い不具合がない | 代表になる人に、ログインの画面から利用を申請してもらい、管理の画面（W05-2）で、その申請から研究室を作る（作ると、本人にメールが届く）。枠（W07-1）を確かめる。その週は、毎日 1 回、失敗、待ち、費用を見る。4 つ目の研究室の前に、解析の会社の月の上限を上げるかを決める。上げない間は、3 つまでにする | 招いた研究室が、最初の 1 件を最後まで終えた。困ったことを聞いて記録した | [切り戻す](#6-切り戻す)か、招待を止める（RB-12） |
| 段階 5 の始めに、GPU の台を増やす | 段階 4 の判定の後 | 変数 `GPU_CONTAINERS` を別紙の値に替え、「公開する」で同じコミットを置き直す | 台の一覧で、同時に動く数が増える。別紙の枠の内 | 変数を戻して置き直す |
| 研究室が利用を終える | 研究室か、オーナーが終える日を決めた時 | 管理の画面（W05-2）で「利用を停止」を押し、書き出しの期限（90 日後）を研究室へ知らせる。90 日の後に `cloud close-lab --lab=<番号> --confirm` を動かす（オーナーの許可が要る。W07-3） | 31 日後に `cloud purge-report --lab=<番号>` の `complete` が真。その記録を研究室へ渡す | 90 日の間は「利用を再開」。消した後の 14 日は、ゴミ箱から戻す |
| 古い画像を安い保管へ移す | 保存量が 1.2 TB を超えた時 | 保管先の `labs/` に、置いて 30 日たったものを低頻度の保管（Infrequent Access）へ移す決まりを足す（[説明](https://developers.cloudflare.com/r2/buckets/object-lifecycles/)）。消す決まりは足さない | 1 件の古い解析を開き、書き出しまで終える | 決まりを消す。移したものは、そのまま読める |
| 5-2 DB を 3 台にする | 有料の提供を始める前。研究室が使わない時間に行う | PlanetScale の画面の「Cluster configuration」で「Replicas」を 2 にし、「Apply changes」を押す（[説明](https://planetscale.com/docs/postgres/cluster-configuration)）。主の台が替わる時に、つながりが切れる | `/v1/ready` が 200 に戻る。`cpu` の確認が通る。画面で 3 台が動いている。続けて、主の台を 1 回切り替え、数分の内に同じ状態へ戻る。監視の条件に料金がかかり始めたかを、公式のページで確かめる | 同じ画面で 0 に戻す |
| DB の台を大きくする | DB の CPU が 1 週間、60% を超えた時 | PlanetScale の画面の「Cluster configuration」で、1 つ大きい台を選ぶ。5-2 と同じく、替わる時につながりが切れる | `/v1/ready` が 200 に戻る。CPU が 60% より下がる | 同じ画面で元の大きさに戻す |
| 6-1 保管先と GPU の契約を見直す | 保存量が 5 TB を超えた時か、GPU の同時の数が足りない時 | M1-1 の道具で、保管先の速さをもう一度測り、費用と合わせて比べる。GPU の台の数（`GPU_CONTAINERS`）を、待ち時間の記録と、契約で同時に使える数と比べる | 比べた表が、非公開の記録にある | — |
| 6-2 2 人で対応できるようにする | 四半期ごと、年 1 回 | 四半期ごとに「DB と画像を戻す」（見本の画像 約 5 GB と、3 日前の DB）と「切り戻す」を練習する。年 1 回、空のアカウントから、この手順書だけで作り直す（RS-03）。もう 1 人が、助けなしで行う（RL-05） | かかった時間と、分かりにくかった所を記録し、この文書を直した | — |

## 17. 決まった時にすること（段階 2 から）

**目的** 気づかないうちに、費用、保存量、復元、鍵がずれるのを防ぐ。

**担当** オーナー。集計と練習の準備はエージェント。

| いつ | すること |
|---|---|
| 毎月 | CO-01（台帳と利用の報告）、CO-08（1 枚あたりの保存量）、DB の書き出しの大きさ（記録 `nightly_step` の `database_dump`）、各社の請求の画面。API のイメージの土台を新しい版に替える PR（[CONTRIBUTING](../../../CONTRIBUTING.md#web-サービスのイメージ)。エージェント） |
| 四半期ごと | RS-01 と RS-08（DB と画像を戻す）、RL-01（前の版へ戻す） |
| 90 日ごと | 鍵の交換（[§4](#4-鍵の一覧と交換)） |
| 年 1 回 | RS-03（空のアカウントから、手順書だけで作り直す） |

**確かめ方** 結果と日付を、非公開の記録に 1 行ずつ書く。前の回から 2 割を超えて変わった数は、理由を書く。

**戻し方** なし。

## 18. クラウドの速さを測る

**目的** 公開画像で、台の起動、解析、GPU の検出、往復、保管先の速さを測り、台の数、GPU の種類、仕事の渡し方、保管先、台を起こす時を、先に決めた規則で決める（手順 1-3。PF-07、EQ-04）。道具と規則は [M1-1](units-analysis.md#m1-1-最初の測定の道具cpu-の台往復保管先) と [M1-2](units-analysis.md#m1-2-最初の測定の道具gpu)。

**担当** 許可と、鍵を使う操作はオーナー。準備と、結果のまとめはエージェント。

**始める前に**
- オーナーの許可がある（手順 0-2）。命令ごとに、下の 1 で出る秒数と、その日の公式の価格表で計算した額を示して、許可を得る。`gpu` は、1 秒の料金が種類ごとに違うので、種類ごとに示す。
- `start`、`cpu`、`dispatch`、`gpu` は「テスト環境を用意する」の D まで、`network` と `storage` は G まで済んでいる。
- `gpu` を動かす PC に Fiji があり、`CYTELLECT_FIJI_EXECUTABLE` がその場所を指す（4DN の画像の核を見つけるため。入れ方は [CONTRIBUTING](../../../CONTRIBUTING.md#ローカル開発)）。
- 測るコミットを取り出したフォルダーで動かす。変更が残っていると、`--once` のほかは始まらない。
- この PC の時計が、自動で合っている。大きくずれていると、どの回も `call_expired` で失敗する。

**手順**

1. 使う秒数の上限を出す。通信はしない。続けて、結果の置き場所を、リポジトリの外に決める。

   ```sh
   python3 scripts/cloud_measure.py plan --once; python3 scripts/cloud_measure.py plan
   M="uv run --with-requirements infra/modal-requirements.txt --with boto3 python scripts/cloud_measure.py"
   RESULTS=$HOME/cytellect-measurement; mkdir -p "$RESULTS/all"
   ```

2. 1 台で 1 回だけ動かし、道具を確かめる。どれも終了コードが 0 で、`cpu` の終わりに出る `compare` の命令が合格してから、次へ進む。

   ```sh
   $M start --once --limit-container-seconds <秒数> --output "$RESULTS/once"                                  # オーナーの許可が要る
   $M cpu --once --limit-container-seconds <秒数> --output "$RESULTS/once" --cache "$RESULTS/images"          # オーナーの許可が要る
   $M gpu --gpu L4 --once --limit-container-seconds <秒数> --output "$RESULTS/once" --cache "$RESULTS/images"  # オーナーの許可が要る
   ```

3. 全部の回を動かす。上限は命令ごとに数えるので、同時に動かさない。

   ```sh
   $M start --limit-container-seconds <秒数> --output "$RESULTS/all"                                          # オーナーの許可が要る
   $M cpu --limit-container-seconds <秒数> --output "$RESULTS/all" --cache "$RESULTS/images"                  # オーナーの許可が要る
   $M dispatch --limit-container-seconds <秒数> --output "$RESULTS/all"                                       # オーナーの許可が要る
   gpu() { $M gpu --gpu "$1" --limit-container-seconds "$2" --output "$RESULTS/all" --cache "$RESULTS/images"; }   # gpu <種類> <秒数>
   gpu L4 <秒数>; gpu A10 <秒数>; gpu L40S <秒数>                                                               # オーナーの許可が要る
   CYTELLECT_APP_ORIGIN="$APP_ORIGIN" $M network --from container --limit-container-seconds <秒数> --output "$RESULTS/all"     # オーナーの許可が要る
   ```

4. 東京の Cloud Run から DB までを測る。イメージは、`scripts/cloud_measure.py` を入れた `cytellect-cloud-check`。次の関数は、ジョブを 1 回動かし、その 1 回の記録を手元に写す。

   ```sh
   read -rp "イメージ（…/cytellect-cloud-check@sha256:…）: " IMAGE
   latest() { gcloud run jobs executions list --job=cytellect-measure --region="$REGION" --limit=1 --format='value(metadata.name)' 2>/dev/null; }
   job() {   # job <値の入れ物> <命令> [引数…]
     local secret=$1 kind=$2 before name arguments result=0; shift 2
     before=$(latest)
     arguments=$(IFS=,; echo "python,scripts/cloud_measure.py,$kind,--from,cloud-run,--limit-container-seconds,600,--output,/tmp/cytellect/measure${*:+,$*}")
     gcloud run jobs deploy cytellect-measure --region="$REGION" --image="$IMAGE" --service-account="$(account jobs)" --cpu=2 --memory=4Gi \
       --set-secrets="CYTELLECT_SECRETS=$secret:latest" --set-env-vars="CYTELLECT_APP_ORIGIN=$APP_ORIGIN" \
       --task-timeout=600 --max-retries=0 --args="$arguments" --execute-now --wait || result=$?
     name=$(latest)
     if [ "$name" = "$before" ]; then echo "ジョブが始まっていない。写す記録はない" >&2; return 1; fi
     sleep 10
     gcloud logging read "resource.type=cloud_run_job AND labels.\"run.googleapis.com/execution_name\"=$name AND jsonPayload.schema=\"cytellect-measurement/1\"" \
       --limit=1000 --format=json | jq -c '.[].jsonPayload' >> "$RESULTS/all/$kind.jsonl"
     return "$result"
   }
   job cytellect-api network                                                                                 # オーナーの許可が要る
   ```

5. 保管先を比べる。先に、Tigris の画面で、東京に置く保管先と、その中だけを読み書きできる鍵を作る（オーナーの許可が要る。画面の名前は、作る時に確かめる）。「テスト環境を用意する」の 9 と同じ決まり（`labs/` の 14 日の削除の防止と、CORS）を付ける。Tigris の削除の防止は、保管先を作る時に [Object Lock](https://www.tigrisdata.com/docs/buckets/object-lock/) を有効にし、既定の保持を 14 日（`GOVERNANCE`）にする。`labs/` だけには付けられず、保管先の全体にかかる。付けられない決まりがあれば、そのまま進む。道具が、足りない機能として記録する。

   ```sh
   gcloud secrets versions access latest --secret=cytellect-api |
     jq '{CYTELLECT_OBJECT_ENDPOINT, CYTELLECT_OBJECT_BUCKET, CYTELLECT_OBJECT_ACCESS_KEY_ID, CYTELLECT_OBJECT_SECRET_ACCESS_KEY}' > "$W/r2.json"
   jq 'map_values("")' "$W/r2.json" > "$W/tigris.json"; "${EDITOR:-vi}" "$W/tigris.json"      # Tigris の 4 つの値を入れる
   gcloud secrets create cytellect-measure --replication-policy=user-managed --locations="$REGION" --data-file="$W/tigris.json"
   gcloud secrets add-iam-policy-binding cytellect-measure --member="serviceAccount:$(account jobs)" --role=roles/secretmanager.secretAccessor > /dev/null
   storage() {   # storage <会社> <場所> <秒数>
     CYTELLECT_APP_ORIGIN="$APP_ORIGIN" CYTELLECT_SECRETS=$(cat "$W/$1.json") \
       $M storage --provider "$1" --from "$2" --limit-container-seconds "$3" --output "$RESULTS/all"
   }
   storage r2 pc 0; storage tigris pc 0                                                                       # オーナーの許可が要る
   storage r2 container <秒数>; storage tigris container <秒数>                                                # オーナーの許可が要る
   beside=$(jq -r .version "$RESULTS/all/storage.jsonl" | sort -u); echo "$beside"                              # 上の 4 回のコミット。1 つだけ出る
   job cytellect-api storage --provider r2 --beside "$beside"; job cytellect-measure storage --provider tigris --beside "$beside"   # オーナーの許可が要る
   ```

   1 行目で `tigris lacks …` と出たら、R2 に決まる。残りの 3 行（台からの `storage` と、2 つの `job`）は動かさない。

6. 決める。通信はしない。GPU の単価は、台 1 つ（GPU 1 つ、2 コア、8 GiB）の 1 秒の合計。測った日の公式の価格表で計算して渡す（値は別紙。表には出ない）。表を PR に書き、決まった値を、テスト環境の変数（`CPU_CONTAINERS`、`GPU_CONTAINERS`、`DISPATCH_MODE`）と、表が名前を挙げた所に入れる。

   ```sh
   uv run python scripts/cloud_measure.py decide "$RESULTS/all" --price L4=<値> --price A10=<値> --price L40S=<値>
   ```

7. L4 が検出した輪郭を、比べる基準に足す（[M1-2](units-analysis.md#m1-2-最初の測定の道具gpu) の 6）。変わるのは `fixtures/public/` の中だけなので、表と同じ PR に入れる。

   ```sh
   uv run python scripts/baseline.py pack "$RESULTS/all/L4-cold-1" && uv run pytest tests/test_baseline.py -k manifest
   ```

**確かめ方**
- どの命令も、終わりの行（`Recorded … of … runs, … failed`）の、記録した回数と全部の回数が同じ。失敗があると終了コードは 1 になるが、記録はそのまま使う。使った秒数（`at most … container seconds used`）が、許可の範囲に収まる。
- `cpu` が出した 6 つの `compare` が、すべて合格（EQ-02、EQ-03）。
- `decide` の表に「決めない」がなく、終了コードが 0。K8 と K10 が入る前の測定では、台の数（検証と本番）、「全部」の秒数、台を起こす時の 4 行だけが「決めない」になり、終了コードは 1。まだ動かしていない命令があれば、その設定も「決めない」になる。
- `uv run --with-requirements infra/modal-requirements.txt modal app list --env "$ENVIRONMENT"` に、動いている `cytellect-measure` がない。

**戻し方** 動いている命令は、Ctrl+C で止める。アプリが残った時は、画面に出た `modal app stop …` の命令で止める（GPU の台も、これで止まる）。基準に足した輪郭は、その PR を取り消すと消える。終わったら `gcloud run jobs delete cytellect-measure --region="$REGION"` と `gcloud secrets delete cytellect-measure`、選ばなかった保管先の鍵を消す。14 日の削除の防止を確かめた時の 1 つ（`labs/` の下、0.1 MB）が、両方の保管先に残る。Tigris では、測るために書いた分（3 つの場所で 10.5 GB）も、前の版として 14 日残る。15 日目に、選んだほうでは残ったものを、選ばなかったほうでは保管先ごと消す。Tigris の前の版は、画面では消せないので、[説明](https://www.tigrisdata.com/docs/buckets/object-lock/)のとおり、版を指定して消す。

**注意**
- 失敗した回も、結果として数える。その回だけをやり直さない。道具か設定の誤りで失敗した時は、直してから、新しいフォルダーで、その命令の全部の回をやり直す。コミットが変わった時は、同じ設定を決める命令を、組でやり直す：`start` と `cpu`、`dispatch` と `network --from container`、`gpu` の 3 つの種類、`storage` の 2 社の全部。`decide` はフォルダーごとに動かし、そろっている組の答えを使う。
- `gpu` の 3 つの種類は、同じ PC と同じ Fiji で動かす。4DN の画像の核が 1 画素でも違うと、種類どうしを比べられない。違う時は、台を始める前に止まる。
- `gpu` と `storage` は、フォルダーに、別のコミットで測った同じ種類の記録がある時も、始める前に止まる。Cloud Run の中からはそのフォルダーが見えないので、`--beside` で渡したコミットと比べる。
- `gpu` は、1 回でも失敗した種類を、使わない種類とする。空きがなかったような、会社の側の一時的な失敗でやり直す時も、許可を得て、新しいフォルダーで 3 つの種類の全部をやり直す。
- `storage` は、会社と場所の組み合わせごとに 3.5 GB を送り、終わりに消す。Cloud Run からは、外へ送る量にも料金がかかる。Tigris では、消した分の 14 日の保存料もかかる。額を示す時に、これらも入れる。
