"""Display receipts correspond to exact pixels, never authoritative measurements."""
import io
import json
import math
import tracemalloc
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from cytellect_analysis.display_contracts import PREVIEW_DISPLAY_HEADER, PreviewDisplayMetadata
from cytellect_analysis.images import read_tiff, reduced_picture, render_preview, render_preview_with_display
from cytellect_api.db import workspaces
from cytellect_api.regions import drawing
from cytellect_worker.main import process_one
from fastapi.testclient import TestClient
from open_files import answers_close_files  # noqa: F401
from PIL import Image
from test_api_optional_channels import metadata
from test_api_worker import HEADERS, authenticated
from test_region_api import tiff_bytes
from traced_memory import start_tracing

pytestmark = pytest.mark.usefixtures("answers_close_files")

PUBLIC = Path(__file__).resolve().parents[1] / "fixtures/public"


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16, np.int16, np.uint32, np.int32, np.float32])
def test_drawing_takes_no_more_memory_than_is_counted_for_it(tmp_path, dtype):
    """In a container of the Web service it waits until so much is free. The values are those of a public image, spread wide where the type
    has room for it."""
    plane = tifffile.imread(PUBLIC / "nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif").astype(np.uint16)
    np.save(tmp_path / "plane.npy", (plane >> 8 if dtype is np.uint8 else plane >> 1 if dtype is np.int16 else plane * (1 if dtype is np.uint16 else 70_001.0)).astype(dtype))
    start_tracing()
    try:
        render_preview_with_display({"c": np.load(tmp_path / "plane.npy")}, "c", 0, 100, 1, field_id="f", composite=False)
        taken = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert taken <= drawing(tmp_path / "plane.npy") <= 2 * taken + 1024**2


@pytest.mark.parametrize("dtype", [np.uint8, np.uint16, np.float32])
def test_drawing_a_plane_beyond_the_side_of_a_screen_is_counted_too(tmp_path, dtype):
    """It is drawn in bands. The public image, repeated until it is 6,000 pixels wide and high."""
    plane = tifffile.imread(PUBLIC / "nuclear-scale/ds6b-30min-cis100-294-nuclear-640.tif").astype(np.uint16)
    plane = np.tile(plane, [math.ceil(6000 / length) for length in plane.shape])[:6000, :6000]
    np.save(tmp_path / "plane.npy", (plane >> 8 if dtype is np.uint8 else plane).astype(dtype))
    del plane
    start_tracing()
    try:
        render_preview_with_display({"c": np.load(tmp_path / "plane.npy", mmap_mode="r")}, "c", 0.1, 99.9, 1, field_id="f", composite=False)
        taken = tracemalloc.get_traced_memory()[1]
    finally:
        tracemalloc.stop()
    assert taken <= drawing(tmp_path / "plane.npy") <= 2 * taken + 1024**2


def pixels(png):
    # A single-channel preview is a grayscale PNG (#317 A7); as a browser draws it, R = G = B.
    return np.asarray(Image.open(io.BytesIO(png)).convert("RGB"))


@pytest.mark.parametrize("gain", [0.1, 1, 2, 10])
def test_exact_16_bit_render_and_effective_range_do_not_modify_input(gain):
    original = np.array([[100, 1100, 2100], [3100, 4100, 5100]], np.uint16)
    preserved = original.copy()
    png, display = render_preview_with_display({"signal": original}, "signal", 20, 80, gain, field_id="f")
    plane = display.planes[0]
    assert (plane.source_min, plane.source_max) == (100, 5100)
    assert (plane.percentile_low_value, plane.percentile_high_value) == (1100, 4100)
    assert plane.normalization_span == 3000 and plane.dtype == "uint16"
    assert (plane.display_black_value, plane.display_white_value) == (1100, 1100 + 3000 / gain)
    expected = (np.clip((original.astype(float) - 1100) / 3000 * gain, 0, 1) * 255).astype(np.uint8)
    np.testing.assert_array_equal(pixels(png), np.repeat(expected[..., None], 3, axis=2))
    np.testing.assert_array_equal(original, preserved)
    assert render_preview({"signal": original}, "signal", 20, 80, gain) == png


