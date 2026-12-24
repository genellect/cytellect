# クラウドの構成の比較（2026-10-03）と、常時動かすサーバーの手順

経緯の記録。ローカル実行版を先に作ると決めた時の比較で、いまの構成とは結論が違う。いまの構成は[クラウド移行：実装計画](../drafts/cloud-migration/plan.md)で決めた（2026-12-24、オーナーの判断）。価格と無料枠は当時の値。前半は `docs/hosting-costs.ja.md`、後半は `docs/deployment.md` にあった。

## 2026-10-03 の構成の比較

確認日: 2026-10-03 JST。比較段階であり、新規契約・課金設定・ホスト移行は行っていない。価格は米ドル表記を維持し、為替・税を固定しない。無料枠の継続や実際の請求額は保証しない。

### 現在の実装判断

低額クラウド構成の受入検証が完了していないため、利用者の指示に基づき、先にローカル実行版を実装する。UIはブラウザに統一し、後から解析先をクラウドへ移す前提を維持する。以下はクラウド移行時の比較であり、常時稼働VPSや各利用者の手動環境構築を必須化しない。

### 比較の判断軸

少人数・断続的なPoCなら、常時稼働VPSを前提にする必要はない。まず利用時だけ起動するクラウドを検討する。許容する制約は、起動待ち、同時実行1、解析量の上限、標準URL、24時間保存。原画素、統計手法、アクセス制御を費用削減の対象にはしない。

クラウドの少額従量課金も許容できない場合は、運営側の既存PCを共用解析サーバーにする案が次候補となる。利用者ごとのインストールは不要だが、運営PCの電源・回線・更新管理に依存する。各利用者へのローカル導入は、その後の選択肢とする。

### 比較

| 構成 | 費用の下限と注意点 | 利用者が許容する制約 | 実装・運用の負担 |
|---|---|---|---|
| Cloud RunのAPI＋必要時だけ実行するJobs | 常設VM費は不要。計算は無料枠あり。保存・通信・イメージ保管・DB・入口サイトまで別途集計 | 起動待ち、直列処理、月間受付上限。最安案は標準HTTPS URL | 中〜高。現在のSQLiteとローカル保存を、永続DB・非公開オブジェクト保存・ジョブ起動に対応させる |
| Modal Starter | 基本料$0、月$30の計算枠。ただし支払方法が必要。独自ドメインはTeam $250/月から | 標準URL、起動待ち、上限到達時の停止。データ保持仕様に合わせた入口の設計が必要 | 中〜高。Functionの入力・出力保持と24時間削除を整合させる必要があり、現時点では採用未確定 |
| 運営者・研究室の既存PCを共用サーバーにする | 新規サーバー賃料$0。電気代・故障・管理時間は残る | PC停止中は解析不可。共用の処理待ち。外部公開は所属組織のネットワーク規程にも従う | 中。既存Compose構成を利用しやすい。OS更新、TLS、アクセス制御、復旧は運営側が担当 |
| 各利用者のPCで解析 | 運営側の計算機賃料$0。各PCの電力・容量を利用 | 初回導入、OS差、ローカル常駐処理、PC性能差 | 高。署名・インストーラー・更新・ブラウザ連携・OSごとのサポートが増える |
| 常時稼働VPS | 例: さくら石狩4GBで税込3,520円/月、8GBで7,040円/月 | 起動待ちを減らせるが、容量・同時実行の上限は残る | 現在の単一サーバー構成からの変更は最も少ない。OS管理は必要 |

