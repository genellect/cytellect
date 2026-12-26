# Runtime and API

The Next.js UI renders images locally in a Konva canvas. It requests private previews directly from FastAPI with credentials, never through Next image optimization. FastAPI validates ownership before every image/mask/result read. SQLite contains workspace metadata, immutable scientific revisions, separate execution jobs and attempt leases. Files live outside the checkout in a private local volume. A separate worker claims one job and starts a supervised child process; Fiji Java runs only inside that process tree.

A revision snapshots input SHA-256, channel mapping, metadata, recipe, masks, exclusions and backgrounds. Edits create child revisions with an active-revision compare-and-swap. Reconfiguring gates/background/exclusions remeasures existing masks; changing nucleolar detection requires explicit resegmentation. Nuclear edits remove children of affected nuclei and require explicit review or redetection. Undo/Redo selects previous immutable revisions; previous statistics stay tied to their original revision.

The worker persists attempts under short internal IDs, renews a lease, enforces process-tree time/memory limits, rejects stale publication and records sanitized codes. A child watchdog terminates if its parent, lease or workspace is lost. Partial field failures remain visible and prevent statistics until explicitly resolved or excluded in a new revision. Retry retains scientific inputs and uses a distinct attempt directory.

## Who asks

[`principal.py`](../services/api/src/cytellect_api/principal.py) decides it for every request, in every version: `principal(request)` returns who asks, with the owner whose workspaces that opens, or refuses with 401 `session_required`. The PC and Docker versions and a laboratory's own server read the cookie of a session; the Web service reads the relay's statement and no cookie ([below](#the-api-of-the-web-service)). The routes and the upload guard ask this function. `tests/test_cloud_identity.py` finds any other place that reads the cookie, and lists for each version the routes that answer without asking.

A request for the workspace of another owner is answered as one for a workspace that does not exist. `api.state.refused` is called with its number, so that the Web service can log it (W22 of the [cloud migration plan](drafts/cloud-migration/plan.md)).

## Database access

The API and the worker reach the database only through `Store` ([`db.py`](../services/api/src/cytellect_api/db.py)), which alone opens connections. `Store.open(settings)` uses the SQLite file in the data folder, or PostgreSQL where the settings hold the address of a database ([below](#sqlite-and-postgresql)).

| Call | Use |
|---|---|
| `store.transaction()` | The write transaction. Every other writer waits for it, so it is short and touches the database only: no stored file, network request, new thread or second transaction (`nested_store_transaction`). What a write depends on is read inside it. |
| `store.read()` | Several reads of one state of the database, without the write lock. |
| `store.one()`, `store.rows()` | One read. |
| `store.now(conn)` | The time that leases are given and compared with. |

Inside a transaction or a `read()`, every read of the same `Store` uses the connection that is already open. A second one could wait for connections whose holders wait for this transaction. Files are written before the transaction that records them opens, and deleted again when it refuses ([drafts](#stored-files)).

- **Order.** A database returns the rows of a read in any order unless the read names one: PostgreSQL moves a row that is written, and a new index can change the order in SQLite as well. `store.rows()` returns images as they were registered (`fields.position`, which each registration sets with `next_position()`) and other rows as they were made (`row_order()`); `rows_by_id()` returns the rows it is asked for in the order it is asked. Every other read of several rows names its order. `tests/test_row_order.py` finds the reads that do not, and lists the ones that need none with the reason.
- **JSON columns.** No statement looks inside a column that can hold a researcher's text, such as a stain's name or a reason: PostgreSQL refuses to read such a document when any text in it holds a NUL character. The rows are chosen by other columns, or the document is searched as text.
- **Copies of an image's row.** A revision's configuration, its export and the key of a saved AI answer hold the columns that `field_snapshot()` returns and no others. A column added to `fields` therefore changes no saved value, and a question that was asked before is not charged again.
- **Results.** A run's next step asks which fields an analysis measured, which outlines they have and why a field failed. These facts are copied from the report, `measurements.json`, to `revisions.outcome`, once and together with the success of the analysis ([`outcomes.py`](../services/api/src/cytellect_api/outcomes.py)). So are the counts the workspace shows of each field (regions, measured and saturated channels): a workspace of a thousand images opens without its reports. Results saved before migration 0015 get theirs before the first run after the update: their reports are read once. A report that could not be read then is looked at again whenever a run starts.
- **Deletion.** The worker removes a deleted or expired workspace in three parts (`purge_workspace`): a transaction that closes it and reads which folders belong to it, the deletion of these folders (`store.files.delete_workspace()`), and a transaction that removes its rows and empties its title. A purge that stops in between keeps the title, and the next cleanup starts it again. A request that was already under way can leave a folder or a row after the purge; about once a minute, cleanup looks for these and purges the workspace again.

`tests/conftest.py` watches every test. When the code it runs asks for a stored file (`store.files`, `store.safe_path()`) or opens, creates, moves or deletes one inside a write transaction, publishes or keeps a draft there, or borrows a second connection while one is open, the test fails and names the place.

## Stored files

The API and the worker read, save and delete files through `store.files` ([`files.py`](../services/api/src/cytellect_api/files.py)), by the place the database recorded and the file's name, so that the Web service can keep them in object storage. None of their other modules builds a path of a saved file: `tests/test_file_access.py` reads the source and names the lines that use the data folder or turn a name into a path. It does not see what is joined to a path that the window gave, or what is asked of `work()`: that is for files of this computer alone, which the Web service may lose at any time. Only the settings and the modules that run the PC version around the service (its lock, owner, updates and storage) use the data folder itself.

| Call | Use |
|---|---|
| `get()`, `has()`, `record()`, `send()` | A file of a saved result: its path to read, whether it is there, its size and SHA-256, or an answer that sends it. For a revision, `result_file()` ([`results.py`](../services/api/src/cytellect_api/results.py)) refuses an analysis that has not succeeded first. |
| `field()`, `field_has()`, `table()` | A file of a registered field or of an imported table. |
| `expired()` | Whether the files of a result were kept only for a time that is over, as those of an export in the Web service. Never on a PC. |
| `folder()` | A result folder, for the analysis functions that take one, with the names of the files they read there. `statistics_files()` ([`saved_files.py`](../packages/analysis/src/cytellect_analysis/saved_files.py)) names those an export copies. |
| `preview()` | A drawn preview of a field: as it was kept beside the field, or drawn now. |
| `taking()` | Around what a request calculates from a large file, with the memory that this takes. The PC version does nothing here; in the Web service it waits until there is so much. |
| `work()` | A place for files that are not a result, such as attempts, scratch and the engine cache. |
| `free()` | How many bytes the place still takes; nothing for one without an end of its own. [`capacity.py`](../services/api/src/cytellect_api/capacity.py) refuses images and stops a job before the disk is full ([I07](requirements.md#limits-that-stay-i07)). |
| `draft()` | The folder of an image or a table that is being registered, for one `with` block. What is not kept by its end is deleted. |
| `publish_run()` | Puts the finished output of an attempt where results are kept, and returns the place to record (`result_dir`). |
| `delete_workspace()` | Deletes the folders of a workspace. What is gone is skipped, so that it can be repeated. |

A registration writes the files into `draft.folder`, checks them, calls `draft.publish()`, adds the row in a transaction and calls `draft.keep()` after it. An upload that was sent again and finds its row keeps nothing. Where the database did not answer COMMIT (`CommitUnanswered`), the files stay, because their row may be saved. The PC version writes the files in their place from the start, so `publish()` does nothing there. In the Web service it sends them to the object storage and returns what the row holds of them (`storage`).

Three errors speak of the place of the files and not of what a request asks for (`STORAGE_FAULTS`): the storage does not answer, a file is not the recorded one, an image can no longer be read as it was. Only the Web service meets them, and it has an answer for each. Code that turns every failed read into another answer lets them pass, or a result would be called missing while its storage is away. So does the worker: such a fault ends the job, and no image of an analysis is called failed for it. After `storage_unavailable` the job waits again; `stored_file_damaged` and `image_reader_changed` stay its error.

A saved file is only read; a change is a new result elsewhere. What a result takes over unchanged (the outlines of a comparison, the values of a figure drawn again) is the same file under a second name, or a copy where the disk has no second names ([`kept_files.py`](../services/worker/src/cytellect_worker/kept_files.py)); deleting one result leaves the other whole. A link or a Windows junction on the way to a file is not followed: the product makes none. The files stay where they were, below the data folder, under the same names (`tests/test_local_layout.py`).

## SQLite and PostgreSQL

The tables, the migrations and the code above are the same for both. The PC and Docker versions and the public demo use SQLite. The Web service sets `CYTELLECT_DATABASE_URL`; only then is [`cloud/postgres.py`](../services/api/src/cytellect_api/cloud/postgres.py) imported, and only the extra `cloud` (`uv sync --extra cloud`) installs the driver, psycopg, and boto3 for the [object storage](#the-api-of-the-web-service).

| | SQLite | PostgreSQL |
|---|---|---|
| One writer at a time | `BEGIN IMMEDIATE`, which waits up to 30 seconds | One advisory lock for the whole service, which waits up to 10 seconds |
| No connection or no lock in time | 500 `internal_error` | 503 `busy_try_again`. An answer of the AI that has arrived is saved again until its lease ends |
| The connection ends before COMMIT is answered | Does not happen | `CommitUnanswered`, also 503. The rows may be saved, so the files written for them stay |
| `store.read()` | A transaction | A read-only transaction at REPEATABLE READ |
| Time of leases | This computer's | The database's, since several machines share it |
| Migrations | When a `Store` opens | `cytellect cloud migrate`, once per release. A `Store` asks the database nothing when it opens, so the API starts while the database is stopped |
| Retention policy | In the database and in a marker file beside it | In the database, where the migration records that of the environment. Where another one is recorded, the migration fails and changes nothing, and a write is answered 503 `service_read_only`; what is saved can still be read |

`Store.on_lock_wait` is told how long each write transaction waited for the lock. The tests run on both databases ([CONTRIBUTING](../CONTRIBUTING.md#postgresql-で試験する)).

## The API of the Web service

The Web service, which is in preparation, runs the same `create_app` with `CYTELLECT_RUNTIME=cloud`; the default is `local`. Only then does `create_app` import [`cloud/app.py`](../services/api/src/cytellect_api/cloud/app.py), whose `install()` makes the changes below. Measurements, statistics and figures do not know the runtime.

- **Settings.** `cytellect serve` and `cytellect cloud …` go through the same check, `runtime_from_env()` ([`config.py`](../services/api/src/cytellect_api/config.py)). Without a setting that is needed, or with one that does not fit, they end with exit code 2 and one line, `cloud_setting_missing` or `cloud_setting_invalid` and the name of the setting, never its value. `CLOUD_REQUIRED` has the names and the form of each. The PC and Docker versions name no environment: where `CYTELLECT_ENVIRONMENT` is set and the runtime is not `cloud`, nothing starts. The address of the database asks for an encrypted connection; in production the server has to prove its name.
- **Keys** come together as the text of a JSON object in `CYTELLECT_SECRETS`, those of the jobs in `CYTELLECT_JOB_SECRETS`, so that a key and its number change at the same moment. Before anything else, [`cloud/start.py`](../services/api/src/cytellect_api/cloud/start.py) makes environment variables of them and removes the two; a name that comes twice stops the command, which names it (`cloud_secrets_name_twice`). The settings that are no keys are in [`infra/cloud/run`](../infra/cloud/run/api.json), the files of the service and its jobs, which [`cloud_release.py`](../scripts/cloud_release.py) fills in for an environment. A setting that the code needs has one place, in these files, in the image or among the keys; `tests/test_cloud_release.py` holds that.
- **Commands.** `cytellect serve` leaves out uvicorn's own log and the `Server` header. Asked to end, it takes no new request and drops after 8 seconds the asynchronous ones that are still open. A synchronous one runs in a thread, which nothing stops: it goes on until it is done, or until Cloud Run ends the container 10 seconds after it asked. `cytellect cloud check` tries this version with the settings and the database of its environment before people get it, names the first part that fails and leaves nothing behind. It builds the API as `serve` does, so whatever that refuses is found, and asks the database at both addresses, that of the API and that of the jobs: the schema, the retention policy, the rights on every table, and a write. A new part is a line in `CHECKS` ([`cloud/cli.py`](../services/api/src/cytellect_api/cloud/cli.py)). [`cloud_check.py`](../scripts/cloud_check.py) asks an environment from outside.
- **Image.** The stage `cloud-api` of [`Dockerfile.python`](../infra/Dockerfile.python) is public and shares nothing with the stages of the Docker version. It holds the API and no engine, and says where the source of each component is ([third-party software](oss.md#images-of-the-web-services-api)). A commit gives the same files whenever it is built. `cloud-check` adds the tests that a real database has to pass.
- **Environment.** `CYTELLECT_ENVIRONMENT` is `staging` or `production`. The two may differ only in what the [contract](drafts/cloud-migration/contracts.md#11-検証環境と本番の違い) (Japanese) lists, so `tests/test_cloud_app.py` lists the places that read it.
- **Routes.** `REMOVED_ROUTES` are those that the Web service does without: the redemption of an invitation, the end of a session, and the two that add images to the earlier workflow. The API does not start when one of them is not found, since it would stay under another name.
- **`GET /v1/ready`** says, without a sign-in, whether this version can work with its database now: 200 with the versions of the code and of the schema, or 503 with `database_unreachable`, `schema_outdated`, `retention_policy_missing` or `database_read_only`. It writes nothing to find that out, and answers within 5 seconds when the database does not. A newer schema is ready, so that an earlier version can be put back. `/v1/health` does not ask the database: containers outlive one that stops for a moment.
- **Files.** With `CYTELLECT_OBJECT_ENDPOINT`, `connect_files()` puts `CloudFiles` ([`cloud/files.py`](../services/api/src/cytellect_api/cloud/files.py)) in the place of the [window to stored files](#stored-files). It has the same calls.
  - The files lie in an S3-compatible storage ([`cloud/objects.py`](../services/api/src/cytellect_api/cloud/objects.py)), packed without loss ([`cloud/compression.py`](../services/api/src/cytellect_api/cloud/compression.py)). The row says which object is which file (`storage`, `outputs`). The name of an object has only fixed words and numbers, never the name of a file, a stain or a condition.
  - A file is fetched when it is asked for, compared with the SHA-256 in its row, and kept below `cache/` in the data folder, which is memory in a container. [`cloud/cache.py`](../services/api/src/cytellect_api/cloud/cache.py) keeps two limits, whatever is asked for at the same time: these files take at most `CYTELLECT_FILE_CACHE_BYTES`, those included that are just coming, and fetching, making and drawing take at most 256 MiB of memory together. What is counted for a TIFF includes its tiles as they are unpacked, which can be larger than the image. What does not fit waits for its turn; what is larger than a limit by itself comes alone. A file stays as long as somebody has the path that was given out for it; then those go first that were not used for the longest time.
  - The arrays of an image that was registered from TIFF files are not kept. They are made again from the TIFF by the reader that registered the image, whose number is recorded, and must be the same to the byte. The planes of an import are kept ([`stored_arrays.py`](../services/api/src/cytellect_api/stored_arrays.py)).
  - A result is published in five steps, by the API as by the containers ([`cloud/outputs.py`](../services/api/src/cytellect_api/cloud/outputs.py)): its files are packed; the objects that they will be are written into the row of the attempt; they are sent; the storage is asked whether all of them are there; one transaction finishes the job and names the attempt. Nobody sees anything of a result before the last step. What stops earlier leaves objects that no result names, and the job has a new attempt.
  - `outputs.KINDS` says, for each kind of job, which files are kept, and which are only the job's own. A file that is in neither list ends the job, since it would be missing in the Web service alone. `tests/conftest.py` looks at every result that a test makes on a PC in the same way.
  - An export and a package for a paper can be saved for 14 days after they were made; then the answer is 410 `export_expired`, for the result of the job as for its files, and they can be made again. Nothing deletes their objects yet: `outputs.expire_exports()` is for the nightly task (K19-1). A browser takes a ZIP from the storage itself, at an address that `GET /v1/jobs/{jid}/files/{name}/link` gives for 15 minutes after the checks of every download, so that neither the memory of the API nor the way out of its region carries it.
  - A storage that does not answer is 503 `busy_try_again`, a file that is not the recorded one, or is recorded and gone, 500 `stored_file_damaged`, and an image that is whole but that this version cannot read as it was read before 500 `image_reader_changed`.
- **Who asks** is said by a statement of the person, the laboratory and the role, which the relay signs for five minutes and the entry puts on each request (`X-Cytellect-Identity`). [`cloud/identity.py`](../services/api/src/cytellect_api/cloud/identity.py) checks it once for each request, with the public keys in `CYTELLECT_IDENTITY_KEYS`. Where anything about it is wrong, the answer is that for no statement at all, and neither the answer nor a log says what it was. The owner of a workspace is the laboratory (`lab:` and its number), so its people open each other's workspaces; `lab_id` and `created_by` keep the numbers of the laboratory and of the person. The tests of the relay, the entry and the API read the same statement, `fixtures/identity-statement.json`: a new form is deployed to the API before the relay writes it.
- **Jobs.** The worker of a PC asks for its jobs four times a second. The Web service hands them to containers that start on demand; what starts them follows with K12, and until then its jobs wait.
  - [`cloud/job_queue.py`](../services/api/src/cytellect_api/cloud/job_queue.py) decides, in the database alone, inside the one write transaction that runs at a time. A free container gets the next job of its pool: `gpu` where Cellpose has to find outlines, `cpu` for everything else. What someone asked for by itself comes first, then the steps of runs, those of the laboratory that uses the fewest containers before the others.
  - What the queue has to know of a job is found out once, when it is made (`add_job` in [`db.py`](../services/api/src/cytellect_api/db.py), the only place that makes one), and stands in columns of its row. Everybody waits while jobs are handed over, so neither the configuration of an analysis nor the payload of a job is read then.
  - [`cloud/dispatch.py`](../services/api/src/cytellect_api/cloud/dispatch.py) gives jobs away in one transaction, asks for their containers outside of any, and writes in a second one what became of that. It is called before every answer 202, which each route that queues a job gives and no other, when a container ends or is refused (K12-2), and by the maintenance (K23).
  - Every hand-over is a new attempt with a ticket of its own (`lease`, [`cloud/tickets.py`](../services/api/src/cytellect_api/cloud/tickets.py)). A container is refused when another one has already started with the ticket, when it comes later than 280 seconds, or when the job was taken back. So a dispatcher that stops half-way, or an answer that is lost, delays a job and never runs it twice.
  - A job that no container started waits again, and its attempts are not counted. After five times it waits for a sign that containers start at all (`waiting`). Until then the maintenance tries another of these jobs each time. One whose container started and vanished is run once more, and has failed after the second time.
  - A request is refused for the jobs that wait (`queue_full`) only where they are those of the same laboratory.
- **Every answer** names the request (`X-Request-Id`, as the entry sent it or a new number) and the Git commit of the code (`X-Cytellect-Version`). `REQUEST_ID` holds the number for the log.
- **Below `/v1/internal/`** the origin is not checked. A ticket or an ID token says who asks there, and no route reads a cookie.

## Replacement boundaries

| Boundary | Current implementation | Replacement |
|---|---|---|
| Identity | `principal.py`: invite exchange and hashed sessions; owner ID | Web service: the same function with the relay's statement of a laboratory account ([above](#who-asks); the screens are W09) |
| Database | SQLAlchemy Store and Alembic schema, local SQLite WAL | Web service: the same Store on PostgreSQL ([above](#sqlite-and-postgresql)) |
| Artifacts | `store.files` over the private data folder ([stored files](#stored-files)) | Web service: private object storage behind the same calls (K4, K5) |
| Jobs | Store leases + supervised worker | Web service: the same leases, taken by containers that start on demand (K6, K12) |
| Image engine | `engine.detect` and fixed recipe contracts | Separately validated detector recipe |
| Method proposal | No runtime dependency; validated Recipe is the accepted execution contract | Structured proposals requiring explicit adoption |

The numbers are work units of the [cloud migration plan](drafts/cloud-migration/plan.md) (Japanese). These boundaries do not authorize arbitrary plugin code or remote URLs.

## API groups

The generated [OpenAPI document](../packages/contracts/openapi.json) is the contract source for TypeScript input and response types.

- `/v1/invitations/redeem`, `/v1/session`: one-use invitation, cookie session and revocation.
- `/v1/workspaces`, `/fields`, `/tables`: metadata, bounded TIFF/CSV registration, private previews.
- `/analyses`, `/v1/revisions/{id}`: automatic detection and immutable measurements.
- Revision `/edits`, `/reconfigure`, `/resegment`, `/review`: masks, gates/background, nucleolar redetection and explicit review.
- `/statistics`, `/export`, `/v1/jobs`: asynchronous processing, cancellation/retry and permission-checked files.
- Workspace `/region-fields`, `/region-analyses`: named 2D channels, optional metadata and manual/imported masks through the same upload guard, ownership, quotas and job lifecycle. Native nuclear recipe endpoints retain their existing contracts.
- `/v1/intake/inspect`: one file judged before registration with registration's readers (image, 32-bit label image or unreadable, with the reason code, shape, type, OME channel names, SHA-256 and a display thumbnail), behind the same upload guard and limits. It belongs to no workspace and stores nothing; the Web service's screens judge the file in the browser instead ([inspection before registration](generic-regions.md#inspection-before-registration)).
- Revision `/region-measurements`, `/region-masks`, `/region-edits`, `/region-reconfigure`: typed region results, canonical labels and immutable corrections. Reusing the current revision explicitly preserves trial masks when adding fields; stale mask/revision writes are rejected.
- Revision `/descriptive`: reviewed per-field distributions for either image workflow. Explicit source/region/channel/metric selection; no inferred experimental units. A statistics job carries `analysis_mode` so clients distinguish these results from inferential models.
- Workspace DELETE blocks access immediately; worker cleanup removes original/derived/temporary data after execution stops.

No registration, analytics or billing endpoint is installed. The optional analysis proposal relay is specified in [workspace redesign](workspace-redesign.md) and is disabled unless configured.