@pytest.mark.parametrize("dtype,low,high", [(np.uint8, 0, 255), (np.uint16, 90, 4095), (np.uint16, 0, 65535), (np.int16, -300, 900), (np.uint32, 70_000, 75_000),
                                            (np.uint32, 0, 5_000_000), (np.int32, -2_000_000, 9)])
@pytest.mark.parametrize("percents,gain", [((0, 100), 1), ((.1, 99.9), 1), ((1, 99), 2.5), ((37.3, 62.9), .3)])
def test_the_table_draws_the_picture_of_calculating_every_pixel(dtype, low, high, percents, gain):
    values = np.random.default_rng(7).integers(low, high, (41, 37), dtype=dtype, endpoint=True)
    png, display = render_preview_with_display({"x": values}, "x", *percents, gain)
    black, white = np.percentile(values, percents)
    assert (display.planes[0].percentile_low_value, display.planes[0].percentile_high_value) == (black, white)
    expected = (np.clip((values.astype(float) - black) / max(white - black, 1) * gain, 0, 1) * 255).astype(np.uint8)
    np.testing.assert_array_equal(np.asarray(Image.open(io.BytesIO(png))), expected)


@pytest.mark.parametrize("path", [*sorted(PUBLIC.glob("bbbc013/*.tif")), *sorted(PUBLIC.glob("nuclear-scale/*.tif")), *sorted(PUBLIC.glob("bbbc039/image/*.tif"))[:2]],
                         ids=lambda path: path.name)
def test_the_table_draws_the_same_picture_of_real_images(path):
    values = tifffile.imread(path)
    for percents, gain in (((0, 100), 1), ((.1, 99.9), 2)):
        black, white = np.percentile(values, percents)
        shown = (np.clip((values.astype(float) - black) / max(white - black, 1) * gain, 0, 1) * 255).astype(np.uint8)
        png, _ = render_preview_with_display({"x": values}, "x", *percents, gain)
        np.testing.assert_array_equal(np.asarray(Image.open(io.BytesIO(png))), shown)


def test_a_smaller_picture_is_the_mean_of_squares():
    picture = np.array([[0, 1, 10, 20, 7], [1, 1, 30, 40, 8], [5, 6, 255, 255, 9]], np.uint8)
    # By two: 3/4 of a unit rounds up, 25 stays, and at the edge only the pixels that exist count (7.5 → 8, 5.5 → 6).
    np.testing.assert_array_equal(reduced_picture(picture, 3), [[1, 25, 8], [6, 255, 9]])
    assert reduced_picture(picture, 5) is picture
    assert reduced_picture(np.zeros((2304, 1500), np.uint8), 1024).shape == (768, 500)


@pytest.mark.parametrize("value", [0, 4095])
def test_constant_plane_keeps_source_value_and_explicit_span(value):
    png, display = render_preview_with_display({"x": np.full((3, 3), value, np.uint16)}, "x")
    plane = display.planes[0]
    assert plane.constant_plane and plane.source_min == plane.source_max == value
    assert (plane.display_black_value, plane.display_white_value) == (value, value + 1)
    assert not pixels(png).any()


def test_percentile_collapse_is_distinct_from_constant_and_legacy_float_is_supported():
    a = np.zeros((100, 100), np.uint16)
    a[-1, -1] = 99
    _, display = render_preview_with_display({"x": a}, "x", 1, 99)
    plane = display.planes[0]
    assert not plane.constant_plane and plane.normalization_span == 1
    assert plane.percentile_low_value == plane.percentile_high_value == 0
    _, legacy = render_preview_with_display({"x": np.array([[-2.5, 0., 7.5]])}, "x", legacy=True)
    assert legacy.planes[0].dtype == "float64" and legacy.planes[0].source_min == -2.5
    assert legacy.planes[0].value_basis == "legacy-imported"