料金根拠: [Cloud Run](https://cloud.google.com/run/pricing)、[Modal](https://modal.com/pricing)、[さくらVPS](https://vps.sakura.ad.jp/specification/)。既存PCの「賃料0」はハードウェア購入不要の場合であり、運用原価0ではない。

### 計算料金の例

比較用の仮定は「月100回、各10分、2 vCPU相当、8 GiBメモリ」。これは実行時間を仮定した料金計算であり、100画像を必ずその時間で処理できるという測定結果ではない。再試行、起動時間、API、待機時間、DB、保存、通信は別に加算する。

| 項目 | 計算 | 無料枠適用前 | 枠が未使用の場合 |
|---|---|---:|---:|
| Cloud Run Jobs: CPU | 120,000 vCPU秒 × $0.000018 | $2.16 | 240,000 vCPU秒の枠内 |
| Cloud Run Jobs: メモリ | 480,000 GiB秒 × $0.000002 | $0.96 | 450,000 GiB秒を超える分が$0.06 |
| Modal Function: 1物理コア＋8 GiB | 60,000秒 × ($0.0000131＋8×$0.00000222) | $1.8516 | $30の計算枠内 |

Cloud Runはus-central1の基準単価で、無料枠は請求先アカウント単位。他の利用と共有され、実際のリージョンで価格が変わる。Modalは要求量と実使用量の大きい側で課金され、起動・終了前の待機も対象となる。8 GiBを仮定した料金表は、4096²画像の動作保証ではない。

この規模では計算料金そのものより、常設サービスの基本料や設計上の待機時間が費用を左右しやすい。クラウド全体を「月$0.06」と案内してはいけない。

### 総費用から外してはいけない項目

- **UI:** Vercel Hobbyは個人・非商用向け。無償PoCというだけで対象と判断しない。商用目的でVercelを継続する場合、Proは月$20からとなり、解析側が無料でも固定費が残る。低額優先ならUIとAPIを同じクラウド標準URLへ置く案、または公開入口の静的配信先を見直す案を比較する。現在のVercel公開先は変更していない。[Hobby](https://vercel.com/docs/plans/hobby)、[料金](https://vercel.com/pricing)
- **DB:** サーバーレス化しても解析版・権限・ジョブ状態は永続化する。Neonには無料Postgres枠があるが、容量だけでなく稼働時間・ポーリングの影響も確認する。画像をDBに保存しない。現時点では未導入。[無料枠の容量改定](https://neon.com/blog/neon-free-plan-1-gb-per-project)
- **画像・成果物:** 24時間保持でも一時保管・取得・削除操作は発生する。原画像を出力ZIPへ既定で含めない。Modal Volumeには無料容量枠があるが、SQLiteを置く共有ディスクとして扱わない。[Volume](https://modal.com/docs/guide/volumes)、[Cloud Storage料金](https://cloud.google.com/storage/pricing)
- **イメージ保管・ビルド:** Fiji・Java・モデルを含むコンテナの保管と更新分を数える。古いイメージを無制限に残さない。[Artifact Registry料金](https://cloud.google.com/artifact-registry/pricing)
- **転送:** アップロード量だけでなく、プレビュー・マスク・図・ZIPのダウンロードを数える。無料枠を東京でも同じと推測しない。
- **ドメイン:** 標準HTTPS URLなら新規ドメイン購入を省ける。別々のVercel/解析基盤の標準ドメインでは現在のStrict Cookie認証は成立しない。同一オリジン配置か、同じ管理ドメイン配下を用意する。第三者Cookieへの切り替えを安易な解決策にしない。

### 低料金化とデータ保護の整合

ModalのFunctions/Web Functionsは入力・出力を最大7日保持する。通常のASGI Functionへ研究画像を直接送る案は、24時間削除と両立したことにならない。別のServers方式はHTTPペイロードを保存しない仕様だが、起動直後の503と再試行、料金枠、永続化を別途検証する。Functionワーカーを使う場合も、引数・戻り値は内部IDと状態に限定し、研究内容を関数結果へ返さない。[セキュリティ](https://modal.com/docs/guide/security)、[Servers](https://modal.com/docs/guide/servers)

Cloud Storageを使う場合、標準のsoft deleteは7日である。専用の一時研究データ用バケットを、最初のアップロード前からsoft delete無効・世代管理無効・保持ロックなしで設定する必要がある。期限時のアクセス遮断と明示的削除を実装し、日次ライフサイクルだけを24時間削除の根拠にしない。[soft delete](https://docs.cloud.google.com/storage/docs/soft-delete)

予算上限と削除は別の仕組みが必要になる。上限で全処理を止め、削除処理まで止まる設計にしない。課金上限は通知だけか実停止かを確認し、報告遅延による超過も扱う。Cloud RunにはPreviewの停止付き予算があるが、超過額が完全にゼロになる保証ではなく、関連サービス全部も停止しない。[予算と上限](https://docs.cloud.google.com/billing/docs/how-to/budgets-spend-caps)、[Modal課金](https://modal.com/docs/guide/billing)

### 現在の性能と許容する制限

[実測](../resource-benchmark.md)では公開NCL画像1536×1739 pxの処理が52.620秒、Python＋Javaの最大RSS合計が1.716 GiBだった。ローカルWindowsでの観測であり、クラウドの所要時間ではない。4096²の容量試験は2 GiB・4 GiBのJavaヒープ双方で失敗した。大きいVMを契約するだけでこの問題が解消すると案内しない。

低予算PoCでは自動検出の受付サイズ、直列処理、月間計算枠を明示する。上限超過時は理由を示し、黙って縮小・画素変換・対象除外をしない。画像サイズ制限と、研究者が定義した標本の統計的な採否は別である。

### 次の実装順

1. 計算値・図・アクセス制御・Fijiの検証を維持し、サイズ超過を実行前に検出する。
2. Cloud Runを第一の低額クラウド検証候補、Modalを保持仕様確認付きの比較候補とする。料金計算にAPI・DB・一時保存・通信・レジストリを加える。
3. 24時間削除、計算中断、再試行、所有権、通信制限を満たす永続化・実行方式を用意する。現在のSQLiteを共有ネットワークディスクへそのまま移さない。
4. 公開画像だけで実ホストの時間・課金対象量・削除・ブラウザ操作を確認してから、非公開画像の受付を開く。
5. 費用上限や稼働制約が合わない場合は、既存PC1台の共用サーバー案と比較する。各利用者へのローカル導入は必須化しない。

有料リソース作成、支払方法の登録、Vercelからの移行は、具体的な構成と費用を提示した後の承認対象とする。

## Delivery decision of October 2026

The first verified implementation was merged through PR #1 as ee81ebfe33f1e99a8f58a8f70fb4b0916acc3810. Its required Python, Web, Linux Fiji/browser and actual isolated worker-container checks passed. Hosted browser acceptance for that deployment is tracked separately.

The next release adds local browser operation because a low-cost hosted backend has not yet passed cost, persistence and retention review. Researchers still use the Web interface; the API and Fiji worker run on the same PC. This is a deployment adapter, not a replacement for shared measurement/statistics contracts. Local setup, browser acceptance and cloud migration remain separate gates. See the [cost/constraint comparison](../hosting-costs.ja.md) and [resource measurements](../resource-benchmark.md).

No hosting provider, paid plan or new domain has been purchased. The following VM comparison is retained as a baseline, not a selected deployment.

### Always-on host baseline (not purchased)

The existing Compose option uses one Linux x86-64 host, local SSD and one analysis job at a time. Its worker-container limit is 5 GB. Host sizing must account for the API, SQLite and OS as well as the Java heap and native TensorFlow allocations. The 4096² capacity workload failed at both 2 and 4 GiB Java heaps; an 8 GB host is not proof of support. GPU is not required by the current CPU-verified engine.

Options checked 2026-10-02:

| Option | Published configuration | Listed monthly cost | Consideration |
|---|---|---|---|
| Sakura VPS, Ishikari | 6 virtual cores, 8 GB, 400 GB SSD | JPY 7,040 incl. tax, monthly billing | Baseline comparison; outside the desired low-cost starting point |
| AWS Lightsail, Tokyo | 2 vCPU, 8 GB, 160 GB SSD, public IPv4 bundle | USD 44 before applicable taxes/extra usage | Existing AWS familiarity can simplify operations; lower CPU headroom |

Sources: [Sakura specifications](https://vps.sakura.ad.jp/specification/), [Lightsail bundles](https://docs.aws.amazon.com/lightsail/latest/userguide/amazon-lightsail-bundles.html), [Lightsail regions](https://docs.aws.amazon.com/lightsail/latest/userguide/understanding-regions-and-availability-zones-in-amazon-lightsail.html). Prices are not a purchase authorization. Domain, Vercel plan suitability and any excess usage remain separate decisions. No automatic snapshots of research volumes in this PoC.

Use app.<controlled-domain> for Vercel and api.<same-controlled-domain> for the server, HTTPS for both. Do not point at an unrelated existing site without authorization. Strict same-site sessions require this domain arrangement. DNS for the API should resolve directly to the TLS proxy, without a public research-content cache. The owner chooses the domain and creates paid resources; credentials remain outside chat and Git.

### Provisioning and acceptance sequence

1. Select host/region/domain and complete the account/payment steps. Create the x86-64 Linux instance and operator-controlled SSH access. No credentials in this repository.
2. Install Docker Engine/Compose from their official packages. Restrict SSH to operator access; expose only HTTPS/HTTP at the TLS proxy. Keep API port 8000 and SQLite private.
3. Check out the reviewed main commit. Create the dedicated runtime directory outside the checkout, owned by UID 10001 and mode 0700. Use local disk, not NFS.
4. Set CYTELLECT_RUNTIME_DIR, CYTELLECT_API_HOST, CYTELLECT_APP_ORIGIN and secure cookies in a host-private environment. Start the Compose TLS configuration described in security.md. Pin the deployed commit and container digests in the operator record.
5. Point the UI/API hostnames and set NEXT_PUBLIC_API_ORIGIN for the Vercel production build. This change follows a main release. Test the public fixtures first.
6. Verify denied worker egress, memory/time cancellation, restart recovery, cross-session artifact denial, secure cookies/CORS/CSRF, quota, 24-hour expiry and physical deletion. Confirm no raw images in logs/backups/CDN.
7. Issue one-use invitations privately. Only then permit private research uploads. Run M4 scientific and M5 usability acceptance separately.

See security.md for retention and recovery. Server deployment is pending host selection; UI publication is not reported as hosted-analysis acceptance.
