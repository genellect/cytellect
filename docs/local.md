# Local browser delivery

Status: Windows development preview. Each version is advertised only after its built package passes installation and browser checks; release notes record the accepted source and evidence. Local execution is an initial deployment option; the product remains a browser workspace with a future hosted backend.

The Windows 11 Microsoft Store package is being verified under [Issue #215](https://github.com/genellect/cytellect/issues/215). See [Windows MSIX](windows-msix.md) for the build, shared workspace location and acceptance steps.

The accepted [0.1.0-local.20 release](https://github.com/genellect/cytellect/releases/tag/v0.1.0-local.20) is available for Windows x86-64. It is the first package with the redesigned two-group comparison (one or two screens, groups and independent runs, a result sentence and a figure with the run as n), keeps workspaces until explicit deletion by default and sends Cellpose inference to an administrator-provided cloud GPU. See its [acceptance record](local-release-0.1.0-local.20.md) for the exact source, checksums, all 27 installed browser cases, numerical replay and evidence limits. The [local.19](local-release-0.1.0-local.19.md) and [local.17](local-release-0.1.0-local.17.md) records remain evidence for those packages. Start with the [public-image guide](quickstart.ja.md). The [local.11 record](archive/local-release-0.1.0.md) remains historical evidence for that immutable package.

## Researcher flow

Source after 0.1.0-local.20 builds two deliverables from the same accepted ZIP: the per-user installer `Cytellect-Setup-<version>.exe` (stage 1, requirements I1–I8 of the Windows access plan under owner review) and the setup ZIP, which stays available until the owner retires it. No released version contains the installer yet.

1. Download `Cytellect-Setup-<version>.exe` and open it. It installs for the current user only (`PrivilegesRequired=lowest`) into `%LOCALAPPDATA%\Cytellect`; there is no administrator prompt, command, extraction or destination choice. Whether Windows warns before it runs depends on signing and reputation ([application control](#windows-application-control), D4 below).
2. Before changing anything, the installer checks Windows 10 1809 or later / Windows 11 on x64, at least 8 GB of memory (7 GiB as reported after hardware reservations) and free space (4 GB plus the unpacked payload for a first installation, 1.5 GB plus the payload for an update that reuses Fiji and Python). A failed check shows the reason and the next action in Japanese and exits without changes. A destination that holds files without Cytellect's ownership marker is also refused unchanged.
3. The installer unpacks its payload to its temporary folder and runs the same `local_setup.ps1` in offline mode. Python 3.14, the hash-locked wheels, uv and Fiji with its plugins are bundled; setup copies them only after checking each file against `offline/offline-manifest.json`, which is bound to the release manifest. Nothing is downloaded on the PC; a missing or altered file stops setup (`offline_artifact_missing`, `offline_hash_mismatch`). Cellpose is not installed on the PC; an existing cloud GPU setting is kept ([cloud GPU](cloud-gpu.ja.md)).
4. On success the workspace opens in the browser, and Desktop and Start menu shortcuts named **Cytellect** exist. The launcher window shows 「起動の準備中」 and then 「作業画面を開いています」, and its 「作業画面を開く」 button reopens the browser. A port in use or a failed start shows the reason with 「再試行」; the third failure has no 「再試行」 and says to restart the PC and open Cytellect again. Opening Cytellect while it already runs opens the running workspace instead of a second copy (I5).
5. Running the installer again is safe: verified files are reused, and an interrupted installation (closed, killed or powered off) finishes on the next run. Windows **Settings → Apps** lists Cytellect for uninstallation. The uninstaller refuses while the launcher runs and asks before deleting research data; by default `data/` and `settings/` stay and a later installation keeps them.
6. Import images, review masks, quantify, compare and export through the browser. Close the launcher to stop the local service and its worker. Closing only the browser tab does not stop the launcher.

With the ZIP, the researcher extracts it and opens **Cytellect Setup.cmd** instead; setup then downloads the same pinned Python, packages and Fiji. The ZIP's setup window is also, for now, where an administrator-provided cloud GPU address and key are entered. The researcher-facing steps are in [install-windows.ja.md](install-windows.ja.md).

Windows x86-64 is the first installation target. Other operating systems retain the developer/Compose setup until their installation paths are tested. The runtime may consume several gigabytes of disk; the tested installer reports its completed footprint separately from the download.

### In-app update

The local API offers `GET /v1/app/update` and `POST /v1/app/update` to the signed-in local session only; the routes are not registered in a hosted API and are not part of the published OpenAPI contract. `GET` returns `current`, `latest`, `available` and `notes_url`, plus `state` (`idle`, `downloading`, `installing`, `restarting`, `updated`, `installed`, `failed`, `rolled_back`, or `unsupported` outside an installed copy, in the Microsoft Store package or without a built-in signing key) and a fixed `error` code. It also returns `stage` and `exit_code` (where the installer stopped, below), `store` (true in the Microsoft Store package: the Store updates it, so the in-app update never checks GitHub, answers `unsupported` without an error and refuses `POST` with 409 `update_unsupported`) and `launch`, a random identifier that changes with every start of the launcher, so that the workspace's 「後で」 lasts one launch (genellect/cytellect#284). `notes_url` is only ever a page under `https://github.com/genellect/cytellect/releases/`. It reads GitHub's public release list of `genellect/cytellect` at most every six hours (15 minutes after a failed check), sends no research data or identifiers, and answers offline with the last known result. A release is offered only when it is published, is newer than the running `X.Y.Z-local.N`, and carries `Cytellect-Setup-<version>.exe`. A version whose source has no update-signing public key yet answers `unsupported` with `update_signing_key_missing` when a newer release exists, refuses `POST` with 409 `update_unsupported`, and still reports the result of an earlier update.

`POST` returns 202 and works in the background. It is refused with 409 `update_jobs_running` while an analysis is queued or running, because the switch stops the worker. It first downloads the release's `Cytellect-update-<version>.json` and its `.sig` and verifies the signature with the built-in public key ([data protection](security.md#windows-local-mode), [release signing](release-signing.md)); a missing or invalid signature, a manifest for another version or another installer stops here (`failed`, for example `update_signature_missing`, `update_signature_invalid`, `update_manifest_version_mismatch`). Only then does it download the installer from GitHub's release hosts, require the SHA-256 and size the manifest states, check the SHA-256 again immediately before running it, and run it silently into the same folder. The installer prepares the new version beside the current one and passes all of setup's checks before the shortcuts change. If any of this fails, the current version keeps running (`failed`); the downloaded installer and partial files are removed, and a hung installer is stopped with its children after an hour. How the installer ended is recorded in `updates/state.json` and returned by `GET`: Windows could not start it (`update_installer_launch_failed`, `stage` `launch`), it was stopped after the hour (`update_installer_timeout`, `stage` `timeout`), or it exited with a code other than 0 (`update_install_failed`, `stage` `exit` and `exit_code`). Failures before the installer runs carry no `stage`. Setup writes its log to `updates/installer.log` (`/LOG`), replacing the previous one; the file stays on this PC, is kept when downloads are removed, and nothing reads or sends it. If an analysis started while the installer ran and does not finish within ten minutes, the switch waits for the next start instead (`installed`, `update_jobs_running`): the shortcut already opens the new version, which reports `updated` when it starts. From the last check for analyses until the launcher stops, other changing requests are refused with 409 `update_switching`, so no analysis can start and then be stopped. Otherwise the launcher stops and a relauncher, run with the previous version's interpreter, copies `data/cytellect.sqlite` with SQLite's backup API, starts the new version and waits up to five minutes for it to answer `/v1/local/setup` with its own version. If it does not, the relauncher stops it, restores the database copy and the previous shortcuts, and starts the previous version (`rolled_back`, `update_new_version_failed_to_start`). Every failure path still restores the shortcuts and ends with the previous version running. The relauncher waits for the stopped new version to exit and tries the restore five times; if the file stays locked, it writes `updates/rollback/pending.json`, and the previous version restores the copy at its next start, after taking its runtime lock and before opening (and migrating) the database. A start that still cannot restore it stops with the ordinary start failure instead of opening the newer database. A previous launcher that does not exit within ten minutes of its stop request is stopped with its children and started again (`update_previous_did_not_exit`); the relauncher, which the previous launcher started, is spared together with its own ancestors (on Windows the virtual environment's redirector) and descendants, and waits until the stopped launcher has exited before it starts the previous version. A copy that could not be restored stays in `updates/rollback/`; otherwise none is kept. Image files are not copied. The trust in a release is described in [data protection](security.md#windows-local-mode).

A version opens only a database whose schema revision it knows. An older version started on a database that a newer version migrated (for example, after reinstalling the older installer) stops at start without changing the database; the update's rollback restores the copy taken before the switch, so it never meets this case.

The workspace banner that calls these routes ("更新があります") and the first-run screen are part of the cloud-account change (genellect/cytellect#156), and the two ship together; [Workspace update banner and cloud sign-in](#workspace-update-banner-and-cloud-sign-in) describes what the banner shows for each state and refusal. The 409 `update_switching` is answered only to other changing requests in the seconds before the launcher stops, and the workspace has no dedicated message for it.

The `windows-installer` job tests the update end to end with two versions built from the same commit: a generated release list on `127.0.0.1` is offered, downloaded, verified, installed and switched to, and a second run, on port 8791 instead of 8765, whose new version exits at start returns to the previous version with its workspace. The relauncher starts both versions on the port the updated launcher listened on (`--port`); the shortcut keeps the default. The generated release is signed by `packaging/windows/update-test/sshsig_test_signer.py` with a key made for that run, and the hook below lets only the tested copy trust its public key. Before that, the same copy without the test key (as distributed) is checked against its built-in key: with the owner's key built in (from 0.1.0-local.21), offline it answers `idle` without an error, and the newer release, signed by another key, is offered but its update fails with `update_signature_wrong_key` before any installer is downloaded, leaving the shortcut on the current version; with an empty built-in key it must answer `unsupported` with `update_signing_key_missing` for the newer release and refuse the update with 409 `update_unsupported`, and offline it answers `unsupported` without an error; the update and rollback runs log that the test key is in effect. After the built-in key check and before the update, a release signed with another run key whose "installer" is a generated file with the MZ and PE signatures and an invalid optional header (not a runnable program; with a text file instead, the state stayed `installing` for 300 s on an unattended runner, likely because a file without the MZ signature is taken for a 16-bit program, which was not verified), must fail with `update_installer_launch_failed` at `stage` `launch`, keep the current version and its shortcut, and leave no downloaded file (genellect/cytellect#284); timeouts and non-zero exits are tested in `tests/test_app_update.py`. The redirection to the local list, the test key and the failing start come from `packaging/windows/update-test/cytellect_ci_update_hook.py`, which the test copies with a one-line `.pth` file into the previous version's site-packages. It is not in the ZIP or the installer (a test checks that nothing under `packaging/` is), so a distributed copy always reads GitHub's releases. After the switch, the job also checks that the starting tab's revoked cookie is refused with 401 and that `POST /v1/local/session` renews it; it drives no browser, so the banner's recovery itself is tested in `apps/web/tests/cloud-account-local.spec.ts`.

The shortcut, the relauncher's commands and the worker run Python with `-E`, so a researcher's own `PYTHONPATH`, `PYTHONHOME` or other `PYTHON*` variables cannot change the installed application. Cytellect needs none of them; bytecode is disabled with `-B` and the worker inherits both flags.

### Application updates and storage

Use the same installation destination for updates. The default is
`%LOCALAPPDATA%/Cytellect`; a different destination creates a separate installation.
Application versions have separate source/virtual-environment directories, but
share the pinned Fiji runtime when its lock is unchanged and the Python runtime
when its composition is unchanged. Updating the application alone does not
download another Fiji. Initial setup and changed dependencies can require network
access; analysis jobs never install dependencies.

The update-storage source increment records successfully checked installations
and retains the current and previous successful application. Only older,
recorded, byte-identical trees are eligible for removal after the replacement's
Python GUI and Fiji numerical launch checks succeed. A new setup failure before
that point leaves previous generations intact. The setup window reports retained
application count and reclaimed bytes. Research data under `data/` is never part
of this collection.

Running versions, modified files, unproven incomplete directories and any reparse
point are preserved. Setup is serialized; managed launches and collection share
an OS-released installation lock. A native Windows process-SID inventory checks
user processes and executable interpreter candidates; an unreadable relevant
process disables collection. The retained applications keep their referenced
Fiji/Python/bootstrap runtimes. Newly installer-created runtimes and reused
runtimes whose complete inventories match pinned input proof can enter the
ownership ledger. A receiptless failed app can be collected only from verified
release/wheel declarations. Other unknown installations prevent shared-runtime
collection because their references cannot be established.

New package installations disable persistent uv caching. Known downloaded
Python/uv ZIPs are retained only while a retained app refers to them; their
recorded hash must still match before removal. Old unregistered caches, modified
archives and incomplete transfers are left in place and reported. This is a
bounded policy for managed successful updates, not permission to delete arbitrary
old files. The stable `Cytellect` shortcut is updated only if it belongs to this
installation. Historical version-specific shortcuts are not silently adopted.
New links are staged before replacement; a later setup failure restores the
prior link if it still matches this setup's write. Initial app ownership requires
the release manifest and installed wheel RECORD files; unrelated files are not
adopted by taking a whole-folder snapshot. Collection journals removal intent
before deleting and can recover a verified partially removed tree after interruption.

The collector's scratch-directory tests include three different application
versions, a failed third setup, one shared Fiji acquisition, active/modified and
unknown trees, junction rejection, referenced runtimes and archive ownership.
Those controlled-download tests do not replace actual installed-release checks.
The immutable published versions retain their original storage behavior.

### Windows application control

An observed local setup attempt was blocked by Windows Smart App Control
(`VerifiedAndReputableDesktop`, error 4551). Code Integrity events identified an
unsigned Python virtual-environment launcher created by the pinned `uv`, not
`uv` itself or the managed base interpreter. The dependency stage did not
complete and no accepted installation was recorded. This is separate from
installation on GitHub's Windows runner; successful CI cannot establish that a
laboratory's application-control policy permits the package.

Do not disable application control, unblock or relocate executables to work
around this result. Keep the failure state and ask the workstation administrator
to review the distribution under the laboratory's software policy. A signed,
policy-compatible Windows distribution is not currently provided. These events
identify a policy rejection, not a finding of malware or its cloud-reputation
cause.
SmartScreen's 「Windows によって PC が保護されました」 is different: the user guide says to press 「詳細情報」 and then 「実行」, which allows this one run and changes no security setting (owner decision, 2026-10-30). Smart App Control offers no such choice; the guide asks users to contact the owner, and stage 0 records it.
See [Microsoft's policy and event-log definitions](https://learn.microsoft.com/en-us/windows/apps/develop/smart-app-control/test-your-app-with-smart-app-control#checking-event-logs).

The installer does not by itself satisfy requirement I1. It is unsigned (D4 below), and it still installs third-party wheels whose
native libraries are not all signed. Whether SmartScreen and Smart App Control allow
it can only be learned on real laboratory PCs.

#### CI audit of Smart App Control's rules

The `windows-sac-audit` CI job ([CI](ci.md#smart-app-control-の監査)) shows, before anyone tries a laboratory PC,
which files Smart App Control would block. Windows Server has no Smart App Control, so the job deploys
equivalent App Control policies in audit mode with `CiTool`: Microsoft's signed
`SmartAppControlAuditNoISG.bin` (signature rules only) and the built-in example `SmartAppControl.xml` with ISG
(cloud reputation), made unconditional so that it applies on Server. An unsigned probe executable must be
audited, or the job fails. It then installs into `%LOCALAPPDATA%\Cytellect`, opens the launcher window and a
workspace, detects nuclei in BBBC013 A01 with Fiji in the worker, exports, uninstalls, and lists Code
Integrity events 3076/3077 (and 3033/3034/3089, script events 8028/8029) per file, with paths relative to
the install root. The count allowed by ISG is reported only when the probe shows both policies active;
otherwise it is marked not verified, so a policy that failed to deploy is not read as reputation. Findings do
not fail the job.

First result (2026-10-30, Windows Server 2025 build 26100, runs 41032300443 and 41036651806): without ISG,
Code Integrity would block 173 Python extension modules and DLLs from PyPI wheels (numpy, scipy, pandas,
scikit-image, matplotlib, pydantic-core, Pillow and others), the TensorFlow JNI and TurboJPEG DLLs that
Fiji's Java plugins unpack at run time, all four Inno Setup executables (the installer, its extracted loader,
the uninstaller and its temporary copy) and `uv.exe`: 182 entries in all. With ISG, 53 were allowed by
reputation (pandas, part of scikit-image, TurboJPEG, MarkupSafe, psutil) and 129 remained, including scipy,
numpy, the TensorFlow JNI DLL, `uv.exe` and every Inno Setup file.
python.org's runtime (Python Software Foundation), the Azul Zulu JDK and Fiji's launcher are signed and were
not audited. No script event was recorded; Smart App Control's example policy disables script
enforcement.

Limits: the list without ISG is a worst case; the ISG list reflects the runner's reputation lookups on that
day, which change over time and may differ on a Windows 11 client. Smart App Control's evaluation mode
(which can switch itself off or on), SmartScreen, Mark of the Web on a downloaded installer and a real
user's dialog are outside this audit. Only the real-machine checklist below decides.

### Real-machine checklist (stage 0, acceptance E1)

Record each item per PC (Windows edition and build, Smart App Control state from
Windows Security → App & browser control, signed or unsigned installer, result).
Change no security setting, and do not unblock or move files.

1. Download `Cytellect-Setup-<version>.exe` in Edge from the release page. Note any
   download warning and its exact wording.
   Follow the [user guide's integrity check](install-windows.ja.md#2-ダウンロードと確認) against the signed manifest and note whether the built-in `ssh-keygen` accepts `-Y verify`.
2. Open it from the Downloads folder. Note whether a SmartScreen or Smart App
   Control dialog appears and whether the dialog offers a way to continue.
3. If it runs: install with one click, time it, and confirm that the browser opens
   the workspace and that Desktop and Start menu shortcuts exist.
4. Open the BBBC013 practice ZIP from the [public-image guide](quickstart.ja.md) and
   detect nuclei in one field.
5. Close the launcher, open **Cytellect** from the Start menu, and confirm the
   workspace returns. Run the installer again and confirm it finishes.
6. Note whether PowerShell runs in ConstrainedLanguage mode (`$ExecutionContext.SessionState.LanguageMode` in a PowerShell window) and whether Smart App Control or WDAC allows the unsigned `.ps1` scripts that the installer unpacks and the unsigned native libraries (`.pyd`, `.dll`) of the bundled wheels. A block here appears as an installer failure or as a launcher that does not start.
7. If anything is blocked: export the Code Integrity events (Event Viewer →
   Applications and Services Logs → Microsoft → Windows → CodeIntegrity →
   Operational, events 3033, 3034, 3076, 3077 and 3089) and record which file was
   blocked, without research file names or paths in shared reports.
8. Uninstall from Settings → Apps, choose to keep data, and confirm that `data/`
   remains under `%LOCALAPPDATA%\Cytellect`.

Distribution (D4, owner decision 2026-10-30): stage 0 uses the unsigned installer and
records how SmartScreen and Smart App Control treat it. If Smart App Control blocks it,
free distribution through the Microsoft Store is tried first; a paid code-signing
certificate is compared only if that is not enough. Passing CI on GitHub's runner is not
this evidence.

## What stays the same

The Web components call the same versioned API contracts. Local delivery adds a same-origin static Web build and explicit loopback startup; it does not fork segmentation, measurements, statistics, masks or exports. Standard Vercel builds retain the public sample viewer and never connect to localhost implicitly.

The local launcher uses the same pinned Fiji/Java/model and Python lockfiles. Its worker runs several fields at once (`CYTELLECT_WORKER_CONCURRENCY=auto`: 1–4 from the PC's memory and cores) and keeps its analysis processes and Fiji JVM for a run instead of starting them for every field. With two or more slots, adding images or sending a message to the AI lets up to two idle slots start the engine before the run (one slot always stays free) and keeps an engine started earlier warm, using only the bundled public check image (#317). Installation downloads are separate from analysis. The worker must not fetch dependencies/models during a job. A later cloud deployment can replace database, file storage and dispatch adapters without changing scientific definitions or the browser editing workflow.

The Windows launcher does not install a firewall rule or inherit Compose's `network_mode: none`. Its worker is not isolated from the network at the operating-system level. The application accepts only registered recipes, verifies installed plugin/model hashes and invokes fixed local Java/Python entry points; it does not accept submitted code, model URLs or remote image URLs. Browser same-origin checks and a no-external-request browser test are separate evidence from OS-level egress denial. The offline Linux container remains the verified egress-isolated deployment option.

### Faster calculation

Since 2027-01-01 the PC edition uses the [faster ways to calculate](methods.md#faster-ways-to-calculate-the-same-2027-01-01):
the automatic background, the start of Fiji, and the numbers after a corrected outline. The results are the same as before.
The start of Fiji changes in the EXE and Docker editions only: the Store package already ships the prepared parts.

- A correction of an outline is one request. The next outline can be drawn while one is saved, and undo and redo can be
  pressed several times in a row. When a correction is refused, the drawing stays and the reason stands at the foot of
  the image; nothing of it is saved.
- The numbers of a correction are calculated in the program that serves the screen, not in a job of the worker. So the memory limit of a
  job (4 GiB) does not hold for it. What a correction on a large image needs on a PC with 8 GB was not measured.
- In the EXE edition the first start of Fiji prepares its parts in `engine-cache/` in the data folder (79 MB on Windows). If that is
  not possible, Fiji starts as before, and the engine record of the result says `"prepared_engine": "not-used"`. The image of the
  Docker edition ships these parts. If one of them was changed, a detection stops with `fiji_artifact_hash_mismatch`.
- If a difference is suspected, one installed EXE edition can go back to the earlier ways: set the environment variable
  `CYTELLECT_FAST_PATHS` to `,` (a comma; Windows treats an empty value as unset) and start Cytellect again. The Store edition
  ignores such variables and keeps its two faster ways until a new version.
  For the Docker edition the variable has to stand in `compose.yaml`, under `environment` of both `api` and `worker`.

## Local security and retention

This is a single-OS-user application, not isolation between multiple people who share one operating-system account. Other processes with local loopback access are inside its trust boundary. Protect the OS account and data directory accordingly. It is not a LAN or public server.

The service binds only `127.0.0.1`, normally port8765. It validates the literal Host and Origin, rejects cross-site browser requests and forwarded host headers, and prevents framing. It does not trust DNS aliases or bind to `0.0.0.0`. A local-only same-origin POST establishes an HttpOnly, SameSite=Strict session; tokens are not placed in URLs, browser storage or logs. Cloud-mode applications do not expose this bootstrap endpoint.

Originals and derived files remain in the chosen private runtime directory, outside the source checkout and installation files. Explicit user activity controls the24-hour expiry; polling does not renew it. Access to expired work is denied. While the launcher is open, the worker performs physical cleanup; if it is closed or the PC is off, physical deletion resumes at the next launch. This limitation is disclosed before upload. Local installation does not provide remote deletion of a powered-off disk.

Closing the launcher stops computation and revokes its local-owner sessions. A subsequent launch can reopen that owner's unexpired work. Cleanup, stop/restart, quota and partial-job behavior must be verified on the installed copy, not only the development environment.

### Stop and restart (停止と再開)

Every stop of the launcher is recorded in `local-stop.json` in the data folder (`data/`), next to `local-owner` ([genellect/cytellect#284](https://github.com/genellect/cytellect/issues/284)). The record holds a schema, a state, one reason code and the time in seconds; no file name, instruction text, path or pixel, and never exception text. Only the launcher that holds the runtime lock reads or writes it, so a refused second launch leaves the running launcher's record alone. It is written by replacing the file atomically; a write that fails never blocks a start or a stop.

| Code | Stop path | At the next start |
|---|---|---|
| `launcher_closed` | 「停止して閉じる」, the window's close button, or Ctrl+C in the command-line launcher | Nothing is shown |
| `update_switch` | The in-app update stops this version before the relauncher starts the next ([In-app update](#in-app-update)) | Nothing is shown |
| `local_worker_stopped` | The worker exited a third time (it is restarted twice; the limit is unchanged) | 「前回の停止：計算処理の停止 · 日時」 |
| `local_worker_start_failed` | The worker could not start, at the launch or at a restart | 「前回の停止：計算処理の起動失敗 · 日時」 |
| `parent_process_gone` | The Windows virtual environment's redirector that owns the launcher disappeared | 「前回の停止：起動元のプロセスの終了 · 日時」 |
| `server_stopped` | The server ended although nothing asked it to stop | 「前回の停止：サービスの停止 · 日時」 |
| `unhandled_exception` | Any other exception while starting or serving | 「前回の停止：予期しないエラー · 日時」 |
| `unrecorded` (read only) | No stop was written: the process was killed (Task Manager, `TerminateProcess`, a SIGTERM that uvicorn re-raises after its shutdown in the command-line launcher), the PC lost power, or the record is damaged. At each start the launcher marks the record `running`; a start that still finds `running` counts the previous run as an abnormal stop | 「前回の停止：理由の記録なし」 |

After an abnormal stop, the next start shows the line once in the launcher window, below its status, and the workspace shows the same line at the top until it is closed. The workspace reads it from `GET /v1/local/previous-stop`, which answers only this PC owner's session (401 otherwise, 403 off the loopback origin) with `{abnormal, reason, time}`; it is not part of the published OpenAPI contract. The command-line launcher prints the code instead. The stop paths themselves, including the worker's restart limit, are unchanged; the record is for finding the cause of a stop such as the `Failed to fetch` of #284, which has no recorded cause yet.

The workspace separates the three ways a request can fail and does not ask for a page reload for any of them:

- **No answer** (the request was not sent, or its answer was lost): 「ローカルのサービス：接続なし」 with 「再接続」 and 「再開には、デスクトップの「Cytellect」の起動が必要です。」. The workspace checks `/v1/local/setup` again every 5 seconds. A request without an answer is never sent again automatically, because the service may have accepted it.
- **Ended session** (401 `session_required`, for example after the launcher was restarted): the API client opens a new session with `POST /v1/local/session`, as the workspace's opening does, and sends the same request once more. A 401 is answered before the route runs, so nothing was written. Requests that meet a 401 together share one renewal. Only a page that has already used a session renews it; a page without one starts it from 「解析を開始」, and the session routes themselves (and an explicit `DELETE /v1/session`) are never renewed. If the second answer is still 401, the workspace shows 「作業画面のセッション：終了」 with 「再接続」.
- **Wrong origin** (403 `local_origin_required`, or a page that is not on the loopback address): 「ローカルのサービス：接続の拒否」 and 「作業画面には、デスクトップの「Cytellect」から開いた画面が必要です。」, without a button.

Once the service answers again, the workspace re-reads the rows and fields (the runtime's `reconnected`, the same reading as 「再読み込み」). The [imports](generic-regions.md#imports) that stopped go on: files from where each stopped, as long as the page still has them, and a reading from where it is. After a reload the page no longer has the files; choosing them again goes on with the same import, so no image is made twice. Nothing else is sent again by the reconnection. A new workspace the researcher started, with nothing saved yet, stays as it is: the reconnection never opens the workspace that was open before it.

Windows virtual environments may run a redirector executable and a separate Python interpreter. The interpreter watches that redirector's PID and creation time; losing it stops the local server. The worker reports its actual process identity over a private pipe, so stopping or retrying a worker also terminates its interpreter, not just its redirector. Ordinary setup shells are not lifetime owners and may exit after opening Cytellect. Tests cover abrupt redirector termination and bounded worker recovery with a real Windows stdlib virtual environment.

Worker identity and parent monitoring start before scientific-library initialization. The15-second process handshake does not impose a15-second limit on cold font or scientific imports; jobs stay queued until initialization finishes. Matplotlib configuration and font caches use the private runtime temporary directory. Parent disappearance during initialization still stops the worker, and ordinary job/Fiji shutdown retains its supervised termination behavior.

## Build and installation evidence

Developers build a local-only Web export with `pnpm --filter @cytellect/web build:local`. For a reviewed clean commit, run:

```sh
uv sync --locked --group build
uv run --no-sync python -m hatchling build -t wheel -d /absolute/outside/checkout/wheels
uv export --locked --no-dev --no-emit-project --no-header --output-file /absolute/outside/checkout/requirements.txt
python scripts/build_local_bundle.py --version 0.1.0-local.12 --output /absolute/outside/checkout/Cytellect-0.1.0-local.12-windows-x64.zip --runtime-data /absolute/outside/checkout/windows-tcltk-9.0.4-data.zip --wheel /absolute/outside/checkout/wheels/cytellect-0.1.0-py3-none-any.whl --requirements /absolute/outside/checkout/requirements.txt
```

The required runtime data ZIP is prepared on a Windows builder by `scripts/prepare_windows_runtime_data.ps1`, with an explicit Python, cache, fresh scratch directory and exclusive output path. It uses the fixed official MSI in administrative extraction mode and verifies the fixed PSF inputs; it does not install MSI components on the researcher's computer. The release workflow contains the complete invocation. See [runtime composition and notices](windows-runtime.md).

The builder rebuilds the Web export and packages tracked allowlisted source files, static output, a normally built source-matched wheel, hash-preserving production requirements and the exact reviewed data-only Tcl/Tk asset. Every entry receives a SHA-256 in `local-release.json`; the archive receives a separate checksum. Redistribution-cleared public demo derivatives, their attribution and hash allowlist are included. No `.env`, database, virtualenv, unpublished research image, private study input, runtime output or developer cache belongs in this package. The installation bootstrap verifies this manifest before copying files. The consumer creates a signed standard-library virtual environment and installs wheels by hash; it does not run an editable project build or download an isolated build interpreter.

The installer is built on a Windows builder from that ZIP:

```sh
python scripts/build_windows_installer.py install-inno --dest /outside/inno --cache /outside/cache
python scripts/build_windows_installer.py build --release-zip /outside/Cytellect-<version>-windows-x64.zip --output-dir /outside/installer --work-dir /outside/work --cache /outside/cache --iscc /outside/inno/ISCC.exe --pip-python <python with pip>
```

The builder accepts the ZIP only when its `.sha256` file and every manifest entry match, reads the uv, Python and Fiji pins from the release itself, downloads them into a content-addressed cache and keeps only copies whose digest matches. `pip download --require-hashes` fetches the CPython 3.14 Windows wheels of the locked requirements; the builder then requires exactly one Windows-compatible wheel per requirement, with a hash listed in the lock. It scans the payload for OpenAI keys, Modal tokens, GitHub tokens, private keys and setting files that hold credentials, reporting rule counts only, and refuses a payload above 1.9 GiB. Inno Setup 6.7.4 is installed for the current user from its pinned SHA-256. The outputs are the installer, its `.sha256` file and a receipt (`Cytellect-Setup-<version>.json`) with the source, both checksums, the bundled counts and `signed`. With `--corresponding-source`, which the release workflow always passes, it also writes `Cytellect-<version>-gpl-sources.zip` and its `.sha256` file: the source of exactly the bundled version of every component whose license requires source (GPL, LGPL and similar), each downloaded against the SHA-256 pinned in `engines/fiji/corresponding-source.lock.json` or `uv.lock`. The obligations are derived from the bundled bytes and must match the lock. A component without a pinned source fails the build unless `engines/fiji/source-exceptions.json` lists it with the same SHA-256, a reason and its upstream source location (owner decision of 2026-10-30); an exception that no longer matches the bundle fails it too. The installer's `licenses/` and the receipt name the asset and its hash; the installer itself carries no source ([third-party software](oss.md#corresponding-source-for-gpl-and-similar-licenses)). CI builds without the option say in `licenses/` that they must not be distributed.

Code signing is a hook; stage 0 is unsigned (D4, [checklist](#real-machine-checklist-stage-0-acceptance-e1)). `--sign-command "<signing command with $f>"` (or `CYTELLECT_SIGN_COMMAND`) is passed to Inno Setup's `SignTool`, which signs the installer and its uninstaller; without it nothing is signed and the receipt records `"signed": false`. No certificate or secret exists in this repository or its workflows.

Installation tests use an isolated directory under the task's scratch workspace. They must not overwrite a user's existing software, data or shortcuts. The `windows-installer` CI job (`packaging/windows/smoke.ps1`; on `main` and manual runs, like `windows-installed`) builds the installer and, with a dead proxy so that any download would fail, checks: refusal of a foreign destination without changes, a fresh silent installation with shortcuts and the Windows Apps entry, no credential-shaped content in the installed folder, start, session, workspace and an offline update status, uninstall refusal while running, re-runs while running and after stopping, uninstall that keeps data and a reinstall that keeps the workspace, uninstall with data deletion, an installation killed at the dependency stage that the next run completes, and migration of a published 0.1.0-local.20 ZIP installation with its workspace. It does not show a dialog to a person, so the Japanese messages, the browser opening and SmartScreen behavior remain real-machine checks. Acceptance includes an actual pinned-Fiji run, a browser upload/edit/export flow, hostile-origin denial, shutdown, restart and expiry. The release report records commit, archive checksum, platform, passed checks and known limitations. Publishing a ZIP is not evidence that installation succeeded.

The **Prepare Windows release** workflow is dispatched against `main` with a unique `0.1.0-local.N` version and, optionally, the full SHA of the `main` commit to release (`commit`; empty means the current head, otherwise the head or one of its ancestors, see [release signing](release-signing.md#4-配布する)). It requires successful Python, Web, Fiji/browser, Windows lifecycle, ZIP installation, installer and full Windows Python3.14 compatibility checks on that exact commit, checks out only that commit, builds an immutable bundle, the installer and the corresponding-source asset from it, and performs fresh and repeat silent installation with the installer, without network access. For a release including area-only measurements, display receipts, paginated figures and native recipe guidance, all twenty-seven browser cases must pass against that installed copy: the published GFP path, imported/manual generic regions, one/two-channel nuclear detection with correction and batch reuse, declared independent/paired comparisons with ZIP replay, planning adoption into actual image/metric choices and a descriptive figure, strict saved-plan import, batch-registration recovery after a lost success response, historical source/mask review, shared registration metadata, saved unit/sample/field hierarchy, area-only revision/export/replay, calibrated-area comparisons, planning2.1 adoption, two exact preview/range workflows, paginated figure recovery and two native recipe/channel guidance workflows saved field-quality navigation and two protected-input/stable-field workflows, plus common-statistics and association figures with edited SVG/PDF downloads. A skipped, failed or flaky case blocks the draft. The tests use the local session and the installed interpreter, with an explicit same-origin loopback API and separate private data directory. They do not create invitations or fall back to developer Python.

The fourteen required specifications contain one local-package case, two generic-region cases, three nuclear/comparison cases, three planning/batch-registration cases and one case each for source review, shared metadata and comparison hierarchy, three area-only cases, two display cases, one paginated-output case two native recipe/channel cases one field-quality case and two draft-navigation cases, plus one complete common-statistics case covering multi-group parametric/rank tests, paired Wilcoxon, Pearson/Spearman, distribution variants, vector exports and source CSV downloads. The integrated workspace additionally verifies registered BBBC007 originals through installed Fiji, a saved independent-unit comparison through graph editing and replay, and the two-screen comparison of two groups over three runs of registered public JUMP Cell Painting images (goals C1, which makes the installed run the C11 acceptance); it checks the workflow and the direction of the descriptive result, not detection accuracy. The planning/batch specification uses registered public BBBC013 DRAQ pixels; repeated images test filename mapping and idempotent retry only, without claiming another stain or biological replication. The workflow requires exactly twenty-seven completed cases and retains failures instead of accepting an incomplete subset.

The additional `scripts/verify_installed_regions.py` gate runs with the installed Python, checks the complete source manifest and imported module locations, and compares the running server's exported source identity. Its module-hash receipt explicitly includes planning, plan adoption and the planning API alongside measurement, detection, comparison and replay code. Four generated regions yield signed background-corrected values A=[−3,−1], B=[2,0]. Welch and paired effect, standard error, degrees of freedom, p-value and confidence interval are checked with elementary closed-form references independently of SciPy's t-test functions. The same installed harness checks exact Mann–Whitney U (p = 1/3) and perfect four-unit Spearman association (p = 1/12) against independent combinatorial references. It verifies editable SVG text and embedded PDF fonts, then downloads every figure source file, verifies ZIP hashes and remeasures explicit raw originals through the saved-mask replay. The generated values verify calculation and packaging, while published microscopy verifies the image/browser paths; neither supplies biological replication or validates a private study.

Only the ZIP/checksum and small, separate acceptance receipts become workflow artifacts. Receipts identify the exact source, archive and acceptance-script hashes, test counts, numerical checks, replay and clean stop. Raw browser reports, logs, session information, uploaded images, screenshots and generated workspaces are not CI artifacts. Any image of a figure that is reviewed separately must retain its own public/generated source and scope. A Japanese or mixed-script figure requires an installed font covering its literal labels; failure is retained and blocks acceptance, rather than replacing labels or silently dropping glyphs.

Passing these checks creates a **draft** GitHub prerelease; it does not automatically publish a download or certify private-image validity. The draft is not created without `Cytellect-<version>-gpl-sources.zip` matching its checksum and the installer receipt, and a draft whose asset list lacks it after one more upload attempt is deleted. Review actual installed/browser evidence and scientific limitations before publication. The local.11 release passed these gates on its recorded CI attempt; it does not retrospectively expand local.10's evidence. Existing versions must never be overwritten.

The current source distinguishes Windows application-control rejection (native
error4551, including a failed uv child launch) from an ordinary setup failure.
It emits only `windows_application_control_blocked`, displays a concise Japanese
explanation and stops repeated setup attempts in that window. Other failures and
cancellation retain the ordinary retry path. Synthetic Windows process tests
check classification and output redaction; they do not establish that a blocked
dependency can run. This correction is not part of the immutable local.11 package
and requires a separately accepted release. No OS protection is disabled.

## Later hosted execution

Preserve the browser workflow and shared analysis packages. Hosted deployment adds a suitable persistent database, private artifacts, durable dispatch and same-origin/domain routing, with access/retention checks on the actual host. Cloud spend controls must not stop required deletion jobs. See the [cloud migration plan](drafts/cloud-migration/plan.md) (Japanese), [deployment](deployment.md) and [remaining gates](roadmap.md).

## Workspace update banner and cloud sign-in

The local workspace (genellect/cytellect#156) shows the in-app update from
`GET /v1/app/update`. It offers 「更新」 only when `available` is true, with
「後で」, which hides the offer (and the manual-installer notice of a version
without a signing key) until the launcher starts again: the browser keeps the
status's `launch` identifier and hides the offer while it is the same. Progress
and results are never hidden by 「後で」. From the click on, the same line shows
the stage: 「更新：受付」 until the first state is read, then 「ダウンロード中」,
「インストール中」 and 「再起動中」, each with 「更新後の再開先：この画面」, and
「更新：完了（版）」 (genellect/cytellect#284). After
`POST`, it re-reads the state every 3 seconds until the state is `idle`,
`installed`, `updated`, `failed`, `rolled_back` or `unsupported`, waits through
the restart's dropped connections, and stops after 20 minutes with a message
to reopen Cytellect. The stopping launcher revokes the local sessions, so the new
version answers that tab with 401: the banner opens the session again with
`POST /v1/local/session`, as the workspace does when it opens, and goes on reading
the state (at most three times). If the session cannot be opened again, it asks to
reopen the workspace (「作業画面を開き直してください」) instead of waiting out the
20 minutes. A settled state that the installer keeps (`updated`,
`installed`, `failed`, `rolled_back`) is shown once per occurrence, remembered
in the browser; `installed` is not shown once the running version is the latest.
The `error` code appears only under 詳細, followed by `stage` and `exit_code`
when the installer stopped (for example `update_install_failed stage=exit exit_code=1`).
A 409 `update_jobs_running` shows 「解析の実行中のため、更新は開始していません。」
before the offer and keeps the button; the analysis is not stopped. A second click
sends nothing while the first is under way, and `update_in_progress` (an update
started in another tab) reads that update's state at once, shows its stage and
follows it. `update_not_available` re-reads the offer and shows 「新しい版：なし」;
`update_unsupported` shows 「この版の更新には、cytellect.app の新しい版のインストーラーが必要です。」,
or in the Microsoft Store package 「Microsoft Store 版の更新には、Microsoft Store が必要です。」;
both lines can be closed. The Store package (`store`) shows no update notice. A version without a signing key shows
「新しい版（…）があります。cytellect.app から新しい版のインストーラーをダウンロードして開いてください。」 with the release notes and no button. The release-notes link is shown only
for a page under `https://github.com/genellect/cytellect/releases/tag/`. Cloud
sign-in for GPU inference and analysis proposals uses `/v1/account/*`; see
[install-windows.ja.md](install-windows.ja.md) and [cloud-gpu.ja.md](cloud-gpu.ja.md).

Every change to `settings/cloud-account.json` made after waiting for the cloud
service is a compare-and-set (`CloudAccount._commit`): under one lock the record
is read again and written or deleted only if its state, address, service,
`sent_at`, `request_token` and device token still equal the record the request
started from. This covers the status check (expiry, revocation), the access
request check (`none`, revocation), sending a code, every verification outcome
(sign-in, remaining attempts, revocation, pending approval), a lapsed code and
the deletion after logout. A request that another tab overtook leaves the newer
record and reports it.

## Workspace entry and Desktop acceptance (2026-10-06)

In local mode and with a loopback API, `/workspace` opens the single analysis
workspace. On the public site `/workspace` redirects to `/demo`, which runs the
same workspace serverless with registered public images and no image upload
([public demo](showcase.md)). On the public site `/` is the
landing page with downloads (`/product` redirects there); GA4 is limited to the
public pages listed in [security](security.md). Installations on the user's own
computer (the Windows package and Docker Desktop, whose analysis API is on a
loopback address) open the workspace at `/` as well, so their launchers are unchanged. The previous detailed
screen is retained at `/legacy` only in local mode or with a loopback API origin.
Public builds return 404 there, including future remote-API builds. An authenticated session is
required before the configured new workspace loads private data. Windows uses
its local-session exchange; Docker uses the existing one-use invitation exchange.

For Docker Desktop, run `scripts/docker-desktop.ps1 Start`. `Open` starts the
existing installation and opens `http://127.0.0.1:3087/`; `Stop` preserves its
private Docker volume. Never use volume deletion to update this installation.
Fiji is installed in the versioned worker image and reused through Docker image
layers; web/API updates do not fetch a new Fiji distribution automatically.

An operator may enable the approved proposal relay with `-ProposalConfig` pointing
to a JSON file **outside this repository**, containing `url` (the approved HTTPS
origin) and `tokenFile` (an absolute, outside-repository device-token file). Only
the API container mounts this token. The browser and analysis worker do not receive
it, and the analysis worker remains offline. This file must not contain the OpenAI
key or the Worker administrator token. Start/Open/Stop should use the same config.
The API forwards a proposal only after the user confirms the displayed transmission
scope. See [proposal deployment](proposal-deployment.md) for the separate production
budget and overrun reconciliation. A failed request is never billed again without
an explicit retry; the UI warns that retrying may incur another charge.

Public-data/browser acceptance and Windows archive acceptance are recorded against
the exact release commit. These checks do not establish private-image validity,
Windows application-control compatibility on every device, or human usability.

### Failed installation recovery

The offline installation check uses the registered public BBBC013v1 A01 DRAQ
image and a minimal exact arithmetic array. It checks runtime execution, not
biological accuracy. Compilation and execution each have 300 seconds;
only transient native failures receive one retry. The parent budget is the
same two attempts plus 120 seconds (1320 seconds), including cleanup and startup.
The fixed Java runtime ignores inherited Java option variables.

`logs/setup-check-latest.json` records each attempt, native exit code, duration
and fixed error hints, including an initial failure when the retry succeeds.
`setup-check-last-failure.json` retains the most recent failed check, and
`setup-latest.json` records the setup phase and cleanup result. The last ten
`setup-<attempt-id>.json` reports (at most 64 KiB each) retain successful and failed
runs, version/commit, OS build, initial free bytes, phase timings, storage errors,
and that run's analysis-check details. Diagnostic I/O failure does not replace
the first execution code. Reports contain no native output, command arguments
or research paths.

After Java exits, a Windows sharing violation (32/33) while deleting its own
temporary files is retried for at most 10 seconds per directory. This covers
the reproduced `tensorflow_jni.dll` cleanup failure without rerunning detection.
Persistent locks are recorded as deferred `fiji_temporary_cleanup_failed` events;
they do not invalidate a successful analysis or replace its first execution error.
Scratch creation journals are locked first, then written before mkdir, and stay
protected by OS locks while an engine owns them; recovery leaves an empty or
unreadable journal in place. Redirections (symlinks, junctions) are refused at and
below the scratch scope root, not above it, so a profile folder moved with a
junction does not stop setup. Setup retries recovery on its next run. Worker cleanup
also reaps unlocked, journal-owned scratch under `runs` on startup and at most
once per minute. Unknown folders, active owners and redirected paths are preserved.
Before another extraction, outstanding unlocked journal-owned trees are counted
across the setup-cache or worker runs scope. At 1 GiB or more, extraction stops
with `fiji_temporary_cleanup_pending`; recovery runs before the next capacity
check. This bounds repeated accumulation without turning a successful analysis
into a failure solely because its cleanup is deferred.

Setup journals its own new app and runtimes under `setup-cache/a-<id>` while
holding `setup.lock`. A failed attempt removes its owned incomplete app and
unreferenced new runtimes; an interrupted attempt is recovered on the next run. Items whose
removal is deferred are recorded in `logs/setup-latest.json`
(`storage_recovery_codes`, `storage_cleanup_types`). A runtime that an
unfinished attempt created and that is still present after cleanup may be partly
deleted. A reference from another app keeps it from being removed but does not
prove it complete, so it is reused only when it is already registered in the
storage ledger or matches the complete pinned inventory (`--verify-existing`);
otherwise setup stops with `fiji_runtime_recovery_pending`. When the unfinished
app of the same version could not be removed, setup stops with
`setup_cleanup_pending` instead of reporting a damaged download. Both stops, and
`fiji_temporary_cleanup_pending`, carry a fixed marker, so the setup window and
the installer show their own guidance. Removal clears
the ReadOnly attribute of owned files first. The installation check requires
175–700 nuclei in the bundled public BBBC013 image (350 on Linux); the band only
catches a broken runtime and is not a measure of detection accuracy.
Each cleanup item is independent, so a locked scratch file does not prevent app
or runtime rollback. Empty directories left between creation intent and the
owner marker, or after the last marker unlink, are recoverable.
Completion receipts are published atomically from the owned scratch area. A
receipt written just before interruption protects the checked app; the next
setup finalizes its journal and removes only its proven ownership marker.
If interruption occurs after the storage ledger was committed, repeated runtime
claims are accepted only when their full inventory still matches the recorded
one. Changed or additional files are never adopted by retrying setup.
Validated, unregistered attempts of other versions are enrolled before the new
generation, then use the existing current/previous retention rule. Recovery errors
are retained as fixed codes instead of silently disappearing.
Pre-journal failed apps are collected only when their release identity and all
remaining release/wheel-declared members establish ownership and they are idle.
Recorded deletion proof survives partial removal. Reused, unregistered runtimes
can be enrolled only after a complete inventory matches pinned input proof:
Python and uv use the verified archive members; Fiji is reconstructed from its
fixed inputs for comparison without modifying the old runtime. Extra or changed
files prevent adoption and remain protected.
Unknown folders, existing apps, in-use files, redirected paths, data and settings
are preserved. A small ownership journal remains when cleanup is deferred.
The Inno temporary payload is released before showing the finished/failure page.
Rerun the same installer; another download is unnecessary.

### Optional lab retention policy

Windows setup asks how to keep workspaces. The default choice keeps them until
explicit deletion (`settings/retention.json`); unchecking it keeps 24-hour TTL
deletion. Once manual retention has been recorded for an installation it is not
reverted, even if setup is rerun with the other choice. Docker Desktop selects it
with `CYTELLECT_WORKSPACE_RETENTION_MODE=manual`. The mode is consistently
propagated to the child worker. Its API/UI reports no age
deadline; manual deletion, session expiry and job leases are unchanged. See
[Docker Desktop retention](docker-desktop.md#8-研究室で作業データを手動保持する)
for the durable mode marker, capacity responsibility and transition restrictions.
This is source implementation, not installed-copy or Docker delivery acceptance.
