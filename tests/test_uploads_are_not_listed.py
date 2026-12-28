"""No setting limits which images are taken (owner's decision of 2026-12-25).

An environment that others could reach once refused every image but six registered ones, so nobody could try their own
there. The images are published and real: BBBC039 was not among the six. Another setting once took no image
of anyone, only made-up ones of its own.
"""
import json

from cytellect_api.app import create_app
from cytellect_api.config import Settings
from fastapi.testclient import TestClient
from test_api_optional_channels import metadata
from test_api_worker import HEADERS
from test_intake_inspect import FIXTURE, ROOT, inspect, ome_from_public

IMAGE = next((FIXTURE / "image").glob("*.tif")).read_bytes()
CHANNEL = json.dumps({"channels": [{"channel_id": "dna", "label": "DNA", "identity_confirmed": True}], "metadata": {}})


def test_every_way_in_takes_anyones_images(tmp_path, monkeypatch):
    monkeypatch.setenv("CYTELLECT_DATA_DIR", str(tmp_path))
    monkeypatch.setenv("CYTELLECT_APP_ORIGIN", "http://test")
    monkeypatch.setenv("CYTELLECT_SECURE_COOKIES", "false")
    monkeypatch.setenv("CYTELLECT_UPLOAD_ALLOWLIST", str(ROOT / "fixtures/public/workspace-inputs.json"))  # what once did it
    monkeypatch.setenv("CYTELLECT_DEMO", "true")  # and this
    app = create_app(Settings.from_env())
    client = TestClient(app)
    assert client.post("/v1/invitations/redeem", json={"token": app.state.store.invite()}, headers=HEADERS).status_code == 200

    def add(place, **request):
        wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "own images"}).json()["id"]
        return client.post(f"/v1/workspaces/{wid}/{place}", headers=HEADERS, **request)

    image = ("own.tif", IMAGE, "image/tiff")
    answers = {
        "inspect": inspect(client, IMAGE),
        "channels": add("region-fields", data={"specification": CHANNEL}, files={"ch0": image}),
        "ome": add("region-fields/ome", files={"ome": ("own.ome.tif", ome_from_public(), "image/tiff")}),
        "stains": add("fields", data={"metadata": json.dumps(metadata())}, files={"dapi": image, "gfp": image}),
        "table": add("tables", files={"file": ("own.csv", b"field_id,value\na,2\nb,3\n", "text/csv")}, data={"mode": "descriptive"}),
    }
    assert {name: answer.status_code for name, answer in answers.items()} == {
        "inspect": 200, "channels": 201, "ome": 201, "stains": 201, "table": 201}, {
        name: answer.text for name, answer in answers.items() if answer.status_code >= 400}