def test_native_merge_omits_unacquired_plane_but_preserves_rgb_formula():
    channels = {"dapi": np.array([[0, 100]], np.uint8), "gfp": np.array([[10, 20]], np.uint16)}
    png, display = render_preview_with_display(channels)
    assert display.composite and [p.channel_id for p in display.planes] == ["gfp", "dapi"]
    np.testing.assert_array_equal(pixels(png), [[[0, 0, 0], [0, 255, 255]]])


@pytest.mark.parametrize("value", [float("nan"), float("inf"), -float("inf")])
def test_settings_that_are_no_numbers_fail_closed(value):
    with pytest.raises(ValueError, match="invalid_display_pixels"):
        render_preview_with_display({"x": np.array([[value]], complex)}, "x")
    with pytest.raises(ValueError, match="invalid_display_settings"):
        render_preview_with_display({"x": np.zeros((1, 1))}, "x", gain=value)


def test_rgb_legacy_receipt_describes_imported_pixels_without_claiming_native_stain(tmp_path):
    rgba = np.array([[[10, 20, 30, 255], [40, 2, 3, 255]]], np.uint8)
    path = tmp_path / "rgba.tif"
    tifffile.imwrite(path, rgba, photometric="rgb")
    with pytest.raises(ValueError):
        read_tiff(path)
    converted = read_tiff(path, legacy=True)
    np.testing.assert_array_equal(converted, [[30, 40]])
    _, display = render_preview_with_display({"x": converted}, "x", legacy=True)
    assert display.planes[0].source_min == 30 and display.planes[0].source_max == 40
    assert display.planes[0].value_basis == "legacy-imported"


def test_generic_named_merge_is_a_real_plane_and_preview_preserves_reviewed_measurements(tmp_path):
    client, app, settings = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "display"}).json()["id"]
    image = np.full((12, 12), 100, np.uint16)
    image[4:6, 4:6] = [[1100, 2100], [3100, 4100]]
    labels = np.zeros((12, 12), np.uint32)
    labels[4:6, 4:6] = 17
    uploaded = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
        data={"specification": json.dumps({"channels": [{"channel_id": "merge", "label": "測定信号", "identity_confirmed": True}]})},
        files={"ch0": ("image.tif", tiff_bytes(image)), "labels": ("labels.tif", tiff_bytes(labels))})
    assert uploaded.status_code == 201, uploaded.text
    fid = uploaded.json()["id"]
    request = {"field_ids": [fid], "recipe": {"region_set_id": "objects", "label": "Regions", "source": "imported"},
               "backgrounds": {fid: {"merge": {"confirmed": True, "polygon": [[0, 0], [2, 0], [2, 2], [0, 2]]}}}}
    queued = client.post(f"/v1/workspaces/{wid}/region-analyses", headers=HEADERS, json=request)
    assert queued.status_code == 202, queued.text
    rid = queued.json()["revision_id"]
    assert process_one(app.state.store, settings)
    assert client.post(f"/v1/revisions/{rid}/review", headers=HEADERS).status_code == 200
    before = {suffix: client.get(f"/v1/revisions/{rid}{suffix}").json()
              for suffix in ("", "/measurements", f"/region-masks?field_id={fid}")}
    assert before["/measurements"]["field_tables"][fid]["rows"][0]["mean"] == 2600
    expires = app.state.store.one(workspaces, id=wid)["expires"]
    response = client.get(f"/v1/region-fields/{fid}/preview?channel_id=merge&gain=2", headers={"origin": "http://test"})
    assert response.status_code == 200 and response.headers["cache-control"] == "no-store"
    header = response.headers[PREVIEW_DISPLAY_HEADER]
    assert header.isascii() and PREVIEW_DISPLAY_HEADER in response.headers["access-control-expose-headers"]
    display = PreviewDisplayMetadata.model_validate_json(header)
    assert not display.composite and display.field_id == fid and display.requested_channel == "merge"
    assert display.planes[0].display_white_value == 2100 and pixels(response.content).max() == 255
    assert before == {suffix: client.get(f"/v1/revisions/{rid}{suffix}").json() for suffix in before}
    assert app.state.store.one(workspaces, id=wid)["expires"] == expires
    # An image that is small already is the same in every size; another size is not known.
    for size in ("full", "reduced"):
        assert client.get(f"/v1/region-fields/{fid}/preview?channel_id=merge&gain=2&size={size}").content == response.content
    assert client.get(f"/v1/region-fields/{fid}/preview?channel_id=merge&size=tiny").status_code == 422
    second = TestClient(app)
    second.post("/v1/invitations/redeem", headers=HEADERS, json={"token": app.state.store.invite()})
    denied = second.get(f"/v1/region-fields/{fid}/preview?channel_id=merge")
    assert denied.status_code == 404 and PREVIEW_DISPLAY_HEADER not in denied.headers


