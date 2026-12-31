"""Channel corrections persist while original pixels and scientific history stay immutable."""
import copy
import json

import numpy as np
import pytest
from cytellect_api.app import create_app
from cytellect_api.db import Store, fields, revisions, schema_head, workspace_channel_assignments
from cytellect_worker.main import cleanup
from fastapi.testclient import TestClient
from older_database import older_database
from test_api_worker import HEADERS, authenticated
from test_region_api import make_field, region_request, tiff_bytes


def setup(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "channels"}).json()["id"]
    field = make_field(client, wid).json()
    return client, app, settings, wid, field


def assignment(stain="GFP", role="measure", version=0):
    return {"version": version, "assignments": [{"channel_id": "actin", "stain": stain, "role": role}]}


def test_assignment_persists_without_changing_upload_pixels_or_old_snapshot(tmp_path):
    client, app, settings, wid, field = setup(tmp_path)
    path = f"/v1/workspaces/{wid}/channel-assignments"
    assert client.get(path).json() == {"version": 0, "assignments": [], "global_field_ids": [], "groups": []}
    pixels_path = app.state.store.safe_path("workspaces", wid, "fields", field["id"], "channel-actin.npy")
    original_pixels = pixels_path.read_bytes()
    original_record = copy.deepcopy(dict(app.state.store.one(fields, id=field["id"])))
    request = region_request(field["id"])
    old_response = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=request)
    assert old_response.status_code == 202, old_response.text
    old_id = old_response.json()["revision_id"]
    old_snapshot = copy.deepcopy(app.state.store.one(revisions, id=old_id)["config"])
    response = client.put(path, headers=HEADERS, json=assignment())
    assert response.status_code == 200, response.text
    assert response.json() == {**assignment(version=1), "global_field_ids": [field["id"]], "groups": []}
    restarted = TestClient(create_app(settings))
    restarted.cookies.update(client.cookies)
    assert restarted.get(path).json() == response.json()
    new_response = restarted.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS,
                                 json={**request, "backgrounds": {}, "measurement": {"version": "1.1.0", "mode": "raw_intensity"}})
    assert new_response.status_code == 202, new_response.text
    config = app.state.store.one(revisions, id=new_response.json()["revision_id"])["config"]
    channel = config["field_snapshot"][field["id"]]["image_info"]["channels"][0]
    assert channel["stain"] == "GFP" and channel["identity_source"] == "user_entered"
    assert config["channel_assignments"] == response.json()
    assert app.state.store.one(revisions, id=old_id)["config"] == old_snapshot
    assert dict(app.state.store.one(fields, id=field["id"])) == original_record
    assert pixels_path.read_bytes() == original_pixels


def test_assignment_ownership_cas_unknown_and_unresolved(tmp_path):
    client, app, _, wid, _ = setup(tmp_path)
    path = f"/v1/workspaces/{wid}/channel-assignments"
    foreign = TestClient(app)
    foreign.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    assert foreign.get(path).status_code == 404
    assert foreign.put(path, headers=HEADERS, json=assignment()).status_code == 404
    unknown = assignment()
    unknown["assignments"][0]["channel_id"] = "missing"
    assert client.put(path, headers=HEADERS, json=unknown).status_code == 422
    assert client.put(path, headers=HEADERS, json={"version": 0, "assignments": []}).status_code == 422
    assert client.put(path, headers=HEADERS, json=assignment(" ")).status_code == 422
    assert client.put(path, json=assignment()).status_code == 403
    saved = client.put(path, headers=HEADERS, json=assignment(None, "unused"))
    assert saved.status_code == 200
    assert saved.json()["assignments"] == assignment(None, "unused", 1)["assignments"]
    assert client.put(path, headers=HEADERS, json=assignment()).status_code == 409
    assert client.get(path).json() == saved.json()


