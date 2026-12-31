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
    (lambda images: images[0]["files"][0].update(name="../a.tif"), "Z01: ../a.tif"),
    (lambda images: images[0].update(id=".."), "..: not the name of a folder"),
    (lambda images: images[0].update(seen=None), "when its answer was decided"),
    (lambda images: images[0].update(draw={"seed": "7", "drawn": "2026-12-25"}), "the draw it comes from"),
    (lambda images: images[0].update(draw=None), "the draw it comes from"),
    (lambda images: images[0].update(chosen_for="x"), "chosen for a question that is not listed"),
    (lambda images: next(image for image in images if "chosen_for" in image).update(draw={"seed": 7, "drawn": "2026-12-31"}), "or drawn as well"),
    (lambda images: [images.remove(image) for image in list(images) if "chosen_for" in image], "a question without its rule"),
    (lambda images: [image.pop("chosen_for", None) for image in images], "BioImage Archive: "),
    (lambda images: images[0].update(exception={"plane": "middle"}), "has no reason"),
    (lambda images: images[0].update(colours=["DAPI", "GFP"]), "has no reason"),
    (lambda images: images[0].update(colours_not_in_file=True), "and none is listed"),
    (lambda images: images[0].update(resolution_um=0.26), "a resolution beside the recorded size"),
    (lambda images: images[0]["files"][0].update(part_of="other.vsi"), "part of one that is not listed"),
    (lambda images: images[0]["kinds"].update(target="ほかの何か"), "unknown kind ほかの何か"),
    (lambda images: [images.remove(image) for image in list(images) if "ピンぼけ" in image["kinds"]["look"]], "ピンぼけ has no image and no reason"),
    (lambda images: [images.remove(image) for image in list(images) if image["source"] not in ("IDR", "Zenodo")], "IDR: "),
])
def test_what_makes_a_list_wrong_is_said(change, problem):
    catalog = copy.deepcopy(CATALOG)
    change(catalog["images"])
    assert any(problem in line for line in variety.problems(catalog))


@pytest.mark.parametrize("missing", ["rule", "written"])
def test_a_question_names_its_rule_and_where_that_is_written(missing):
    catalog = copy.deepcopy(CATALOG)
    next(iter(catalog["chosen_for"].values()))[missing] = ""
    assert any("a question without its rule" in line for line in variety.problems(catalog))


def test_the_check_says_how_many_images_stand_outside_the_share(capsys):
    assert variety.main(["check"]) == 0
    said = capsys.readouterr().out
    for question in CATALOG["chosen_for"]:
        assert f"{sum(image.get('chosen_for') == question for image in CATALOG['images'])} of them chosen for {question}" in said


def test_whole_draws_join_the_list_one_after_the_other():
    """At each of the five stages, 30 images are listed with their answers before the product sees them."""
    like = CATALOG["images"][0]
    for seed in range(20):
        catalog, studies = {**CATALOG, "images": list(CATALOG["images"])}, set()
        for stage in range(5):
            drawn = variety.draw(SOURCES, catalog, 30, seed=100 * seed + stage)
            studies |= {entry["study"] for entry in drawn}
            catalog["images"] += [{**like, "id": f"D{stage}-{index}", "source": entry["collection"], "page": entry["page"], "licence": entry["licence"],
                                   "seen": False, "draw": {"seed": 100 * seed + stage, "drawn": "2026-12-25"},
                                   "files": [{"name": "a.tif", "url": entry["url"], "bytes": entry["bytes"], "sha256": "0" * 64}]}
                                  for index, entry in enumerate(drawn)]
            assert variety.problems(catalog) == []
        assert len(studies) == 150