def test_native_header_actual_plane_dtypes_and_openapi(tmp_path):
    client, app, _ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "native"}).json()["id"]
    uploaded = client.post(f"/v1/workspaces/{wid}/fields", headers=HEADERS,
        data={"metadata": json.dumps(metadata())}, files={
            "dapi": ("nuclear.tif", tiff_bytes(np.array([[0, 255]], np.uint8))),
            "gfp": ("signal.tif", tiff_bytes(np.array([[100, 4095]], np.uint16)))})
    assert uploaded.status_code == 201, uploaded.text
    fid = uploaded.json()["id"]
    response = client.get(f"/v1/fields/{fid}/preview")
    display = PreviewDisplayMetadata.model_validate_json(response.headers[PREVIEW_DISPLAY_HEADER])
    assert [(p.channel_id, p.dtype, p.source_max) for p in display.planes] == [("gfp", "uint16", 4095), ("dapi", "uint8", 255)]
    document = app.openapi()
    assert "PreviewPlaneDisplay" in document["components"]["schemas"]
    for path in ("/v1/fields/{fid}/preview", "/v1/region-fields/{fid}/preview"):
        contract = document["paths"][path]["get"]["responses"]["200"]
        assert list(contract["content"]) == ["image/png"]
        assert contract["headers"][PREVIEW_DISPLAY_HEADER]["content"]["application/json"]["schema"]["$ref"].endswith("PreviewDisplayMetadata")


# --- planes of other types, and beyond 4,096 px ---

def picture(png):
    return np.asarray(Image.open(io.BytesIO(png)))


@pytest.mark.parametrize("scale", [1.0, 1e-4, 1e6])
def test_fractions_are_drawn_by_their_own_range(scale):
    """The picture of a camera image and of the same image divided by a number are the same."""
    counts = np.random.default_rng(1).integers(100, 4000, (60, 80), np.uint16)
    before, _ = render_preview_with_display({"c": counts}, "c", 1, 99, composite=False)
    png, shown = render_preview_with_display({"c": (counts * scale).astype(np.float64)}, "c", 1, 99, composite=False)
    assert np.abs(picture(png).astype(int) - picture(before)).max() <= 1
    plane = shown.planes[0]
    assert plane.dtype == "float64" and plane.normalization_span == pytest.approx(
        (np.percentile(counts, 99) - np.percentile(counts, 1)) * scale)
    assert "pixels_per_picture_pixel" not in plane.model_dump()


def test_negative_values_and_pixels_without_a_number_have_a_picture():
    plane = np.linspace(-3, 5, 48, dtype=np.float32).reshape(6, 8)
    plane[2, 3], plane[0, 1] = np.nan, np.inf
    png, shown = render_preview_with_display({"c": plane}, "c", composite=False)
    drawn = picture(png)
    assert drawn[2, 3] == drawn[0, 1] == drawn[0, 0] == 0 and drawn[-1, -1] == 255
    assert (shown.planes[0].source_min, shown.planes[0].source_max) == (-3, 5)
    empty, shown = render_preview_with_display({"c": np.full((4, 5), np.nan)}, "c", composite=False)
    assert not picture(empty).any() and shown.planes[0].constant_plane