def test_additional_import_uses_corrected_identity_and_retention_removes_assignments(tmp_path):
    client, app, _, wid, _ = setup(tmp_path)
    path = f"/v1/workspaces/{wid}/channel-assignments"
    assert client.put(path, headers=HEADERS, json=assignment()).status_code == 200
    spec = {"version": "1.1.0", "channels": [{"channel_id": "actin", "label": "GFP", "stain": "GFP", "identity_source": "user_entered"}]}
    response = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
        data={"specification": json.dumps(spec)},
        files={"ch0": ("additional.tif", tiff_bytes(np.full((12, 12), 10, np.uint16)), "image/tiff")})
    assert response.status_code == 201, response.text
    client.delete(f"/v1/workspaces/{wid}", headers=HEADERS)
    cleanup(app.state.store)
    assert app.state.store.one(workspace_channel_assignments, workspace_id=wid) is None


@pytest.mark.sqlite_only
def test_upgrade_from_previous_schema(tmp_path):
    older_database(tmp_path, "0004")
    upgraded = Store(tmp_path)
    with upgraded.read() as conn:
        assert conn.exec_driver_sql("SELECT version_num FROM alembic_version").scalar_one() == schema_head()
        assert conn.exec_driver_sql("SELECT count(*) FROM workspace_channel_assignments").scalar_one() == 0


def test_explicit_unused_and_non_nuclear_roles_block_detection(tmp_path):
    from test_region_nuclear_contracts import nuclear_recipe

    client, _, _, wid, field = setup(tmp_path)
    path = f"/v1/workspaces/{wid}/channel-assignments"
    recipe = nuclear_recipe()
    recipe["defining_channel_id"] = "actin"
    for version, role, expected in [(0, "unused", "channel_assignment_unused"), (1, "measure", "channel_assignment_nuclear_role_required")]:
        saved = client.put(path, headers=HEADERS, json=assignment("DAPI", role, version))
        assert saved.status_code == 200, saved.text
        response = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS,
            json={"field_ids": [field["id"]], "recipe": recipe})
        assert response.status_code == 422 and response.json()["detail"] == expected
    ambiguous = {"version": 2, "assignments": [
        {"channel_id": "actin", "stain": "DAPI", "role": "nuclear"},
        {"channel_id": "another", "stain": "Hoechst", "role": "nuclear"},
    ]}
    assert client.put(path, headers=HEADERS, json=ambiguous).status_code == 422


def test_assignment_put_browser_preflight(tmp_path):
    client, _, _, wid, _ = setup(tmp_path)
    path = f"/v1/workspaces/{wid}/channel-assignments"
    response = client.options(path, headers={"origin": "http://test", "access-control-request-method": "PUT",
        "access-control-request-headers": "content-type,x-cytellect-request"})
    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://test"
    assert "PUT" in response.headers["access-control-allow-methods"]
    foreign = client.options(path, headers={"origin": "http://foreign", "access-control-request-method": "PUT"})
    assert foreign.status_code == 400 and "access-control-allow-origin" not in foreign.headers


def test_how_roles_were_found_is_kept_for_their_images_until_a_person_chooses(tmp_path):
    client, _, _, wid, field = setup(tmp_path)
    path, other = f"/v1/workspaces/{wid}/channel-assignments", make_field(client, wid).json()
    both = {"field_ids": [field["id"], other["id"]]}
    saved = client.put(path, headers=HEADERS, json={**assignment(role="nuclear"), **both, "decided": "image"})
    assert saved.status_code == 200, saved.text
    assert [group["decided"] for group in saved.json()["groups"]] == ["image"] == [group["decided"] for group in client.get(path).json()["groups"]]
    chosen = client.put(path, headers=HEADERS, json={**assignment(role="nuclear", version=1), "field_ids": [field["id"]]}).json()
    assert {tuple(group["field_ids"]): group.get("decided") for group in chosen["groups"]} == {(other["id"],): "image", (field["id"],): None}
    assert all("decided" not in group for group in chosen["groups"] if group["field_ids"] == [field["id"]])
    for wrong in ({"decided": "guess", **both}, {"decided": "image"}):
        assert client.put(path, headers=HEADERS, json={**assignment(version=2), **wrong}).status_code == 422


