"""Where the local form keeps the files it saves, and the bytes of the originals, the arrays and the imported table.

A record made with the code before the file window (cytellect_api/files.py, cloud migration K4-1). What an installed
version has saved must stay readable by every later one: a difference here is a change of the stored format, which needs
a way to read what is already saved, not a new record.

Synthetic (合成): the smallest arrays and table that make each kind of saved file. Only places and bytes are compared;
nothing here is an image of cells or says anything about detection or biology.
"""

import io
import json
import re
import zipfile

import numpy as np
import tifffile
from cytellect_analysis.images import sha256
from cytellect_api.db import attempts, fields, jobs
from cytellect_worker.main import process_one
from cytellect_worker.supervision import AnalysisSession
from sqlalchemy import update
from test_api_worker import HEADERS, authenticated
from test_common_statistics_api import common_request
from test_csv import content
from test_numeric_export import specification

NUMBER = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")

# The record. A number (UUID) is written as a symbol in the order it was made: W workspace, F field, T table and A the
# attempt of a job: A1 analysis, A2 edit, A3 cohort, A4 statistics, A5 figure, A6 export, A7 publication package,
# A8 table, A9 legacy analysis.
IMPORTED_FIELDS = ("F1", "F2", "F3", "F4")
STATISTICS = """comparisons.csv counts.csv experimental-units.csv field-summary.csv figure-caption.md figure-data.json
    figure.pdf figure.png figure.svg graphical-summary.csv methods.md observations.csv plot-data.csv result.json
    sample-summary.csv source-fields.csv unit-ledger.csv unit-summary.csv""".split()
TABLE_STATISTICS = """comparisons.csv experimental-units.csv field-summary.csv figure-caption.md figure-data.json
    figure.pdf figure.png figure.svg methods.md plot-data.csv""".split()
EXPORT = "runs/A6/output/analysis.zip"
PLACES = {
    **{f"workspaces/W1/fields/{field}": ["ch0.tif", "channel-marker.npy", "labels.npy", "labels.tif"]
       for field in IMPORTED_FIELDS},
    "workspaces/W1/fields/F1/previews": ["<key>.json", "<key>.png"],
    "workspaces/W1/fields/F5": ["channel-c1.npy", "channel-c2.npy", "ome.tif"],
    "workspaces/W1/tables/T1": ["input.csv", "table.json"],
    "workspaces/W2/fields/F6": ["dapi.npy", "dapi.tif", "gfp.npy", "gfp.tif", "ncl.npy", "ncl.tif",
                                "synthetic-truth.npz"],
    **{f"runs/A{attempt}": ["status.json"] for attempt in range(1, 10)},
    **{f"runs/A{attempt}/output": ["measurements.json", "provenance.json"] for attempt in (1, 2, 3, 9)},
    **{f"runs/A{attempt}/output/{field}": ["background-marker.npy", "labels.npy"]
       for attempt in (1, 2, 3) for field in IMPORTED_FIELDS},
    # Beside each result, since F6: what the screen reads of it first (cytellect_api/observations.py).
    "runs/A4/output": [*STATISTICS, "result-summary.json", "source-review.json"],
    "runs/A5/output": [*STATISTICS, "figure-archive.json", "figure.zip", "result-summary.json"],
    # The files of the export are in its archive alone. Before F6 they lay beside it as well, in `bundle/`, which nothing reads.
    "runs/A6/output": ["analysis.zip", "methods.md", "result.json"],
    EXPORT: ["REPLAY.md", "environment.json", "field-outcomes.csv", "manifest.json",
                              "measurements.json", "methods.md", "provenance.json", "regions.csv", "replay.py",
                              "revision.json"],
    **{f"{EXPORT}/masks/{field}": ["background-marker.npy", "labels.npy", "labels.tif", "regions-rois.zip"]
       for field in IMPORTED_FIELDS},
    **{f"{EXPORT}/raw/{field}": ["ch0.tif", "labels.tif"] for field in IMPORTED_FIELDS},
    f"{EXPORT}/statistics/0": STATISTICS,
    "runs/A7/output": ["README.md", "figure-result.json", "manifest.json", "publication-archive.json",
                       "publication.zip", "replay-figure.py", "result.json"],
    "runs/A8/output": [*TABLE_STATISTICS, "analysis.zip", "result.json"],
    "runs/A8/output/bundle": [*TABLE_STATISTICS, "REPLAY.md", "environment.json", "manifest.json", "provenance.json",
                              "replay.py", "source.json", "statistics.json", "table.json"],
    "runs/A9/output/F6": ["masks.npz"],
}
# SHA-256 of each array as np.save wrote it.
RESULTS = ("runs/A1/output", "runs/A2/output", "runs/A3/output", f"{EXPORT}/masks")
BACKGROUND = "9864cf34f1e9f26164eeae22f59a25ea5d5c466bc81d63263531b815f2af85e4"
IMPORTED = "cf5437fdb8608a4a910675156794addf488b237342080b531409dbf903d9ed0b"
EDITED = "c981fbc8a8158591956b72106ecb44ed40a32acd51dd27d28c5e68538916fa4c"
# Apart from their names: the secret scan of the CI takes `dapi` with a hash behind it for an API key.
STAINS = ("2401efe0c85988cbc7b221bdd711a1edcc8eba96f39ae477a54deb1e9db88889",  # dapi
          "79cedb6924b086c5403babcecb7f98357dbee5ada56562ad23dca78f63f4d3b4",  # gfp
          "d5750c5633ea543fa60dfa51e7a60c58f161c3c18cf666cfcea13745c09a96a3")  # ncl
