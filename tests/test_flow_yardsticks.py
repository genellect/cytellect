"""The twenty experiments of the researcher's flow, the files that are made of them, and how a run is kept
(scripts/flow_yardsticks.py, scripts/flow_files.py). No network, browser or detector: the pixels here are synthetic rows of
numbers (合成). The rules by which a run is judged are tested in apps/web/scripts/flow-yardsticks.test.mjs."""

import copy
import hashlib
import importlib.util
import io
import json
import os
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pytest
import tifffile
from cytellect_analysis.open_images import open_images

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))


def loaded(name):
    spec = importlib.util.spec_from_file_location(name, SCRIPTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    spec.loader.exec_module(module)
    return module


files, yard = loaded("flow_files"), loaded("flow_yardsticks")
LISTED, CATALOG = yard.load(), json.loads(yard.CATALOG.read_text(encoding="utf-8"))


def test_twenty_experiments_with_every_shape_are_listed_completely():
    assert yard.problems(LISTED, CATALOG) == []
    experiments = LISTED["experiments"]
    assert len(experiments) == 20
    assert {experiment["review"] for experiment in experiments} == {None, *range(1, 9)}
    assert sum("tissue" in experiment["has"] for experiment in experiments) >= 6
    assert {"japanese", "restarting", "exposure", "once", "twice", "groups", "two-factors", "plate", "split-colours",
            "exported", "table", "stack"} <= set(LISTED["shapes"])
    assert sum(experiment["names"]["from"] == "study" for experiment in experiments) >= 10


def test_the_document_shows_every_experiment():
    text = (yard.ROOT / "docs/flow-yardsticks.md").read_text(encoding="utf-8")
    for experiment in LISTED["experiments"]:
        assert f"| {experiment['id']} | {experiment['line']} |" in text


def by_id(listed, ident):
    return next(experiment for experiment in listed["experiments"] if experiment["id"] == ident)


def in_field(listed, ident, field):
    return [file for file in by_id(listed, ident)["files"] if file.get("field") == field]


@pytest.mark.parametrize(("change", "problem"), [
    (lambda listed: listed["experiments"].append(listed["experiments"][0]), "listed 2 times"),
    (lambda listed: by_id(listed, "F09")["files"].append(by_id(listed, "F09")["files"][0]), "twice"),
    (lambda listed: by_id(listed, "F09")["files"][0].update(path="../a.tif"), "leaves its folder"),
    (lambda listed: by_id(listed, "F09")["files"][0].pop("unit"), "no group, unit or field"),
    (lambda listed: by_id(listed, "F09")["files"][0].update(group="ほか"), "no group, unit or field"),
    (lambda listed: next(file for file in by_id(listed, "F12")["files"] if file.get("beside")).update(group="0min"), "no group, unit or field"),
    (lambda listed: by_id(listed, "F09")["n"].update(ActD1=9), "n is said to be"),
    (lambda listed: by_id(listed, "F09").update(paired=False), "paired"),
    (lambda listed: by_id(listed, "F15").update(paired=True), "paired"),
    (lambda listed: by_id(listed, "F09").update(control="ActD1"), "the control is not the first group"),
    (lambda listed: by_id(listed, "F09").update(nuclear="DAPI"), "no colour DAPI"),
    (lambda listed: by_id(listed, "F09")["files"][0]["colours"][0].update(name="DAPI"), "no colour DAPI"),
    (lambda listed: by_id(listed, "F11")["files"][0].update(colour="DAPI 2"), "no colour DAPI 2"),
    (lambda listed: by_id(listed, "F09")["saturated"].append("DAPI"), "no colour DAPI"),
    (lambda listed: by_id(listed, "F09")["files"][0].update(pixels="?"), "how to make"),
    (lambda listed: by_id(listed, "F09")["files"][0]["of"][0].__setitem__(0, "ほか"), "no source"),
    (lambda listed: listed["sources"]["actd"].update(study="0"), "no registered study"),
    (lambda listed: next(iter(listed["studies"].values())).update(licence="CC BY-NC 4.0"), "licence CC BY-NC 4.0"),
    (lambda listed: listed["experiments"].remove(by_id(listed, "F12")), "no experiment has the shape twice"),
    # A truth that would call a right figure wrong, or a wrong one right.
    (lambda listed: in_field(listed, "F17", "siCON 1")[1].update(group="siCON_Dex"), "siCON 1 is in two groups or units"),
    (lambda listed: in_field(listed, "F17", "siCON 1")[2].update(unit="siCON 2"), "siCON 1 is in two groups or units"),
    (lambda listed: next(file for file in by_id(listed, "F18")["files"] if "nuclei" in file).update(nuclei=[12, 8]), "numbers of nuclei"),
    (lambda listed: by_id(listed, "F01").update(may=["expsure"]), "no line is ever about"),
    (lambda listed: by_id(listed, "F09")["want"].pop("of"), "nuclear_mean of no colour"),
    (lambda listed: by_id(listed, "F14")["want"].pop("limit"), "a limit for positive_fraction"),
    (lambda listed: by_id(listed, "F11")["files"].pop(0), "has no"),
    (lambda listed: by_id(listed, "F09")["files"][1].update({key: by_id(listed, "F09")["files"][0][key] for key in ("of", "pixels")}), "holds what another file holds"),
    (lambda listed: by_id(listed, "F03")["files"][0]["colours"].reverse(), "another order than red, green, blue"),
    (lambda listed: next(file for file in by_id(listed, "F14")["files"] if "samples" in file).update(samples=[0]), "has its stain not in"),
    (lambda listed: by_id(listed, "F10")["differences"][0].reverse() or by_id(listed, "F10")["differences"].reverse(), "do not make up the groups"),
    (lambda listed: by_id(listed, "F17")["called"].update(siDUSP22=["D22"]), "another name for ['siDUSP22']"),
    (lambda listed: by_id(listed, "F13").update(units_named=True), "does not name its run or animal"),
])
def test_what_makes_the_list_wrong_is_said(change, problem):
    listed = copy.deepcopy(LISTED)
    change(listed)
    assert any(problem in line for line in yard.problems(listed, CATALOG))


def result(ident, figure, operations, **more):
    return {"id": ident, "figure": figure, "operations": operations, "silent_errors": {}, "idle_notices": [], "lacking_notices": [], "refused": None, **more}


def test_the_table_counts_the_experiments_that_reached_their_figure():
    done = result("F09", "wanted", 45)
    stopped = result("F01", None, 1, silent_errors={"groups": "群が違う：2 群（正しくは 4 群）", "count": "核の数が違う"}, idle_notices=["a"], lacking_notices=["b", "c"],
                     says="TIFF 以外（60）", refused="TIFF 以外（60）")
    text = yard.table({"experiments": [done, stopped]}, LISTED)
    assert "| F09 |" in text and "| **出た** | 45 | — | — |" in text
    assert "| 群が違う：2 群（正しくは 4 群）。核の数が違う | TIFF 以外（60） |" in text
    assert "2 通りのうち 1 通り" in text and "知らせずに出た誤り：2。" in text and "誤りがないのに出た行：1。" in text and "書くはずなのに、ない行：2。" in text
    assert "未測定" not in text and "知らない行" not in text


def test_the_table_says_what_was_not_measured_and_what_was_refused_on_the_way():
    broken = result("F02", "unmeasured", 3, says="Timeout", unknown_lines=["新しい文"])
    on_the_way = result("F03", "other", 20, says="p65 だけを測れない", refused="JPEG（9）")
    text = yard.table({"experiments": [broken, on_the_way]}, LISTED)
    assert "| 未測定 | 3 | — | Timeout |" in text and "未測定の実験：1。" in text and "道具が知らない行：1。" in text
    assert "| 別の図だけ | 20 | — | p65 だけを測れない。登録できなかった：JPEG（9） |" in text


def test_the_judge_is_asked_for_the_experiments_that_have_a_record(monkeypatch):
    asked = []

    def run(command, **more):
        asked.append((Path(command[1]).name, json.loads(more["input"])))
        return SimpleNamespace(returncode=len(asked) - 1, stdout=b'[{"id": "F09"}]', stderr="だめ".encode())

    monkeypatch.setattr(yard.shutil, "which", lambda name: name)
    monkeypatch.setattr(yard.subprocess, "run", run)
    experiments = [by_id(LISTED, ident) for ident in ("F01", "F09")]
    assert yard.judged(experiments, {"F09": {"events": []}}) == [{"id": "F09"}]
    assert asked == [("flow-judge.mjs", [{"experiment": experiments[1], "record": {"events": []}}])]
    with pytest.raises(SystemExit, match="The judge failed: だめ"):
        yard.judged(experiments, {})


class Researcher:
    """What stands in for the researcher's program: it writes what it has seen. `needs`: how often it has to be told before it
    ends; 0 when it ends by itself."""
    needs, writes, told, environment = 0, True, [], {}

    def __init__(self, command, env):
        type(self).told, type(self).environment = [], env
        task = json.loads(Path(command[-2]).read_text(encoding="utf-8"))
        if self.writes:
            record = {"id": task["experiment"]["id"], "events": [{"op": "choose", "what": task["view"]}], "seconds": 1, "task": task}
            Path(command[-1]).write_text(json.dumps(record, ensure_ascii=False), encoding="utf-8")

    def __enter__(self):
        return self

    def __exit__(self, *error):
        pass

    def wait(self, timeout):
        if len(self.told) < self.needs:
            raise subprocess.TimeoutExpired("node", timeout)

    def terminate(self):
        self.told.append("terminate")

    def kill(self):
        self.told.append("kill")


@pytest.fixture
def played(tmp_path, monkeypatch):
    """Plays F09 with files of a few bytes."""
    def play(content=lambda index: bytes([index]), session=None, **researcher):
        def build(listed, experiment, root, cache):
            made = []
            for index, file in enumerate(experiment["files"]):
                path = root / file["path"]
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(content(index))
                made.append(files.Made(path, [f"values {index}"]))
            return made

        monkeypatch.setattr(files, "build", build)
        monkeypatch.setattr(yard.shutil, "which", lambda name: name)
        monkeypatch.setattr(yard.subprocess, "Popen", type("Own", (Researcher,), researcher))
        args = SimpleNamespace(origin="http://localhost/", invitation="開けて", keep=False, minutes=15, view="workspace", version="abc")
        return yard.play(LISTED, by_id(LISTED, "F09"), args, tmp_path, session)
    return play


def test_the_researcher_is_told_the_truth_and_the_files_and_nothing_stays(played, tmp_path):
    record = played()
    task, listed = record["task"], by_id(LISTED, "F09")
    assert [file["path"] for file in task["experiment"]["files"]] == [file["path"] for file in listed["files"]]
    first = task["experiment"]["files"][0]
    assert (first["sha256"], first["values"], first["group"]) == (hashlib.sha256(b"\0").hexdigest(), ["values 0"], listed["files"][0]["group"])
    assert first["at"].endswith(f"now/F09/{listed['folder'] + '/' if 'folder' in listed else ''}{first['path']}") and "of" not in first
    assert task["view"] == "workspace"
    assert all(f"{view}: () => import(" in (yard.DRIVER / "flow-researcher.mjs").read_text(encoding="utf-8") for view in yard.SCREENS)
    assert (record["version"], len(record["measured"])) == ("abc", 10)
    assert json.loads((tmp_path / "records/workspace/F09.json").read_text(encoding="utf-8")) == record
    assert not (tmp_path / "records/workspace/task.json").exists() and not (tmp_path / "now/F09").exists()  # The invitation is in the first.


def test_a_session_reaches_the_browser_and_no_file(played, tmp_path):
    record = played(session=SimpleNamespace(environment=lambda: {"CYTELLECT_WEB_SESSION": "of nobody"}))
    assert yard.subprocess.Popen.environment["CYTELLECT_WEB_SESSION"] == "of nobody"
    assert "of nobody" not in json.dumps(record)  # it holds the whole task
    assert not any(b"of nobody" in path.read_bytes() for path in tmp_path.rglob("*") if path.is_file())


@pytest.mark.parametrize("more", [[], ["--invitation", "code"]])
def test_a_service_elsewhere_is_entered_as_the_check_person_alone(tmp_path, monkeypatch, more):
    """The proxy of the environment adds the session to every request for it, whether or not the tool speaks of one."""
    monkeypatch.delenv("CYTELLECT_WEB_SESSION", raising=False)
    monkeypatch.setattr(yard.urllib.request, "build_opener", None)
    monkeypatch.setattr(yard, "play", None)
    with pytest.raises(SystemExit, match="--session-added"):
        yard.main(["run", "--cache", str(tmp_path), "--origin", "https://app.example", "--id", "F09", *more])


def test_records_of_a_service_name_one_state_of_it(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend(str(Path(yard.__file__).parent))
    import web_access

    versions, played, who = [], [], ["u1.l1"]

    def said():
        if (version := versions.pop(0)) is None:
            raise web_access.Silent("the service does not answer (503)")
        return version

    monkeypatch.setattr(web_access, "web_api", lambda session: SimpleNamespace(version=said, account="u1.l1", who=lambda: who[0]))
    monkeypatch.setattr(yard.urllib.request, "build_opener", None)  # A service is first asked who the tool is there, and nothing before that.

    def play(listed, experiment, args, cache, session, account=None):
        assert account == "u1.l1"
        played.append(args.version)
        path = cache / "records" / args.view / f"{experiment['id']}.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"id": experiment["id"], "events": [], "broken": "…", "seconds": 1, "measured": "2026-12-30", "version": args.version}), encoding="utf-8")
        return json.loads(path.read_text(encoding="utf-8"))

    monkeypatch.setattr(yard, "play", play)
    run = ["run", "--cache", str(tmp_path), "--origin", "https://app.example", "--session-added", "--id", "F09"]
    versions[:] = ["1" * 40, "1" * 40]
    assert yard.main(run) == 0 and played == ["1" * 40]
    versions[:] = ["1" * 40, "2" * 40]
    with pytest.raises(SystemExit, match="another version now"):
        yard.main(run)
    assert not (tmp_path / "records/workspace/F09.json").exists()
    versions[:] = ["1" * 40, None]
    with pytest.raises(SystemExit, match="does not answer: F09 is not recorded"):
        yard.main(run)
    assert not (tmp_path / "records/workspace/F09.json").exists()
    versions[:], who[0], count = ["1" * 40, "1" * 40], "u2.l2", len(played)
    with pytest.raises(SystemExit, match="somebody else"):
        yard.main(run)
    assert len(played) == count  # nothing was begun in another laboratory
    versions[:], who[0] = ["1" * 40, "1" * 40], "u1.l1"
    monkeypatch.setattr(yard, "play", lambda *given: who.__setitem__(0, "u2.l2") or play(*given))
    with pytest.raises(SystemExit, match="somebody else.*F09 is not recorded"):
        yard.main(run)
    assert not (tmp_path / "records/workspace/F09.json").exists()
    monkeypatch.setattr(yard, "play", play)
    versions[:], who[0] = ["development", "development"], "u1.l1"
    yard.main(run)
    assert played[-1].startswith("development (")  # not put together with those of another run


def test_what_was_seen_before_the_time_was_over_is_kept(played):
    for needs, ended in ((1, ["terminate"]), (2, ["terminate", "kill"])):
        assert [event["op"] for event in played(needs=needs)["events"]] == ["choose"]
        assert yard.subprocess.Popen.told == ended
    empty = played(writes=False)
    assert (empty["events"], empty["broken"]) == ([], "記録がない")


def test_files_that_nobody_can_tell_apart_are_not_measured(played):
    with pytest.raises(SystemExit, match="files with the same bytes"):
        played(content=lambda index: bytes([index // 2]))


def test_the_records_of_one_state_are_judged_together(tmp_path, monkeypatch):
    monkeypatch.setattr(yard, "judged", lambda experiments, records: [result(name, "wanted", 1) for name in records])
    places = tmp_path / "records/workspace"
    places.mkdir(parents=True)
    for index, (name, state) in enumerate((("F01", "old"), ("F09", "new"), ("F14", "new"))):
        (places / f"{name}.json").write_text(json.dumps({"events": [], "version": state, "measured": f"2026-12-{20 + index}"}), encoding="utf-8")
        os.utime(places / f"{name}.json", (index, index))
    (places / "task.json").write_text("{}", encoding="utf-8")
    said = yard.results(LISTED, tmp_path, "workspace")
    assert ([one["id"] for one in said["experiments"]], said["version"], said["measured"]) == (["F09", "F14"], "new", "2026-12-22")
    assert [one["id"] for one in yard.results(LISTED, tmp_path, "workspace", "old")["experiments"]] == ["F01"]
    assert json.loads((tmp_path / "results-workspace.json").read_text(encoding="utf-8"))["version"] == "old"
    with pytest.raises(SystemExit, match="No records"):
        yard.results(LISTED, tmp_path / "elsewhere", "workspace")
    (places / "F02.json").write_text(json.dumps({"events": []}), encoding="utf-8")
    with pytest.raises(SystemExit, match="did not say which product it measured: F02"):
        yard.results(LISTED, tmp_path, "workspace")


def test_a_checkout_with_edited_files_is_another_state(tmp_path, monkeypatch):
    def git(*arguments):
        subprocess.run(["git", "-c", "user.name=a", "-c", "user.email=a@example.org", *arguments], cwd=tmp_path, check=True, capture_output=True)

    git("init", "-q")
    (tmp_path / "a.txt").write_text("1")
    git("add", ".")
    git("-c", "commit.gpgsign=false", "commit", "-qm", "a")
    monkeypatch.setattr(yard, "ROOT", tmp_path)
    states = [yard.version()]
    for name, text in (("a.txt", "2"), ("a.txt", "3"), ("b.txt", "1"), ("b.txt", "2")):
        (tmp_path / name).write_text(text)
        states.append(yard.version())
    assert len(states[0]) == 40 and len(set(states)) == 5 and all(state.startswith(f"{states[0]}+") for state in states[1:])


NUMBERS = {"study": "0", "url": "https://example.org/{name}.tif", "at": 8, "shape": [2, 6, 7], "axes": "CYX", "dtype": ">u2"}


@pytest.fixture
def served(monkeypatch):
    """合成: files on a server that is a dictionary. Says what was asked."""
    held, asked = {}, []

    def ask(url, span=None):
        asked.append(url)
        return held[url][slice(*span)] if span else held[url]

    monkeypatch.setattr(files, "ask", ask)
    files.stretch.cache_clear()
    yield held, asked
    files.stretch.cache_clear()


def test_a_crop_is_the_place_that_the_list_says(served, tmp_path):
    held, asked = served
    data = (np.arange(84).reshape(2, 6, 7) * 500).astype(">u2")
    held["https://example.org/a.tif"] = b"MM\0*\0\0\0\0" + data.tobytes()
    take = ["numbers", {"name": "a", "C": 1}, [1, 2, 3, 4]]
    np.testing.assert_array_equal(files.crop({"numbers": NUMBERS}, take, tmp_path), data[1, 1:4, 2:6])
    count = len(asked)
    np.testing.assert_array_equal(files.crop({"numbers": NUMBERS}, take, tmp_path), data[1, 1:4, 2:6])
    assert len(asked) == count  # Kept.
    with pytest.raises(SystemExit, match="outside the image"):
        files.crop({"numbers": NUMBERS}, ["numbers", {"name": "a", "C": 1}, [1, 5, 3, 4]], tmp_path)


def test_the_bytes_of_a_pixel_are_read_in_the_order_that_the_file_says(served, tmp_path):
    """The twelve files of the kidney were once read with their bytes exchanged, and their hashes with them."""
    held, _ = served
    held["https://example.org/a.tif"] = b"MM\0*\0\0\0\0" + np.arange(84, dtype=">u2").tobytes()
    take = ["numbers", {"name": "a", "C": 0}, [0, 0, 6, 7]]
    with pytest.raises(SystemExit, match="in the other order"):
        files.crop({"numbers": {**NUMBERS, "dtype": "<u2"}}, take, tmp_path)
    right = files.crop({"numbers": NUMBERS}, take, tmp_path)
    # A crop from before the list was corrected is not taken for one of the corrected list.
    assert files.kept(NUMBERS, take, tmp_path).is_file() and not files.kept({**NUMBERS, "dtype": "<u2"}, take, tmp_path).is_file()
    assert right.max() == 41 and right.dtype == np.uint16


def test_a_file_in_the_cache_is_whole_or_not_there(tmp_path):
    with pytest.raises(OSError), files.complete(tmp_path / "crops/a.npz") as part:
        part.write_bytes(b"half")
        raise OSError("no room")
    assert list((tmp_path / "crops").iterdir()) == []
    with files.complete(tmp_path / "crops/a.npz") as part:
        part.write_bytes(b"all")
    assert [path.name for path in (tmp_path / "crops").iterdir()] == ["a.npz"]


def test_public_files_are_compared_with_their_hash_and_copies_differ(served, tmp_path):
    held, asked = served
    picture = io.BytesIO()
    tifffile.imwrite(picture, np.arange(60, dtype=np.uint8).reshape(4, 5, 3), photometric="rgb")
    held["https://example.org/a.tif"] = picture.getvalue()
    digest = hashlib.sha256(picture.getvalue()).hexdigest()[:16]
    take = [["numbers", {"name": "a"}]]
    listed, experiment = {"sources": {"numbers": NUMBERS}}, {"id": "T", "files": [{"path": "a.tif", "as": "whole", "of": take, "pixels": digest},
                                                                                {"path": "b/a.vsi", "as": "copy", "of": take, "pixels": digest}, {"path": "c/a.vsi", "as": "copy", "of": take, "pixels": digest}]}
    made = files.build(listed, experiment, tmp_path / "made", tmp_path)
    own, *copies = [path.read_bytes() for path, _ in made]
    assert own == picture.getvalue() and copies == [own + b"b/a.vsi", own + b"c/a.vsi"]
    assert len(made[0].values) == 3 and made[1].values == []  # Red, green and blue; a VSI is not opened here.
    experiment["files"][0]["pixels"] = "0" * 16
    with pytest.raises(SystemExit, match="not the recorded file"):
        files.build(listed, experiment, tmp_path / "made", tmp_path)
    count = len(asked)
    experiment["files"][0]["pixels"] = digest
    files.build(listed, experiment, tmp_path / "made", tmp_path)
    assert len(asked) == count + 1  # What was not the recorded file was not kept.


def test_the_values_of_a_colour_have_the_hash_that_the_api_gives_them(tmp_path):
    plane = np.arange(12, dtype=np.uint16).reshape(3, 4)
    np.save(tmp_path / "ch0.npy", plane, allow_pickle=False)  # As the API keeps a colour of a field.
    assert files.value_hashes([plane, plane[::-1]])[0] == hashlib.sha256((tmp_path / "ch0.npy").read_bytes()).hexdigest()
    assert len(set(files.value_hashes([np.stack([plane, plane + 1, plane + 2], -1)]))) == 3
    # No colour of a stack is one plane, and a compressed picture gives other values back.
    planes, how = [plane, plane + 1], {"channels": [{}, {}]}
    assert len(files.written(planes, {"as": "imagej"}, how)) == 2 and files.written(planes * 5, {"as": "imagej"}, how) == [] and files.written(planes, {"as": "lif"}, how) == []


def test_files_are_built_from_kept_crops_and_refused_when_the_pixels_are_others(tmp_path):
    """合成: two planes of numbers stand for crops that were fetched before."""
    sources = {"numbers": {"study": "0", "url": "https://example.org/{name}.tif", "at": 0, "shape": [2, 4, 6], "axes": "CYX", "dtype": "<u2"}}
    takes = [["numbers", {"name": "a", "C": colour}, [0, 0, 4, 6]] for colour in (0, 1)]
    planes = [np.arange(24, dtype=np.uint16).reshape(4, 6) * 100 * (colour + 1) for colour in (0, 1)]
    (tmp_path / "crops").mkdir()
    for take, plane in zip(takes, planes, strict=True):
        np.savez(files.kept(sources["numbers"], take, tmp_path), plane=plane)
    file = {"path": "1 回目/対照_1.tif", "as": "imagej", "of": takes, "how": {"times": [1, 40]}, "pixels": files.pixels(planes)}
    listed, experiment = {"sources": sources}, {"id": "T", "files": [file], "forms": {"imagej": {"channels": [0, 0], "um": 0.5}}}
    [(made, values)] = files.build(listed, experiment, tmp_path / "made", tmp_path)
    assert len(values) == 2
    assert made.relative_to(tmp_path / "made").as_posix() == file["path"]
    with tifffile.TiffFile(made) as written:
        assert written.is_imagej and written.series[0].axes == "CYX"
        np.testing.assert_array_equal(written.asarray(), np.stack([planes[0], np.minimum(planes[1].astype(int) * 40, 65535)]))  # Another exposure.
    file["pixels"] = "0" * 16
    with pytest.raises(SystemExit, match="not the recorded pixels"):
        files.build(listed, experiment, tmp_path / "made", tmp_path)


def test_the_tissues_of_a_slide_lie_beside_each_other_on_the_glass(tmp_path):
    """合成: three tissues of numbers, in two columns."""
    parts = [{"of": [["numbers", {"name": name, "C": colour}, [0, 0, 2, 3]] for colour in (0, 1)]} for name in "abc"]
    (tmp_path / "crops").mkdir()
    for number, part in enumerate(parts):
        for colour, take in enumerate(part["of"]):
            np.savez(files.kept(NUMBERS, take, tmp_path), plane=np.full((2, 3), 10 * (number + 1) + colour, np.uint16))
    planes, taken = files.slide({"numbers": NUMBERS}, parts, tmp_path, {"columns": 2, "gap": 1, "glass": 7})
    assert len(taken) == 6
    np.testing.assert_array_equal(planes[1], [[7] * 9, *[[7, 11, 11, 11, 7, 21, 21, 21, 7]] * 2, [7] * 9, *[[7, 31, 31, 31, 7, 7, 7, 7, 7]] * 2, [7] * 9])


def test_the_forms_of_microscopes_hold_the_pixels_as_they_are(tmp_path):
    """合成: numbers, not an image. The readers of CZI and LIF are not in this environment; their files were read back with
    czifile, liffile and Bio-Formats when they were written."""
    planes = [np.arange(48 * 64, dtype=np.uint16).reshape(48, 64) + 1000 * colour for colour in (1, 2)]
    how = {"channels": [{"name": "DAPI", "ms": 5, "lut": "Blue"}, {"name": "CD8", "ms": 50, "lut": "Green"}], "um": 0.5, "step_um": 1, "date": "2024-01-01T00:00:00Z"}
    files.write_czi(tmp_path / "a.czi", planes, how)
    files.write_lif(tmp_path / "a.lif", [("Series001", planes), ("Series002", planes[::-1])], how)
    czi, lif = (tmp_path / "a.czi").read_bytes(), (tmp_path / "a.lif").read_bytes()
    assert czi.startswith(b"ZISRAWFILE") and all(czi.count(plane.tobytes()) == 1 for plane in planes) and b'Name="CD8"' in czi
    assert lif.startswith(b"\x70\0\0\0") and all(lif.count(plane.tobytes()) == 2 for plane in planes) and "Series002".encode("utf-16-le") in lif
    files.write_qptiff(tmp_path / "a.qptiff", planes, how)
    with tifffile.TiffFile(tmp_path / "a.qptiff") as slide:
        assert slide.is_qpi
        np.testing.assert_array_equal(slide.series[0].asarray(), np.stack(planes))
    # The product reads the names from the pages, not from the name of the file: what a colour shows, and its dye where both are written.
    how["channels"][1]["dye"] = "Opal 520"
    files.write_qptiff(tmp_path / "GFP.qptiff", planes, how)

    def said(name):
        with open_images(tmp_path / name) as slide:
            return [(one.name, one.dye, one.exposure_ms) for one in next(one for one in slide.pictures if not one.beside).channels]
    assert said("a.qptiff") == [("DAPI", None, 5), ("CD8", None, 50)] and said("GFP.qptiff") == [("DAPI", None, 5), ("CD8", "Opal 520", 50)]
    # A page with a damaged record loses its own name, and no other.
    content = (tmp_path / "GFP.qptiff").read_bytes()
    (tmp_path / "damaged.qptiff").write_bytes(content.replace(b"<Name>DAPI</Name>", b"<Name>DAPI<Name/>"))
    assert said("damaged.qptiff") == [(None, None, None), ("CD8", "Opal 520", 50)]
    colours = np.full((48, 64, 3), (200, 90, 120), np.uint8)
    files.write_ndpi(tmp_path / "a.ndpi", [colours], how)
    with tifffile.TiffFile(tmp_path / "a.ndpi") as slide:
        assert slide.is_ndpi and np.abs(slide.pages[0].asarray().astype(int) - colours).max() <= 3  # JPEG.


def test_no_measurement_starts_without_a_product(tmp_path):
    with pytest.raises(SystemExit, match="No Cytellect answers"):
        yard.main(["run", "--cache", str(tmp_path), "--origin", "http://127.0.0.1:9"])


def test_the_cache_is_never_inside_the_checkout():
    with pytest.raises(SystemExit, match="outside the checkout"):
        yard.outside(yard.ROOT / "cache")
