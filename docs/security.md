# Data protection and operations

The security policy and current measures are maintained in [SECURITY.en.md](../SECURITY.en.md). This document gives the data-protection specification and operating details behind them.

The [Microsoft Store privacy policy](https://cytellect.app/privacy) describes the Windows app's data use in Japanese and links to the existing contact form for privacy requests.

This early prototype has local automated tests for invitation replay/revocation, Origin/CSRF, cross-session ownership, immutable versions, stale leases, job timeout/retry and expiry/deletion. These tests do not certify a hosted deployment. Run the acceptance checks on the actual analysis host before receiving private research data.

## Data boundaries

Unpublished research images, papers, filenames, conditions, masks, tables and plots stay outside Git, Cloud development, CI, external AI and public demos. The product exceptions are analysis proposal requests, requested discussion drafts and operator-configured remote Cellpose inference, described below. For development, the owner-designated isolated local area allows the owner-designated AI and its model provider to handle private data for the designated purposes ([team development §6](team-development.md#6-研究データの扱い)). This permission applies only to that local area. Public published images can be used for appropriate internal tests with recorded source and conditions. Only assets with a verified public redistribution basis belong in the public UI/repository; register hashes and attribution separately. Synthetic images remain numerical unit-test fixtures.

Browser uploads go directly to the analysis API. Choosing files sends them as they are. Of a chosen folder, files that are surely no images by the ending of their names (documents, presentations, spreadsheets, programs) stay on the computer; other files without an image, such as texts and tables of values, can belong to one and are sent. The list of the import names them, and 「取り込みから外す」 deletes them from the service. Disable Vercel image optimization, analytics/session recording, Service Workers and CDN caching for research content. API responses carry no-store and a Content-Security-Policy that allows no script and no external resource (`default-src 'none'`), so a result file such as an SVG figure opened directly in the browser is inert; in Windows local mode the screen's own policy applies to the screen only, not to `/v1/` responses. The workspace shows a figure by inserting sanitized DOM nodes (SVG elements on an allow list and their text; comments, processing instructions, CDATA and external references are removed), never by parsing its markup as HTML. The screen's own policy still allows inline scripts (`script-src 'self' 'unsafe-inline'`), because the framework's pages embed their start-up data as inline scripts and the Windows build is a static export without per-request nonces. The API does not serve its interface description (`/openapi.json`, `/docs`); the contract is published in the repository. Every upload route (images, region images including OME, tables) passes one guard before its body is read: session, workspace ownership, demo mode, declared size, concurrent uploads, idle timeout and remaining capacity (a test fails when a route that accepts a file is not covered). Every read checks the owning live session and workspace; IDs alone confer no permission. Do not log request bodies, filenames or token values. A field's display name (by default the last segment of its file name, as the workspace lists it) is stored with the field and appears in its figure labels, legends and Methods, so exported figures carry it. It is sent to the proposal service with the field's records when the user sends an instruction to the AI (the scope below), and never to the Cellpose service. The workspace record keeps, for each image the researcher added, its file names (a folder-relative path when the browser gives one), how far it got and the reason code when it was not registered ([#284](https://github.com/genellect/cytellect/issues/284) W1), so that a refused or interrupted image is named after a restart. The researcher's messages to the AI and the answers are kept in the same database (`assistant_messages`, [#284](https://github.com/genellect/cytellect/issues/284) W2) so the conversation reopens without another model call; they are sent only in the proposal request the researcher makes and are never logged. The browser keeps no name and no content of a chosen file. The tab's sessionStorage holds the cell that images were added to (run, group and the cell's optional sample name) with the identifiers of their import and fields, and the browser's localStorage the identifiers of the imports whose list the researcher put away, each with a number. The record stays in the workspace database and the researcher's own export (the comparison's saved selection is written to Methods); it is not logged and not sent to the discussion or Cellpose services. Of this record, a proposal request sends only the names a registered field's files were added with, relative to the folder the researcher chose ([below](#analysis-proposal-service)); the names and reasons of images that were not registered are not sent. No screen sends files to `POST /v1/intake/inspect` (#284 W4) any more. The API reads one file with registration's readers and answers its role, reason code, shape, type, OME channel names, SHA-256 and a small display thumbnail. It saves nothing: no database row and no file, and the private temporary copy is removed before the answer. A copy left by a process that stopped mid-inspection (a crash, a power loss) is removed when the API next starts and by the worker's cleanup, once it is an hour old. It does not read or return the file name, and it has the same session, Origin/CSRF, size and upload-list checks as registration ([inspection before registration](generic-regions.md#inspection-before-registration)).

An [import](generic-regions.md#imports) keeps the chosen files as they are, with their own names, below the workspace's folder (`imports/<id>/files/`), because the files of a microscope find each other by name. Each file gets its place once, when it is announced, made of names that every system takes, below that folder. Its record in the database holds the paths as they were chosen (relative to the chosen folder), the sizes, the times of the last change, and what became of each file. Each field that is made holds the paths and the SHA-256 of its files (`image_info.reading`), and so do the revisions, saved comparisons and exports, which copy a field's image record; an export therefore names them. A proposal request sends the names of a registered field's files as it does for other images (relative to the chosen folder, [below](#analysis-proposal-service)), and nothing else of the record of an import; the discussion and Cellpose services get none of it. Each request that carries a piece of a file checks the session, the owner and Origin/CSRF before it reads the piece, takes 64 MiB at most, and cannot write past the announced size. A file counts as arrived only when it is whole; until then it lies apart (`imports/<id>/arriving/`). A file that is taken out of an import is deleted at once. A process of its own opens the files. Of the environment it gets only what a list allows, and none of the service's keys and addresses are on it. Of a file that another one names and that was not chosen, only the name is kept, not where it lay on the computer of the microscope. Files, fields and records go with the workspace when it is deleted; an import that gave no field can be deleted alone.

## Analysis proposal service

The optional proposal service is off by default ([design](workspace-redesign.md#analysis-proposal-service-llm)). When the user sends an instruction to the AI, the workspace marks the request with `transmission_confirmed: true` (requests without it are refused) and the local API sends what the user consented to at cloud sign-in ([LLM assistance redesign](drafts/llm-assistant/plan.md), 2026-11-16): the stated goal, channel labels and recorded stains, every field's name and records (condition, experimental unit, pair, acquisition date), dimensions and counts, and per-channel display-scaled previews (≤512 px) of one representative field unless the user turns previews off in settings. From context 1.3.0 ([#284](https://github.com/genellect/cytellect/issues/284) W7, prompt `2026-11-26.1`) it also sends, per field, an opaque identifier (`f1`, `f2`…), the names its files were added with (at most four, from the selection row's `intake.names`: a path that starts at the name of the folder the user chose, or the file name alone when files were chosen one by one; a name that looks absolute is reduced to its file name, and `.`/`..` segments are dropped) and its run and group, and the experiment design's layout and run and group names. This widened scope is shown once more before the next proposal (`cytellect.ai.proposal-scope-seen.v3`). An operator who pins an earlier prompt version sends context 1.2.0 without these additions. The Cytellect proposal service calls the Anthropic API (redesigned prompt versions, when configured) or the OpenAI API (`store: false`). Locations on the PC (absolute paths), documents, masks and measurement tables are never sent. Neither provider's setting means zero retention: each may retain requests for abuse monitoring under its API data policy. The service stores access rights and usage counters only: invitation and device token hashes, and for the e-mail login the address, hashes of login codes and tokens, request/approval/revocation times, keyed hashes of rate-limit keys (IP addresses are not stored), per-user monthly GPU seconds and proposal cost, and a cost ledger whose rows carry the device-token hash, the request and settlement times, the model and token counts (the hourly request counter of a device is keyed by the same device-token hash) ([cloud access](proposal-service.md#cloud-access-e-mail-login-approval-and-gpu-gateway)). Its database also has the tables of a Web sign-in that is in preparation: labs (name, monthly proposal limit and cost), their members with roles and times, and hashes of sign-in codes and browser sessions; they stay empty until the operator makes a lab or the sign-in is offered. It does not log prompt bodies, images, codes or tokens. Its responses carry diagnostic headers with codes and counts only (how many model calls were made, why a correction was asked and whether the corrected answer has the requested form, why an answer was unusable), never text of the model, the prompt or the context ([proposal service](proposal-service.md#operator-deployment-not-performed-by-these-prs)). Budget notices to the operator (at 50%, 80% and 100% of the monthly budget, and when requests are stopped) go through Resend and contain amounts only. Login codes are sent by e-mail through Resend, which therefore receives the address and the code; the mail that tells a person of their lab on the Web app also carries the lab's name. Accepted risk: the login request answers with the address's state (allowed, waiting for approval or revoked) because the PC shows the matching screen, so anyone can learn the state of an address they know; rate limits per IP (/64) and per address keep this from scaling into enumeration ([login limits](proposal-service.md#login-limits)). The operator keys exist only as service secrets. Developer tools, CI and public repositories still never receive private research content.

When the user confirms transmission for a discussion draft, the API sends the saved comparison as the researcher sees it (the result summary's heading and points as shown, the metric's name and definition, the region, group, run and channel names, the aggregate values, the n breakdown, and the recorded aggregation and test settings with the researcher's unit definition and pairing basis) and the experiment purpose, which starts from the goal last written to the AI in the workspace, through the same service. The request leaves out images, masks, per-object measurement tables, filenames and paths. The provider receives the request as above. The app checks only the draft's structure and saves it, as written, with the comparison in the workspace. See [discussion requirements AC-02–AC-06](drafts/results-and-demo-story/requirements.md).

The authenticated AI availability read exposes only state and configuration source, with no URL or credential and no external request. Discussion-history reads enforce ownership of the current job and select earlier discussions only within that workspace; an older discussion remains labelled as belonging to the previous result. The shared AI settings panel repeats both transmission scopes in all installation modes. Its preview preference is stored in the browser, not sent as telemetry.

## Remote Cellpose inference

An operator may point an installation at a remote GPU inference service
(`settings/cellpose-remote.json` on Windows; the client reads
`CYTELLECT_CELLPOSE_REMOTE_URL` and `CYTELLECT_CELLPOSE_REMOTE_TOKEN`); see
[cloud GPU](cloud-gpu.ja.md). The Docker worker keeps `network_mode: none`, so the
Docker deployment does not use remote inference until a reviewed network-enabled
worker profile exists. Only
Cellpose candidate detection is sent: the one detection plane, the adopted nuclear
labels for nucleolar protocols, and the detector parameters. Filenames, workspace
titles, conditions, paths and other channels are not sent. Binding to nuclei,
refinement, measurement and statistics remain local.

A Windows installation that signs in to the Cytellect cloud service keeps one device
token in `settings/cloud-account.json`, next to `settings/cellpose-remote.json` and
outside the research `data` directory, readable only by the OS user. The local API
never returns or logs it, sends it only to the base URL that issued it, and refuses
redirects. Signing out deletes it; explicit `CYTELLECT_CELLPOSE_REMOTE_*` settings
keep precedence over the signed-in service.

The PoC deployment (`infra/modal_cellpose.py`) is a Modal Server: per Modal, Server request and response payloads are proxied to the container and not stored, unlike Web Functions, whose inputs are kept up to 7 days. It uses no Volume or memory snapshot, requires a Modal proxy-auth token, runs at most one single-GPU container (L4 preferred, A10 as fallback) and is deployed only from `main` by a workflow whose deploy token is a secret of the `modal-deploy` environment, which the owner restricts to `main`, so a workflow on another branch cannot read it ([setup](cloud-gpu.ja.md#3-github-に登録してデプロイする)). The inference server compares its shared secret in constant time and refuses numeric request values outside the client contract's ranges before inference (which values a protocol requires remains the runner's rule). The workspace spend limit is set to zero in the Modal dashboard; deployment cannot change it. The GPU choice does not change the endpoint or token scope. The main residual risk is takeover of the Modal account or deploy token, which could replace the server with one that records inputs; the account uses GitHub sign-in with two-factor authentication and no other members.

With the e-mail login, the installation does not hold a Modal token: it sends the
same request to the Cytellect Worker (`/v1/cellpose/*`) with its device token, and
the Worker adds the Modal proxy-auth token and forwards it. The detection plane,
labels and parameters therefore pass through Cloudflare in transit. The Worker
streams request and response bodies without reading, storing or logging them,
keeps Workers observability off, and records only the user's address, the start
time of the request in flight and the elapsed seconds.

The URL must be https (loopback http only for tests), without credentials, query or
fragment in it. The access token travels in the Authorization header and never
appears in errors. The service (`engines/cellpose/server.py`) holds request content
only in memory for the duration of the request, writes no files and logs no request
content, paths or client addresses. On Hugging Face Inference Endpoints, the provider
does not store payloads and keeps its own logs for 30 days. The client accepts a
result only when the service reports the release's runner, model and package-lock
hashes; otherwise it fails with `cellpose_remote_version_mismatch`.

## Installation and invitations

For local development set `CYTELLECT_DATA_DIR` to a private directory outside checkout, `CYTELLECT_APP_ORIGIN=http://localhost:3000` and `CYTELLECT_SECURE_COOKIES=false`. Run `uv run cytellect serve`, `uv run cytellect-worker` and `pnpm dev` in separate terminals.

For Linux containers create a dedicated private directory owned by UID 10001 with mode0700, set its absolute path in `CYTELLECT_RUNTIME_DIR`, then run `docker compose up --build -d`. The worker has `network_mode: none` and shares only the private local volume. SQLite must not live on a network share. Fiji/model acquisition happens during build, never in a job.

Use `uv run cytellect invite --hours 24` (or `docker compose exec api cytellect invite --hours 24`) from a private operator terminal. The CLI emits the one-use invitation once: do not pipe it into shared logs. Tokens are stored hashed; sessions use HttpOnly cookies. Logout revokes the session.

## Shared development environments

No setting limits uploads to a list of files (owner's decision, 2026-12-25; `CYTELLECT_UPLOAD_ALLOWLIST`, which once did, is no longer read). An environment that others can reach accepts every image that the product supports, as every installation does, and is protected by sign-in, short-lived invitations and the separation of owners. What must not enter development is a rule for people and tools, not a refusal in the product: private research data stays out of the repository, CI, logs and development AI ([Team development, section 6](team-development.md#6-research-data)).

## Windows local mode

The local launcher binds only the literal `127.0.0.1` address and uses strict Host/Origin/CSRF checks, but it does not install OS firewall restrictions for its Python/Fiji worker. Fixed recipes, installed-artifact hashes and the absence of runtime downloads are application safeguards, not proof of denied network egress. See [local delivery](local.md) for the single-user trust boundary and cleanup behavior while the PC is off.

The launcher revokes its sessions at every stop. A workspace tab that has used a session renews it after a 401 with the same same-origin `POST /v1/local/session` as 「解析を開始」 (Origin, CSRF header and `Sec-Fetch-Site` checks unchanged) and repeats the refused request once; this grants nothing that the page could not already obtain, and the HttpOnly cookie is never read or logged by the page. Each stop's reason code and time are kept in `data/local-stop.json`, which holds no file names, instruction text, paths, pixels or exception text, and only this PC owner's session can read the last abnormal stop ([stop and restart](local.md#stop-and-restart-停止と再開)).

The installed Windows copy asks GitHub's public release list of `genellect/cytellect` whether a newer version exists when the signed-in workspace requests its update status (at most every six hours). The request carries no research data, file names, workspace identifiers or account information; GitHub sees the PC's address and a fixed user agent. An update, after an explicit request, first downloads that release's signed update manifest from GitHub's release hosts and checks its signature, and then downloads and runs only the installer whose SHA-256 and size the manifest states. The installer bundles every runtime dependency and downloads nothing. The release build also downloads the corresponding source of the bundled GPL/LGPL-type components from public Maven repositories, PyPI and the JDK vendor, each verified against a SHA-256 pinned in the repository, and attaches it to the release; it is never installed and contains no research data. The installer and its payload contain no Modal or OpenAI credentials, and a fresh installation writes none; only a cloud GPU access key that an administrator enters is stored, in `settings/cellpose-remote.json`. The build and the CI installation check scan for credential patterns and report rule counts only.

**Trust in an update.** The trust anchor is the owner's Ed25519 update-signing key, not the release itself. Each release carries `Cytellect-update-<version>.json` (version, installer file name, SHA-256, size, source commit and time of issue) and its OpenSSH signature `.sig` (`ssh-keygen -Y sign`, namespace `cytellect-update`, SHA-512). The installed copy holds only the public key, built into its source (`update_signature.py`); before it requests the installer it verifies the signature with that key, requires the manifest's version to be the offered one, and runs the installer only if its SHA-256 and size equal the manifest's. The release's `.sha256` file and GitHub's asset digest are not trusted: they can only stop an update when they disagree. A missing, altered or foreign signature, another namespace or version, or a different installer stops the update before anything runs (`failed`, `update_signature_*`, `update_manifest_*`, `update_installer_hash_mismatch`). The private key stays with the owner and in the `UPDATE_SIGNING_KEY` secret of the designated signing environments. The owner approves the manual `release` jobs and controls activation of the main-only `windows-exe-publish` environment for [automatic EXE distribution](release-signing.md#exe-の自動配布). A version without a built-in key never updates in the app and asks for the new installer instead. Creating, registering, revoking and replacing the key are described in [release signing](release-signing.md). The installer is not code-signed in stage 0 (owner decision D4 in [local distribution](local.md#real-machine-checklist-stage-0-acceptance-e1)). A first installation, or a manual one from a version without the built-in key, does not pass through this check: whoever can replace release assets can replace the installer and its `.sha256` together, and Windows runs the replacement with the user's rights. Until the installer carries an Authenticode signature, the user guide checks a download against the signed manifest and the public key on `main` with Windows' own `ssh-keygen` ([download and check](install-windows.ja.md#2-ダウンロードと確認)); that check is optional and manual. Once the installer is signed, a valid signature from the fixed publisher can be required in addition.

## Public host

These settings are for a laboratory that runs Cytellect on its own server. The web application follows the [cloud migration plan](drafts/cloud-migration/plan.md) (Japanese).

Use an API hostname under the same registrable domain as the Vercel UI, exact `CYTELLECT_APP_ORIGIN`, HTTPS and `CYTELLECT_SECURE_COOKIES=true`. Strict same-site cookies deliberately do not support an arbitrary unrelated third-party API domain. The default Vercel domain can host the public sample viewer while an analysis domain is being provisioned.

`docker compose -f compose.yaml -f infra/compose.tls.yaml up -d` adds the Caddy TLS proxy; configure `CYTELLECT_API_HOST`. Only the proxy should face the Internet. Apply host firewall rules, storage capacity alarms and OS updates. A workspace has no size of its own: images are refused while less than 2 GiB of the disk is free ([I07](requirements.md#limits-that-stay-i07)). Where several people share the disk, `CYTELLECT_MAX_UPLOAD_BYTES` limits the images of one workspace, in bytes. The Compose memory limit bounds the whole worker; the supervisor also bounds children. Caddy rejects over-limit bodies before multipart parsing; temporary uploads stay in /data/tmp.

Verify browser Origin/cookie behavior, cross-session read denial for every artifact type, cancellation, server restart, cleanup, quota handling, and the worker's denied external network access on the actual host. Public UI deployment alone does not pass these gates.

## Retention and recovery

Workspaces of the PC edition and of a laboratory's own server expire 24 hours after explicit actions, unless [manual retention](#explicit-manual-workspace-retention) is chosen; that section also covers the web service. Automatic polling/preview reads do not extend retention. Expiry and DELETE block reads immediately. Active work is protected from physical deletion until its process tree stops; cleanup then removes inputs, arrays, masks, figures, exports and attempt directories. A deletion that is interrupted (a file in use, the PC switched off) starts again at the next cleanup. What a request that was already under way writes after the deletion is removed within about two minutes. Files are not included in ordinary PoC backups.

The Web service keeps exports and packages for a paper for a shorter time than their workspace: they can be saved for 14 days after they were made. Their objects are to be deleted a day later, by a nightly task that does not exist yet (K19-1 in the [plan](drafts/cloud-migration/units-worker.md)); until then they stay until the workspace is deleted. They can be made again at any time. A browser takes a ZIP from the object storage itself. The API gives the address after the same checks as for every other file; whoever has it can read that one file, and nothing else, for 15 minutes. The address and the name under which the browser saves the file hold numbers and fixed words only, never the name of a laboratory, a file or a condition.

Workspace expiry also invalidates the parent's heartbeat, the independent child
watchdog and final result publication. An active task cannot extend its lifetime
by renewing a lease after the workspace deadline. The supervisor stops and reaps
the process tree before releasing its lease; cleanup retains active files until
then. This also applies when an operator configures a shorter retention period.

Run `cytellect cleanup` manually if the worker was offline. Durable leases recover interrupted jobs with at most two automatic attempts; old workers cannot commit. The worker runs `CYTELLECT_WORKER_CONCURRENCY` jobs at once (default 1; `auto` on a researcher's own installation chooses 1–4 from memory, cores and a container's memory limit). Each slot keeps one analysis child for successive jobs of one workspace and starts a new one for another workspace; every job keeps its own lease, heartbeat, time and memory limit, and a job that fails, times out, exceeds memory or is cancelled stops the child's whole process tree (#317). With two or more slots, idle slots (at most two, always leaving one idle) may start a workspace's analysis child and Fiji JVM before a run when its screen registers the first image of an addition or sends a message to the AI. The request is only a time on the workspace record. The warm-up runs one detection on the bundled public installation-check image in a temporary directory that is then removed; it reads no image of the workspace and saves nothing. The descriptor that passes the settings to the child is removed as soon as the child reports that it has read it, and otherwise after a failure, a 60-second timeout or the worker stopping (or by the worker's cleanup if the worker stopped meanwhile). A warm-up that times out, whose child ends, or that the worker's stop interrupts stops the child; one whose engine could not start leaves the child for the next job and is not counted as warm. A slot that has been warm for the workspace for a minute or more repeats the same warm-up on its running engine. After a warm-up in which an engine answered, an idle slot whose child served another workspace and has no running descendant (no engine) replaces it with a fresh child that has read nothing; a child with an engine is never stopped this way, and a child still serves one workspace. A failed retry starts a fresh attempt; it does not overwrite a previous result. Inspect sanitized job error codes, not raw engine stderr.

Alembic upgrades execute under the SQLite write lock at startup, including adoption of the initial unversioned checkpoint (the Web service's PostgreSQL database is upgraded by `cytellect cloud migrate` instead: [architecture](architecture.md#sqlite-and-postgresql)). Deploy code/schema changes with API and worker stopped together. Do not automatically downgrade or copy live WAL files. Before any operator-approved schema recovery, use an offline, private, short-lived metadata snapshot and follow the workspace retention policy. Research-file backups are outside this PoC.

See [SECURITY](../SECURITY.en.md) for private vulnerability reporting.


## Watchdog and container verification

The parent and child both require a live fenced lease. Database/monitor errors
fail closed: the supervisor terminates the scientific process tree, retains no
published result and removes the private launch descriptor; the child watchdog
also terminates computation if it cannot verify the DB or parent identity.
A process-launch failure records only a fixed error code and releases the lease.
If the database remains unavailable, finite lease recovery handles the orphaned
job after its child has stopped. Linux attempts have dedicated process groups so
Fiji descendants are terminated even if the direct Python child exits first.
No raw subprocess output is retained. A job that ends without a result (failed, cancelled,
over its limit) leaves nothing but the small records of the detectors of an analysis. What
it wrote, such as planes, outlines, or the copies and the ZIP of an export, is deleted when
its processes have stopped. If the worker itself was stopped, or the database could not be
reached at the end of the job, the next cleanup after the end of the lease does it; it removes
a launch descriptor that is left, too. The records stay on the private volume and are removed
by workspace-retention cleanup.

Container CI checks the real worker image as UID10001, root-filesystem read-only,
with a writable private `/data` volume, `network none`, no Linux capabilities,
and bounded memory/process count. It verifies loopback-only interfaces and a
denied outbound socket, then runs the actual pinned Fiji detector on a
registered public image and a plane of numbers. This is infrastructure evidence, not scientific performance
on user images or acceptance of an Internet-facing production host.

## Public-page analytics

Four public pages of the production site `https://cytellect.app` use the existing COMPASS official GA4 destination `G-EHKJ8B8N0Y` (no new tag or property): the landing page `/`, the public demo `/demo` (the workspace on registered public images, see [showcase](showcase.md)), the analysis planning guide `/plan`, and the Windows installation guide `/download`. None of them accepts research images. Each page marks itself with `data-cytellect-public-page` and mounts a separate `/lp-metrics.html` document that owns the Google tag; the document checks the parent path against a fixed allowlist and is destroyed on leaving the page. The analysis workspace of an installation (`/workspace`, which the public build redirects to `/demo`), `/legacy`, the `/product` redirect, API-enabled builds, local installations, previews and development hosts do not load the tag. `/product` permanently redirects to `/`; the local package keeps its workspace at its own root. The main document CSP continues to exclude Google; only the metrics document permits the required Google script and collection hosts.

Each page sends its fixed canonical URL/title (`/` Cytellect, `/demo` Cytellect — Example analysis, `/plan` Cytellect — Analysis planning, `/download` Cytellect — Windows installation), the referring HTTPS origin (without its path/query), and allowlisted interaction names. No URL query/hash, link URL, user-entered text, filenames, study metadata, images, measurements or application state is included. The same-origin iframe separates lifecycle, not access permissions: it is not a sandbox against a compromised third-party script. Google may use analytics cookies for visitor/session measurement; advertising consent is denied and Google signals/personalization are disabled. Browser Do Not Track and Global Privacy Control suppress the tag, and automated browsers (`navigator.webdriver`) never load it. The owner leaves a browser out of the count by opening `https://cytellect.app/?measure=off` once in it, and returns it with `/?measure=on`; the page confirms the choice, which is kept only in that browser (localStorage `measure`). Blocking it never blocks the product links. There is no session recording.

Events: `page_view`, `store_click` (Microsoft Store listing), `download_click` (Windows release file), `download_section_click`, `example_click`, `planning_click`, `launch_help_click`, `workspace_click` (link from the LP to the analysis screen; a private workspace is never measured), `demo_step_click` (fixed `content_id`: demo_experiment/demo_image/demo_statistics/demo_figure, the demo's tab buttons), `demo_download_click` (the demo's download link), `demo_guide_click` (the demo's guide button, in the header and the phone menu), `consult_click` (the link to the contact form for lab adoption), `contact_click` (the link to the contact form for other questions), `install_guide_click` (a link to `/download`), `guide_click` (fixed `content_id`: guide/quickstart/methods/setup/figures), and `scroll` (once per view, when 90% of the landing page `/` has been reached). The LP's buttons into the demo and the demo's own tabs share `demo_step_click`; separate them by page path (`/` or `/demo`). GA4's ordinary session/engagement events may also be produced within that isolated public document. Use Hostname = `cytellect.app` to separate these results from COMPASS; include `cytellect.vercel.app` as well when the period reaches back before the move to the custom domain on 2026-10-29. No cross-domain user stitching or shared-stream administration change is required for this addition.

Automated browser checks intercept the Google script and do not populate production reports. Production verification separately checks real tag/collection requests and absence of the tag after navigating away. A browser request is not proof that GA4 reports have processed the event; Realtime/DebugView confirmation requires access to that GA4 property.

## Docker Desktop owner access

The Desktop overlay enables `CYTELLECT_DESKTOP_OWNER` for the loopback-published
API (127.0.0.1:8001) and UI (127.0.0.1:3087). The private volume stores a stable
`local-owner` identifier across service restarts and browser session expiry.
The UI obtains a seven-day HttpOnly, SameSite=Strict session without an invitation;
opening the UI after expiry restores access as the same owner.

The bootstrap rejects foreign/missing Origin, Host, CSRF header, Fetch Metadata,
and forwarded headers. Docker's loopback port binding is part of this boundary:
never enable this adapter behind a public proxy or change its published bindings
to 0.0.0.0. Local OS users/processes are trusted, as in the Windows launcher.
Hosted invitation authentication is unchanged; this endpoint is absent by default.
Earlier invitation-owned workspaces are not silently reassigned. Research-data
expiry remains 24 hours after explicit use. Deleting the private runtime volume
also removes the persistent local owner.

### Explicit manual workspace retention

A researcher's own installation may select manual retention for all API/worker
processes: Docker Desktop through `CYTELLECT_WORKSPACE_RETENTION_MODE=manual`, the
Windows launcher through the setup choice saved as `settings/retention.json`.
Settings refuse manual mode unless the application origin is loopback, so a
laboratory's own server keeps continuous TTL deletion. In the web service, which is in preparation,
the environment decides: production keeps workspaces until someone deletes them, staging until 30 days
after their last use ([architecture](architecture.md#the-api-of-the-web-service)). Manual mode is an explicit exception to the default workspace
24-hour expiry above, not to session/invitation expiry, ownership, lease fencing,
cancellation or deletion. Manual mode ignores workspace age for reads, queued
work, heartbeat/watchdog and final publication. Explicit DELETE still revokes
access immediately; active-lease protection still delays physical cleanup.

The database records the policy (`retention_policy`, migration 0010) and an empty
persistent marker in the private runtime volume repeats it. Either rejects a
subsequent TTL startup, and every TTL transaction rechecks the recorded policy, so a
lost marker cannot let a stale process expire retained work. On first activation,
workspaces whose TTL deadline already passed are marked deleted and removed by
cleanup; manual retention never revives them. Preserve the DB, marker and
artifacts together.
Stop all writers before changing installation policy; no live mixed-mode operation
or automatic manual-to-TTL conversion is supported. No timestamps are rewritten.
Private backups, capacity monitoring and manual deletion remain the lab's
responsibility; automatic age cleanup is not a storage-pressure fallback.


## Model-version compatibility

The GPU image includes only public, revision-pinned model weights and code.
Each fine-tuned checkpoint is verified against its fixed size and SHA-256 before
loading with `weights_only=True` and strict state-dict keys. Request parameters
cannot specify URLs, filesystem paths or arbitrary model identities.
The exact previous baseline runner is copied from its digest-pinned public image
and verified before serving installed clients. Fine-tuned requests cannot use
that compatibility identity. The single-container and single-request limits,
authentication, request-memory-only handling and network payload remain unchanged.
