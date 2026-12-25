# Runtime and API

The Next.js UI renders images locally in a Konva canvas. It requests private previews directly from FastAPI with credentials, never through Next image optimization. FastAPI validates ownership before every image/mask/result read. SQLite contains workspace metadata, immutable scientific revisions, separate execution jobs and attempt leases. Files live outside the checkout in a private local volume. A separate worker claims one job and starts a supervised child process; Fiji Java runs only inside that process tree.

A revision snapshots input SHA-256, channel mapping, metadata, recipe, masks, exclusions and backgrounds. Edits create child revisions with an active-revision compare-and-swap. Reconfiguring gates/background/exclusions remeasures existing masks; changing nucleolar detection requires explicit resegmentation. Nuclear edits remove children of affected nuclei and require explicit review or redetection. Undo/Redo selects previous immutable revisions; previous statistics stay tied to their original revision.

The worker persists attempts under short internal IDs, renews a lease, enforces process-tree time/memory limits, rejects stale publication and records sanitized codes. A child watchdog terminates if its parent, lease or workspace is lost. An [import](generic-regions.md#imports) is a job, too. It runs beside the analyses in a slot of its own, one for each workspace at a time, so that neither waits for the other; it does not count towards the jobs that may wait, and it goes on from the fields it has when its worker is lost. Partial field failures remain visible and prevent statistics until explicitly resolved or excluded in a new revision. Retry retains scientific inputs and uses a distinct attempt directory.

## Database access

The API and the worker reach the database only through `Store` ([`db.py`](../services/api/src/cytellect_api/db.py)), which alone opens connections. `Store.open(settings)` uses the SQLite file in the data folder, or PostgreSQL where the settings hold the address of a database ([below](#sqlite-and-postgresql)).

| Call | Use |
|---|---|
| `store.transaction()` | The write transaction. Every other writer waits for it, so it is short and touches the database only: no stored file, network request, new thread or second transaction (`nested_store_transaction`). What a write depends on is read inside it. |
| `store.read()` | Several reads of one state of the database, without the write lock. |
| `store.one()`, `store.rows()` | One read. |
| `store.now(conn)` | The time that leases are given and compared with. |

Inside a transaction or a `read()`, every read of the same `Store` uses the connection that is already open. A second one could wait for connections whose holders wait for this transaction. Files are written before the transaction that records them opens, and deleted again when it refuses.

- **Order.** A database returns the rows of a read in any order unless the read names one: PostgreSQL moves a row that is written, and a new index can change the order in SQLite as well. `store.rows()` returns images as they were registered (`fields.position`, which each registration sets with `next_position()`; a field that takes the place of another one when its files are read in another way stands where that one stood) and other rows as they were made (`row_order()`); `rows_by_id()` returns the rows it is asked for in the order it is asked. Every other read of several rows names its order. `tests/test_row_order.py` finds the reads that do not, and lists the ones that need none with the reason.
- **JSON columns.** No statement looks inside a column that can hold a researcher's text, such as a stain's name or a reason: PostgreSQL refuses to read such a document when any text in it holds a NUL character. The rows are chosen by other columns, or the document is searched as text.
- **Copies of an image's row.** A revision's configuration, its export and the key of a saved AI answer hold the columns that `field_snapshot()` returns and no others. A column added to `fields` therefore changes no saved value, and a question that was asked before is not charged again.
- **Replaced images.** When files are read in another way, the rows of the old fields move to `replaced_fields`, so that no list of a workspace's images can count a picture twice. `store.field()` finds an image in both tables: a saved result still opens with the field that it was made of.
- **Results.** A run's next step asks which fields an analysis measured, which outlines they have and why a field failed. These facts are copied from the report, `measurements.json`, to `revisions.outcome`, once and together with the success of the analysis ([`outcomes.py`](../services/api/src/cytellect_api/outcomes.py)). So are the counts the workspace shows of each field (regions, measured and saturated channels): a workspace of a thousand images opens without its reports. Results saved before migration 0015 get theirs before the first run after the update: their reports are read once. A report that could not be read then is looked at again whenever a run starts.
- **Deletion.** The worker removes a deleted or expired workspace in three parts (`purge_workspace`): a transaction that closes it and reads which folders belong to it, the deletion of these folders, and a transaction that removes its rows and empties its title. A purge that stops in between keeps the title, and the next cleanup starts it again. A request that was already under way can leave a folder or a row after the purge; about once a minute, cleanup looks for these and purges the workspace again.

`tests/conftest.py` watches every test. When the code it runs asks for a stored file (`store.files`, `store.safe_path()`) or opens, creates, moves or deletes one inside a write transaction, or borrows a second connection while one is open, the test fails and names the place.

## Stored files

The API and the worker read saved files through `store.files` ([`files.py`](../services/api/src/cytellect_api/files.py)), by the place the database recorded and the file's name, so that the Web service can keep them in object storage.

| Call | Use |
|---|---|
| `get()`, `has()`, `record()`, `send()` | A file of a saved result: its path to read, whether it is there, its size and SHA-256, or an answer that sends it. For a revision, `result_file()` ([`results.py`](../services/api/src/cytellect_api/results.py)) refuses an analysis that has not succeeded first. |
| `field()`, `field_has()`, `table()` | A file of a registered field or of an imported table. |
| `folder()` | A result folder, for the analysis functions that take one, with the names of the files they read there. `statistics_files()` ([`saved_files.py`](../packages/analysis/src/cytellect_analysis/saved_files.py)) names those an export copies. |
| `work()` | A place for files that are not a result, such as attempts, scratch, the engine cache and the saved previews. |
| `free()` | How many bytes the place still takes; nothing for one without an end of its own. [`capacity.py`](../services/api/src/cytellect_api/capacity.py) refuses images and stops a job before the disk is full ([I07](requirements.md#limits-that-stay-i07)). |

A saved file is only read; a change is a new result elsewhere. What a result takes over unchanged (the outlines of a comparison, the values of a figure drawn again) is the same file under a second name, or a copy where the disk has no second names ([`kept_files.py`](../services/worker/src/cytellect_worker/kept_files.py)); deleting one result leaves the other whole. A link or a Windows junction on the way to a file is not followed: the product makes none. The files stay where they were, below the data folder, under the same names (`tests/test_local_layout.py`). Registration (imports among it, whose chosen files lie in `workspaces/<id>/imports/<first 8 of the import's ID>/files/`), the place recorded for a finished result and deletion still use `store.safe_path()` and `store.relative_path()` until K4-3 of the [cloud migration plan](drafts/cloud-migration/plan.md) moves them.

## SQLite and PostgreSQL

The tables, the migrations and the code above are the same for both. The PC and Docker versions and the public demo use SQLite. The Web service sets `CYTELLECT_DATABASE_URL`; only then is [`cloud/postgres.py`](../services/api/src/cytellect_api/cloud/postgres.py) imported, and only the extra `cloud` (`uv sync --extra cloud`) installs the driver, psycopg.

| | SQLite | PostgreSQL |
|---|---|---|
| One writer at a time | `BEGIN IMMEDIATE`, which waits up to 30 seconds | One advisory lock for the whole service, which waits up to 10 seconds |
| No connection or no lock in time | 500 `internal_error` | 503 `busy_try_again`. An answer of the AI that has arrived is saved again until its lease ends |
| The connection ends before COMMIT is answered | Does not happen | `CommitUnanswered`, also 503. The rows may be saved, so the files written for them stay |
| `store.read()` | A transaction | A read-only transaction at REPEATABLE READ |
| Time of leases | This computer's | The database's, since several machines share it |
| Migrations | When a `Store` opens | `cytellect cloud migrate`, once per release. A `Store` asks the database nothing when it opens, so the API starts while the database is stopped |
| Retention policy | In the database and in a marker file beside it | In the database |

`Store.on_lock_wait` is told how long each write transaction waited for the lock. The tests run on both databases ([CONTRIBUTING](../CONTRIBUTING.md#postgresql-で試験する)).

## Replacement boundaries

| Boundary | Current implementation | Replacement |
|---|---|---|
| Identity | Invite exchange and hashed sessions; owner ID | Web service: laboratory accounts through the relay service (W05, W06) |
| Database | SQLAlchemy Store and Alembic schema, local SQLite WAL | Web service: the same Store on PostgreSQL ([above](#sqlite-and-postgresql)) |
| Artifacts | `store.files` over the private data folder ([stored files](#stored-files)) | Web service: private object storage behind the same calls (K4, K5) |
| Reading files | `cytellect_analysis.importing` in a process of its own, over files on the disk | Web service: the same process where the analyses run, with files that the browser sent to object storage (W13, K12) |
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
- Workspace `/imports`, `/reading`: any files, sent in pieces, and the fields that are read from them; what was set aside, what gave no picture and why; reading them in another way ([imports](generic-regions.md#imports)). Not part of the upload guard, which bounds the parsing of forms: a piece is no form, is at most 64 MiB, and is written as it arrives after session, owner and Origin/CSRF were checked.
- Workspace `/region-fields`, `/region-analyses`: named 2D channels, optional metadata and manual/imported masks through the same upload guard, ownership, quotas and job lifecycle. Native nuclear recipe endpoints retain their existing contracts.
- `/v1/intake/inspect`: one file judged before registration with registration's readers (image, 32-bit label image or unreadable, with the reason code, shape, type, OME channel names, SHA-256 and a display thumbnail), behind the same upload guard and limits. It belongs to no workspace and stores nothing. No screen asks it any more ([inspection before registration](generic-regions.md#inspection-before-registration)).
- Revision `/region-measurements`, `/region-masks`, `/region-edits`, `/region-reconfigure`: typed region results, canonical labels and immutable corrections. Reusing the current revision explicitly preserves trial masks when adding fields; stale mask/revision writes are rejected.
- Revision `/descriptive`: reviewed per-field distributions for either image workflow. Explicit source/region/channel/metric selection; no inferred experimental units. A statistics job carries `analysis_mode` so clients distinguish these results from inferential models.
- Workspace DELETE blocks access immediately; worker cleanup removes original/derived/temporary data after execution stops.

No registration, analytics or billing endpoint is installed. The optional analysis proposal relay is specified in [workspace redesign](workspace-redesign.md) and is disabled unless configured.