def test_a_large_plane_is_drawn_smaller_and_band_by_band(monkeypatch):
    from cytellect_analysis import field_bands

    plane = np.random.default_rng(2).integers(0, 60_000, (5, 9001), np.uint16)
    png, shown = render_preview_with_display({"c": plane}, "c", 0, 100, composite=False)
    drawn = picture(png)
    assert drawn.shape == (2, 3001) and shown.planes[0].pixels_per_picture_pixel == 3
    low, high = plane.min(), plane.max()
    gray = ((plane.astype(float) - low) / (high - low) * 255).astype(np.uint8)
    assert drawn[0, 7] == round(gray[:3, 21:24].mean()) and drawn[1, 3000] == round(gray[3:, 9000:].mean())
    monkeypatch.setattr(field_bands, "BAND_PIXELS", 9001 * 3)
    assert render_preview_with_display({"c": plane}, "c", 0, 100, composite=False)[0] == png
    png, shown = render_preview_with_display({"c": plane}, "c", 0, 100, composite=False, side=1024)
    assert picture(png).shape == (1, 1001) and shown.planes[0].pixels_per_picture_pixel == 9


@pytest.mark.parametrize("dtype", [np.uint16, np.float32, np.int32])
def test_a_small_picture_of_any_type_shows_the_same(dtype):
    plane = np.random.default_rng(3).integers(0, 60_000, (70, 90)).astype(dtype)
    full, whole = render_preview_with_display({"c": plane}, "c", 1, 99, composite=False)
    small, shown = render_preview_with_display({"c": plane}, "c", 1, 99, composite=False, side=30)
    assert shown == whole and picture(small).shape == (24, 30)
    assert picture(small)[1, 2] == round(float(picture(full)[3:6, 6:9].mean()))


def test_outlines_of_a_large_field_have_fewer_corners_and_stay_in_place(tmp_path):
    from cytellect_analysis.masks import contours
    from cytellect_api.regions import outlines

    store = SimpleNamespace(files=SimpleNamespace(taking=lambda memory: nullcontext()))

    labels = np.zeros((40, 9000), np.uint32)
    y, x = np.indices(labels.shape)
    labels[(y - 20) ** 2 + (x - 700) ** 2 < 15 ** 2] = 4
    np.save(tmp_path / "labels.npy", labels)
    exact, shown = contours(labels)[0], outlines(store, tmp_path / "labels.npy")[0]
    assert shown["id"] == 4 and len(shown["points"]) < len(exact["points"]) / 3
    corners = {tuple(point) for point in exact["points"]}
    assert all(tuple(point) in corners for point in shown["points"])
    np.save(tmp_path / "labels.npy", labels[:, :4096])
    assert outlines(store, tmp_path / "labels.npy")[0] == exact
def test_a_picture_for_a_list_is_not_darkened_by_a_few_bright_pixels(tmp_path):
    client, *_ = authenticated(tmp_path)
    wid = client.post("/v1/workspaces", headers=HEADERS, json={"title": "small"}).json()["id"]
    image = np.zeros((900, 1300), np.uint16)
    image[0, 0], image[600:, :] = 60_000, 30_000  # one bright pixel sets the white of the open image, and not that of a list
    fid = client.post(f"/v1/workspaces/{wid}/region-fields", headers=HEADERS,
        data={"specification": json.dumps({"channels": [{"channel_id": "signal", "label": "signal", "identity_confirmed": True}]})},
        files={"ch0": ("image.tif", tiff_bytes(image))}).json()["id"]
    shown = {}
    for size in ("full", "reduced", "small", "small"):  # the second time from the saved picture
        response = client.get(f"/v1/region-fields/{fid}/preview?channel_id=signal&size={size}")
        display = PreviewDisplayMetadata.model_validate_json(response.headers[PREVIEW_DISPLAY_HEADER])
        assert (display.planes[0].display_black_value, display.planes[0].display_white_value) == (0, 30_000 if size == "small" else 60_000)
        picture = np.asarray(Image.open(io.BytesIO(response.content)))
        assert shown.setdefault(size, picture.tolist()) == picture.tolist()
        assert picture[-1, -1] == (255 if size == "small" else 127)
    assert {size: (len(picture), len(picture[0])) for size, picture in shown.items()} == {"full": (900, 1300), "reduced": (450, 650), "small": (150, 217)}