ARRAYS = {
    **{f"workspaces/W1/fields/{field}/labels.npy": IMPORTED for field in IMPORTED_FIELDS},
    **{f"{result}/{field}/background-marker.npy": BACKGROUND for result in RESULTS for field in IMPORTED_FIELDS},
    **{f"{result}/{field}/labels.npy": EDITED if field == "F1" and result != "runs/A1/output" else IMPORTED
       for result in RESULTS for field in IMPORTED_FIELDS},
    "workspaces/W1/fields/F1/channel-marker.npy": "ea878940b0b8e15e2b4a6ec3ce70492cf75902035de100550b6f181d2171716e",
    "workspaces/W1/fields/F2/channel-marker.npy": "2ac191196b0f0be15ba83b4b810fdf5e076d866c8ab61c909d433404a53e283c",
    "workspaces/W1/fields/F3/channel-marker.npy": "c6825d366372b7a3b03e2b0db17de87695a4d938afdb65be17970b26fdb9abf2",
    "workspaces/W1/fields/F4/channel-marker.npy": "21dbe4b4d94a4fcb7241c4fe3916b93bfdd14af2c6a792fc82e01e188fc0ccd5",
    "workspaces/W1/fields/F5/channel-c1.npy": "65956dfe587ced724ae90b6f19d2bde4bb288ae5a13c697ce8c8888c31a0d026",
    "workspaces/W1/fields/F5/channel-c2.npy": "1c2d003b459010f35ac33f0643a5d52da7e41a73e93292ee12fe4dd72f51e2ff",
    **{f"workspaces/W2/fields/F6/{stain}.npy": value for stain, value in zip(("dapi", "gfp", "ncl"), STAINS)},
}


def tiff(array, **options):
    stream = io.BytesIO()
    tifffile.imwrite(stream, array, **options)
    return stream.getvalue()


def files_below(root, symbols):
    """Each file below the folder by its place, except the database and matplotlib's own font list."""
    found = {}
    for path in root.rglob("*"):
        place = path.relative_to(root).as_posix()
        if path.is_file() and not place.startswith(("cytellect.sqlite", "tmp/matplotlib/")):
            place = NUMBER.sub(lambda number: symbols.get(number.group(), number.group()), place)
            found[re.sub(r"(?<=/previews/)[0-9a-f]{32}", "<key>", place)] = path
    return found


