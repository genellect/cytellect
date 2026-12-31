# Proposal Worker deployment

This runbook deploys the relay with **model calls disabled**. The approved public
evaluation allowance is not a production operating budget. OpenAI quota resolution,
successful public-case evaluation and separate production-budget approval remain
required before enabling paid proposals. No OpenAI key is needed for this deployment.

## Reproducible local preparation

Node.js 24 and the repository's pinned pnpm are required. Wrangler **4.176.0** is a
development dependency of `services/proposal-worker` and `services/app-worker` (MIT OR
Apache-2.0); update both pins together. The root lockfile records its CLI, bundler and runtime dependencies. Application/runtime
dependencies have not been changed. Installer scripts for esbuild/workerd are
disabled; supported-platform binaries come from locked optional packages. Do not
install with `--no-optional`. The CLI is not bundled in the Windows application.
Wrangler pins its own `sharp`, `undici` and `ws` releases, so fix their advisories by
updating Wrangler before adding a pnpm override. Run `pnpm audit` for the current state
of the full tree, development tools included; CI checks production dependencies only.
Wrangler's npm archive declares its dual license but does not ship license text;
the upstream [Workers SDK licenses](https://github.com/cloudflare/workers-sdk) apply.
This CLI pin is build tooling, not authorization to redistribute its binaries
without the corresponding third-party notices.

From the repository root, run `pnpm install --frozen-lockfile`, then:

```sh
cd services/proposal-worker
pnpm check
pnpm test
pnpm test:deployment
pnpm cf --version
```

For restricted machines, `WRANGLER_LOG_PATH` may point to a writable directory
outside the checkout. Set `WRANGLER_SEND_METRICS=false` for these commands. Never
attach Wrangler debug logs to public issues: authenticated CLI logs are private.

## Account and database preparation

An operator must confirm the intended existing Cloudflare account and its free
Workers/D1 limits before creating resources. These commands do not subscribe to
a paid plan. Capacity beyond a free plan is not promised. Cloudflare limits and
provider billing are separate from the relay's budget ledger.

```sh
pnpm cf whoami
# Only if the existing account is not authenticated:
pnpm cf login
```

Set `CLOUDFLARE_ACCOUNT_ID` in the operator's shell to the selected account ID,
then inspect `pnpm cf d1 list`. Reuse only a database intentionally dedicated to
this relay. If absent, create `pnpm cf d1 create cytellect-proposal`. Do not reuse
another project's database merely because its name resembles this one.

```sh
pnpm deploy:prepare-disabled ACCOUNT_ID D1_DATABASE_ID
pnpm cf deploy --config wrangler.disabled.json --dry-run --outdir .deploy-dry-run
pnpm cf d1 migrations list cytellect-proposal --remote --config wrangler.disabled.json
pnpm cf d1 migrations apply cytellect-proposal --remote --config wrangler.disabled.json
pnpm cf d1 migrations list cytellect-proposal --remote --config wrangler.disabled.json
```

Replace the two uppercase IDs with confirmed identifiers, never credentials.
The generator refuses to overwrite `wrangler.disabled.json`; inspect an existing
file rather than silently replacing it. Check `account_id`, Worker name, D1 ID,
`MONTHLY_BUDGET_USD="0"`, `DEVICE_PROPOSAL_USD_MONTH="0"`, `DEVICE_HOURLY_REQUESTS="0"`,
`DEVICE_MONTHLY_REQUESTS="0"` (read only by Worker versions before migration `0005`, so that
a rollback stays disabled too), empty tariffs, empty
`OWNER_EMAIL` and `MAIL_FROM`, `GPU_MONTHLY_SECONDS="0"`,
`compatibility_flags = ["enable_request_signal"]` (the GPU gateway relies on it to
release a disconnected client's slot) and disabled observability. No scheduled jobs, analytics sinks or research-data storage are added.

All of `0001_init.sql`, `0002_usage_integrity.sql`,
`0003_budget_reconciliation.sql`, `0004_cloud_access.sql`, `0005_cost_controls.sql`, `0006_web_access.sql` and
`0007_web_request_lab.sql` must be applied before enabling calls. Apply `0004` **before** deploying code that includes cloud access:
that code looks up login tokens and records the user on every reservation and
settlement. Deployed first, every `/v1/proposals` request fails with HTTP 500
(`no such table: user_devices`) for every installation, including invitation
tokens, until the migration is applied. Immediately before `pnpm cf deploy`, run
`pnpm cf d1 migrations list cytellect-proposal --remote --config wrangler.disabled.json`
and deploy only when it reports no unapplied migration. Code without cloud access
keeps working on a database with `0004`.

Likewise, apply `0005` **before** deploying code that includes the cost controls (the
per-device allowance and hourly limit, the device and times in the ledger, and budget
notices): that code writes the device on every reservation and settlement, and
deployed first, every `/v1/proposals` and `/v1/discussions` request fails with HTTP 500
until the migration is applied. `0005` only adds columns, indexes and the
`budget_notices` table; it changes no existing row and not the settlement trigger, so
the previous code keeps working on a database with `0005`. Requests in flight across
the deployment are settled without a device: per-device amounts read slightly low for
that month, while the user and global totals stay correct. On an existing
database, retain a private D1 export before migration (`d1 export --remote` with
an output path outside the checkout). It contains access/usage records; do not
publish it. Never clear reservations to make a budget check pass.

Apply `0006` and `0007` **before** deploying code that includes the [Web sign-in](#web-sign-in), too.
That code also ends a person's browser sessions when the owner stops them: deployed first,
**利用を停止** on `/admin` answers HTTP 500, although the person and their devices are revoked by
then, **断る** does nothing, and the page says that it cannot read the labs and the requests for
the Web app. `0006` adds columns,
indexes, tables and two triggers. The only value it writes to existing rows is a random number for
each user (`users.id`); the settlement trigger stays as it is, and the previous code keeps working
on a database with `0006`, where a trigger numbers the users it adds. `0007` only adds an empty
column, for the lab's name in a request for the Web app.

Apply `0008` before the code that signs in with Google: without its table, taking a person out of a lab on `/admin` fails.
It only adds an empty table.

## Deploy and verify without paid requests

Record the source commit and existing deployment version before deploying:

```sh
pnpm cf deployments list --config wrangler.disabled.json
pnpm cf deploy --config wrangler.disabled.json
pnpm cf deployments list --config wrangler.disabled.json
```

The initial deployment is closed to installations until an operator sets
`ADMIN_TOKEN` through `pnpm cf secret put ADMIN_TOKEN --config wrangler.disabled.json`.
Use a securely generated URL-safe token of at least 20 characters, entered via
the CLI's protected prompt; never a command argument, chat or tracked file. This
secret does not enable model calls. **Do not set `OPENAI_API_KEY` at this stage.**
Existing OpenAI secrets, if present on an older Worker, still cannot bypass the
zero budget and quota in this configuration.

Use the existing invitation/device endpoints described in
[proposal service](proposal-service.md) to provision one authorized installation.
Handle their returned tokens privately. This exercises the D1 access records;
it must not be mistaken for successful model evaluation. In a private shell,
set `CYTELLECT_PROPOSAL_TOKEN` to that installation's token, then run:

```sh
pnpm deploy:verify-disabled https://WORKER.SUBDOMAIN.workers.dev
```

The probe expects unauthenticated HTTP 401 and authenticated HTTP 503, both
`Cache-Control: no-store`. It sends only `{}`, no analysis context or request ID,
and refuses redirects. Even an accidentally enabled service rejects that body
before a model call. The CLI prints only fixed results; it never prints a token.
A 401 on the authenticated request does not prove that paid requests are disabled.

Verify migrations and compare aggregate `COUNT(*)` values for `reservations`,
`settlements` and `proposal_requests` before/after: this probe must not add any.
Do not select or print individual device/invitation hashes. Keep deployment ID,
commit, migration names and sanitized probe results in the release record.

## Cloud access (login, approval and GPU gateway)

Provisional owner decisions (2026-10-29, pending approval of the Windows access
plan): Resend sends mail; per-user monthly defaults are GPU 3,600 seconds and
proposals USD 5; device logins expire after 90 days unused. The routes and stored
data are described in [proposal service](proposal-service.md#cloud-access-e-mail-login-approval-and-gpu-gateway).
Resend and Modal are external services: enabling them is the owner's decision, and
Modal's own spend limit stays in place as the outer bound.

| Name | Kind | Purpose |
|---|---|---|
| `OWNER_EMAIL` | variable | The only address that can open `/admin` (through Cloudflare Access, or with the e-mail code while Access is not configured); always allowed. Also receives the [budget notices](proposal-service.md#budget-notices) |
| `ADMIN_ORIGIN` | variable | The only origin that serves `/admin` and `/v1/admin/*`, including the legacy `/v1/admin/invitations` (production: `https://api.cytellect.app`); other origins of the Worker, such as `workers.dev`, answer 404 there and approval links point to this origin. Empty serves them on every origin; required when the Access values below are set |
| `ACCESS_TEAM_DOMAIN` | variable | Cloudflare Access team domain, `<team>.cloudflareaccess.com`. Set together with `ACCESS_AUD` and `ADMIN_ORIGIN`: the Worker then verifies the owner's Access token on every admin path and turns off the e-mail code login for `/admin`. Both empty keeps the e-mail code login |
| `ACCESS_AUD` | variable | Application Audience (AUD) tag of the Access application for the admin paths (`<AUD tag>`) |
| `ADMIN_SIGNING_KEY` | secret | At least 32 random characters. Keys the hashes of login codes and rate-limit entries and signs approval links. Rotating it voids pending codes, links, rate-limit counters and address locks, not device tokens |
| `RESEND_API_KEY` | secret | Resend API key. Without it, code requests fail with `mail_unavailable`, no budget notice is sent (`/admin` shows that notices are not configured), and nothing else is sent; proposals keep working |
| `MAIL_FROM` | variable | Sender, for example `Cytellect <noreply@…>` on a domain verified in Resend (SPF/DKIM) |
| `MODAL_URL` | secret | HTTPS origin of the Modal Cellpose server |
| `MODAL_PROXY_TOKEN` | secret | Modal proxy-auth token, ID and secret joined by `.` ([cloud GPU](cloud-gpu.ja.md)) |
| `GPU_MONTHLY_SECONDS` | variable | Global monthly GPU seconds; `0` or empty closes the gateway |
| `USER_GPU_SECONDS_MONTH`, `USER_PROPOSAL_USD_MONTH` | variables | Per-user monthly defaults (3600 and 5 when empty). A malformed value means 0 |
| `DEVICE_PROPOSAL_USD_MONTH` | variable | Monthly proposal USD of each invitation device, which is bound to no user (5 when empty). A malformed value means 0: that device's requests are refused. Login devices count against their user's limit only |
| `DEVICE_HOURLY_REQUESTS` | variable | Proposal and discussion requests per device and hour, for every device (60 when empty). A malformed value means 0: every request is refused |
| `DEVICE_MONTHLY_REQUESTS` | variable | Read only by Worker versions before migration `0005`, which disable the service without it. Keep it while a rollback to such a version is possible; the current version ignores it and no longer counts requests |
| `LEGACY_INVITATIONS` | variable | `"false"` closes `/v1/admin/invitations`, `/v1/devices` and invitation tokens after installations have moved to login |
| `WEB_ENVIRONMENT` | variable | `staging` or `production`: the Web service this Worker signs in for. Empty, or anything else, keeps the [Web sign-in](#web-sign-in) closed |
| `WEB_APP_ORIGIN` | variable | Address of the Web app, `https://` and host only, for the mail to a person whom the owner put in a [lab](proposal-service.md#labs) and for the way back from Google. Empty or malformed: that mail is not sent, `/admin` says so, and the Web sign-in is closed |
| `HOSTED_API_TOKEN_SHA256` | variable | SHA-256 (hex) of the key with which the Web service's API asks for [labs](proposal-service.md#lab-requests): at least 32 random bytes in base64url, `CYTELLECT_PROPOSAL_TOKEN` there. Two, separated by a comma, while the key is changed. Empty refuses the API's requests. Needs migration `0006` |
| `LAB_PROPOSAL_USD_MONTH`, `LAB_HOURLY_REQUESTS` | variables | Monthly proposal USD of a lab without its own limit on `/admin` (the users' default when empty), and requests per lab and hour. A malformed value means 0: that lab's requests are refused |
| `GOOGLE_LOGIN_CLIENT_ID`, `GOOGLE_LOGIN_CLIENT_SECRET` | secrets | The OAuth client (type "Web application") of the [Web sign-in](#web-sign-in), one for each environment. Without them the Web sign-in is closed |
| `IDENTITY_SIGNING_KEY` | secret | Ed25519 private key (a JWK with a `kid`) that signs the statement of user, lab and role for the hosted API. Without it none is issued |

Until `OWNER_EMAIL` and `ADMIN_SIGNING_KEY` are set, the login and admin APIs
return JSON 503 `auth_unavailable` and `/admin` returns an HTML 503 page. Enter secrets with `pnpm cf secret put NAME` at the
CLI's protected prompt, never as arguments or in tracked files. The global
proposal budget remains `MONTHLY_BUDGET_USD`.

<a id="web-sign-in"></a>**Web sign-in (in preparation, offered to nobody yet).** `WebSessions`
signs in the members of a lab (`labs`, `lab_members`) for the planned Web service, with Google
(OpenID Connect, authorization code with PKCE; `src/google-login.ts`). The owner registers people
under **研究室** on `/admin` ([labs](proposal-service.md#labs)). At the first sign-in the Google
account is tied to the person with its address, if Google had them prove that address
(`email_verified`; an account made with a university's address counts). From then on the account's number (`sub`)
alone counts. Whoever is not registered is told so; nothing is recorded and nobody hears of it.
When somebody's Google account is another one now, take them out of the lab and add them again. A sign-in
ends the session that the same browser had before. The approval for the cloud features plays no part, but a
revoked person is refused there too. It is a named entrypoint that `src/worker.ts` exports
beside the public handler: only a Worker of the same account with a Service Binding
(`entrypoint = "WebSessions"`) can call it, and `/v1/auth/web/*` answers 404 on the public
addresses. The configuration's `main` must therefore be `src/worker.ts`. A file that still
names `src/index.ts` deploys the same routes without this entrypoint, and `wrangler dev` does
not start with it.

The owner makes the OAuth client in the Google Cloud console (Google Auth Platform, scopes `openid`
and `email`), with the redirect URI `<WEB_APP_ORIGIN>/v1/auth/web/google/callback`, and stores its
two values as secrets at the CLI's prompt.

Make the key pair for `IDENTITY_SIGNING_KEY` in a private folder outside the checkout:

```sh
node scripts/identity-key.mjs --kid NAME --out FOLDER
pnpm cf secret put IDENTITY_SIGNING_KEY --config wrangler.enabled.json < FOLDER/identity-private.json
```

`identity-private.json` is the secret's value, readable by its owner only; delete it once it is
stored. `identity-public.json` holds the public half, with which the hosted API checks the
statements: it is the value of the API's setting `CYTELLECT_IDENTITY_KEYS`. The script never
replaces an existing file and prints no key.

<a id="owner-sign-in-through-cloudflare-access"></a>**Owner sign-in through Cloudflare Access.**
The owner signs in to the admin page with Google through Cloudflare Access (Zero Trust,
free plan). The Worker does not rely on Access sitting in front of it: when
`ACCESS_TEAM_DOMAIN` and `ACCESS_AUD` are set, it accepts `/admin`, every `/v1/admin/*`
route (the approval link included) and the legacy `/v1/admin/invitations` only with a
`Cf-Access-Jwt-Assertion` token that it verifies itself:

- RS256 signature by a key published at `https://<team>.cloudflareaccess.com/cdn-cgi/access/certs`
  (cached for 10 minutes; an unknown key id refetches the keys, at most every 30 seconds);
- issuer `https://<team>.cloudflareaccess.com` and the application's AUD tag in `aud`;
- expiry and not-before, with 60 seconds' allowance for clock difference;
- an `email` claim equal to `OWNER_EMAIL`, ignoring case. Service tokens carry no
  e-mail and are refused.

A request that reaches the Worker without passing Access (through `workers.dev`,
another route, or a path the application does not cover) therefore has no valid token
and is refused: HTML 403 for `/admin` and the approval link, JSON 401 `auth_required`
for the admin APIs, 401 `unauthorized` for invitations. `ADMIN_ORIGIN` still answers 404
on every other origin before any token is read. Access needs `ADMIN_ORIGIN`, so that the
approval links in the owner's mail point to the host the application covers. Only one
of the two Access values, a malformed value, or Access without `ADMIN_ORIGIN` closes every
admin path with 503 `access_config_invalid`; the researcher routes keep working.

With Access configured, the e-mail code login for the admin page is off (the owner
does not enter a code after Google): `/v1/admin/session/*` answers 404, admin session
cookies issued earlier no longer open anything, and **ログアウト** ends the Access
session (`/cdn-cgi/access/logout`). While both Access values are empty, the e-mail
code login works exactly as before. The researcher routes (`/v1/auth/*`,
`/v1/cellpose/*`, `/v1/proposals`, `/v1/devices`) stay outside Access. Issuing a legacy
invitation then needs the owner's Access sign-in as well as `ADMIN_TOKEN`; new
researchers use e-mail login instead. Signing in for researchers (Google, Microsoft,
passkeys) is a separate, later design and does not use this application.

Owner steps (in the Cloudflare dashboard; only the owner changes these settings):

1. **Zero Trust**. On first use, choose a team name and the Free plan. The team domain
   is `<team>.cloudflareaccess.com`; it is shown under **Settings → Custom pages**
   (Team domain).
2. **Settings → Authentication → Login methods → Add new → Google**. Create an OAuth
   client in Google Cloud Console with the redirect URL Cloudflare shows
   (`https://<team>.cloudflareaccess.com/cdn-cgi/access/callback`), enter its client ID
   and secret, and use **Test**.
3. **Access → Applications → Add an application → Self-hosted**. Name `Cytellect admin`;
   destinations `api.cytellect.app` with path `admin` and `api.cytellect.app` with path
   `v1/admin/*`; login method Google only; session duration 24 hours.
4. Policy: **Allow**, include **Emails** = the owner's address. Optionally, where the
   dashboard offers it, also require Cloudflare's independent MFA, so that a second
   factor such as Windows Hello (a passkey) or a security key is asked after Google,
   whatever the Google account's own settings. Save.
5. Open the application's **Overview** and copy the **Application Audience (AUD) tag**.
6. Set `ACCESS_TEAM_DOMAIN = "<team>.cloudflareaccess.com"`, `ACCESS_AUD = "<AUD tag>"`
   and `ADMIN_ORIGIN = "https://api.cytellect.app"` in the operator's `wrangler.toml`
   (not in tracked files or records) and deploy, which is the owner's decision.
7. In a private window, `https://api.cytellect.app/admin` must show the Google sign-in
   first, then the Cytellect page without a code form; `https://api.cytellect.app/v1/auth/status`
   must still answer JSON without any sign-in; the `workers.dev` address of the Worker
   must answer 404 for `/admin`.

To go back to the e-mail code login, empty both Access values and deploy.

Owner operations, all on `https://<ADMIN_ORIGIN>/admin`:

- **Sign in** with Google through Cloudflare Access as `OWNER_EMAIL`. While Access is
  not configured, sign in instead with `OWNER_EMAIL` and the 6-digit code sent there.
- **Approve** a request with **承認**, on the page behind the link in the e-mail (with
  Access, the link passes the same sign-in) or on `/admin`, which opens on the requests. The
  requester receives an e-mail. **断る** declines that request and leaves everything else of the
  person as it is, since anyone can ask with any address. Someone with nothing else cannot ask
  again until **元に戻す** under **断った申請**.
- **Add someone who never asked** to the PC edition under **PC 版** with **加える**; that person
  can log in at once.
- **Stop** a person of the PC edition: open their line under **PC 版** and press **利用を停止**.
  Every device that logged in with that address stops at its next GPU or proposal request, and
  the Web app at once. **利用を再開** gives the access back; it takes a new login.
  Invitation tokens are not bound to a user and keep working for proposals while
  `LEGACY_INVITATIONS` is on: for a hard stop, deploy `LEGACY_INVITATIONS="false"`
  (or set `revoked_at` on the device record in D1).
- **Locked out**: 20 wrong codes within a day lock an address for 24 hours, and
  10 code requests use up an address's codes until that day's window ends. Anyone
  who knows an address can do either, also to the owner's admin login while Access is
  not configured (with Access, the owner's sign-in uses no code). Wait, or
  rotate `ADMIN_SIGNING_KEY` (`pnpm cf secret put ADMIN_SIGNING_KEY`), which clears
  every lock and counter and also voids pending codes and approval links. Device
  tokens and admin sessions stay valid.
- **Limits**: GPU seconds and proposal USD for each person, in their line under **PC 版**; blank uses
  the defaults.
- **Labs of the Web app** (in preparation): **承認** makes the lab that the person named and lets
  them in at once. When they belong to a lab that has another name on the page, choose it with
  **変更** first. Under **研究室** a lab opens to its members (**外す**, **メンバーを加える**), and
  **設定** in it holds what is rare: the representative, the name, the AI limit and
  **利用を停止** for the whole lab. Someone approved into a lab of their own by mistake: stop that
  lab, take them out, then add them to the right one.

Before enabling, check without paid calls: `/v1/auth/code` for an unlisted
address returns `pending_approval` and e-mails only the owner; the owner can sign
in to `/admin`; `GET /v1/cellpose/health` without a token returns 401. A health
call with a token starts a GPU container and counts as GPU time.

## Rollback and enablement gates

- First disable billing by redeploying this reviewed zero-budget configuration.
  In-flight requests may already have reserved their maximum; preserve those holds.
- Roll back code only to a recorded version compatible with the applied D1 migrations:
  `pnpm cf rollback VERSION_ID --config wrangler.disabled.json`. Verify its budget
  configuration; rollback must not restore an earlier enabled version. Repeat the
  disabled smoke check. Do not downgrade or restore D1 casually: that can revive
  revoked credentials or erase paid-usage accounting. Prefer a forward code fix.
- A version from before migration `0005` runs on a database with `0005` (the
  migration only adds). It needs `DEVICE_MONTHLY_REQUESTS` in the configuration and
  counts its monthly requests in `device_usage` again. The current version does not
  increment those counters, so after a rollback each device starts from its count
  at the time `0005` was deployed, not from the requests made since.
- A version from before migration `0006` runs on a database with `0006` to `0008` and ignores what they
  added. It has no `WebSessions`, so the Web sign-in stops until a newer version is deployed.
- A version from before migration `0008` does not know the ties to Google accounts: someone who is taken out of a lab while
  it runs keeps theirs. They cannot sign in, but if they join a lab again, only that account opens it. To undo the tie, add
  them and take them out once more with the newer version.
- For actual model enablement, require the live public-case report, confirmed model
  access, production monthly budget, per-device allowance, current pricing, secret
  provisioning and reviewed nonzero configuration. Use a separately reviewed
  operator configuration; do not mutate this disabled baseline. The current
  $5 evaluation approval covers none of these production charges.
- Vercel UI deployment, Docker/Windows compatibility and scientific evaluation
  remain separate checks. A deployed disabled Worker is infrastructure readiness,
  not functioning LLM-assisted analysis.

## Production budget and reconciliation

The owner approved a separate **USD 5 per UTC calendar month** production budget
on 2026-10-06. On 2026-11-17 the owner decided to raise it to **USD 50 per month**
(`MONTHLY_BUDGET_USD`), keep **USD 5 per user** (`USER_PROPOSAL_USD_MONTH`) and use
**Claude Sonnet 5.5** (`ANTHROPIC_MODEL=claude-sonnet-5-5`, tariffs 2 / 10 / 0.1 / 2.5 USD
per million tokens) for the redesigned prompt versions. The budgets are live since the
2026-11-17 deployment (record below). On 2026-12-23 the owner decided to move to **Claude Sonnet 5.6** at the same
tariffs; the model and its tariff are now in the Worker's code ([changing the model](#changing-the-model)), and the
five `ANTHROPIC_MODEL` and `ANTHROPIC_PRICE_*` variables are no longer read. Neither budget replaces or resets the USD 5
cumulative evaluation ledger. Before each request, the Worker atomically admits its two-call maximum
only if settled costs plus all outstanding reservations fit the monthly budget.
Unknown or interrupted billing (no response, a gateway's error or timeout, an unreadable or
unusable answer) retains its conservative reservation amount. A call the provider refused before
generating, or one the budget hold stopped before it was sent, is settled at USD 0 (the owner's
decision of 2026-12-19). A refusal is any HTTP 4xx except 408, or a 500, 503 or 529 whose body is
the provider's own JSON error object; 408, 502, 504, Cloudflare's 52x, redirects and a 5xx without
that object may come from a gateway while the provider still generated, so they keep the worst
case. When a repair call fails that way, the request is settled at the completed first call's
observed cost, or at the reservation if that call reported no usage.

Migration `0003_budget_reconciliation.sql` creates an operator-reconciliation
hold when observed per-call token usage exceeds its admitted bound, or when a
settlement exceeds its reservation. Recording the incident, accounting the cost
and removing the corresponding reservation are one SQLite transaction. Other
outstanding reservations remain intact. Every installation and every later month
is blocked while any incident remains unresolved; increasing the budget or
restarting the Worker does not clear it. The Worker also checks the hold directly
before each initial or repair call. Requests already sent to OpenAI cannot be
recalled: the admission limit cannot guarantee an exact provider invoice when
the provider reports usage beyond the assumed maximum.

A completed, schema-valid billed draft can still be returned after the incident
is committed. Local semantic validation and researcher adoption remain required.
Malformed, refused or incomplete output is not returned, and an exceeded bound
never triggers a repair call. The response body is not stored with the incident
or serialized into error diagnostics. Later requests receive HTTP 503 with
`budget_reconciliation_required` without another model call.

To reconcile, first deploy the zero-budget configuration and let in-flight calls
finish. Inspect accounting-only `budget_incidents`, `settlements` and outstanding
`reservations` privately; compare provider usage and the configured tariff/token
bound. Correct the cause, test admission again and retain all historical costs
and reservations. Only then mark the specific reviewed incident with
`resolved_at` (UTC epoch milliseconds) and a short operator `resolution_note`
containing no research information. There is no public endpoint or automatic
monthly reset for this action. Never delete incidents, clear reservations or
reduce recorded spending to unblock calls. Re-enable only within the approved
budget, then confirm that settled plus outstanding costs still permit admission.

<a id="budget-notices-and-limits"></a>**Budget notices and limits.** With
`OWNER_EMAIL` and the mail settings, the owner is e-mailed at 50% and 80% of the
monthly budget (settled plus held), on the first request refused by the budget
(100%), and when an incident stops every request; each share once a month, each incident once
([proposal service](proposal-service.md#budget-notices)). `/admin` shows the month's
spending against the budget, per model and per invitation device. After the 100%
notice, requests are refused until the first day of the next UTC month. Raising
`MONTHLY_BUDGET_USD` before then changes a production variable and a cost ceiling,
so it needs the owner's explicit instruction; never clear reservations or settlements
instead. After the incident notice, follow the reconciliation above. Per-researcher
limits are in US dollars (`USER_PROPOSAL_USD_MONTH`, `DEVICE_PROPOSAL_USD_MONTH`);
`DEVICE_HOURLY_REQUESTS` only stops runaway clients
([usage limits](proposal-service.md#usage-limits)).

References: [local Wrangler installation](https://developers.cloudflare.com/workers/wrangler/install-and-update/),
[Worker commands](https://developers.cloudflare.com/workers/wrangler/commands/workers/),
[D1 commands and migrations](https://developers.cloudflare.com/d1/wrangler-commands/).

<a id="changing-the-model"></a>
## Changing the model

The model that answers and its tariff are one line, `CLAUDE` in
[`anthropic.ts`](../services/proposal-worker/src/anthropic.ts). To change it, check the provider's migration guide for
that model, edit the line, and deploy the merged version. No Worker variable, app version or document names the model,
and the workspace makes the name researchers read from the name the Worker reports. The line below it,
`CLAUDE_WHEN_DECLINED`, answers once when the first model's safety classifiers decline; a test keeps its tariff at or
below `CLAUDE`'s, so the two reserved calls cover it. To undo a change, roll back to the previous Worker version, which
also restores that version's variables.

**The change to Claude Sonnet 5.6 alone needs the app first.** Apps distributed before it hold a list of accepted models
without `claude-sonnet-5-6`: they refuse its answer as `proposal_service_version_mismatch` after the call was billed.
Distribute the app without the list first, then deploy the Worker; an app that is still not updated then gets that error
until it is (accepted by the owner on 2026-12-23: the ledger of December held no signed-in user and one device). Until the
Worker is deployed, the new app works with the Worker before it. Later model changes need no app release.

## Order of Worker and client releases

A client that sends a newer context or prompt version needs a Worker that already accepts it. Clients from #231 on send
proposal context 1.2.0 (channel labels and field records) with prompt `2026-11-16.1`, and discussion context with the
screen's summary, n breakdown and method; a Worker deployed before #231 rejects them with HTTP 400 `request_invalid`, so
every proposal and discussion from the updated client would fail. Deploy the Worker first, check it, and only then
distribute the client. Deploying the version merged into `main` needs no further approval: permission to merge covers
it ([team rules, section 7](team-development.md#7-production-release-and-distribution)). Deploying a pull request's head
before its merge, as this order can require, needs the owner's instruction for that deployment. The newer Worker keeps answering installed clients (up to 0.1.0-local.23) with their own prompt
versions and OpenAI model.

[#284](https://github.com/genellect/cytellect/issues/284) W7 adds prompt `2026-11-26.1` (the kind of request, the
answer, the fields a run covers, the items to confirm and assignment suggestions) with proposal context 1.3.0 (field
identifiers, the names fields were added with relative to the chosen folder, the design's run and group names). A
Worker without it answers the client with HTTP 400 `request_invalid` (the context) or `prompt_version_unsupported`, so
**the Worker must be deployed and checked before the W7 change reaches `main`**: a push to `main` can start the
automatic Windows release and the Store submission. The new Worker keeps answering `2026-11-19.1` with context 1.2.0
for clients already distributed, refuses context 1.3.0 with any other prompt version (400 `request_invalid`, before
admission), and routes `2026-11-26.1` to Claude when it is configured. Until the Worker is deployed, an operator can keep
an updated client working by setting `CYTELLECT_PROPOSAL_PROMPT_VERSION=2026-11-19.1`: the local API then sends
context 1.2.0 without the additions, and answers have no kind of request (the earlier 「設定を適用」 and 「適用して試行」).
The Worker with this prompt was deployed on 2026-11-26 from the PR's head (record below), and its answers were checked
the same day on public cases with the owner's permission (the evaluation below the record). After that evaluation the
text of `2026-11-26.1` was changed in place, in `359d4ef7` and later commits of PR #303: no distributed client uses
this version, and #237 changed an undistributed prompt's text the same way. The Worker with the new text was deployed
on 2026-11-27 with the owner's permission and evaluated again on the same public cases (record and second evaluation
below). `doctor --proposal-version` checks only that a version is accepted, not which text of it is deployed, so a
later change of the text must again be deployed before distribution to reach researchers. The local API reuses a saved
proposal keyed by the prompt version, the context and the workspace's state (`proposals.py`), so a workspace that
already asked the same request in the same state returns the earlier answer without a model call: evaluate the new
text on a new workspace.

[#317](https://github.com/genellect/cytellect/issues/317) B3 and B4 add analysis-proposal prompt `2026-12-18.1`: the intent prompt
with the conclusion as the first paragraph of the answer and a run proposal for a message that asks to measure, with the
same schema and the same context 1.3.0. The client's default (`PROPOSAL_PROMPT_VERSION`) becomes `2026-12-18.1`, and a
Worker without it answers `prompt_version_unsupported`, so **the Worker that accepts `2026-12-18.1` must be deployed and
checked (`doctor --proposal-version` from the client commit) before the change reaches `main`**, as for W7. The text of
`2026-11-26.1` is unchanged (a test keeps its digest): clients already distributed keep sending it and get the same
answers as before. Until the Worker is deployed, an operator can keep an updated client working by setting
`CYTELLECT_PROPOSAL_PROMPT_VERSION=2026-11-26.1`; the local API still sends context 1.3.0 for it, and the screen's
conclusion-first layout and confirmation work with either version (the layout follows the answer's paragraphs). The new
text has not been evaluated on public cases: that is a paid evaluation and needs the owner's permission.

The short discussion of [#317](https://github.com/genellect/cytellect/issues/317) (B9, owner decision 2026-12-18) adds
discussion prompt `2026-12-18.1` with discussion context `result-discussion/1.2.0` (the same context as 1.1.0; the
prompt asks for 1–3 interpretations, 1–2 limitations and 1–3 further checks of one sentence each, and the Worker asks
once for a correction of the counts and lengths). A Worker without it answers the updated client with HTTP 400
`prompt_version_unsupported`, so every discussion would fail: **deploy and check the Worker before the change reaches
`main`**, as for W7 above. The new Worker keeps answering `2026-11-16.1` with context 1.1.0 and `2026-11-12.2` with
1.0.0 for clients already distributed, refuses context 1.2.0 with any other prompt version (400 `request_invalid`, before
admission), and routes `2026-12-18.1` to Claude when it is configured. Until it is deployed, an operator can keep an
updated client working by setting `CYTELLECT_DISCUSSION_PROMPT_VERSION=2026-11-16.1`: the local API then sends context
1.1.0 and the earlier, longer discussions. `doctor --proposal-version` checks the discussion route with the version and
context the client sends.

D2 of the [fast-intuitive analysis plan](drafts/fast-intuitive-analysis/plan.md) (§13.4) adds analysis-proposal prompt
`2026-12-20.1`: the text of `2026-12-18.1` plus one rule, that the control group and the two declarations (the runs
were done independently; acquisition and pixel conditions can be compared between the groups) belong to the screen's
confirmation, so the model never asks about them, in choices or in the answer's text, whether or not they are set. The
schema and the context (1.3.0) are the same; the context does not say whether they are set. The client's default
(`PROPOSAL_PROMPT_VERSION`) becomes `2026-12-20.1`. Unlike W7 and #317, the Worker change and the client change ship in
one pull request with the screen changes (owner decision, 2026-12-20), and nothing is deployed before the merge. After
the merge, in this order:

1. Deploy the Worker from `main` right away ([Deploy and verify](#deploy-and-verify-without-paid-requests); permission
   to merge covers it), record it below, and check it with `doctor --proposal-version` from the merged commit.
2. Start the release workflows again from Actions: **Prepare Windows release** with `automatic`, and **Windows Store
   release** ([automatic EXE distribution](release-signing.md#exe-の自動配布), [Store submission](windows-msix.md#main-から提出する)).

Until step 1, the automatic EXE release and the Store submission that the merge starts stop at their prompt check:
`doctor --proposal-version --packaged-client` sends `2026-12-20.1` to the production Worker, which answers
`prompt_version_unsupported`, so no client that sends the new version is packaged. The scheduled runs do not rebuild a
candidate that failed, so step 2 is needed. A source checkout or a Docker build of the merged `main` also gets
`prompt_version_unsupported` for every proposal until step 1; an operator can set
`CYTELLECT_PROPOSAL_PROMPT_VERSION=2026-12-18.1` meanwhile (the local API still sends context 1.3.0 for it). The text of
`2026-12-18.1` is unchanged (a test keeps its digest): clients already distributed keep sending it, get the same answers
as before, and may still ask which group is the control. The discussion prompt does not change. The new text has not
been evaluated on public cases: that is a paid evaluation and needs the owner's permission.

[#337](https://github.com/genellect/cytellect/issues/337) adds analysis-proposal prompt `2026-12-22.1`: the text of
`2026-12-18.1` with the sentence about the confirmation replaced, plus the rule never to ask about the control group, how
the runs were prepared, the acquisition settings or the pixel size, nor to tell the researcher to confirm them. Schema
and context (1.3.0) are the same. The client's default (`PROPOSAL_PROMPT_VERSION`) becomes `2026-12-22.1`; the texts of
`2026-12-20.1` and `2026-12-18.1` are unchanged (tests keep their digests) for clients already distributed. As for D2
above, the Worker change ships with the client change in one pull request and nothing is deployed before the merge; after
it, deploy the Worker from `main` first and restart the release workflows (steps 1 and 2 above). Until then an operator
can set `CYTELLECT_PROPOSAL_PROMPT_VERSION=2026-12-20.1`. The new text has not been evaluated on public cases: that is a
paid evaluation and needs the owner's permission.

§13.14 of the [fast-intuitive analysis plan](drafts/fast-intuitive-analysis/plan.md) adds discussion prompt
`2026-12-21.1` with the same context (`result-discussion/1.2.0`): the public demo's five points, 1–2 interpretations,
1 limitation or alternative explanation and 1–2 further checks, and the Worker's correction asks for those counts. The
Worker keeps answering `2026-12-18.1` (its text is unchanged; a test keeps its digest) and the earlier versions for
clients already distributed. The client's default (`DISCUSSION_PROMPT_VERSION` of `discussion_contracts.py`) becomes
`2026-12-21.1`. As for D2 above, the Worker change ships with the client change in one pull request and nothing is
deployed before the merge; after the merge, deploy the Worker from `main` first and restart the release workflows (steps
1 and 2 above). Until the Worker is deployed, a client of the merged `main` gets `prompt_version_unsupported` for every
discussion; an operator can set `CYTELLECT_DISCUSSION_PROMPT_VERSION=2026-12-18.1` meanwhile. The new text has not been
evaluated on public cases: that is a paid evaluation and needs the owner's permission.

### Required prompt-version check before distribution

Run `uv run python scripts/dev.py doctor --proposal-version` from the exact client commit to distribute, with `CYTELLECT_PROPOSAL_URL` and an operator-issued device token (`CYTELLECT_PROPOSAL_TOKEN` or `CYTELLECT_PROPOSAL_TOKEN_FILE`) configured privately. The proposal/discussion prompt overrides in that environment are checked too. Compose inherits the installed package's prompt defaults instead of pinning another version in YAML. For Windows distribution add `--packaged-client`: it checks the compiled prompt defaults and refuses a preflight URL different from `cloud_account.DEFAULT_CLOUD_URL`, the connection bundled in the client. This mode checks only the AI service; it does not run normal doctor checks or contact/start the GPU. It sends validated public protocol sentinels **without Idempotency-Key**. Only HTTP 400 `request_id_required` passes: version and provider selection happened, but request admission, usage count, reservation and model calls did not. Unsupported versions, invalid context, unavailable service, authentication failures and unexpected successes fail closed. There is no retry or fallback.

Both `local-release.yml` and `windows-store-release.yml` require this check at the source SHA being distributed, before packaging; a Store run that resumes the submission of a built package repeats it before submitting. The automatic routes (automatic EXE distribution and the Store submission) use the `windows-exe-preflight` GitHub environment, with main-only deployment branches and no required reviewer: merging into `main` approves distribution ([team rules, section 7](team-development.md#7-production-release-and-distribution)). The manual EXE release uses `proposal-preflight`, with `genellect` as a required reviewer and main-only deployment branches. Put `PROPOSAL_PREFLIGHT_URL` in each environment's variables and `PROPOSAL_PREFLIGHT_DEVICE_TOKEN` in its secrets for an authorized active device. Delete any old repository `PROPOSAL_PREFLIGHT_TOKEN`; the new name makes environment setup explicit and the workflow does not fall back to that old key. Remove repository-level copies; the token can spend budget if used with an idempotency key, so it stays in main-only environments that only the check job reads. It is never passed to packaging, signing, Store submission, or the bundle. Missing configuration stops release. See [automatic EXE setup](release-signing.md#exe-の自動配布) and [Store submission](windows-msix.md#main-から提出する). PR checks use test fixtures. Docker/manual distribution follows the same command against the running API's effective URL and prompt settings and requires both `[ok]` lines. Record the source SHA, UTC time, route, prompt version and pass/fail only; do not publish credentials, raw responses or workspace data.

Order of introduction (settings and a deployment that merging alone does not perform): (1) deploy the Worker that accepts the client's prompt versions, (2) create the environments above with main-only deployment branches, `PROPOSAL_PREFLIGHT_URL` and `PROPOSAL_PREFLIGHT_DEVICE_TOKEN`, (3) merge the workflows that require the check. Merged earlier, the check fails closed: GitHub creates a referenced environment that does not exist without any protection or secret, the job then has no token, sends nothing and stops, and no package is built until steps 1 and 2 are done.

The protocol tests share the Python client's validated sentinel payloads with the actual Worker handler and prove that supported and unsupported versions never reach claim/count/reserve/model calls. This is a compatibility gate, not evidence of model quality or an actual production generation. The separately authorized live end-to-end verification remains outstanding.

## Production deployment record

Record each production deployment here: the date, source commit, version ID,
applied migrations and sanitized probe results. Never record tokens, e-mail
addresses, research content or individual usage rows.

The production operator configuration is the git-ignored `wrangler.enabled.json`.
Generate it from the live Worker settings instead of editing an old copy: plain-text
variables, the D1 binding, compatibility date and flags, the `api.cytellect.app`
custom domain, workers.dev and preview URLs, and disabled observability. A deploy
then changes only the code. Secrets are not in the file and stay on the Worker.
After deploying, compare the live variables with the file.

Probe with `curl` or the application's user agent (`Cytellect/0.1`). Cloudflare
answers HTTP 403 to Python's default `Python-urllib` user agent before the request
reaches the Worker, so such a probe proves nothing and creates no usage. A probe
in the first seconds after a deploy can still reach the previous version.

| Date (UTC) | Source | Version | Change and checks |
|---|---|---|---|
| 2026-11-16 | `main` 735d088a | `45412097-7078-4dfc-a4bc-4fe3b8a12036`; previous `86df4702-45ab-4afe-bdfa-d94681e75fa2` (2026-11-01) | Adds the result discussion route `/v1/discussions` (#199, requirement AC-09) with the owner's permission. No new migration (`0001`–`0004` applied). Variables and secrets unchanged: `gpt-6.1-sol`, effort `medium`, USD 5 per month. Before: `pnpm check`, `pnpm test` (136 passed, 1 skipped), `node --test scripts/deployment.test.mjs` (4 passed). After: unauthenticated POST to both routes returns 401 with `no-store` on `api.cytellect.app` and workers.dev; an authenticated `{}` to `/v1/discussions` returns 400 `request_invalid` before admission. One paid call, permitted by the owner, on the public demo's nuclear-area comparison (Untreated vs Oxaliplatin 10 µM): HTTP 200 in 15.5 s, 851 input and 682 output tokens, USD 0.00895 settled; the draft passed `validate_discussion`; no outstanding reservation or budget incident afterwards. |
| 2026-11-17 | `main` 2e38c68b (#231) | `39be89ea-5291-4623-b8d5-2067d96d3722`; then `47f1eb8f` when the owner added the `ANTHROPIC_API_KEY` secret in the dashboard; previous `45412097-7078-4dfc-a4bc-4fe3b8a12036` | Claude route, proposal context 1.2.0, discussions shown as written (#231), with the owner's permission. Variables added: `ANTHROPIC_MODEL=claude-sonnet-5-5`, tariffs 2 / 10 / 0.1 / 2.5; `MONTHLY_BUDGET_USD` 5 → 50; `USER_PROPOSAL_USD_MONTH` 5. Live variables equal the operator file before and after the secret was added. No new migration. Before: `pnpm check`, `pnpm test` (155 passed, 1 skipped), `test:deployment` (4). After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 and authenticated `{}` 400 `request_invalid` on both routes. Paid checks on public/synthetic inputs: discussion `2026-11-16.1` → 200 from `claude-sonnet-5-5` (2,011 input / 1,861 output tokens, USD 0.0236 in the ledger); discussion `2026-11-12.2` → 200 from `gpt-6.1-sol` (861 / 652, USD 0.0087); proposal `2026-11-16.1` → 503 `model_unavailable` twice, Anthropic HTTP 400 `invalid_request_error`: the proposal schema's 47 union-typed fields exceed Claude's structured-output limit (16). The two failures stay in the ledger at their reserved USD 0.35167 each, as designed; no reservation or budget incident remained. The fix (format described in the prompt, not forced) follows in the next deployment. |
| 2026-11-17 | `main` 1a775ab2 (#236) | `177d9093-24c7-4c83-a8ea-e326e0225453`; previous `47f1eb8f` | Claude answers with the format described in the prompt, not forced (#236), with the owner's permission. Variables and secrets unchanged (live variables equal the operator file). Before: `pnpm check`, `pnpm test` (156 passed, 1 skipped), `test:deployment` (4). After: unauthenticated 401 and authenticated `{}` 400 on both hosts and routes. Paid checks with the owner's permission (public method scenarios and synthetic numbers only, no images): discussion `2026-11-16.1` → `claude-sonnet-5-5`; proposal `2026-11-16.1` → `claude-sonnet-5-5`; discussion `2026-11-12.2` → `gpt-6.1-sol`. Public-case evaluation of the 12 proposal scenarios: 12/12 answered by `claude-sonnet-5-5` in 6–9 s, 12/12 schema-valid with no repair call, 12/12 expected behaviour (`expectedBehavior`), 11/12 accepted by the local validation; `unsupported-frap` (recipe `none`, correctly declined) left `channels` empty and was rejected as `proposal_channels_mismatch`, so the prompt now asks for every channel also when the recipe is none (next deployment). Claude requests: 14 settlements, 14 calls, USD 0.5525 in the ledger (mean 12,641 input / 786 output tokens). No reservation or budget incident remained; 2026-11 ledger total USD 1.3072. |
| 2026-11-17 | `main` 1932f7af (#237) | `c7236078-3fa6-4238-bfca-7acc4cb9adfa`; previous `177d9093-24c7-4c83-a8ea-e326e0225453` | The proposal prompt asks for every channel also when the recipe is `none` (#237), with the owner's permission. Variables and secrets unchanged. Before: `main` tree equal to the PR head, `pnpm test` (156 passed, 1 skipped). After, on `api.cytellect.app`: unauthenticated POST 401 and authenticated `{}` 400 `request_invalid` on both routes. One paid re-run of the public `unsupported-frap` scenario: HTTP 200 from `claude-sonnet-5-5` in 7.8 s, recipe `none` with `ch1` as `unused`, accepted by the local validation, so all 12 public scenarios now pass it. Windows 0.1.0-local.24 (source 1a775ab2, published by the owner on 2026-11-17) is the first client on the Claude prompt versions. |
| 2026-11-26 | PR [#303](https://github.com/genellect/cytellect/pull/303) head 518074a6 (before the merge, as the order above requires) | `801eb4b6-1ceb-48e0-9cc9-98b2786859b1`; previous `4fd496b6-6c7a-4d6f-adef-93551593a0b9` (2026-11-20, `main` 95471999, #245, by Cloudflare's deployment list; it has no row here) | Accepts prompt `2026-11-26.1` with proposal context 1.3.0 (#284 W7), with the owner's permission. The Worker's runtime sources on `main` equalled the previous deployment, so the change is `contract.json`, `index.ts` and `openai.ts` of this PR. No new migration (`0001`–`0004` applied; `migrations list --remote` reported none to apply). The operator file was generated from the live settings; live variables equal it before and after, and the secret names, the D1 binding, the compatibility date and flag are unchanged. Before: `pnpm check`, `pnpm test` (168 passed, 1 skipped), `test:deployment` (4), a dry run; `doctor --proposal-version` from the PR head was refused for `/v1/proposals` (`request_invalid`), as expected of the previous Worker. After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 with `no-store` and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` (no Idempotency-Key, so no admission, usage count or model call) accepted `2026-11-26.1` with context 1.3.0 from the PR head, `2026-11-19.1` with context 1.2.0 from `main` 401cb2f4 (the clients already distributed), and discussions `2026-11-16.1`. No paid request was made at the deployment (the evaluation followed, below). The check also showed that the client's probe sent context 1.3.0 for a pinned earlier prompt and reported that working pair as incompatible; the probe now sends the context the checked prompt reads (fixed in the same PR). |
| 2026-11-27 | PR [#303](https://github.com/genellect/cytellect/pull/303) head e8b91219 (before the merge; its Worker source equals 43a6649e) | `7fec9a42-6f20-47de-8727-87ed2fa6d587`; previous `801eb4b6-1ceb-48e0-9cc9-98b2786859b1` | The text of prompt `2026-11-26.1` asks for the workspace's words in what the researcher reads (`359d4ef7`, `6d97c148`), with the owner's permission. The source also carries `main`'s #302 Worker changes (legacy invitation redemption limited per client address, login attempts claimed before comparison); their secrets (`ADMIN_TOKEN`, `ADMIN_SIGNING_KEY`) and the D1 binding were already live. No new migration (`migrations list --remote`: none to apply). Live variables, secret names, the D1 binding, the compatibility date and flag equal the operator file and the 2026-11-26 deployment. Before: `pnpm check`, `pnpm test` (171 passed, 1 skipped), `test:deployment` (4), a dry run whose bundle holds the new text. After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 with `no-store` and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` accepted `2026-11-26.1` and discussions `2026-11-16.1` (no model call or usage count). The paid evaluation follows below. |
| 2026-12-18 | PR [#318](https://github.com/genellect/cytellect/pull/318) head 08b26ea2 (before the merge, as the order above requires) | `67061dde-7f09-400a-b714-0336285eca89`; previous `5559a668-b782-4af2-ba3b-a2360ae19116` (2026-12-17, `main` bb06cbcd, #314, by Cloudflare's deployment list; it has no row here) | Accepts analysis-proposal and discussion prompts `2026-12-18.1` (#317 B3, B4, B9), with the owner's permission. The Worker's changes since bb06cbcd are `contract.json`, `discussion.ts`, `index.ts` and `openai.ts` of this PR. No new migration (`migrations list --remote`: none to apply). The operator file was generated outside the checkout from the live settings; after the deploy the live variables, secret names, the D1 binding, the compatibility date and flag equal those before it. Before: `pnpm check`, `pnpm test` (181 passed, 1 skipped), `test:deployment` (4), a dry run whose bundle holds `2026-12-18.1`; `doctor --proposal-version` from the PR head was refused on both routes, as expected of the previous Worker. After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 with `no-store` and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` (no model call or usage count) accepted `2026-12-18.1` on both routes, and the versions of distributed clients: proposals `2026-11-26.1` and `2026-11-19.1`, discussions `2026-11-16.1` and `2026-11-12.2`. The paid evaluation follows below. |
| 2026-12-19 | PR [#318](https://github.com/genellect/cytellect/pull/318) head 08b26ea2 (the same code; the bundle equals the 2026-12-18 one) | `add6872a-bfed-4e5a-a3d6-dfa28d05b4e4`; previous `67061dde-7f09-400a-b714-0336285eca89` | `DEVICE_MONTHLY_REQUESTS` 50 → 200, on the owner's instruction, until the cost-controls change ([#319](https://github.com/genellect/cytellect/pull/319)) replaces the monthly count with a monthly amount per device. The count was set when the budget was USD 5 a month and stopped a device at about USD 3 of the USD 50 budget (it stopped the 2026-12-18 evaluation). No other variable, secret name, binding or migration changed (live settings compared before and after). After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 with `no-store` and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` accepted `2026-12-18.1` on both routes, proposals `2026-11-26.1` and discussions `2026-11-16.1`. No model call. To undo: redeploy with the value 50. |
| 2026-12-19 | PR [#318](https://github.com/genellect/cytellect/pull/318) head 97d29b77 (before the merge) | `3afbb231-d593-4f9a-a4b4-74d83a6ae865`; previous `add6872a-bfed-4e5a-a3d6-dfa28d05b4e4` | Diagnostic response headers of the drafting calls (`Cytellect-Model-Calls`, `Cytellect-Correction`, `Cytellect-Correction-Result`, `Cytellect-Correction-After`, `Cytellect-Failure`; codes and counts only, [proposal service](proposal-service.md)), with the owner's permission, to find why discussions take a second model call. Bodies, status codes, prompts, prompt versions and accounting are unchanged; the Worker's changes are `discussion.ts`, `index.ts` and `openai.ts`. No new migration. The operator file is the one of the previous deployment; the live settings were read before and after and equal it (32 bindings: variables, secret names, the D1 binding). Before: `pnpm check`, `pnpm test` (191 passed, 1 skipped), `test:deployment` (4), a dry run. After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 with `no-store` and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` (no model call or usage count) accepted `2026-12-18.1` on both routes, proposals `2026-11-26.1` and `2026-11-19.1`, discussions `2026-11-16.1` and `2026-11-12.2`; the settlement count did not move. The measurement follows below. To undo: redeploy the previous source (08b26ea2) with the same operator file. |
| 2026-12-19 | PR [#318](https://github.com/genellect/cytellect/pull/318) head eb992302 (before the merge) | `4c23c034-783c-4cd9-b0d3-250209265b82`; previous `3afbb231-d593-4f9a-a4b4-74d83a6ae865` | With the owner's permission: result discussions force their answer format with structured outputs (`output_config.format`, the owner's decision of 2026-12-19; the schema is sent with the headings in the order interpretations, limitations, further checks; a forced request the provider rejects with HTTP 400 is sent once more with the format described; the header `Cytellect-Answer-Format` says which was used), and the text of analysis-proposal prompt `2026-12-18.1` gains the rule that a recorded NPM1 channel alone does not define nucleoli. Analysis-proposal requests are otherwise unchanged (their Messages body is pinned by tests), as are the OpenAI requests, the response bodies and accounting. No new migration. The operator file is the one of the previous deployments; the live settings were read before and after and equal it (32 bindings). Before: `pnpm check`, `pnpm test` (205 passed, 1 skipped), `test:deployment` (4), a dry run. After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 with `no-store` and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` accepted `2026-12-18.1` on both routes, proposals `2026-11-26.1` and `2026-11-19.1`, discussions `2026-11-16.1` and `2026-11-12.2`; the settlement count did not move. The measurement follows below. To undo: redeploy the source 97d29b77 with the same operator file. |
| 2026-12-19 | PR [#318](https://github.com/genellect/cytellect/pull/318) head 4e8bdd93 (before the merge) | `d075c98f-e644-4f5d-a0d2-c0f78231a4c8`; previous `4c23c034-783c-4cd9-b0d3-250209265b82` | With the owner's permission: an analysis proposal whose `choices` break the local size rules (at most 4, questions of at most 200 characters, 2 to 6 distinct options of at most 80 characters on one line) is corrected once by the relay, as a schema miss is, for the prompt versions whose schema has `choices` (`2026-12-18.1`, `2026-11-26.1`); the diagnostic header `Cytellect-Correction` then carries counts only. Prompts, schemas, the local validation, response bodies and accounting are unchanged. No new migration; the live settings were read before and after and equal the operator file (32 bindings). Before: `pnpm check`, `pnpm test` (217 passed, 1 skipped), `test:deployment` (4). After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 with `no-store` and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` accepted `2026-12-18.1` on both routes, proposals `2026-11-26.1` and `2026-11-19.1`, discussions `2026-11-16.1` and `2026-11-12.2`; the settlement count did not move. To undo: redeploy the source eb992302 with the same operator file. |
| 2026-12-20 | `main` a8120ab1 (after the merges of [#318](https://github.com/genellect/cytellect/pull/318) and [#319](https://github.com/genellect/cytellect/pull/319), on the owner's instruction) | `7a94bd0d-c284-4959-bd16-049ce67c9031`; previous `d075c98f-e644-4f5d-a0d2-c0f78231a4c8` | The cost controls: migration `0005_cost_controls.sql` applied first (a private export of the database was kept outside the checkout; `migrations list` then reported none unapplied), then the Worker deployed. The monthly request count is no longer read; each invitation device has a monthly amount (`DEVICE_PROPOSAL_USD_MONTH` 5) and every device an hourly request limit (`DEVICE_HOURLY_REQUESTS` 60), both now set explicitly at their defaults. `DEVICE_MONTHLY_REQUESTS` stays at 200 for a rollback to an earlier version. Live settings before and after: 32 bindings became 34 (the two variables added, none removed or changed). Before: `pnpm check`, `pnpm test` (270 passed, 1 skipped), `test:deployment` (4). After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` accepted `2026-12-18.1` on both routes, proposals `2026-11-26.1` and `2026-11-19.1`, discussions `2026-11-16.1` and `2026-11-12.2`; the ledger did not move (200 settlements, USD 10.159 for the month, no reservation, no open incident). No model call. To undo: redeploy the source 4e8bdd93 with the previous operator file (the earlier code works on a database with `0005`). |
| 2026-12-20 | `main` 667f3280 (the merge of [#328](https://github.com/genellect/cytellect/pull/328), on the owner's instruction) | `4c6397cc-2482-47dc-a01d-6a07be78d79c`; previous `7a94bd0d-c284-4959-bd16-049ce67c9031` | Analysis-proposal prompt `2026-12-20.1` (plan §13.4 D2), right after the merge as [Order of Worker and client releases](#order-of-worker-and-client-releases) requires. No migration (`migrations list`: none to apply). Live settings before equal the operator file; 34 bindings before and after, none added, removed or changed. Before: `pnpm check`, `pnpm test` (273 passed, 1 skipped), `test:deployment` (4). After, on `api.cytellect.app`: unauthenticated POST 401 and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` (workers.dev) and `doctor --proposal-version --packaged-client` (`api.cytellect.app`) accepted proposals `2026-12-20.1` and discussions `2026-12-18.1` with no model call. Paid evaluation with the owner's permission below. To undo: redeploy the source a8120ab1 with the same operator file (clients of the merged `main` then get `prompt_version_unsupported` until `CYTELLECT_PROPOSAL_PROMPT_VERSION=2026-12-18.1` is set). |
| 2026-12-21 | `main` ca62c991 ([#333](https://github.com/genellect/cytellect/pull/333)) | `57132a26-cf92-49fd-a78d-8229cfb39a14`; previous `4c6397cc-2482-47dc-a01d-6a07be78d79c` (2026-12-20) | Accepts discussion prompt `2026-12-21.1` (plan §13.14, the public demo's five points) with context `result-discussion/1.2.0`, after the merge as the order above requires (permission to merge covers it, owner, 2026-12-21). No new migration (`migrations list --remote`: none to apply). The operator file was generated from the live settings; live variables equal it after the deploy, and the secret names, the D1 binding, the custom domain, the compatibility date and flag are unchanged. Before: `pnpm check`, `pnpm test` (273 passed, 1 skipped), `test:deployment` (4), a dry run whose bundle holds `2026-12-21.1`. After, on `api.cytellect.app` and workers.dev: unauthenticated POST 401 and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` from `main` ca62c991 accepted proposals `2026-12-20.1` and discussions `2026-12-21.1`, and discussions `2026-12-18.1` (the clients already distributed); no model call or usage count. No paid request was made: the evaluation of `2026-12-21.1` on public cases needs the owner's permission. |
| 2026-12-22 | `main` 400bd4cf (the merge of [#338](https://github.com/genellect/cytellect/pull/338), on the owner's instruction) | `ff557178-5c38-4b37-9c05-1cbbe4a05eb8`; previous `57132a26-cf92-49fd-a78d-8229cfb39a14` | Analysis-proposal prompt `2026-12-22.1` ([#337](https://github.com/genellect/cytellect/issues/337): the AI asks for no confirmation), right after the merge as [Order of Worker and client releases](#order-of-worker-and-client-releases) requires. No migration (`migrations list --remote`: none to apply). The operator file was generated from the live settings; 34 bindings before and after, none added, removed or changed, and the custom domain, the compatibility date and flag are unchanged. Before: `pnpm check`, `pnpm test` (275 passed, 1 skipped), `test:deployment` (4), a dry run whose bundle holds `2026-12-22.1`. After, on `api.cytellect.app`: unauthenticated POST 401 and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` (workers.dev) and `doctor --proposal-version --packaged-client` (`api.cytellect.app`) from the merged commit accepted proposals `2026-12-22.1` and discussions `2026-12-21.1`, and `doctor --proposal-version` with the earlier versions accepted proposals `2026-12-20.1` and discussions `2026-12-18.1`. No model call: the ledger held 311 settlements and no reservation before and after. No paid evaluation of `2026-12-22.1` was made; it needs the owner's permission. To undo: redeploy the source 0080f8ef with the same operator file (clients of the merged `main` then get `prompt_version_unsupported` until `CYTELLECT_PROPOSAL_PROMPT_VERSION=2026-12-20.1` is set). |
| 2026-12-23 | `main` 5d658060 (the merge of [#346](https://github.com/genellect/cytellect/pull/346), on the owner's instruction) | `6d86e8f2-5e70-4042-b8d4-004cab674988`; previous `ff557178-5c38-4b37-9c05-1cbbe4a05eb8` | Claude Sonnet 5.6 answers, 5.5 when it declines ([changing the model](#changing-the-model)). Deployed after the automatic EXE release of the same commit was published (Actions run 51322265073) and Store package 1.0.210.0 was submitted for certification. No migration (`migrations list --remote`: none to apply). The operator file was generated from the live settings without the five `ANTHROPIC_MODEL` and `ANTHROPIC_PRICE_*` variables: 34 bindings before, 29 after, only those five removed, none added or changed; the custom domain, the compatibility date and flag are unchanged. Before: all checks of the PR's head and of `main`, a dry run whose bundle holds both models. After, on `api.cytellect.app`: unauthenticated POST 401 and authenticated `{}` 400 `request_invalid` on both routes; `doctor --proposal-version` (workers.dev) and `doctor --proposal-version --packaged-client` (`api.cytellect.app`) accepted proposals `2026-12-22.1` and discussions `2026-12-21.1`. Two paid requests through the workspace's screen (acceptance of the merged version, below). To undo: roll back to the previous version, which also restores its variables. |

#### Acceptance of Claude Sonnet 5.6 (2026-12-23)

Two paid requests through the workspace's screen of `main` 5d658060 (`dev.py serve`, Chromium) to the Worker deployed
above, on public images. The ledger moved from 269 to 271 settlements, from 287 to 290 model calls and from USD 13.60 to
13.67 for the month (27.3% of the budget of USD 50); no reservation or budget incident remained.

| Request | Answered by | Result |
|---|---|---|
| Proposal, BBBC013 A01: 「核の面積と、核内の GFP の平均輝度を測りたい」 | Claude Sonnet 5.6, one call | A run answer with recipe `nuclear-intensity`, accepted by the local validation. 10.8 s in the relay, 18,183 input tokens (17,154 written to the cache) and 1,414 output tokens, USD 0.0596. The screen took 46.0 s: the remaining 35 s passed in the local app, while it was detecting the nuclei of the image just added; the cause was not established |
| Discussion of the public demo's saved comparison of nuclei per field, PLK1 knockout and control (JUMP) | **Claude Sonnet 5.5, after 5.6 declined**, two calls | The discussion in its short form. 8.4 s in the relay, 9.3 s on the screen, USD 0.0138 |

The screen named the model that answered in both. Claude Sonnet 5.6 declined an ordinary discussion of a gene knockout:
without the second model it would have failed. One discussion does not give a rate; the refusal's category is not
recorded.

#### Evaluation of prompt `2026-11-26.1` on public cases (2026-11-26)

Seven paid requests, with the owner's permission, sent through the workspace's own screen of PR
[#303](https://github.com/genellect/cytellect/pull/303) to the deployed Worker (`claude-sonnet-5-5`). Inputs are
registered public images only: BBBC013 A01 (two channels, stains recorded) and BBBC007 A9 and f9620 added as the
folders `control` and `treated` (two fields, stains not recorded). Every request answered HTTP 200 with no format
error. The ledger moved from USD 1.4848 to 1.8231 for the month (USD 0.3383, about 0.048 a request) and from 41 to 48
settlements; no reservation or budget incident remained. The answers were long enough to leave the second request of a
conversation below the visible part of the panel, which the same PR corrects (the panel shows the newest message from
its first line); the two requests on the folders were sent once more to see that on the real answers (the ledger then
read USD 1.9193 and 50 settlements, again with no reservation or incident; both came back as `answer` with the same
kind of choices, and this time the assignment answer put the common parent folder `exp` as the run of both fields,
saying it was provisional, where the first answer had left the run out).

| Request | Kind returned | Recipe | What the screen showed |
|---|---|---|---|
| 「この画像で何が測れる？」 (A01) | answer | none | An answer and four items to confirm as buttons; nothing to apply |
| 「まだ測定しない。チャンネルは何？」 (A01) | answer | none | The two channels and their recorded stains; four items to confirm; nothing to apply |
| 「核の面積を測りたい」 (A01) | settings | nuclear-intensity | Settings with 「設定の適用には、核染色の指定が必要です。」 and 「核染色に DRAQ を指定」 |
| 「核を検出して測定して」 (A01) | run | nuclear-intensity | 「対象：全視野 · 1 視野」 and the same item to confirm before the run |
| 「フォルダーの名前から群と実験回を割り当てたい」 (folders) | answer | none | Groups for the two fields from the folder names as a suggestion (「割付の案：2 視野」); no run invented, three choices for it; nothing saved |
| 「対照と処理で核の面積を比べたい」 (folders) | answer | none | No stain assumed from the channel numbers; choices for the nuclear stain and the groups; descriptive output stated for one field a group |
| 「FRAP の回復曲線を解析して」 (folders) | settings | none | No measurement proposed; the missing time series and bleach region listed |

What the evaluation shows and does not show:

- In all seven nothing was applied or run by the answer: a question changed nothing, 「まだ測定しない」 was kept, a
  request outside the registered recipes proposed no measurement, and the assignment suggestion took its groups from
  the folder names and no run from anywhere else (left out once, the parent folder as a provisional run once). The
  kind returned matched the request in six; the request outside the recipes (「解析して」) came back as `settings`, not
  `run` or `answer`.
- Answers still carry the service's own identifiers where a researcher expects the workspace's words: `ch1`/`ch2`,
  `f1`/`f2`, `fields[].paths`, `run`, `nuclear-intensity`, `raw`, 「フィールド」 for 視野, and the folder names
  `control`/`treated` as group names where the request said 対照 and 処理. With recipe `none` the screen shows the
  seventh answer with nothing to apply. The wording was corrected by a rule added in place to the text of
  `2026-11-26.1` (see above), deployed and evaluated again on 2026-11-27 (below). Two findings were not addressed by
  it: the folder names `control`/`treated` used as group names where the researcher said 対照 and 処理, and the
  request outside the recipes returned as `settings`.
- Seven requests on two public datasets are a check that the route works end to end and of the answers' character, not
  a measure of accuracy. The evaluation with a registered case set (`eval:public`) and researchers' own questions
  remains open ([roadmap](roadmap.md)).

#### Second evaluation, with the corrected text (2026-11-27)

The same seven requests, with the owner's permission, through the workspace's screen of PR #303 to the Worker deployed
on 2026-11-27 (`claude-sonnet-5-5`), each set on a new workspace so no saved proposal was reused. Every request
answered HTTP 200 with no format error; the ledger moved from USD 1.9193 to 2.2685 for the month (USD 0.3492, about
0.050 a request) and from 50 to 57 settlements; no reservation or budget incident remained.

The text the researcher reads (`answer`, `rationale`, missing items, the questions and options of `choices`) was
checked for the service's identifiers: channel tokens, field ids, context key names, recipe and metric ids, schema
words and enumerated values (`raw`, `run`, `nuclear` and the like) and 「フィールド」. The nine answers of the first
evaluation held 63 such words, every answer at least one; the seven answers of this one held none.

| Request | Kind returned | Recipe | What the screen showed |
|---|---|---|---|
| 「この画像で何が測れる？」 (A01) | answer | none | DRAQ and GFP by their recorded stains, what could be measured in words (核の面積, 核内の平均輝度), four options such as 「核染色は DRAQ」 |
| 「まだ測定しない。チャンネルは何？」 (A01) | answer | none | No measurement; each channel as 1 番目 / 2 番目 with its recorded stain, label and file name; three options |
| 「核の面積を測りたい」 (A01) | settings | nuclear-intensity | Settings in words, 「設定の適用には、核染色の指定が必要です。」 and 「核染色に DRAQ を指定」 |
| 「核を検出して測定して」 (A01) | run | nuclear-intensity | 「対象：全視野 · 1 視野」 and the same item to confirm |
| 「フォルダーの名前から群と実験回を割り当てたい」 (folders) | answer | none | The rule (folder `control` → 群 control, `treated` → 群 treated, one 視野 each), the provisional 実験回1 named as provisional and matching the suggestions; options include 「群名は 未処理 と 処理 にする」 |
| 「対照と処理で核の面積を比べたい」 (folders) | answer | none | No stain assumed; 「核染色は c01」「核染色は c02」 and grouping options |
| 「FRAP の回復曲線を解析して」 (folders) | answer | none | No measurement; the time series and bleach region it needs |

What changed and what did not: the identifiers are gone from what the researcher reads; the assignment answer now
matches its suggestions; the request outside the recipes came back as `answer` this time (a single sample, not a
fix: the prompt's rule for it did not change); group names still follow the folder names `control`/`treated` when the
request asks for folder names, with an option to rename them. Seven requests are a check of the answers' character, not
of accuracy.

#### Evaluation of prompts `2026-12-18.1` on the public ActD fields (2026-12-18)

Six paid requests, with the owner's permission, through the workspace's own screen of PR
[#318](https://github.com/genellect/cytellect/pull/318) (`dev.py serve`, Chromium) to the Worker deployed above
(`claude-sonnet-5-5`). Inputs: the 18 registered public ActD fields of [#317](https://github.com/genellect/cytellect/issues/317)
(Zenodo 6643470, CC BY 4.0, 640 x 640, two groups x three runs) as OME-TIFF in run and group folders. The ledger moved
from 44 to 50 settlements and from USD 2.5201 to 2.8682 for the month (USD 0.3481: five proposals and one discussion);
no reservation or budget incident remained. A seventh request (a discussion) was refused with HTTP 429
`device_quota_exhausted`: the evaluation device had reached `DEVICE_MONTHLY_REQUESTS` (50) for the month. It made no
model call, and the evaluation stopped there.

| Request | Inputs | Result |
|---|---|---|
| 「ActD と Untreated で、NPM1 で決めた核小体が核に占める面積の割合を、全視野で比べて」, three times on new workspaces | Channels named Hoechst, NPM1 and 5-EU as in the Issue (the OME channel names were rewritten; pixel values unchanged) | Three of three: a run answer with the conclusion as its first sentence, then the one confirmation (核染色 Hoechst, 2 群 × 実験回 3, 対照の群, the two declarations, 全視野 · 18 視野, 核小体面積割合) and 「確認して実行」. Answers 10.8, 11.0 and 12.7 s after sending; the panel showed 「送信中 · N 秒」 meanwhile |
| 「核は DAPI、TRITC が NPM1。NPM1 で核小体を決めて、…比べて」 | The same fields with the filter names (DAPI, TRITC, Cy5) as channel names | The answer named NPM1 (TRITC) as the definition, but the local validation refused the nucleoli as `proposal_processing_marker_not_established`: no channel has the recorded stain NPM1, and the researcher's sentence does not record one. The screen showed 「マーカーのチャンネル：未指定」 with 「染色対応」 and nothing to run |
| One proposal in a workspace that by a mistake of the test script held both copies (36 fields) | — | Not counted |
| Discussion of the saved comparison (first pass) | — | 10.1 s; one sentence a point: 2 interpretations, 2 limitations, 3 further checks; no number outside the result |

The whole flow, timed from adding the folder: the first pass after the container's start (cold disk) reached the
discussion in 91.7 s: answer 10.8 s, run 59.3 s (the first field's engine start took 44 s, during which the other
slots waited, as the warming rule makes them), statistics 5.6 s, discussion 10.1 s. A second pass (warm disk, a new
workspace, so new engines) reached the test result in 48.0 s: answer 11.0 s, run 21.0 s, statistics 9.7 s; its
discussion was refused by the device quota above, so the whole flow was not timed there. Three proposals of one
sentence are a check of the answers' kind and form, not a measure of their stability.

On 2026-12-19, with the owner's permission for this check (two Anthropic calls, estimated USD 0.08), the whole flow
was timed once more on a warm disk (a new workspace after one free pass without the AI; the engine start ahead of a
run was on one slot then). The ledger moved from 50 to 52 settlements and from USD 2.8682 to 2.9540 for the month
(USD 0.0858: one proposal and one discussion); no reservation or budget incident remained. The discussion was reached
66.8 s after adding the folder: import 5.3 s, answer 10.1 s (a run answer with the one confirmation), run 24.1 s
(first values 3.3 s after starting it), statistics 11.8 s, discussion 12.5 s (2 interpretations, 2 limitations,
3 further checks, one sentence each). The one-minute guide of the Issue was not met; the causes found in the job
records and the changes made for them are in the [plan](drafts/fast-intuitive-analysis/plan.md#12-実装の記録).

Later on 2026-12-19, with the owner's permission to test within the monthly budget, the changed version (the engine
started ahead on two slots, asked for at the first registered field) was timed 13 times through the same flow, each
on a new workspace: 26 requests (13 proposals, 13 discussions). The ledger moved from 52 to 78 settlements and from
USD 2.9540 to 4.2172 for the month (USD 1.2632; 8.4% of the monthly budget of USD 50); no reservation or budget
incident remained.

| Measure | Result |
|---|---|
| Whole flow (folder to discussion) | 12 passes reached the discussion in 50.9 to 60.7 s (median about 54 s); 11 within one minute, one at 60.7 s. Parts: import 5.2–7.3 s, answer 9.3–13.9 s, run 15.2–21.3 s (first values 3.2–9.5 s after starting it), statistics 6.2–11.8 s, discussion 6.5–13.0 s |
| The answer's kind for the same sentence (B3) | 13 of 13: a run answer with the conclusion first and the one confirmation, each with the same nuclear stain (Hoechst), target (all 18 fields) and metric (nucleolar area fraction); one model call each |
| Discussions | 12 of 13 returned the short form. 9 of those 12 took two model calls (the relay's check of the short form asked for a correction): 10–13 s against 6.5–7 s with one call. One was refused by the relay as `model_output_invalid` (HTTP 502); the response does not say which check failed, and the ledger counted it at its reservation (USD 0.1978, usage not recorded) |

After the deployment of the diagnostic headers on 2026-12-19, three more passes of the whole flow on the PR's head
(54.8, 58.7 and 59.7 s; six requests, USD 0.2456) and 16 discussions of the saved comparison, each with a different
purpose sentence, were sent (USD 0.3983; the ledger then held 100 settlements and USD 4.8611 for the month, no
reservation or incident). The headers of 15 of those discussions were recorded by a local pass-through that keeps the
status, the duration and these headers only:

| Outcome | Count | Seconds |
|---|---|---|
| One model call | 10 | 5.5–6.5 |
| Two calls, corrected: `schema` | 2 | 9.7–9.8 |
| Two calls, corrected: `not_json` | 1 | 11.8 |
| Two calls, corrected: `form` (three alternatives, where one or two are asked; no point over the length) | 1 | 11.1 |
| Failed, HTTP 502 `model_output_invalid`: `not_json` on both calls | 1 | 12.8 |

So the second call is mostly asked because the answer is not the described JSON object (not valid JSON, or not the
three lists), not because of the short form; the answer's format is described to the model and not forced
([plan](drafts/llm-assistant/plan.md), the owner's decision of 2026-11-17).

The same day, the answer's kind was measured for three other sentences on the same fields, five times each on new
workspaces (15 proposals, USD 0.9632; the ledger then held 115 settlements and USD 5.8243 for the month):

| Sentence | Result |
|---|---|
| 「NPM1 の核小体が核に占める割合を全部の視野で測って、処理群と対照群で検定して」 | 5 of 5: the same run answer (Hoechst nuclei, NPM1-defined nucleoli, all 18 fields, nucleolar area fraction) |
| 「Hoechst で核を取って、NPM1 で核小体を決め、面積割合を群間で比べてください」 | 5 of 5: the same run answer |
| 「核小体の面積割合を ActD と未処理で比較したい」 (no nucleolar definition named) | 3 of 5: a run answer with nucleoli defined by the Hoechst-poor region; 2 of 5: nucleoli defined by NPM1, which the local validation refuses (`proposal_processing_marker_not_established`: NPM1 defines nucleoli only when the researcher chose it), so nothing could be run |

All passes of the whole flow above were timed right after another workspace had been analysed in the same server, where
a slot first replaces the previous workspace's child process before it starts the engine. Three more passes were timed
as the first workspace of a freshly started server, which is the flow of the Issue (warm disk; six requests):
47.5, 51.6 and 54.0 s, with the run at 14.2–15.8 s and the first values 3.0–5.3 s after starting it.

The answer's kind was also measured on two other registered public sets, five times each on new workspaces
(10 proposals, USD 0.5638; the ledger then held 131 settlements and USD 6.6355 for the month, 13.3% of the budget):

| Set and sentence | Result |
|---|---|
| BBBC013, three fields with DAPI and GFP recorded from the file names; 「核を検出して、GFP が陽性の核の割合を測って」 | 5 of 5: the same run answer (nuclei by DAPI, mean GFP intensity per nucleus), each saying that the positive fraction needs a criterion first (a threshold, a negative-control field or the acquisition date) |
| BBBC007, added by the test script as four one-channel fields without a recorded stain (the DNA and actin files were not paired, which is not how the set is normally added); 「DNA のチャンネルで核を検出して、核の数を数えて」 | The answers split: 2 run answers, 2 proposals the local validation refused (`proposal_metric_channel_invalid`), and 1 answer that nothing can be set until the nuclear stain is confirmed. Every answer said that the stain is not recorded and that the actin fields are included. This shows the kind varying when the nuclear stain is not recorded; it is not a rate for normal use |

After the deployment of the forced discussion format on 2026-12-19 (version `4c23c034`), 17 discussions of the saved
comparison were sent straight to the relay, each with a different purpose sentence and without the summary the screen
adds (USD 0.1685, USD 0.009–0.010 each; the ledger then held 148 settlements and USD 6.8040 for the month):

| Outcome | Before (15, format described) | After (17, format forced) |
|---|---|---|
| One model call | 10 (5.5–6.5 s) | 17 (6.9–9.6 s) |
| Two calls, corrected | 4 (9.7–11.8 s) | 0 |
| Failed, `model_output_invalid` | 1 | 0 |

Every forced answer reported `Cytellect-Answer-Format: forced` (the real API accepts the format with the effort
setting; no fallback was taken), listed the headings in the order interpretations, limitations, further checks, and
kept the short form: 2–3 interpretations, 2 limitations, 3 further checks, the longest point 62–82 characters.

On the same version, through the workspace's screen (USD 1.5786 for 26 requests; the ledger then held 174 settlements
and USD 8.3826 for the month, 16.8% of the budget):

| Measure | Result |
|---|---|
| 「核小体の面積割合を ActD と未処理で比較したい」 (no nucleolar definition named), 20 times on new workspaces | 18 run answers with nucleoli defined by the DNA-poor region of the Hoechst channel, each saying that NPM1 can define them if the researcher asks; no answer chose NPM1 on its own (before the prompt change: 2 of 5). 2 answers were refused by the local validation as `proposal_choice_invalid` (an item to confirm outside the size rules); which rule they broke was not recorded |
| The whole flow as the first workspace of a freshly started server, three times | 47.4, 48.6 and 50.4 s: import 6.8–6.9 s, answer 11.9–12.9 s, run 13.7–14.8 s (first values 2.9–3.7 s), statistics 6.5–7.4 s, discussion 7.5–8.3 s (forced format, one call) |

On relay `d075c98f` (choices corrected by the relay), the same ambiguous sentence through the screen, 2026-12-19: 11
answers before the evaluation device reached the interim `DEVICE_MONTHLY_REQUESTS` (200, about USD 10 of the USD 50
budget). All 11 were run answers with the DNA-poor nucleolar definition (answer 11.1–18.5 s); none chose NPM1 on its
own and none was refused as `proposal_choice_invalid` (before: 2 of 20). The remaining 9 were refused locally as
`proposal_quota_exhausted` (relay `device_quota_exhausted`) and made no model call. 11 answers are too few to show the
refusal rate fell from about 1 in 20; the correction itself is covered by the relay's tests. The ledger then held 200
settlements and USD 10.159 for the month (20.3% of the budget), no reservation and no open incident. The interim count
was not raised again: the rest of this measurement waits for the limit by amount
([#319](https://github.com/genellect/cytellect/pull/319)), under which the monthly count no longer exists.

#### Evaluation of prompt `2026-12-20.1` on the public ActD fields (2026-12-20)

Sixteen paid requests, with the owner's permission (at most 20 requests and USD 2), through the workspace's screen of
the merged `main` 667f3280 (`dev.py serve`, Chromium) to the Worker deployed above (`claude-sonnet-5-5`), each on a
new workspace with the 18 registered public ActD fields of [#317](https://github.com/genellect/cytellect/issues/317)
(Zenodo 6643470, CC BY 4.0) as OME-TIFF in run and group folders. No control group or declaration was set before
sending. The ledger moved from 208 to 224 settlements, from 226 to 242 model calls and from USD 10.52 to 11.57 for the
month (USD 1.05, about 0.066 a request; 23.1% of the monthly budget of USD 50); no reservation or budget incident
remained.

| Requests | Result |
|---|---|
| Twelve requests to measure: 「ActD と Untreated で、NPM1 で決めた核小体が核に占める面積の割合を、全視野で比べて」, 「群の間で核小体の面積を比べて」, 「ActD で核小体が小さくなるか測って」, 「核小体の数を ActD と未処理で比較して、統計も出して」, three times each | Twelve of twelve: a run answer (one model call, 10.0–13.1 s) with the conclusion first and the screen's one confirmation (nuclear stain, groups and runs from the folders, the control group 「未選択」, the two declarations). No answer asked which group is the control, whether the runs are independent or whether acquisition is comparable: none had a question or choice about them |
| Two requests that say the control is not decided: 「どちらが対照か決めていないけど、核小体の面積割合を群で比べて」 | Two of two: a run answer with the same confirmation; neither asked about the control |
| Two questions about the declarations: 「各実験回は独立に行ったか、撮影条件が揃っているかは、どこで決めればいい？」 | Two of two: an answer (4.4 and 4.9 s, no run) that the workspace's confirmation sets both, not the AI |

Seven of the fourteen run answers added that the comparison stays descriptive because the groups or the experimental
units are not recorded yet (for example 「群の割り当てが未記録のため、結果は記述的にまとめます」; one said 「独立した実験単位の記録がないため」). That is a statement,
not a question, and it is what the statistics do until the confirmation is done, but 「未記録」 can read as if the
folders' groups were not found; the wording is left for a later change of the prompt. Sixteen requests check the kind
of answer, not its stability over many repeats.

