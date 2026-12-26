"""The Web service reads the images of an import from object storage as they are on a PC (cytellect_api/cloud/files.py,
stored_arrays.py): those that are there now, one that another took the place of, and the files that were chosen.

One file is a registered public one (spleen.oib), the other a stack of synthetic (合成) numbers."""

import pytest
from cytellect_api.cloud.compression import restore
from cytellect_api.db import fields, imports, replaced_fields, revisions
from cytellect_api.stored_arrays import kept_files, original_of
from fake_s3 import FakeS3
from test_import_steps import bench, read  # noqa: F401 (bench is a fixture)
from test_import_worker import stack
from test_importing import FORMATS
from test_imports import lab  # noqa: F401 (a fixture)
from web_service import moved


def test_an_import_is_read_from_the_storage(bench, tmp_path):  # noqa: F811
    pytest.importorskip("boto3")
    chosen = {"spleen.oib": (FORMATS / "spleen.oib").read_bytes(), "stack.tif": stack(colours=3)[0]}
    view = read(bench, bench.choose(list(chosen.items())))
    old = bench.fields()["stack"]["id"]
    with bench.store.transaction() as conn:  # A result was saved with the image that is replaced now.
        conn.execute(revisions.insert().values(id="r", workspace_id=bench.wid, config={"field_ids": [old]}, state="succeeded", created=1.0))
    assert bench.change({"field_id": old, "reading": {"heights": {"mode": "plane", "first": 2}}}).status_code == 202
    read(bench, view)
    pc, folder = bench.store, bench.store.root / "workspaces" / bench.wid / "fields"
    assert [row["id"] for row in pc.rows(replaced_fields)] == [old] and len(pc.rows(fields)) == 2
    with FakeS3() as storage:
        web = moved(pc, tmp_path / "service", storage)
        for row in (*pc.rows(fields), *pc.rows(replaced_fields)):
            names = {path.name for path in (folder / row["id"]).iterdir()}
            assert set(kept_files(row["image_info"])) == names and {original_of(row["image_info"], name) for name in names} == {None}
            for name in names:
                assert web.files.field_has(bench.wid, row["id"], name)
                assert web.files.field(bench.wid, row["id"], name).read_bytes() == (folder / row["id"] / name).read_bytes()
        [row] = web.rows(imports)
        for (number, content) in enumerate(chosen.values()):
            restore(web.files._objects.stream(row["storage"][str(number)]["key"]), row["storage"][str(number)], tmp_path / "back")
            assert (tmp_path / "back").read_bytes() == content
        assert not [key for key in storage.objects if "spleen" in key or "dapi" in key]
        with pytest.raises(NotImplementedError):  # On a PC the chosen files lie there. Here it would be the cache.
            web.files.work("workspaces", bench.wid, "imports", row["id"][:8])