@pytest.fixture
def host():
    """Serves `files`, whole or by range, and counts what is asked. Of a path with /whole/ it never sends a range, and a
    path with /cut/ ends in the middle the first time it is asked for more than a byte."""
    files, asked, cut = {}, [], set()

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self):
            asked.append(self.path)
            data, span = files.get(self.path), re.fullmatch(r"bytes=(\d+)-(\d+)", self.headers.get("Range", ""))
            if data is None:
                self.send_error(404)
                return
            if "/whole/" in self.path:
                span = None
            part = data[int(span[1]):int(span[2]) + 1] if span else data
            self.send_response(206 if span else 200)
            if span:
                self.send_header("Content-Range", f"bytes {span[1]}-{span[2]}/{len(data)}")
            self.send_header("Content-Length", str(len(part)))
            self.end_headers()
            if "/cut/" in self.path and len(part) > 1 and self.path not in cut:
                cut.add(self.path)
                part, self.close_connection = part[:len(part) // 2], True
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


def test_a_host_that_sends_whole_files_only_and_one_that_breaks_off(host, tmp_path, monkeypatch):
    address, files, asked = host
    monkeypatch.setattr(variety.time, "sleep", lambda seconds: None)
    inner, archive = bytes(range(256)) * 700, io.BytesIO()
    with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED) as pack:
        pack.writestr("set/a.tif", inner)
    paths = [f"/{kind}/{name}" for kind in ("whole", "cut", "whole/cut") for name in ("a.zip", "a.tif")]
    files.update({path: archive.getvalue() if path.endswith("zip") else inner for path in paths})
    kinds = {"target": "核", "mode": "共焦点", "file": "TIFF", "look": []}
    catalog = {"images": [{"id": f"P{index}", "kinds": kinds, "files": [
        listed("a.tif", address + path, inner, **({"member": "set/a.tif"} if path.endswith("zip") else {}))]} for index, path in enumerate(paths)]}
    assert variety.fetch(catalog, tmp_path / "out") == 0
    assert all((tmp_path / f"out/P{index}/a.tif").read_bytes() == inner for index in range(len(paths)))
    assert len([path for path in (tmp_path / "out").rglob("*") if path.is_file()]) == len(paths)  # Nothing else is left.
    assert asked.count("/cut/a.tif") == 2


def test_a_host_that_does_not_answer_is_asked_four_times(tmp_path, monkeypatch):
    waited = []
    monkeypatch.setattr(variety.time, "sleep", waited.append)
    with pytest.raises(OSError):
        variety.take(listed("a.tif", "http://127.0.0.1:1/a.tif", b"x"), tmp_path / "a.tif")
    assert waited == [2, 8, 20]


def test_a_host_that_does_not_answer_holds_up_neither_the_others_nor_its_own_files(host, tmp_path, monkeypatch):
    address, files, _ = host
    asked, take = [], variety.take

    def silent(file, target):
        if "127.0.0.1" in file["url"]:
            return take(file, target)
        asked.append(file["name"])
        raise TimeoutError("silent")
    monkeypatch.setattr(variety, "take", silent)
    kinds = {"target": "核", "mode": "共焦点", "file": "TIFF", "look": []}
    files.update({"/a.tif": b"good"})
    catalog = {"images": [{"id": "P1", "kinds": kinds, "files": [listed(name, f"https://silent.invalid/{name}", b"x") for name in ("1.tif", "2.tif", "3.tif")]},
                          {"id": "P2", "kinds": kinds, "files": [listed("a.tif", f"{address}/a.tif", b"good")]}]}
    assert variety.fetch(catalog, tmp_path / "out") == 3
    assert asked == ["1.tif"] and (tmp_path / "out/P2/a.tif").read_bytes() == b"good"


def test_no_file_is_written_outside_the_output_folder(tmp_path):
    kinds = {"target": "核", "mode": "共焦点", "file": "TIFF", "look": []}
    for name, file in (("..", "a.tif"), ("/tmp/x", "a.tif"), ("P1", "../a.tif"), ("P1", "a\\b.tif"), ("P1", "..")):
        catalog = {"images": [{"id": name, "kinds": kinds, "files": [listed(file, "https://example.invalid/a.tif", b"x")]}]}
        with pytest.raises(SystemExit, match="would leave the output folder"):
            variety.fetch(catalog, tmp_path / "out")
    assert not (tmp_path / "out").exists()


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
    with pytest.raises(SystemExit, match="to draw from"):
        variety.draw(SOURCES, CATALOG, 5000, seed=7)


def test_what_is_drawn_from_can_be_fetched_and_is_named():
    for name, part in SOURCES["collections"].items():
        assert part["studies"], name
        for study in part["studies"]:
            assert study["licence"] in variety.LICENCES, study["id"]
            assert study["page"].startswith("https://") and study["base"].startswith("https://") and study["files"], study["id"]
            assert all(0 < size <= 300_000_000 for _, size, *_ in study["files"]), study["id"]


def test_the_command_line(capsys):
    assert variety.main(["check"]) == 0
    capsys.readouterr()
    assert variety.main(["draw", "--count", "5", "--seed", "1"]) == 0
    report = json.loads(capsys.readouterr().out)
    assert report["seed"] == 1 and len(report["images"]) == 5
    for name in ("sources", "catalog"):  # Together with the seed they give the same draw.
        assert report[f"{name}_sha256"] == hashlib.sha256((variety.FOLDER / f"{name}.json").read_bytes()).hexdigest()
