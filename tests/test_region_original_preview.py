"""Original display RGB stays separate from unchanged max-RGB measurement planes."""
import hashlib
import io
import json
import tracemalloc
from pathlib import Path

import numpy as np
import pytest
import tifffile
from cytellect_analysis.display_contracts import (
    PREVIEW_DISPLAY_HEADER,
    OriginalRgbPreviewMetadata,
    RegionPreviewDisplayMetadata,
)
from cytellect_analysis.images import open_tiff, read_pixels
from cytellect_api.db import workspaces
from cytellect_api.regions import drawing_colours, drawing_original
from fastapi.testclient import TestClient
from PIL import Image
from test_api_worker import HEADERS, authenticated
from traced_memory import start_tracing

PLANE = Path(__file__).resolve().parents[1] / "fixtures/public/nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif"


@pytest.mark.parametrize("colours", [3, 4])
@pytest.mark.parametrize("form", ["strips", "tiles", "planes", "one large tile", "large tiles"])
def test_drawing_an_original_takes_no_more_memory_than_is_counted_for_it(tmp_path, colours, form):
    """In a container of the Web service it waits until so much is free. The values are those of a public image, shifted for each colour."""
    grey = (tifffile.imread(PLANE) >> 4).clip(0, 255).astype(np.uint8)
    rgb = np.stack([np.roll(grey, 97 * colour, 1) for colour in range(colours)], -1)
    options = {"strips": {}, "tiles": {"tile": (128, 128), "compression": "zlib"}, "planes": {"planarconfig": "separate"},
               "one large tile": {"tile": (2048, 2048), "compression": "zlib"}, "large tiles": {"tile": (400, 400), "compression": "zlib"}}[form]
    tifffile.imwrite(tmp_path / "rgb.tif", np.moveaxis(rgb, -1, 0) if form == "planes" else rgb, photometric="rgb",
                     extrasamples=[2] * (colours - 3), **options)

    def taken(calculate):
        start_tracing()
        try:
            return calculate(), tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()

    with open_tiff(tmp_path / "rgb.tif") as tif:
        series = tif.series[0]
        reading = taken(lambda: read_pixels(series).shape)[1]
        (shape, png), all_of_it = taken(lambda: drawing_original(series))
        counted = drawing_colours(series)
    assert shape == rgb.shape and np.array_equal(np.asarray(Image.open(io.BytesIO(png))), rgb)
    # Pillow has its own copy, of four bytes for each pixel, which Python does not count.
    most = max(reading, all_of_it, rgb.nbytes + 4 * grey.size)
    assert most <= counted <= 4 * most + 1024**2


def upload_rgb(client, *, planar=False, alpha=False):
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "Display fixture"}).json()["id"]
    rgb = np.zeros((4, 7, 4 if alpha else 3), np.uint8)
    rgb[..., :3] = [11, 23, 37]
    rgb[1, 2, :3] = [91, 52, 18]
    rgb[3, 5, :3] = [22, 77, 66]
    if alpha:
        rgb[..., 3] = 255
        rgb[1, 2, 3] = 129
    stored = np.moveaxis(rgb, -1, 0) if planar else rgb
    stream = io.BytesIO()
    tifffile.imwrite(stream, stored, photometric="rgb", planarconfig="separate" if planar else "contig")
    original = stream.getvalue()
    response = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
        data={"specification": json.dumps({"input_mode": "display-rgb", "channels": [
            {"channel_id": "signal", "label": "Display signal", "identity_confirmed": True}]})},
        files={"ch0": ("not-a-channel-name.tif", original, "image/tiff")})
    assert response.status_code == 201, response.text
    return wid, response.json()["id"], rgb, original


@pytest.mark.parametrize(("planar", "alpha"), [(False, False), (True, False), (False, True)])
def test_original_rgb_samples_size_and_alpha_survive_preview(tmp_path, planar, alpha):
    client, app, _ = authenticated(tmp_path)
    wid, fid, rgb, original = upload_rgb(client, planar=planar, alpha=alpha)
    folder = app.state.store.safe_path("workspaces", wid, "fields", fid)
    measured_before = (folder / "channel-signal.npy").read_bytes()
    assert np.array_equal(np.load(io.BytesIO(measured_before)), rgb[..., :3].max(axis=-1))
    expires = app.state.store.one(workspaces, id=wid)["expires"]
    response = client.get(f"/v1/region-fields/{fid}/preview?channel_id=signal", headers={"origin": "http://test"})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    assert np.array_equal(np.asarray(Image.open(io.BytesIO(response.content))), rgb)
    header = response.headers[PREVIEW_DISPLAY_HEADER]
    assert header.isascii() and PREVIEW_DISPLAY_HEADER in response.headers["access-control-expose-headers"]
    display = RegionPreviewDisplayMetadata.model_validate_json(header).root
    assert isinstance(display, OriginalRgbPreviewMetadata)
    assert display.mode == "original-display-rgb" and display.value_basis == "display-rgb-code"
    assert display.source_axes == ("SYX" if planar else "YXS")
    assert display.rendered_shape == rgb.shape and display.alpha_preserved is alpha
    assert display.source_file_sha256 == hashlib.sha256(original).hexdigest()
    assert not display.contrast_applied and display.sample_values_unchanged
    assert (folder / "ch0.tif").read_bytes() == original
    assert (folder / "channel-signal.npy").read_bytes() == measured_before
    assert app.state.store.one(workspaces, id=wid)["expires"] == expires


@pytest.mark.parametrize("query", ["gain=2", "low=1", "high=99"])
def test_original_preview_does_not_silently_ignore_contrast_request(tmp_path, query):
    client, _, _ = authenticated(tmp_path)
    _, fid, _, _ = upload_rgb(client)
    response = client.get(f"/v1/region-fields/{fid}/preview?channel_id=signal&{query}")
    assert response.status_code == 422
    assert response.json()["detail"] == "original_rgb_preview_has_no_contrast_adjustment"
    assert PREVIEW_DISPLAY_HEADER not in response.headers


@pytest.mark.parametrize("change", ["modified", "missing"])
def test_original_preview_fails_closed_without_using_measurement_fallback(tmp_path, change):
    client, app, _ = authenticated(tmp_path)
    wid, fid, _, original = upload_rgb(client)
    path = app.state.store.safe_path("workspaces", wid, "fields", fid, "ch0.tif")
    if change == "modified":
        path.write_bytes(original[:-1] + bytes([original[-1] ^ 1]))
    else:
        path.unlink()
    response = client.get(f"/v1/region-fields/{fid}/preview?channel_id=signal")
    assert response.status_code == 409 and response.json()["detail"] == "region_original_image_mismatch"
    assert PREVIEW_DISPLAY_HEADER not in response.headers


def test_original_preview_uses_live_owner_and_exposes_truthful_union(tmp_path):
    client, app, _ = authenticated(tmp_path)
    wid, fid, _, _ = upload_rgb(client)
    other = TestClient(app)
    other.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    response = other.get(f"/v1/region-fields/{fid}/preview?channel_id=signal")
    assert response.status_code == 404 and PREVIEW_DISPLAY_HEADER not in response.headers
    document = app.openapi()
    schema = document["components"]["schemas"]["RegionPreviewDisplayMetadata"]
    assert {item["$ref"].rsplit("/", 1)[1] for item in schema["anyOf"]} == {
        "PreviewDisplayMetadata", "OriginalRgbPreviewMetadata"}
    assert client.delete(f"/v1/workspaces/{wid}", headers=HEADERS).status_code == 200
    assert client.get(f"/v1/region-fields/{fid}/preview?channel_id=signal").status_code == 404