def test_saved_files_keep_their_names_and_bytes(tmp_path, tmp_path_factory):
    client, app, settings = authenticated(tmp_path)
    store, session, symbols, sent = app.state.store, AnalysisSession(), {}, {}

    def made(kind, number):
        symbols[number] = f"{kind}{sum(symbol.startswith(kind) for symbol in symbols.values()) + 1}"
        return number

    def post(url, status=202, **request):
        response = client.post(f"/v1/{url}", headers=HEADERS, **request)
        assert response.status_code == status, (url, response.text)
        return response.json()

    def workspace():
        return made("W", post("workspaces", 201, json={"title": "layout"})["id"])

    def register(url, files, data=None):
        field = post(url, 201, data=data, files={slot: (f"{slot}.tif", body, "image/tiff") for slot, body in files.items()})
        made("F", field["id"])
        for slot, body in files.items():
            sent[f"workspaces/{symbols[field['workspace_id']]}/fields/{symbols[field['id']]}/{slot}.tif"] = body
        return field["id"]

    def run(url, **request):
        """Queue one job, run it as the worker does, and name its attempt. The database holds where its result is."""
        queued = post(url, **request)
        assert process_one(store, settings, session)
        job = store.one(jobs, id=queued["job_id"])
        attempt = made("A", store.one(attempts, job_id=job["id"])["id"])
        assert (job["state"], job["result_dir"]) == ("succeeded", f"runs/{attempt}/output"), (url, job["error"])
        return queued

    try:
        wid = workspace()
        labels = np.zeros((12, 12), np.uint32)
        labels[4:6, 4:6] = 1
        fids, metadata = [], {}
        for index, (condition, value) in enumerate((("A", 2), ("A", 4), ("B", 5), ("B", 7))):
            pixels = np.where(labels > 0, 10 + value, 10).astype(np.uint16)
            record = {"condition": condition, "sample": f"sample-{index}", "experimental_unit": f"culture-{index}",
                      "acquisition_date": "batch-1"}
            fids.append(register(f"workspaces/{wid}/region-fields", {"ch0": tiff(pixels), "labels": tiff(labels)}, {
                "specification": json.dumps({"metadata": record, "channels": [
                    {"channel_id": "marker", "label": "Marker", "identity_confirmed": True}]})}))
            metadata[fids[-1]] = {**record, "pair": None}
        background = {"marker": {"confirmed": True, "polygon": [[0, 0], [2, 0], [2, 2], [0, 2]]}}
        analysis = run(f"workspaces/{wid}/region-analyses", json={
            "field_ids": fids, "recipe": {"region_set_id": "objects", "label": "Objects", "source": "imported"},
            "backgrounds": dict.fromkeys(fids, background)})["revision_id"]
        edit = run(f"revisions/{analysis}/region-edits", json={
            "field_id": fids[0], "region_set_id": "objects", "operation": "add",
            "polygon": [[8, 8], [10, 8], [10, 10], [8, 10]], "expected_mask_revision_id": analysis})["revision_id"]
        cohort = run(f"workspaces/{wid}/region-cohorts", json={
            "sources": [{"field_id": fid, "revision_id": edit if fid == fids[0] else analysis} for fid in fids],
            "metadata": metadata, "expected_active_revision_id": edit})["revision_id"]
        post(f"revisions/{cohort}/review", 200, json={})
        comparison = run(f"revisions/{cohort}/common-statistics", json=common_request())["job_id"]
        figure = run(f"jobs/{comparison}/figure-render", json={"request_id": "1", "plot": {"y_label": "Marker"}})["job_id"]
        export = run(f"revisions/{cohort}/export?include_raw=true")["job_id"]
        run(f"jobs/{figure}/publication-package", json={"request_id": "2", "analysis_job_id": export})
        assert client.get(f"/v1/region-fields/{fids[0]}/preview?channel_id=marker").status_code == 200

        table = made("T", post(f"workspaces/{wid}/tables", 201, files={"file": ("table.csv", content(), "text/csv")})["table_id"])
        sent["workspaces/W1/tables/T1/input.csv"] = content()
        run(f"tables/{table}/statistics", json=specification().model_dump())
        register(f"workspaces/{wid}/region-fields/ome", {"ome": tiff(
            np.stack([np.full((12, 12), value, np.uint8) for value in (5, 6)]), ome=True, metadata={"axes": "CYX"})})

        # Fields of the first releases: fixed roles, and masks from the outlines a synthetic field brings along.
        wid = workspace()
        fid = register(f"workspaces/{wid}/fields", {role: tiff(np.full((16, 16), value, np.uint16))
                                                   for role, value in (("dapi", 4), ("ncl", 2), ("gfp", 1))},
                       {"metadata": json.dumps({"condition": "A", "experimental_unit": "culture", "sample": "sample",
                                                "acquisition_date": "batch-1"})})
        nuclei, nucleoli = np.zeros((2, 16, 16), np.uint32)
        nuclei[5:11, 5:11] = nucleoli[7:9, 7:9] = 1
        np.savez(store.root / "workspaces" / wid / "fields" / fid / "synthetic-truth.npz", nuclei=nuclei, nucleoli=nucleoli)
        with store.transaction() as conn:
            conn.execute(update(fields).where(fields.c.id == fid).values(synthetic=True))
        run(f"workspaces/{wid}/analyses", json={"backgrounds": {
            fid: {"confirmed": True, "polygon": [[0, 0], [3, 0], [3, 3], [0, 3]]}}})
    finally:
        session.stop()
        client.close()

    found = files_below(store.root, symbols)
    archive = tmp_path_factory.mktemp("archive")
    with zipfile.ZipFile(found[EXPORT]) as opened:
        opened.extractall(archive)
    found |= {f"{EXPORT}/{place}": path for place, path in files_below(archive, symbols).items()}
    places: dict[str, list[str]] = {}
    for place in found:
        folder, name = place.rsplit("/", 1)
        places.setdefault(folder, []).append(name)
    assert {folder: sorted(names) for folder, names in places.items()} == {
        folder: sorted(names) for folder, names in PLACES.items()}
    # The originals and the table are the bytes that were sent, also in the export.
    for place, body in sent.items():
        assert found[place].read_bytes() == body, place
        if place.startswith("workspaces/W1/fields/") and not place.endswith("ome.tif"):
            assert found[place.replace("workspaces/W1/fields", f"{EXPORT}/raw")].read_bytes() == body, place
    assert {place: sha256(path) for place, path in found.items() if path.suffix == ".npy"} == ARRAYS