def test_a_guess_and_the_stain_that_came_with_it_say_nothing_of_the_images_that_follow(tmp_path):
    """Read by the reading of the next import (import_book.py) and by the assistant (proposals.py): each asks who stands behind a role."""
    from cytellect_analysis.colour_identity import Colour, KnownColours
    from cytellect_api import proposals
    from cytellect_api.channel_assignments import assignments_at, entries_of, said_by_person
    from cytellect_api.import_book import brief

    client, app, _, wid, field = setup(tmp_path)
    path, version = f"/v1/workspaces/{wid}/channel-assignments", 0

    def saved(**how):
        nonlocal version
        body = {**assignment("Hoechst", "nuclear", version), "field_ids": [field["id"]], **how}
        assert client.put(path, headers=HEADERS, json=body).status_code == 200
        version += 1
        with app.state.store.read() as conn:
            snapshot = assignments_at(conn, wid)
        # Nothing that an earlier version does not know is kept.
        assert all(set(group) == {"id", "field_ids", "channel_ids", "assignments"} for group in snapshot["groups"])
        known = KnownColours()
        known.add_field(brief({**field["image_info"], "reading": {"colours": [{"channel_id": "actin"}]}}, entries_of(said_by_person(snapshot))(field["id"])))
        [(name, _)] = known.identify([Colour("DAPI")])
        context, _ = proposals.build_context(app.state.store, wid, "核の大きさ")
        return name, context.channels[0].role, context.channels[0].stain, context.channels[0].label

    own = field["image_info"]["channels"][0].get("stain")
    assert saved(decided="image") == ("dapi", None, own, "Hoechst")
    assert saved() == ("actin", "nuclear", "Hoechst", "Hoechst")


@pytest.mark.parametrize(("decided", "said"), [(None, ("actin", "nuclear")), ("as_person", ("dapi", "nuclear")), ("as_name", ("dapi", "nuclear"))])
def test_roles_that_were_taken_from_another_image_have_behind_them_what_that_one_has(tmp_path, decided, said):
    from cytellect_analysis.colour_identity import Colour, KnownColours
    from cytellect_api import proposals
    from cytellect_api.channel_assignments import assignments_at, entries_of, said_by_person, unsaid_roles
    from cytellect_api.import_book import brief

    client, app, _, wid, field = setup(tmp_path)
    path, fid = f"/v1/workspaces/{wid}/channel-assignments", field["id"]
    body = {**assignment("Hoechst", "nuclear"), "field_ids": [fid], **({"decided": decided} if decided else {})}
    saved = client.put(path, headers=HEADERS, json=body)
    assert saved.status_code == 200 and saved.json()["groups"][0].get("decided") == decided == client.get(path).json()["groups"][0].get("decided")
    with app.state.store.read() as conn:
        snapshot = assignments_at(conn, wid)
    assert unsaid_roles(snapshot, [fid]) == ({fid: "name"} if decided == "as_name" else {})
    known = KnownColours()
    known.add_field(brief({**field["image_info"], "reading": {"colours": [{"channel_id": "actin"}]}}, entries_of(said_by_person(snapshot))(fid)))
    [(name, _)] = known.identify([Colour("DAPI")])
    assert (name, proposals.build_context(app.state.store, wid, "核の大きさ")[0].channels[0].role) == said


def test_a_stain_that_the_file_says_is_not_called_entered():
    from cytellect_api.channel_assignments import apply_channel_assignments

    snapshot = {"version": 1, "assignments": [], "global_field_ids": [], "groups": [{"id": "name-1", "field_ids": ["a"], "channel_ids": ["c1", "c2", "c3"], "assignments": [
        {"channel_id": "c1", "stain": "DAPI", "role": "nuclear"}, {"channel_id": "c2", "stain": "NPM1", "role": "measure"}, {"channel_id": "c3", "stain": "GFP", "role": "measure"}]}]}
    channels = [{"channel_id": "c1", "label": "SD DAPI", "stain": "DAPI", "identity_source": "ome_metadata"}, {"channel_id": "c2", "label": "FBL", "stain": "FBL", "identity_source": "filename"},
                {"channel_id": "c3", "label": "GFP", "stain": "GFP", "identity_confirmed": True}]
    row, = apply_channel_assignments(None, "w", [{"id": "a", "image_info": {"channels": channels}}], assignment_snapshot=snapshot)
    assert [(one["label"], one["stain"], one["identity_source"]) for one in row["image_info"]["channels"]] == [
        ("DAPI", "DAPI", "ome_metadata"), ("NPM1", "NPM1", "user_entered"), ("GFP", "GFP", "user_entered")]
