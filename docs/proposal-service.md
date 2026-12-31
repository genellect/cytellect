# Analysis proposal service

Source for the optional LLM proposal described in [workspace redesign](workspace-redesign.md#analysis-proposal-service-llm). It is **disabled by default** and CI does not deploy the production service.
The staging environment of the Web service has a copy of its own, with every AI and GPU limit at 0, which [`cloud-staging.yml`](../.github/workflows/cloud-staging.yml) places once the owner enables it.

Use the [disabled deployment runbook](proposal-deployment.md) for pinned tooling,
remote D1 migrations, no-paid-call acceptance and rollback conditions.

```text
Browser → local API POST /v1/workspaces/{id}/proposal-drafts   {"goal": "…"} (optional)
            local API derives ProposalContext from the workspace
          → proposal service POST /v1/proposals   (Cloudflare Worker + D1)
            → Anthropic Messages API (redesigned prompt versions; proposals: the JSON Schema is described in the prompt, not forced; discussions: forced with structured outputs since 2026-12-19)
              or OpenAI Responses API (installed clients' versions; Structured Outputs, store: false)
          ← draft → local semantic validation → ValidatedProposal (requires adoption)
```

## Components

| Part | Location | Responsibility |
|---|---|---|
| Contract | `packages/analysis/src/cytellect_analysis/proposal_contracts.py` | `ProposalContext` (what leaves the PC), `ProposalDraft` (what the model may return), strict output schema. Recipes, metrics, tests and references are closed enumerations; the exploratory clustered regression is not representable. |
| Validation | `proposal_validation.py` | For prompt `2026-11-26.1` and later ([#284](https://github.com/genellect/cytellect/issues/284) W7), an answer of `intent: answer` is valid whatever the workspace lacks, as long as it has text. A question's answer has no way to apply a setting, so validation leaves out any setting it carries instead of refusing the answer: the recipe becomes `none`; metrics, figures, analyses, processing, background, gate and figure presentation are emptied; each channel it lists keeps only the stain and role the workspace records (`unused` without a recorded role), and a channel the workspace does not have is dropped. Its text, `choices` and `assignments` are kept and checked as for any answer, and the text check reads the answer as the model wrote it. `run` needs a `scope` and an analysis; `choices` are at most 4 items of a question (≤200 characters) and 2–6 distinct one-line options (≤80); `assignments` name the context's field identifiers once each, with run and group names valid as design labels (1–24 characters, no `·`, no surrounding spaces or control characters) and at most as many groups as the design has (two without one). Otherwise it rejects unknown or unacquired channels, stains asserted for index-only tokens, changed stains, NCL metrics without a measured NCL channel (the channel-neutral nucleolar area fraction and count need a nucleolar definition instead), an NPM1 nucleolar marker the researcher did not name or save, corrected intensity without background, inference without independent units, paired tests without pairing, missing omnibus for ≥3 independent conditions, figures of unproposed metrics, duplicate references and any URL/code/macro text. The explanation (`rationale`, channel `reason`, `missing_information`) has no length or count limit since 2026-11-17 ([redesign §8](drafts/llm-assistant/plan.md)). Lists tokens whose suggested role still needs the researcher's confirmation. |
| Local route | `services/api/src/cytellect_api/proposals.py` | Owner-checked `POST /v1/workspaces/{id}/proposal-drafts`. Inputs are an optional goal sentence and `transmission_confirmed`, which must be `true` (428 otherwise): the UI shows what is sent and asks once, and the API refuses to send anything without it. Redirects from the service are refused so the device credential is never re-sent elsewhere; channel tokens, recorded stains, field and condition counts and the unit/pairing/region/table/background flags are derived from the workspace. Returns the validated draft and the token → channel mapping; 409 without images; 503 `proposal_service_disabled` unless configured; reuses an identical validated draft (durable, private, per workspace) without another call; returns rejection codes only. |
| Service | `services/proposal-worker/` | E-mail login → user-bound device token ([cloud access](#cloud-access-e-mail-login-approval-and-gpu-gateway)), invitation tokens during migration, an hourly request limit per device, monthly cost limits (per user, per invitation device, and the monthly budget) reserved before every call, one repair call at most, `store: false`, no logging of bodies. The same Worker relays GPU inference to Modal. |
| Result discussion | `discussion_contracts.py`, `discussion_context.py`, `discussion_validation.py`, `services/api/src/cytellect_api/discussions.py` | Protocol `result-discussion/1.2.0`, prompt `2026-12-18.1` (installed clients keep theirs: protocol 1.1.0 with prompt `2026-11-16.1`, protocol 1.0.0 with `2026-11-12.2`) ([requirements AC-01–AC-09](drafts/results-and-demo-story/requirements.md#c-考察ac), L07, L08). Prompt `2026-12-18.1` asks for the public demo's short form (owner decision, 2026-12-18): 1–3 interpretations, 1–2 limitations or alternative explanations, 1–3 further checks, one sentence of about 60 characters each; what a point may contain is unchanged. Protocol 1.2.0 sends the same context as 1.1.0, and the local API sends it only with that prompt (`discussion_protocol`; an operator who pins `2026-11-16.1` sends 1.1.0). The service accepts context 1.2.0 only with prompt `2026-12-18.1` (400 `request_invalid` before admission otherwise), checks the counts and a length of at most 120 characters per point, and asks once for a correction through the repair call; a correction that is still off, unusable or not received leaves the draft received, which is returned as it is. Owner-checked `POST /v1/jobs/{job}/discussion` on one saved two-group comparison with estimates, and `GET` of the stored discussion. Sends the context the discussion needs, as the workspace shows it: the summary's heading and points (`summary`, sent by the page), the metric with its name and definition, the region and its name, stain and channel label, the researcher's group and run names, values, intervals, n with its breakdown (`counts`), the recorded method (`method`), test, p value, warning codes, and the researcher's purpose (by default the goal last written to the AI in the workspace), cells and stain names. Images, file names and paths are not sent. `transmission_confirmed` is required (428). The draft is shown as written once it has the three headings; its numbers, wording, references, length and number of points are not checked by the local API and no note is added (2026-11-17, [redesign §8](drafts/llm-assistant/plan.md)). It is stored with the result job, model and prompt version. Same service, credential, reuse, explicit retry and failure codes as proposals. The service route `POST /v1/discussions` (`services/proposal-worker/src/discussion.ts`) uses the same device token, per-device and per-user quotas, budget reservation, one repair call at most and `store: false`; its schema is generated into `contract.json` (strict output for OpenAI; for Claude, forced with structured outputs, `output_config.format`, since 2026-12-19 by the owner's decision, for every prompt version and for the correction call, where it was described in the prompt before; the headings are sent in the order the researcher reads them, interpretations first; when Anthropic rejects the forced request with HTTP 400, the format is described as before for the rest of that request; the answer is still parsed and checked as before). The public demo never calls it: it shows mock discussions marked as examples (AC-08). Production calls the model since 2026-11-16 (AC-09), when the owner permitted deploying and enabling it; since 2026-11-17 the 2026-11-16.1 prompt is answered by Claude Sonnet 5.5 ([deployment record](proposal-deployment.md#production-deployment-record)), and `2026-12-18.1` goes to Claude too when it is configured (`CLAUDE_PROMPT_VERSIONS`). The Worker that accepts `2026-12-18.1` must be deployed before a client that sends it is distributed ([order of releases](proposal-deployment.md#order-of-worker-and-client-releases)). |
| Shared schema | `services/proposal-worker/src/contract.json` | Generated by `uv run python scripts/proposal_schema.py`; CI fails when stale. |

The researcher is never asked to fill in this context. The local API builds the `ProposalContext` (1.3.0 for prompts `2026-12-22.1`, `2026-12-20.1`, `2026-12-18.1` and `2026-11-26.1`, 1.2.0 for any earlier prompt an operator pins; [LLM assistance redesign](drafts/llm-assistant/plan.md)) sent to the service from the workspace: goal (≤2,000 characters), channel tokens with their labels and recorded stains (roles only where a recipe records them), every field's name and records (condition, experimental unit, pair, acquisition date; up to 200 fields), from 1.3.0 each field's opaque identifier (`f1`, `f2`…; the response's `fields` maps them to the workspace's fields), the names its files were added with (at most four, from the selection row's `intake.names`, as paths that start at the chosen folder's own name; a name that looks absolute, or that starts at a users' folder (`Users/…`, `home/…`), is reduced to its file name) and its run and group, and the experiment design's layout and run and group names, field count, condition count and whether units, pairing, supplied regions, a measured table and an established background exist. Locations on the PC (the path above the chosen folder), measurements and masks are not part of the contract (extra fields are rejected). With each request it also sends up to six display-scaled PNG previews (`previews`, ≤512 px, one per channel) of the selected or first native field, unless the researcher turned previews off in the account settings (`include_previews`). A label suggests a stain only; a stain is established by the recorded stain. Prompt `2026-11-16.1` keeps the latest rules and schema and adds how to read these records and previews; prompt `2026-11-19.1` (the local API's default since 2026-11-19) adds `figure_presentation`, the main figure's composition and the legend facts the workspace does not record (cell line, treatment, stains), with its own schema (`figure_draft_schema`); the workspace offers them for adoption and never takes a number from them ([publication figures](drafts/publication-figures/plan.md) FM). The service must be deployed with `2026-11-19.1` before a release that sends it; the service sends it to Claude when Claude is configured (`CLAUDE_PROMPT_VERSIONS`) and to the OpenAI model otherwise. Prompt `2026-11-26.1` (the local API's default from #284 W7) adds the kind of request with its own schema (`intent_draft_schema`): `intent` (`answer` for a question, a request to wait, or a request to split fields into runs or groups, answered from the context with what needs confirming; `settings` for a change of analysis conditions; `run` only when the researcher asks to measure or run now), `answer`, `scope` (`selected`, `all`), `choices` (question and options, each option written as the researcher's next message) and `assignments` (field identifier, run, group). For the text the researcher reads (`answer`, `rationale`, each missing item, and the questions and options of `choices`) the prompt asks the model for the workspace's words: a channel by its recorded stain, otherwise by its label (as the screen names it), a field, a run and a group by their names, 視野, 実験回 and 群, and a recipe, a measurement or a test described in words, with tokens, identifiers, context key names and the schema's values kept to the JSON fields that require them. It also asks that `answer` state the rule of an assignment suggestion and how many fields each group and run gets, say so when a run is a provisional name because nothing names the runs, and never contradict `assignments`. These are instructions to the model; no check enforces them, so they are confirmed by evaluation. 「まだ測定しないで」 does not decide the kind: with a question it is an `answer`, with a change of conditions it is `settings` (applying settings measures nothing), and it is never `run`. A request to split fields is an `answer` whose suggestions go in `assignments`, with no analysis drafted. A stain or a role proposed in reply to a question is written in `answer` with its reason and offered in `choices`, never in the settings fields. `intent` only chooses the actions the workspace shows; the answer never changes settings or runs anything (decision 4 of the #284 plan). Reply text is `answer`, then `rationale`, then each missing item. Prompt `2026-12-18.1` ([#317](https://github.com/genellect/cytellect/issues/317)) keeps that schema and context and asks for the conclusion first; prompt `2026-12-20.1` (the local API's default, D2 of the [fast-intuitive analysis plan](drafts/fast-intuitive-analysis/plan.md) §13.4) adds that the control group and the two declarations (the runs were done independently; acquisition and pixel conditions can be compared between the groups) are set in the screen's confirmation, so the model never asks about them, in `choices` or in the text, whether or not they are set. The context stays 1.3.0 and does not say whether they are set. Clients already distributed send `2026-12-18.1`, whose text is unchanged, and may still ask which group is the control. Context 1.3.0 is accepted only with the prompts written for it (`2026-12-20.1`, `2026-12-18.1` and `2026-11-26.1`; 400 `request_invalid` before admission otherwise); the Worker must be deployed before the client ([order of releases](proposal-deployment.md#order-of-worker-and-client-releases)). Installed clients' prompt versions stay on the OpenAI model, and the local API accepts any model in `PROPOSAL_MODELS` and stores the one that answered.

## Availability and settings in the workspace

The authenticated `GET /v1/ai/status` reads only local configuration and the installed account credential. It returns `state` (`available`, `sign_in_required`, `unconfigured`, or `misconfigured`) and `source` (`operator`, `account`, or `none`), never a token or service URL. It makes no service or model request and does not verify provider uptime, quotas, or prompt compatibility. Explicit operator configuration takes precedence over an installed account. The Windows account's sign-in/approval state also controls whether the screen enables sending.

The AI panel's **AI の設定** is available in Windows, Docker, and development. It repeats both transmission scopes and offers the representative-preview setting. Windows users follow sign-in. Docker operators first obtain an owner-issued invitation and redeem it once for a device token (steps 6–7 under [operator deployment](#operator-deployment-not-performed-by-these-prs)); they keep the token in a file outside the repository and use `docker-desktop.ps1 Start -ProposalConfig` ([Docker setup](docker-desktop.md#解析提案と考察の有効化)). Compose passes it as `CYTELLECT_PROPOSAL_TOKEN_FILE=/run/secrets/proposal_device_token`, not as a plaintext token environment variable. Development operators use their private environment's URL and token/token-file settings. After restart, refresh local availability. Credentials are not entered into browser settings; this does not add e-mail login to Docker.

The optional **サービスの対応を確認** action calls authenticated `POST /v1/ai/check`. It sends public protocol sentinels to the configured service without Idempotency-Key and accepts only the stop before request admission. It checks both the configured prompt versions, distinguishes incompatible requests and authentication from unavailable service, and returns only a fixed state. It sends no workspace data and never runs from a status read or page load. The same implementation is used by the distribution check. A failed explicit check disables sending until the setting is refreshed or the check succeeds; refresh clears a stale check. It does not test model output quality or guarantee later service uptime.

Discussion scope and optional purpose are shown before the single **考察を生成** action, including first use. Opening a result never generates automatically. The authenticated `GET /v1/jobs/{job}/discussion-history` returns `current` separately from the most recent earlier stored discussion of the same workspace, measure/channel, groups and stratum. Recalculation shows **前の結果の考察** and offers generation for the new result. A redrawn figure uses its source comparison. These reads work with AI disabled and make no model request.

## Protocol 1.1 and durable local reuse

The Sol integration uses protocol `1.1.0`, model `gpt-6.1-sol` and prompt
`2026-10-06.1`. Area and intensity selections identify their measurement region;
association proposals identify both axes, and figures reference the corresponding
analysis index. A proposal can include one primary and up to three additional
analyses. These remain drafts, not executable statistical confirmations. Native
NCL compartment ratios require a confirmed background; the measurement engine
still separately checks positive corrected means. Multi-condition paired designs
are rejected until an explicit supported contrast is selected. No equation changes.

A service that does not accept the client's prompt version is reported as
`proposal_service_version_mismatch`. A failed or timed-out instruction is not sent again automatically:
an older service rejecting the current request schema reports `proposal_service_request_incompatible`,
with the same service-update guidance. Known rejections before a model call (disabled or invalid local
configuration, authentication, quota admission, unsupported prompt, invalid request schema), and any
failure whose relay body says `"billed": false` (see [the ledger](#budget-notices)), are stored
as `unbilled`; a later user-initiated send after the cause is fixed does not require a paid retry.
An unknown failure, timeout, malformed answer, or mismatched answer version remains potentially billed:
the researcher may send the same instruction, read the cost notice, and explicitly choose to resend it
with `retry_failed: true`. Cancelling sends nothing. The confirmation appears once, without a second copy
in the workspace error banner. Error messages cover both proposals and discussions and do not name a
particular model provider. These behaviours implement LP-02–LP-04 of [#249](https://github.com/genellect/cytellect/issues/249).

The context uses opaque channel tokens rather than research-defined IDs, includes
anonymous independent-unit counts per condition and complete-pair counts, and
checks the whole image cohort. Unknown stain identity does not prevent generic
raw measurements; only a new detector-defining nuclear role needs confirmation.
Backgrounds and metadata come from the active saved snapshot, never any historical
revision. Mixed input modes or incomplete channel coverage require cohort correction.
The minimum unit counts are computational prerequisites, not a claim of adequate
statistical power or confirmed biological independence.

Each message the researcher sends is kept (#284 W2, migration `0013`, `assistant_messages`): its text,
the selected field, its state (`pending`, `answered`, `failed`), the answer, whether it can be applied,
the reason codes and the stage that stopped it (`context`, `service`, `validation`), and what the
researcher did with it (`effect`: `none`, `settings`, `run`). `GET /v1/workspaces/{wid}/assistant-messages`
lists them in order and `PATCH /v1/workspaces/{wid}/assistant-messages/{id}` records the effect (only for
an applicable answer). A message is made for every request that reaches the model or the cache, and for one
the workspace context refuses; none is made without the transmission confirmation, for a request already in
progress or for one that needs an explicit resend. A resend names its message (`message_id`) and reuses it.
When the model's draft is well formed and its text passes the text check but its settings are refused, the
route answers 200 with `proposal: null` and the message carries the answer (`rationale` and
`missing_information`), `applicable: false` and the reasons; a malformed draft or a refused text keeps only
the reasons and the route answers 502 as before. The workspace shows the answer, and the reason codes in two
kinds: something the researcher changes, with the place to change it, or a service-side failure, with 「再送」.
Sending never changes settings or runs anything; applying is the researcher's action (requirement L02). After a
reload the messages and answers are shown again without a model call; applying a reloaded answer resends its
message, which the cache answers without the model when the context is unchanged. A question's answer
(`intent: answer`) has no settings, and neither has an answer without an analysis (recipe `none`, no processing:
it only names a stain or a role, which the researcher records in the workspace): its message carries
`applicable: null` and offers no application.
The listing carries the text of an answer, not its items to confirm or its run and group suggestions. Each
message therefore says whether the proposal recorded for it holds any (`restorable`, read from the draft the
message points to; false without one). For such a message the workspace offers 「再送」 after a reload: for
items to confirm as the latest message, where they are offered, and for run and group suggestions
(`suggests_assignments`) from any message, since the experiment table shows them. The resend is answered from the record when the request is the same as
the one recorded; a message that continued an earlier proposal, or a workspace whose context has changed since,
is another request and calls the model, so the workspace asks before any resend.
The text of messages and answers stays in the workspace database and is never logged.

Private SQLite migration `0003` stores validated drafts and atomic request claims
under the workspace. Reuse survives restart and is invalidated by local input/design,
recipe, protocol, model, prompt, or service changes. Presentation changes alone do
not trigger a new proposal. Cached responses still require live workspace ownership
and transmission permission; deletion/expiry blocks access and retention cleanup
removes the stored proposal. Drafts never imply adoption or overwrite confirmations.

Concurrent requests return `proposal_request_in_progress` rather than incur another
call. A timed-out or interrupted request requires explicit `retry_failed: true`;
that new user action receives a new UUID. Transport resends must not invent new
UUIDs. Worker idempotency prevents duplicate charges for an already submitted UUID.
Response model/prompt provenance must exactly match the local configuration.

### Reporting generated content

The workspace links to the developer's contact form from an AI analysis proposal and from a model-generated discussion shown with a saved result. Opening the form sends no prompt, generated text, images or workspace identifiers. The user decides what to submit in the form. The product owner reviews incoming reports and takes action on confirmed inappropriate output.

## Cloud access: e-mail login, approval and GPU gateway

Status: implemented, tested locally and deployed to the production Worker (in
production at least since 2026-10-30, [deployment record](proposal-deployment.md#production-deployment-record));
the unverified paths are listed under [status and limits](#status-and-limits). It follows the draft plan
for one-click Windows access (requirements A1–A6, C1–C3, C5). The owner's
decisions below are **provisional** until the plan is approved:
mail is sent with Resend from `MAIL_FROM`; per-user monthly defaults are GPU
3,600 seconds and proposals USD 5; a device login expires after 90 days unused;
the owner can both pre-register addresses and approve requests.

An installation signs in once with an e-mail address and a 6-digit code. Only
addresses the owner allowed receive a code; any other address becomes an access
request, and the owner receives one approval link. The device token from the
login is the only credential the PC holds. The Worker alone holds the Anthropic,
OpenAI and Modal keys.

JSON bodies; addresses are trimmed and lowercased. Errors are `{"error": "…"}`.

| Route | Result |
|---|---|
| `POST /v1/auth/code {email}` | `{"state":"code_sent","retry_after_seconds":60}` for an allowed address (code valid 10 minutes, stored only as a keyed hash); `{"state":"pending_approval","request_token":"…"}` otherwise (request recorded, no code sent; the token is random, stored only as a hash, valid 14 days and good only for the next route); `{"state":"revoked"}`. 429 `rate_limited` with `retry_after_seconds` (see [limits](#login-limits)). 503 `mail_unavailable` without a mail sender; 502 `mail_failed` if sending fails |
| `POST /v1/auth/verify {email, code, device_name?}` | `{"device_token","email","expires_at"}`. 400 `code_invalid` with `attempts_left`, `code_expired` (also when no code is active) or `too_many_attempts` (the 5th wrong code voids it). 429 `rate_limited` while the address is locked. `device_name` is accepted but not stored |
| `GET /v1/auth/status` (Bearer) | `{"state":"allowed","email","limits":{"gpu_seconds_month","proposal_usd_month"},"usage":{"gpu_seconds","proposal_usd"},"resets_at"}`. 401 `auth_required` (missing, unknown, expired or logged-out token); 403 `revoked` |
| `POST /v1/auth/request {request_token}` | `{"state":"pending_approval"\|"allowed"\|"revoked"\|"none"}` for the request the token was issued for, so the PC can show that it was approved without a login. `none` for a request that was declined while the person has a lab or a Web request (the PC app then lets them ask again), and for unknown, malformed or expired tokens. The address never appears in a URL, and no other address's state can be read. Rate-limited per IP (/64) |
| `POST /v1/auth/logout` (Bearer) | 204; the token is deleted |
| `GET /v1/cellpose/health`, `POST /v1/cellpose/` and `POST /v1/cellpose/v1/cellpose` | GPU gateway: the Modal server's routes (`GET /health`, `POST /`, `POST /v1/cellpose`) under the `/v1/cellpose` prefix, so the PC can use `<base>/v1/cellpose` as its Cellpose service URL unchanged |
| `POST /v1/proposals` | Unchanged request and response; also accepts login tokens (below) |

The gateway requires an allowed user's device token and remaining GPU time, then
forwards to the `MODAL_URL` secret with `Authorization: Bearer <MODAL_PROXY_TOKEN>`.
Request and response bodies are streamed unchanged; only `Content-Type`, `Accept`
and `Content-Length` go upstream, and only `Content-Type`, `Content-Length` and
`Retry-After` come back. Upstream statuses, including 503 while the GPU starts,
are returned unchanged for the client to retry. Elapsed wall time from forwarding
to the upstream response (rounded up to whole seconds, health checks included)
is added to the user's monthly GPU usage. The Modal server runs one container
that serves one request at a time, so this time also includes waiting behind
other users' requests and the container's start-up.

Every GPU request, an inference (`POST`) or a health check (`GET /v1/cellpose/health`),
is admitted in one D1 statement and takes the user's single slot, so each user has
at most one GPU request in flight. A request while the user's slot is taken is
answered at once, without the upstream, with `Retry-After: 5`, which the client
retries like a starting GPU:

| The user's request in flight | Answer to another request of the same user |
|---|---|
| An inference | 503 `{"error":"gpu_busy","retry_after_seconds":5}` |
| A health check | 503 `{"error":"gpu_starting","retry_after_seconds":5}` |

Admission needs user time left, and room for one inference (300 seconds) after the
global total and the holds of every other request in flight; otherwise both kinds
get the same 429 with `scope` and `resets_at`. An admitted inference then holds
300 seconds, a health check 30 seconds (its 25-second deadline plus rounding; its
counted time is capped at 30 seconds). So an inference needs at least 300 seconds
of the global cap left; a personal limit is exceeded by at most the one request
that started before it was reached; and the global cap only by an inference that
runs longer than 300 seconds. A health check waits at most 25 seconds; during a
longer cold start it returns 503 `{"error":"gpu_starting","retry_after_seconds":5}`
and the client asks again. Its slot is released when it ends, or expires after
60 seconds.

When a request ends (an inference with an answer, or any health check), its elapsed
time is added and its slot released in one D1 transaction. If that transaction fails, both are kept as they
were: the slot stays and counts as a hold until it expires (35 minutes after the start
for an inference, 60 seconds for a health check), and the Worker logs only the fixed text `gpu_usage_record_failed`. The
answer is still returned.

The Worker runs with the `enable_request_signal` compatibility flag, so a client
that disconnects aborts the upstream call at once. The Modal server still finishes
an inference it has accepted, so a disconnected inference is counted as 300 seconds
(or its elapsed time, if longer), and its slot stays until 300 seconds after the
start (or the disconnect, if later): meanwhile that user's next inference gets
`gpu_busy`. Sending long inferences and disconnecting therefore cannot use the GPU
for less than it is charged, unless one inference runs beyond 300 seconds after
its client left. The Worker does not wait for the upstream answer after a
disconnect (`waitUntil` allows only 30 seconds); it uses `waitUntil` only to finish
this accounting step. A health check that ends by a disconnect
counts its elapsed time. Only a Worker stopped without the signal (for example a
runtime restart) leaves a slot behind; it stops blocking after 35 minutes, and that
request's GPU time is not counted.

Errors: 401 `auth_required`, 403 `revoked`, 429
`{"error":"quota_exceeded","resets_at","scope":"user"|"global"}`, 503 `gpu_busy` or `gpu_starting`,
411/413 for a missing or excessive `Content-Length`, 502
`gpu_upstream_unreachable`/`gpu_upstream_invalid` (a redirect is never followed),
503 `gpu_service_disabled` unless the secrets and a positive `GPU_MONTHLY_SECONDS`
are set. Invitation tokens are not accepted by the gateway.

For proposals, a login token is checked first: 401 `{"code":"unauthorized"}` when
expired, 403 `{"code":"revoked"}` when revoked. The worst-case reservation must fit
both the monthly budget and the user's monthly limit (settled cost plus the user's
outstanding reservations); otherwise 429 `{"code":"quota_exceeded","resets_at"}`.
Settlement adds the accounted cost to the user's usage in the same transaction.
Invitation tokens keep working while `LEGACY_INVITATIONS` is not `"false"`;
they are bound to no user and have a monthly allowance per device instead
(see [usage limits](#usage-limits)).

<a id="usage-limits"></a>**Usage limits for proposals and discussions.** What a
researcher can use in a month is set in US dollars, not in requests
([cost controls](drafts/cost-controls/plan.md)). Every limit is checked before any
model call; a refused request calls no model and is not added to any monthly amount.

| Limit | Applies to | Value | Refusal |
|---|---|---|---|
| Hourly requests (`DEVICE_HOURLY_REQUESTS`) | Every device token | 60 per device and hour by default; a malformed value refuses every request | 429 `{"code":"rate_limited","retry_after_seconds"}` |
| User's monthly cost (`USER_PROPOSAL_USD_MONTH`, or the user's own limit on `/admin`) | Login tokens, summed over the user's devices | 5 USD by default | 429 `{"code":"quota_exceeded","resets_at"}` |
| Device's monthly cost (`DEVICE_PROPOSAL_USD_MONTH`) | Invitation tokens only, each device on its own | 5 USD by default; a malformed value is 0, so that device's requests are refused | 429 `{"code":"quota_exceeded","resets_at"}` |
| Lab's hourly requests (`LAB_HOURLY_REQUESTS`) | The Web service's API, for each lab | A malformed value refuses every request of a lab | 429 `{"code":"rate_limited","retry_after_seconds"}` |
| Lab's monthly cost (`LAB_PROPOSAL_USD_MONTH`, or the lab's own limit on `/admin`) | The Web service's API, for each lab | The users' default when empty; a malformed value is 0 | 429 `{"code":"quota_exceeded","resets_at"}` |
| Monthly budget (`MONTHLY_BUDGET_USD`) | Everyone | Required; the service is disabled without it | 429 `{"code":"monthly_budget_exhausted","resets_at"}` |
| Budget incident (usage beyond the reserved worst case) | Everyone | Until the operator resolves it | 503 `{"code":"budget_reconciliation_required","billed":false}` |

The hourly limit stops runaway or abusive clients; normal use stays far below it, so
a researcher reaches a cost limit first. It is a fixed window per device that starts
at its first request, kept in the `rate_limits` table. It counts only well-formed
requests, after the `Idempotency-Key` check and before the request ID is recorded:
the release checks (no `Idempotency-Key`, or an empty body) are never counted, and a
refused request adds no request record. Failed model calls count, because the limit
guards against runaway clients rather than cost.

A device's monthly cost is its settled cost in `settlements` plus its outstanding
reservations, checked together with the budget in the same single statement as a
user's. A login token is never limited per device: only its user's limit applies.
`resets_at` is the first instant of the next UTC month.

<a id="lab-requests"></a>**Requests of the Web service's API** (in preparation). That API asks for all labs
with one key, which is no device token. When the SHA-256 of the presented key is in
`HOSTED_API_TOKEN_SHA256`, the service reads the lab's number from the header
`X-Cytellect-Lab`: without the number of a lab in use, the answer is 403
`{"code":"lab_unknown"}`. The hourly limit and the request IDs are then kept under
`lab:<number>`, and the reservation has to fit the monthly budget and the lab's limit in one
statement. Only the lab's number is written to the ledger: the service does not know which
person asked. From any other key the header changes nothing. The API takes the number from
the owner of the analysis, never from what a browser sends, and a PC sends no such header.
Emptying `HOSTED_API_TOKEN_SHA256` stops the API's requests and nothing else.

The local API (`proposals.py`, shared by proposals and discussions) tells these
refusals apart for the researcher ([cost controls §6.4](drafts/cost-controls/plan.md)):
429 `quota_exceeded` becomes `proposal_allowance_exhausted`, `monthly_budget_exhausted`
becomes `proposal_service_budget_exhausted` and `rate_limited` becomes
`proposal_rate_limited`. The error detail is then `{"code", "resets_at"}` or
`{"code", "retry_after_seconds"}`; a `resets_at` that is not a short ISO-8601 time, or
a wait that is not an integer from 0 to 86,400 seconds, is left out. Any other 429
(an older service, or a body it cannot read) keeps `proposal_quota_exhausted`, and the
503 incident is `proposal_budget_reconciliation_required`. No 429 is billed, so sending
again needs no paid-retry confirmation. The 503 incident needs none either when the relay
says `"billed": false`, as this version does for every refusal before a model call; from an
older relay without the field it keeps the paid-retry confirmation. The AI panel shows the reason with the
date or minutes, and a signed-in researcher sees one line once the month's AI use
reaches 80% of their limit (from the account view; no extra request).

<a id="budget-notices"></a>**Budget notices.** When `OWNER_EMAIL` and the mail
sender (`RESEND_API_KEY`, `MAIL_FROM`) are set, the owner gets an e-mail when settled
plus held spending first reaches 50% and 80% of `MONTHLY_BUDGET_USD`, when a request
is first refused by the budget (100%), and when a budget incident stops every
request. Each share is sent at most once per month, and each incident at most once,
keyed by its settlement (`budget_notices`, threshold `incident:<settlement id>`; when
several are open, the oldest unresolved one first; the id never appears in the mail
or in `dev.py costs`). A reservation refused while an incident opened after the
request's own check is answered as the incident (503), not as the budget (429). The
row is claimed before sending and marked sent afterwards, so concurrent requests
cannot send it twice, and a failed send keeps its claim, so it is tried again on a
later occasion 10 minutes after the attempt at the earliest. Mail is sent
after the response; a failure or a missing mail configuration never fails or delays a
request. The mail states only the month, the spent and held amounts, the budget and
what happens next: no research content, device hashes or users' addresses. Notices
are optional: without the mail settings, `/admin` says that they are not configured.

Months are UTC calendar months. Revocation takes effect on the next request of
every device that logged in with that address; re-allowing a user requires a new
login. Invitation tokens are bound to no user, so revocation cannot reach them:
while `LEGACY_INVITATIONS` is on, a person who also holds one can still request
proposals with it. Set `LEGACY_INVITATIONS="false"` for a hard stop (or set
`revoked_at` on that device record). The owner's address is always allowed and
cannot be revoked.

<a id="login-limits"></a>**Login limits.** Counters are keyed hashes of the
address or the client IP; an IPv6 client counts by its /64 prefix. Each counter is a fixed
window that starts at its first hit and resets when it ends; it is not a sliding
window.

| Limit | Value |
|---|---|
| Code requests (`/v1/auth/code`) | 20 per hour per IP; 6 per hour per address; 60 s between codes. A request during those 60 s gets `retry_after_seconds`: it counts against the IP but not against the address |
| Device codes sent | 10 per day per address, whatever the requesting IP |
| Admin codes sent to the owner (only while Cloudflare Access is not configured) | 5 per hour and 10 per day; 10 admin code requests per hour per IP, counting requests during the owner's 60-second resend interval (those get `retry_after_seconds` and send nothing) |
| Code checks | 30 per hour per IP (admin: 20); at most 5 candidates are compared against one code. Each check claims its attempt before the comparison, so requests that arrive together cannot exceed the 5; the fifth wrong guess voids the code |
| Invitation redemption (`/v1/devices`, while `LEGACY_INVITATIONS` is on) | 10 per hour per IP. The counters are keyed hashes like the login's: with `ADMIN_SIGNING_KEY` when the e-mail login is configured, otherwise with `ADMIN_TOKEN`, so an installation that only uses invitations (steps 1–7 below) keeps working. They live in the `rate_limits` table of migration `0004` (step 2 applies every migration). Without the database or either key the route answers 503 `auth_unavailable` |
| Wrong codes per address | 20 within a day lock that address for 24 hours (device, admin and Web codes separately). The lock also voids the current code and stops new codes |
| Access requests | 240 request-state checks per hour per IP; 20 owner notices per day in total |

The [Web sign-in](proposal-deployment.md#web-sign-in), which is in preparation and offered to
nobody yet, counts its code requests, codes sent, code checks and owner notices together
with the device login's, so using both gives nobody more of them. Its codes, the 60 seconds
between them and the attempts are its own. It answers with the same three states as
`/v1/auth/code` below, for the membership of a lab, and with `lab_required` for someone who has not
asked for access yet.

`/v1/auth/code` answers with the address's state (`code_sent`, `pending_approval`
or `revoked`), because the PC shows the matching screen. This is an accepted risk:
anyone can learn whether an address is allowed, waiting or revoked, at most 20
addresses per hour per IP (/64) and 6 requests per hour per address
([data protection](security.md#analysis-proposal-service)).

Rotating IP addresses therefore adds neither codes nor guesses for one address: an
attacker gets at most 20 wrong guesses per address and kind of code per day (a one-in-50,000 chance). The limits can be used against a person, without any code: anyone can lock an
address for a day by guessing wrong, or use up its daily codes (10 requests for
the owner's admin login without Cloudflare Access, or for a researcher's address) so that no code reaches it until
that window ends, up to about a day. Rotating `ADMIN_SIGNING_KEY` ends every lock and
counter at once, and also voids pending codes and approval links.

**Owner operations.** When `ADMIN_ORIGIN` is set, `/admin` and `/v1/admin/*` answer
only on that origin (404 elsewhere, 503 `admin_origin_invalid` if it is malformed), and
approval e-mails link there. When `ACCESS_TEAM_DOMAIN` and `ACCESS_AUD` are set
(production), the owner signs in with Google through Cloudflare Access, and the Worker
itself verifies the `Cf-Access-Jwt-Assertion` token on every admin path, the approval
link and the legacy invitation route included: signature, issuer, audience, expiry and
the owner's address. Without a valid token those paths are refused, however the request
reached the Worker; the e-mail code login for `/admin` is then off and
`/v1/admin/session/*` answers 404. A half-set or malformed Access configuration, or
Access without `ADMIN_ORIGIN`, answers 503 `access_config_invalid` there
([deployment](proposal-deployment.md#owner-sign-in-through-cloudflare-access)).
While Access is not configured, the owner opens `/admin`, enters `OWNER_EMAIL` and the
code sent there (a 12-hour session cookie; codes for other addresses are never sent).
The page opens on **承認待ち**: who asked for the cloud features of the PC edition or for the
Web app (in preparation), the earliest first, each with the button **承認** and nothing to
type. **断る** declines that one request, which the link in its e-mail then cannot approve either. Anyone
can ask with any address, so whatever else the person has stays: their use of the PC edition, their lab, their other request. Only someone with
nothing else is refused for good, and **断った申請** lists them with **元に戻す**. The other views are **研究室** ([labs](#labs)); **PC 版**, with everyone who may use
the cloud features there or once did (monthly usage, limits with blank = default,
**利用を停止**, **利用を再開**, and a field that adds an address that never asked); and **費用**:
the month's proposal cost against the budget (settled, held and the percentage), settled
requests and model calls, cost per model, cost per invitation device (only the first 8
characters of the token hash and its registration time), and whether budget notices can be
sent. `POST /v1/admin/users {"email","action"}` makes one change: `allow`; `decline` with
`"request":"pc"` or `"web"` (409 `request_not_found` when it was answered already); `revoke`, which
stops a person everywhere; `limits` (`gpu_seconds_month`, `proposal_usd_month`); or `restore`, which
undoes a revocation. Access that had been approved is back and the person is told; a declined
request waits again. When nothing was revoked the answer is 409 `not_revoked`.
A request e-mails the owner a link to `GET /v1/admin/approve?t=…`: a signed (HMAC with
`ADMIN_SIGNING_KEY`), single-use token valid for 7 days. Opening the link only shows whom it
is about and the button **承認**, so mail scanners that follow links cannot approve. The button
approves what the page showed: when the request or the labs changed meanwhile, the page asks once
more. The links for the PC edition and for the Web app are signed apart, and neither opens the
other. Approval e-mails the requester. At most 20 request notices per day reach the owner; further requests
remain listed on the page.

<a id="labs"></a>**Labs of the Web app** (in preparation). Being in a lab is what lets a person use
the [Web sign-in](proposal-deployment.md#web-sign-in); it gives no access to the cloud features of
the PC edition. Whoever asks for the Web app writes the name of their lab, so that the owner only
has to press **承認**: it makes a lab of that name with the person as its representative (role
`owner`). When a lab in use has the name already (letter width, case and spaces aside), the page
and the link say so and offer **この研究室に加える**, which opens that lab's images and results to
the person, and **別の研究室として登録**. When several have it, there is a button for each, with its
representative. The page uses these routes, behind the same checks as
`/v1/admin/users`:

- `GET /v1/admin/labs` returns `{"month","labs":[{"id","name","state","created_at","limit_usd","usage_usd","requests","members":[{"email","role","joined_at"}]}],"waiting":[{"email","lab","same_labs","requested_at"}]}`.
  `limit_usd` is null while the default applies, and `usage_usd` is the month's settled cost plus
  holds. `waiting` lists who asked for the Web app and is in no lab, except revoked people, with the
  name they gave and the IDs of the labs in use that have it.
- `POST /v1/admin/labs {"action",…}` makes one change and returns `{"lab":"<id>"}`:

| `action` | Fields | Effect |
|---|---|---|
| `create` | `name`, `email`, optionally `same` | A new lab with this person as its representative. Everything is written or nothing. `same` are the IDs that `same_labs` gave: when the labs of that name are others by now, nothing is done |
| `add_member` | `lab`, `email` | Adds the person as a member; the first person in an empty lab is its representative. Someone who left this lab gets the same membership back |
| `remove_member` | `lab`, `email` | Takes the person out and ends their browser sessions. If they ask for the Web app again, that is a new request, of which the owner is told |
| `representative` | `lab`, `email` | Makes this member the lab's only representative; the earlier one becomes a member |
| `rename` | `lab`, `name` | Changes the lab's name |
| `limits` | `lab`, `limit_usd` | The lab's own monthly USD limit; null or `""` returns to the default |
| `close`, `reopen` | `lab` | Nobody can sign in to a closed lab: its members are told that they cannot use it. Nothing is deleted |

`create` and `add_member` also accept an address that never asked. They tell the person by e-mail,
with the address in `WEB_APP_ORIGIN`, and add `"notified"` to the answer: when no mail could be sent
the change stands, `notified` is false and the page says so. Stopping a person's access is never
refused; the page then says when a lab in use has no representative who can sign in.

| Status | `error` |
|---|---|
| 400 | `name_invalid` (allowed are 1 to 80 characters on one line, one of them a letter or a digit, without `://`, `www.` or control and format characters; in mails, a sign after each dot keeps programs from making a link of the name), `email_invalid`, `limits_invalid`, `action_invalid` |
| 404 | `lab_not_found`, `member_not_found` |
| 409 | `already_in_lab` (a person is in one lab at a time, a closed one included), `last_owner` (nobody is taken out of a lab in use when that leaves it no representative whose access is not revoked), `lab_closed` (`add_member`), `user_revoked`, `name_taken` (`create` with `same`) |

**Stored data.** Migration `0004_cloud_access.sql` adds `users` (address, state,
optional limits, request/notice/approval/revocation times), `login_codes` (keyed
hash, expiry, attempts), `user_devices` and `admin_sessions` (token hashes and
times; admin sessions only from the e-mail code login), `approval_links` (hash, expiry, use time), `request_tokens` (hash, address, expiry), `rate_limits` (keyed hashes of
addresses and IPs with counters and lock times), `gpu_slots` (address, kind,
held seconds, start and expiry time of a GPU request in flight) and `user_usage` (GPU seconds and proposal cost
per user and month). Migration `0006_web_access.sql` gives each user a random number and adds
what the Web sign-in needs, empty until the owner makes a lab or the sign-in is offered: the times of a person's request for it and of the notice to the owner,
`labs` (name, state, monthly proposal limit, times), `lab_members` (user, role, times of
joining and leaving), `web_login_codes` (like `login_codes`), `web_sessions` (hash, user,
times) and `lab_ai_usage` (proposal cost and requests per lab and month), with the lab's number
in the ledger. Migration `0007_web_request_lab.sql` adds the lab's name that the person wrote in
their request, and `0008_identities.sql` the number of the Google account with which a person signs in. Since `0008` nobody can ask
for the Web app any more: `/admin` still shows and answers requests, but no way in makes one. Images, goals, prompts, outputs, device names and request
bodies are not stored or logged.

## Operator deployment (not performed by these PRs)

Requires the operator's Cloudflare account and a model-provider account (Anthropic, and OpenAI while installed clients use it). No paid contract is implied by this source.

1. `cd services/proposal-worker && cp wrangler.toml.example wrangler.toml`.
2. `wrangler d1 create cytellect-proposal`; put its ID in `wrangler.toml`; `wrangler d1 migrations apply cytellect-proposal --remote`.
3. `wrangler secret put OPENAI_API_KEY`, `wrangler secret put ANTHROPIC_API_KEY` (for redesigned prompt versions) and `wrangler secret put ADMIN_TOKEN` (random, ≥20 URL-safe characters).
4. Keep `OPENAI_MODEL=gpt-6.1-sol` and `REASONING_EFFORT=medium`. Claude answers the redesigned versions once its key is set; its model and tariff are in the code, not in variables ([changing the model](proposal-deployment.md#changing-the-model)). Without the key, redesigned versions also use the OpenAI model. `ANTHROPIC_MAX_OUTPUT_TOKENS` (1,024–16,000) sets Claude's own output ceiling, which includes its thinking; empty or malformed uses `MAX_OUTPUT_TOKENS`. Each model call times out after 120 seconds, so an initial and a repair call fit the local API's 300-second request. After explicit operator budget approval, set all four tariffs (`PRICE_INPUT_USD_PER_MTOK`, `PRICE_OUTPUT_USD_PER_MTOK`, `PRICE_CACHED_INPUT_USD_PER_MTOK`, `PRICE_CACHE_WRITE_USD_PER_MTOK`) and `MONTHLY_BUDGET_USD`. Missing values keep billable calls disabled (503). `DEVICE_PROPOSAL_USD_MONTH` and `DEVICE_HOURLY_REQUESTS` may stay empty for their defaults (5 USD per invitation device and month, 60 requests per device and hour; [usage limits](#usage-limits)). Keep `DEVICE_MONTHLY_REQUESTS` set as well while a rollback to a Worker version from before migration `0005` is possible: that version requires it, and this one ignores it. `low` requires `LOW_EFFORT_EVALUATED=true` after equivalent evaluation; it is not the default. The example output ceiling is 8,000 tokens including reasoning and visible JSON, subject to public-case evaluation rather than a quality guarantee.
5. `wrangler deploy`. Keep Workers observability/log persistence off for request bodies.
6. Issue an invitation: `POST /v1/admin/invitations?hours=24` with `Authorization: Bearer <ADMIN_TOKEN>`. Give it privately to the installation owner, who redeems it once with `POST /v1/devices {"invitation": "…"}` to obtain a device token.
7. On the PC, set `CYTELLECT_PROPOSAL_URL=https://…` and `CYTELLECT_PROPOSAL_TOKEN=<device token>` for the local API. HTTPS is required except for `127.0.0.1`/`localhost` testing.
8. Cloud access (e-mail login, approval, GPU gateway) needs migration `0004` and the secrets and variables in the [deployment runbook](proposal-deployment.md#cloud-access-login-approval-and-gpu-gateway). Until then, steps 6–7 remain the way to authorize an installation.

The app neither chooses nor lists models: it stores and shows the name the service reports with each answer.
Local `CYTELLECT_PROPOSAL_PROMPT_VERSION` defaults to `PROPOSAL_PROMPT_VERSION` in `proposal_contracts.py`
(`2026-12-22.1`: the conclusion-first prompt of [#317](https://github.com/genellect/cytellect/issues/317), `2026-12-18.1`, for a workspace without confirmations ([#337](https://github.com/genellect/cytellect/issues/337)): it never asks about the control group, the runs, the acquisition or the pixel size),
and must match the deployed Worker ([order of releases](proposal-deployment.md#order-of-worker-and-client-releases)).
`CYTELLECT_PROPOSAL_TIMEOUT_SECONDS` defaults to 300: this is an upper deadline,
not a predicted wait, and covers at most two 120-second provider requests. An
incomplete model answer is classified separately and never automatically repeated
with the same exhausted output ceiling. Provider refusal and invalid output also
remain distinct from service unavailability.

On Claude, three things keep a request from ending without an answer, and none adds a call that can be billed beyond the
two reserved:

- When the model's safety classifiers decline (`stop_reason: "refusal"`), the second call asks `CLAUDE_WHEN_DECLINED`
  the same question, and the response and the ledger name the model that answered. A declined call can be billed, also
  before any output, so its usage is counted. A refusal of category `general_harms` or
  `reasoning_extraction` stands, as the provider keeps it on every model. If it stands, that model declines too, or the declined call was itself a correction,
  the failure is `model_refused`.
- When the provider refuses a call before generating, in its own error object, for congestion or a momentary failure
  (HTTP 429, 500, 503 or 529), the same call is sent once more, after 1 second or the wait the provider asks for. It is
  sent once per request, and not when that wait exceeds 10 seconds or the failure took over 30. A failure that may have
  been billed is never resent.
- When a forced format does not hold (`stop_reason: "schema_enforcement_failed"`), the answer can be cut off: its text is
  not read, and the correction call is made as for an answer that misses the schema.

The system prompt, the same text for every researcher, is cached by the provider for 5 minutes. The context, images
and everything else about the workspace come after it and are not cached.

Responses of `/v1/proposals` and `/v1/discussions` say how the model calls went in
headers; the bodies are unchanged, and installed clients ignore the headers. On
HTTP 200, `Cytellect-Model-Calls` is `1` or `2`. When a correction was asked,
`Cytellect-Correction` says why (`not_json`, `no_text`, `schema`, or, for a
discussion of prompt `2026-12-18.1` and a proposal whose `choices` break their limits
(below), `form` with the first answer's numbers, such as
`form; implications=4; alternatives=3; next_steps=3; long=2; longest=141`: the three
list lengths, how many points exceeded 120 characters and the longest point's length)
and `Cytellect-Correction-Result` whether the corrected answer was returned
(`applied`) or the first one (`kept_first`). For a discussion of that prompt the
corrected answer is checked for the form too, without changing what is returned:
when it still misses the form, the result is `applied_still_off` and
`Cytellect-Correction-After` gives its numbers in the same format (for example
`implications=5; alternatives=2; next_steps=3; long=1; longest=200`).

Proposals of prompts `2026-12-22.1`, `2026-12-20.1`, `2026-12-18.1` and `2026-11-26.1`, whose schema has `choices`,
are checked the same way against the limits the local validation puts on them, which
would otherwise refuse the draft with `proposal_choice_invalid` and leave the
researcher nothing to run: at most 4 choices, each with a non-blank question of at
most 200 characters and 2 to 6 non-blank options of at most 80 characters without a
line feed, distinct after trimming and lower-casing. Characters are code points, as
Python counts them. A draft that breaks one is asked once to be corrected with a
message that names the rule, never the draft's text, and
`Cytellect-Correction` is, for example,
`form; choices=5; options_min=1; options_max=7; option_longest=94; question_longest=210; blank=0; newline=1; duplicate=1`:
the number of choices, the fewest and most options of a choice, the longest option and
question, and how many questions or options are blank, options hold a line feed and
options repeat an earlier one of their choice. `Cytellect-Correction-Result` and
`Cytellect-Correction-After` mean what they mean for a discussion: a schema-valid
correction is returned (`applied`, or `applied_still_off` with its numbers), an
unusable or failed one leaves the first draft (`kept_first`), and the local API then
validates whichever draft it receives as before. JavaScript's `toLowerCase()` is not
Python's `casefold()`, so a rare duplicate such as ß and ss passes the relay and is
still refused locally. Proposals of every other prompt version have no form check.

A schema-valid draft returned after the usage ceiling was exceeded (HTTP 200 on the
`model_usage_exceeded` path) gives only the call count. On HTTP 502 `model_output_invalid`,
`Cytellect-Model-Calls` gives the calls made and `Cytellect-Failure` why the last
answer was unusable (`unreadable_body`, `no_text`, `not_json`, `schema`). On both,
a discussion answered by Claude also carries `Cytellect-Answer-Format`: `forced`
when the format was forced with structured outputs, or `described_fallback` when
Anthropic rejected the forced request with HTTP 400 and the same call was sent once
more with the format described in the prompt, as was the rest of that request
(its correction included). The rejected request generated nothing: it is not counted
in `Cytellect-Model-Calls` and has no usage to settle. A 400 on the described request,
and any other provider failure, is handled as before. Routes that only describe the
format (proposals) and OpenAI send no such header. The values
are codes and counts only, never text of the model, the prompt or the context, and
nothing is logged; they exist to learn which rule the answers miss, so the prompts
can be tuned. Responses stay `Cache-Control: no-store`.

Budget control reserves a conservative input/output ceiling for up to two calls
only if `spent + unsettled reservations + reservation ≤ budget` in one statement.
Usage settlement records model, prompt version, input/cached-input/output tokens,
calls, the device (token hash), the request and settlement times (UTC milliseconds),
and the cache-write tokens where the provider reports them (stored apart; they stay
priced inside input). Noncached input is provisionally priced at the higher cache-write tariff
until its actual billing breakdown is confirmed: this ledger is conservative and
is not an invoice. Failures whose billing is unknown (no response, a gateway's error or timeout,
an unreadable, refused, incomplete or invalid answer) and absent usage are retained at the reserved
amount. A call the provider refused before generating, or one the budget hold stopped before it was
sent, made no billable generation and is settled at USD 0. A refusal is any HTTP 4xx except 408, or
a 500, 503 or 529 whose body is the provider's own JSON error object (`{"error": {...}}`, also inside
Anthropic's `{"type": "error", ...}`; only that such an object was read is kept, never its message).
408, 502, 504, Cloudflare's 520–524, redirects and a 5xx without that object can come from a
gateway while the provider's origin still generated and billed, so they keep the worst case. A
request is never settled below the calls that completed before such a failure (their observed
cost, or the reservation when they reported no usage). A zero settlement still records the model,
prompt version, device and times. A failure response for which no model call was billed (the
refusal of an open incident before or during the request, before its first call, and a zero
settlement) carries `"billed": false`; a response after which a call may have been billed carries
no such field.
Unsettled reservations continue counting after interruption and require reconciliation
with provider billing; do not routinely delete them to restore quota. D1 migration
`0002_usage_integrity.sql` adds request idempotency and usage evidence;
`0005_cost_controls.sql` adds the device and times to the ledger and the
`budget_notices` table, without changing existing rows or the settlement trigger. The same
device/request UUID returns 409 rather than initiate another paid request; no research
prompt or answer is stored remotely. D1 SQL is tested locally using `node:sqlite`;
remote D1 execution remains a separate deployment check.

## Development environments

A development environment that runs the installation's stack
(`python3 scripts/dev.py serve`, see [CONTRIBUTING](../CONTRIBUTING.md#外部サービス))
is enrolled like any installation, with its own device token:

1. The operator issues an invitation from their own machine or the owner's cloud
   environment ([CONTRIBUTING](../CONTRIBUTING.md#オーナーの環境), step 6 above) and redeems it
   once with `POST /v1/devices`. Neither the admin token nor the device token is pasted
   into chat, commits, issues or logs.
2. The operator stores `CYTELLECT_PROPOSAL_URL` and `CYTELLECT_PROPOSAL_TOKEN` in the
   environment's secret settings (for Claude Code cloud sessions: the environment's
   variables, read by new sessions). `serve` passes them to the local API unchanged.
3. Open **AI の設定** and choose **サービスの対応を確認**. This checks the device and
   the actual prompt/request format without model admission or a reservation.
   The normal status refresh checks configuration only. `doctor --live` remains
   an authenticated empty-request check; `400 request_invalid` there does not prove
   prompt compatibility.

Each development environment counts against the same monthly budget, its own
monthly allowance (`DEVICE_PROPOSAL_USD_MONTH`) and its own hourly limit
(`DEVICE_HOURLY_REQUESTS`). Test proposals use registered public images only. To
stop an environment, the operator sets `revoked_at` on its device record in D1
(there is no revocation endpoint for invitation tokens; login tokens are revoked on
`/admin`); deleting the environment variable alone leaves the token valid.

## Model evaluation before enabling

The fixed public scenarios in `src/public-cases.ts` cover BBBC013 DRAQ/FKHR-EGFP,
4DN DAPI/NCL, BBBC039 Hoechst, unknown channels/units, paired and multigroup designs,
and unsupported requests. `pnpm --dir services/proposal-worker eval:public` normally
skips billable calls. An operator-approved run needs `CYTELLECT_ALLOW_PAID_PUBLIC_EVAL=true`,
`CYTELLECT_PUBLIC_EVAL_BUDGET_USD` (positive, at most $20), and the private API key;
`CYTELLECT_PUBLIC_EVAL_REPEATS` is 1–3 (default 3), effort defaults to `medium`.
The harness uses the actual adapter and Python semantic validator. Evaluate useful
correct proposals as well as refusal: rejecting everything cannot pass. Record latency,
tokens and correct usable recipes/axes/figures. No live evaluation is implied by a
passing offline test. Never invent stains or biological independence. Re-evaluate
after prompt/model changes before enabling a lower effort setting.

## Input principle

Ask only what cannot be derived, only when it is needed, once for the whole set, with a default already filled in. The goal sentence is optional. The next step lets the model turn the goal (for example, "three independent experiments comparing treated and control") into a suggested condition/unit assignment from folder and file-name candidates, shown on one confirmation screen; without the service the same screen is filled from those candidates alone. Units are never adopted without that single confirmation.

## Status and limits

- Implemented and tested locally: contract, validation, durable local route, Worker logic, offline public-case checks and actual D1 SQL via SQLite. Live Sol evaluation and remote Worker/D1 checks remain release gates.
- The owner's Cloudflare Access sign-in is tested with RSA keys generated in the test and a fake certs endpoint; sign-in through a real Access application and Google remains unverified.
- Cloud access (login, approval, admin page, quotas, GPU gateway) is tested with fake mail and a fake Modal server. Delivery through Resend, forwarding of an actual ~5 MB Cellpose request to Modal, and the PC's login screen remain unverified.
- The workspace connects explicit AI requests to validated processing settings and a representative-field trial. Preview transmission and device-token registration from the application remain separate work; the configured local service currently sends metadata and the bounded continuation described below.
- Draft reuse is persisted privately across restarts. Only an executed recipe produces a scientific revision; reading a stored draft does not restart analysis.
- `store: false` is not zero data retention; see [security](security.md#analysis-proposal-service).
- Result discussions: the contract, the structure check, local route, Worker route, prompt and workspace panel (`DiscussionPanel.tsx`: 「考察を生成」, what is sent, the purpose starting from the AI goal, the screen's summary, the frame naming the model and day) are implemented and tested with a stand-in model. Not implemented yet (requirements L07, L08): the one line on how to enable the service for users without it (the panel shows the service's failure message after the request), the scope in the settings, and marking a recalculated result's earlier discussion as 「前の結果の考察」 (a recalculated result shows none). A stored discussion with `origin: "example"` is shown as the demo's example, not a model's output; the demo's examples are added with the demo scenes. With the owner's permission, the route was deployed and enabled in production on 2026-11-16 (AC-09) and checked with one paid call on a public comparison ([deployment record](proposal-deployment.md#production-deployment-record)). Up to 0.1.0-local.23 the context accepted a unit of at most 20 characters, so comparisons with longer units, such as positivity rates, got no discussion; protocol 1.1.0 accepts any unit.
# Structured execution settings (2026-10-07)

Prompt `2026-10-07.1` adds optional `processing` version `1.0.0` to the
validated draft. This is a settings contract, not a new segmentation algorithm.
It uses the actual registered StarDist, nucleolar and positive-pixel detector
models and their bounds. The local validator checks channels, roles, nuclear
parent requirements and marker identity. Unknown channel numbers do not establish
DAPI, GFP, NCL or a nucleolar marker.

Following an explicit AI request, the UI applies validated settings and runs one
representative-field trial, retaining the existing workspace behavior. Unknown
nuclear channel roles wait for the researcher to select the channel. The trial
resolves the adopted parent nucleus and stores the exact detector settings in
the immutable recipe. Applying the method to all fields remains an explicit action. Visible manual thresholds take
precedence; changing the nucleolar source or pixel calibration drops incompatible
hidden detector overrides. Image-only explicit requests remain supported; image
registration itself does not invoke the paid provider.

The worker accepts old prompt versions `2026-10-06.1` and `2026-10-06.2` with
their old output schema. Stored drafts lacking `processing` remain readable;
they do not acquire fabricated detector settings. Deploy the worker before
enabling the new local API prompt version.

The ordinary local proposal route transmits metadata, the stated goal, current
structured detector settings and at most one previous goal/proposal, **not image
previews**. The local API maps channel IDs back to opaque service tokens and
validates the closed settings contract before transmission. The browser maps
every channel reference in the response back to the acquired image IDs, including
detector settings, statistics axes, figures and pending nuclear-role selections.
A follow-up continues from the previous proposal's settings: the local API leaves out
its items to confirm (`choices`) and its run and group suggestions (`assignments`)
before it checks the contract, so a proposal with one suggestion per field does not
stop the messages after it, and neither is sent to the model again.
The provider request-size reservation includes this entire bounded continuation.
Suggested thresholds are starting settings, not
image-validated segmentation. Positive-pixel segmentation is not classification
of GFP-positive nuclei. Nuclear selection from GFP still uses the separate
registered gate and its control/threshold requirements.
