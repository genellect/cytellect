"""The list of varied public images and its tool (scripts/variety.py). The network is a small server of this test."""

import copy
import hashlib
import importlib.util
import io
import json
import re
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location("variety", Path(__file__).resolve().parents[1] / "scripts/variety.py")
variety = importlib.util.module_from_spec(spec)
spec.loader.exec_module(variety)
CATALOG, SOURCES = variety.load("catalog.json"), variety.load("sources.json")


def test_the_list_is_complete_and_varied():
    assert variety.problems(CATALOG) == []
    assert len(CATALOG["images"]) >= 60
    assert {image["expect"]["answer"] for image in CATALOG["images"]} == variety.ANSWERS


@pytest.mark.parametrize(("change", "problem"), [
    (lambda images: images.append(images[0]), "listed 2 times"),
    (lambda images: images[0]["expect"].update(why=""), "no expected answer"),
    (lambda images: images[0].update(licence="CC BY-NC 4.0"), "licence CC BY-NC 4.0"),
    (lambda images: images[0]["files"][0].update(sha256="0"), ": 40x_U2OS"),
    (lambda images: images[0]["kinds"].update(target="ほかの何か"), "unknown kind ほかの何か"),
    (lambda images: [images.remove(image) for image in list(images) if "ピンぼけ" in image["kinds"]["look"]], "ピンぼけ has no image and no reason"),
    (lambda images: [images.remove(image) for image in list(images) if image["source"] not in ("IDR", "Zenodo")], "IDR: "),
])
def test_what_makes_a_list_wrong_is_said(change, problem):
    catalog = copy.deepcopy(CATALOG)
    change(catalog["images"])
    assert any(problem in line for line in variety.problems(catalog))


@pytest.fixture
def host():
    """Serves `files`, whole or by range, and counts what is asked."""
    files, asked = {}, []

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            data, span = files.get(self.path), re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range", ""))
            if data is None:
                self.send_error(404)
                return
            part = data[int(span[1]):int(span[2]) + 1] if span else data
            self.send_response(206 if span else 200)
            if span:
                self.send_header("Content-Range", f"bytes {span[1]}-{span[2]}/{len(data)}")
            self.send_header("Content-Length", str(len(part)))
            self.end_headers()
            self.wfile.write(part)

        def log_message(self, *_):
            pass

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{server.server_port}", files, asked
    finally:
        server.shutdown()
        server.server_close()


def listed(name, url, data, **more):
    return {"name": name, "url": url, "bytes": len(data), "sha256": hashlib.sha256(data).hexdigest(), **more}


def test_files_are_fetched_whole_or_out_of_an_archive_and_kept(host, tmp_path):
    address, files, asked = host
    plain, inner = b"II*\0" + bytes(range(256)) * 40, b"MM\0*" + bytes(range(255, -1, -1)) * 90
    archive = io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("set/other.tif", b"x" * 100)
        pack.writestr("set/field 1.tif", inner)
    files.update({"/a.tif": plain, "/b.zip": archive.getvalue()})
    kinds = {"target": "核", "mode": "共焦点", "file": "TIFF", "look": []}
    catalog = {"images": [{"id": "P1", "kinds": kinds, "files": [listed("a.tif", f"{address}/a.tif", plain)]},
                          {"id": "P2", "kinds": {**kinds, "look": ["飽和"]}, "files": [listed("field 1.tif", f"{address}/b.zip", inner, member="set/field 1.tif")]}]}
    assert variety.fetch(catalog, tmp_path / "all") == 0
    assert (tmp_path / "all/P1/a.tif").read_bytes() == plain and (tmp_path / "all/P2/field 1.tif").read_bytes() == inner
    # A second run asks for nothing; a damaged file is fetched again.
    asked.clear()
    assert variety.fetch(catalog, tmp_path / "all") == 0 and asked == []
    (tmp_path / "all/P1/a.tif").write_bytes(b"cut")
    assert variety.fetch(catalog, tmp_path / "all") == 0 and asked == ["/a.tif"]
    assert (tmp_path / "all/P1/a.tif").read_bytes() == plain
    assert variety.fetch(catalog, tmp_path / "some", kinds=["飽和"]) == 0
    assert [path.name for path in (tmp_path / "some").rglob("*") if path.is_file()] == ["field 1.tif"]
    for ids in (["P3"], ["P1", "P3"]):
        with pytest.raises(SystemExit, match="No such image"):
            variety.fetch(catalog, tmp_path / "none", ids=ids)


def test_a_file_that_is_not_the_recorded_one_is_not_kept(host, tmp_path):
    address, files, _ = host
    kinds = {"target": "核", "mode": "共焦点", "file": "TIFF", "look": []}
    files.update({"/changed.tif": b"new!", "/longer.tif": b"image and more", "/good.tif": b"good"})
    catalog = {"images": [{"id": "P1", "kinds": kinds, "files": [
        listed("changed.tif", f"{address}/changed.tif", b"old!"), listed("longer.tif", f"{address}/longer.tif", b"image"),
        listed("gone.tif", f"{address}/gone.tif", b"gone"), listed("good.tif", f"{address}/good.tif", b"good")]}]}
    assert variety.fetch(catalog, tmp_path / "out") == 3  # The others are still fetched.
    assert [path.name for path in (tmp_path / "out/P1").iterdir()] == ["good.tif"]


def test_images_stay_out_of_the_checkout():
    for folder in (variety.ROOT, variety.ROOT / "fixtures/public/variety"):
        with pytest.raises(SystemExit, match="outside the checkout"):
            variety.fetch(CATALOG, folder)


def test_the_draw_can_be_repeated_and_takes_no_image_that_was_looked_at():
    drawn = variety.draw(SOURCES, CATALOG, 30, seed=7)
    assert drawn == variety.draw(SOURCES, CATALOG, 30, seed=7) != variety.draw(SOURCES, CATALOG, 30, seed=8)
    pages, urls = {image["page"] for image in CATALOG["images"]}, {file["url"] for image in CATALOG["images"] for file in image["files"]}
    assert not {entry["page"] for entry in drawn} & pages and not {entry["url"] for entry in drawn} & urls
    assert len({entry["study"] for entry in drawn}) == 30
    counts = [sum(entry["collection"] == name for entry in drawn) for name in SOURCES["collections"]]
    assert max(counts) <= 30 / variety.SHARE
    with pytest.raises(SystemExit, match="to draw from"):
        variety.draw(SOURCES, CATALOG, 5000, seed=7)


def test_what_is_drawn_from_can_be_fetched_and_is_named():
    for name, part in SOURCES["collections"].items():
        assert part["licence"] and len(part["studies"]) >= 6, name
        for study in part["studies"]:
            assert study["page"].startswith("https://") and study["base"].startswith("https://") and study["files"], study["id"]
            assert all(0 < size <= 300_000_000 for _, size, *_ in study["files"]), study["id"]


def test_the_command_line(capsys):
    assert variety.main(["check"]) == 0
    capsys.readouterr()
    assert variety.main(["draw", "--count", "5", "--seed", "1"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["seed"] == 1 and len(report["images"]) == 5
    assert report["sources_sha256"] == hashlib.sha256((variety.FOLDER / "sources.json").read_bytes()).hexdigest()
