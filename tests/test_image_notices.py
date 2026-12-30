"""The record of the software in a published image (scripts/image_notices.py), on small packages made for the test.
test_cloud_image.py reads that of the real image."""

import hashlib
import importlib.metadata
import io
import json
import re
import sys
import tomllib
import zipfile
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import corresponding_source  # noqa: E402
import image_notices  # noqa: E402
import image_sources  # noqa: E402
import prepare_engine  # noqa: E402

COMMIT = "a" * 40
SOURCES = {(name, "1.0"): {"url": f"https://files.example/{name}-1.0.tar.gz", "sha256": "b" * 64} for name in ("with-archive", "scipy")}


def install(folder, name, version="1.0", license="MIT", files=None):
    """A package as an installer leaves it. Without `files`, it brings a license text."""
    info = f"{name.replace('-', '_')}-{version}.dist-info"
    files = {f"{info}/licenses/LICENSE.txt": "words"} if files is None else {path.format(info=info): text for path, text in files.items()}
    files = {**files, f"{info}/METADATA": f"Metadata-Version: 2.4\nName: {name}\nVersion: {version}\n"
             + (f"License-Expression: {license}\n" if license else "")}
    for path, text in files.items():
        (folder / path).parent.mkdir(parents=True, exist_ok=True)
        (folder / path).write_text(text, encoding="utf-8")
    (folder / info / "RECORD").write_text("".join(f"{path},,\n" for path in [*files, f"{info}/RECORD"]), encoding="utf-8")


def listed(folder, register=None):
    """The texts of the licenses are in the folder `texts` beside the packages."""
    return image_notices.python_packages(importlib.metadata.distributions(path=[str(folder)]), SOURCES, COMMIT, register or {},
                                         folder / "texts")


def test_each_package_has_its_license_and_the_place_of_its_source(tmp_path):
    install(tmp_path, "cytellect", "0.1.0", "AGPL-3.0-only")
    install(tmp_path, "Freely-Usable", "2.0", "MIT")
    install(tmp_path, "psycopg-binary", "3.3.10", "LGPL-3.0-only")
    # Any file in the folder `licenses` is a license text, whatever its name is.
    install(tmp_path, "with-archive", license="GPL-3.0-only", files={"{info}/licenses/words-of-the-authors.md": "words"})
    assert listed(tmp_path) == [
        "- cytellect 0.1.0", "  License: AGPL-3.0-only", f"  Source: https://github.com/genellect/cytellect/tree/{COMMIT}",
        "- Freely-Usable 2.0", "  License: MIT", "  Source: https://pypi.org/project/Freely-Usable/2.0/",
        "- psycopg-binary 3.3.10", "  License: LGPL-3.0-only",
        "  Source: https://codeload.github.com/psycopg/psycopg/tar.gz/refs/tags/3.3.10\n    SHA-256 " + image_notices.ELSEWHERE["psycopg-binary", "3.3.10"][1],
        "- with-archive 1.0", "  License: GPL-3.0-only",
        "  Source: https://files.example/with-archive-1.0.tar.gz\n    SHA-256 " + "b" * 64]


def test_the_libraries_inside_a_package_are_named_with_their_licenses(tmp_path):
    """Where its own files have these. One whose license asks for the source has the place of exactly that source."""
    install(tmp_path, "scipy", license="BSD-3-Clause", files={
        "{info}/licenses/LICENSE.txt": "Name: libquadmath\nLicense: LGPL-2.1-or-later\n  Words.\nLicense: BSD-3-Clause\n",
        "scipy.libs/libquadmath-2284e583-0a1b2c3d.so.0": "", "scipy.libs/libown.so": "", "scipy/data.txt": "",
        "{info}/sboms/auditwheel.cdx.json": json.dumps({"components": [
            {"purl": "pkg:pypi/scipy@1.0"}, {"purl": "pkg:rpm/centos/libquadmath@8.5"}, {"name": "without a place"}]})})
    assert listed(tmp_path) == [
        "- scipy 1.0", "  License: BSD-3-Clause; LGPL-2.1-or-later", "  Source: https://files.example/scipy-1.0.tar.gz\n    SHA-256 " + "b" * 64,
        "  Libraries inside:", "    libown.so", "    libquadmath-2284e583-0a1b2c3d.so.0",
        "      Source: https://vault.almalinux.org/8.10/BaseOS/Source/Packages/gcc-8.5.0-28.el8_10.alma.1.src.rpm\n"
        "        SHA-256 " + image_notices.SOURCES["libquadmath-2284e583"][1],
        "  Some of them from: pkg:rpm/centos/libquadmath@8.5"]


def with_libraries(folder, *names, package="psycopg-binary"):
    """A package that says nothing of the libraries inside it."""
    install(folder, package, "3.3.10", license="LGPL-3.0-only", files={
        "{info}/licenses/LICENSE.txt": "words", **{f"{package.replace('-', '_')}.libs/{name}": "" for name in names}})
    (folder / "texts").mkdir()
    (folder / "texts" / "libpq.txt").write_text("words")


def test_a_library_of_which_its_package_says_nothing_has_its_license_and_its_text(tmp_path, monkeypatch):
    monkeypatch.setitem(image_notices.LICENSES, "libcrypt", ("LGPL-2.1-or-later", "libpq.txt"))
    with_libraries(tmp_path, "libpq-01234567.so.5.18", "libcrypt-bc2db45e.so.1")
    assert listed(tmp_path)[3:] == [
        "  Libraries inside:", "    libcrypt-bc2db45e.so.1", "      License: LGPL-2.1-or-later; its text: libpq.txt at the end of this list",
        "      Source: {}\n        SHA-256 {}".format(*image_notices.SOURCES["libcrypt-bc2db45e"]),
        "    libpq-01234567.so.5.18", "      License: PostgreSQL; its text: libpq.txt at the end of this list"]


@pytest.mark.parametrize(("library", "package", "reason"), [
    ("libnew-01234567.so.1", "psycopg-binary", "image_license_unknown"), ("libnew.so", "psycopg-binary", "image_license_unknown"),
    ("libldap-01234567.so.2", "psycopg-binary", "image_license_text_missing"),  # The test gives that of libpq alone.
    # Another build of a library whose source has to be offered: its place has to be found first.
    ("libquadmath-01234567.so.0", "scipy", "image_source_unknown"), ("libquadmath.so.0", "scipy", "image_source_unknown"),
])
def test_a_library_of_which_nobody_knows_enough_ends_the_build(tmp_path, monkeypatch, library, package, reason):
    monkeypatch.setitem(image_notices.ELSEWHERE, ("scipy", "3.3.10"), ("https://source.example", "e" * 64))
    with_libraries(tmp_path, library, package=package)
    with pytest.raises(image_notices.NoticeError, match=f"^{reason}: {package}: {library}$"):
        listed(tmp_path)


def test_what_others_made_in_our_own_package_is_named(tmp_path):
    """By the register of the public files, which knows more than an image has."""
    install(tmp_path, "cytellect", license="AGPL-3.0-only", files={"{info}/licenses/LICENSE": "words", "cytellect_analysis/assets/a.ttf": "font"})
    entry = {"license": "OFL-1.1", "source": "https://fonts.example ; A 1.0, unmodified", "sha256": "c" * 64}
    own = "packages/analysis/src/cytellect_analysis/assets/"
    assert listed(tmp_path, {own + "a.ttf": entry, own + "not-installed.ttf": entry, "apps/web/public/fonts/a.ttf": entry})[3:] == [
        "  Inside it, made by others, with their notices beside them:", "    cytellect_analysis/assets/a.ttf", "      License: OFL-1.1",
        "      Source: https://fonts.example ; A 1.0, unmodified"]
    wheel = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))["tool"]["hatch"]["build"]["targets"]["wheel"]
    assert {path.rsplit("/", 1)[0] + "/" for path in wheel["packages"]} == set(image_notices.OWN_SOURCES)


@pytest.mark.parametrize("license", ["LGPL-3.0-only", "GPL-2.0-or-later", "MPL-2.0", "Words of its own", None])
def test_a_package_whose_source_has_to_be_offered_and_is_not_known_ends_the_build(tmp_path, license):
    install(tmp_path, "without-archive", license=license)
    with pytest.raises(image_notices.NoticeError, match="^image_source_unknown: without-archive$"):
        listed(tmp_path)


@pytest.mark.parametrize("files", [{}, {"without_text/code.py": "License: MIT"}])
def test_a_package_without_its_license_text_ends_the_build(tmp_path, files):
    install(tmp_path, "without-text", files=files)
    with pytest.raises(image_notices.NoticeError, match="^image_license_text_missing: without-text$"):
        listed(tmp_path)


def test_the_text_of_a_license_that_the_package_only_names_is_that_of_the_image(tmp_path, monkeypatch):
    install(tmp_path, "without-text", license="Apache-2.0", files={})
    monkeypatch.setitem(image_notices.WITHOUT_TEXT, "without-text", ("Apache-2.0", str(tmp_path / "Apache-2.0")))
    with pytest.raises(image_notices.NoticeError, match="^image_license_text_missing: without-text$"):
        listed(tmp_path)
    (tmp_path / "Apache-2.0").write_text("words")
    assert listed(tmp_path)[1].endswith(f"; its text: {tmp_path / 'Apache-2.0'}")
    install(tmp_path, "without-text", license="MIT", files={})  # Another version has another license.
    with pytest.raises(image_notices.NoticeError, match="^image_license_text_missing: without-text$"):
        listed(tmp_path)


def test_a_debian_package_has_the_place_of_its_source(tmp_path):
    (tmp_path / "libssl3").mkdir()
    (tmp_path / "libssl3" / "copyright").write_text("words")
    row = "libssl3\t3.0.17-1~deb12u3\topenssl\t3.0.17-1~deb12u3\n"
    assert image_notices.debian_packages(row, tmp_path) == [
        "- libssl3 3.0.17-1~deb12u3", "  Source: https://snapshot.debian.org/package/openssl/3.0.17-1~deb12u3/"]
    with pytest.raises(image_notices.NoticeError, match="^image_license_text_missing: other$"):
        image_notices.debian_packages(row + "other\t1\tother\t1\n", tmp_path)


@pytest.mark.parametrize("commit", ["", "main", "A" * 40])
def test_an_image_without_its_commit_is_not_built(tmp_path, monkeypatch, capsys, commit):
    """Its own source could not be named, and the service does not start without it (config.CLOUD_REQUIRED)."""
    monkeypatch.setenv("CYTELLECT_CODE_REVISION", commit)
    monkeypatch.setattr("sys.argv", ["image_notices.py", "--lock", str(ROOT / "uv.lock"), "--output", str(tmp_path / "out.txt"),
                                     "--image", "ghcr.io/someone/image", "--register", str(ROOT / "fixtures/public/allowlist.json")])
    assert image_notices.main() == 1 and not (tmp_path / "out.txt").exists()
    assert capsys.readouterr().err.startswith("image_code_revision_missing: ")


def test_the_driver_of_the_database_has_an_archive_or_a_place():
    """psycopg and what it installs with `binary` are the packages of the extra `cloud` whose license asks for the source."""
    text = (ROOT / "uv.lock").read_text(encoding="utf-8")
    names = {name for name, _ in corresponding_source.sdists(text)}
    assert "psycopg" in names and "psycopg-binary" not in names and 'name = "psycopg-binary"' in text
    [version] = re.findall(r'name = "psycopg-binary"\nversion = "([^"]+)"', text)
    assert set(image_notices.ELSEWHERE) == {("psycopg-binary", version)}


def test_every_license_text_is_used():
    texts = {text for _, text in image_notices.LICENSES.values() if not text.startswith("/")}
    texts |= {part["text"] for part in json.loads((image_notices.FIJI_LOCKS / "image-sources.json").read_text())["parts"] if "text" in part}
    assert {path.name for path in image_notices.TEXTS.iterdir()} == texts and image_notices.ASKING == {"libcrypt", "libkeyutils", "libquadmath"}


# The Fiji of the image of the analysis containers


def jar(*files, **texts):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as archive:
        for name in files:
            archive.writestr(name, texts.get("said", "words"))
    return data.getvalue()


JAVA = b'IMPLEMENTOR="Somebody"\n'
PLACE = {"url": "https://files.example/a-sources.jar", "sha256": "d" * 64, "bytes": 5}


@pytest.fixture
def fiji(tmp_path):
    """A small Fiji with its locks. `put` adds a JAR that the lock of the Windows edition knows."""
    runtime, locks = tmp_path / "fiji", tmp_path / "locks"
    (runtime / "java/linux64/some-21").mkdir(parents=True)
    (runtime / "java/linux64/some-21/release").write_bytes(JAVA)
    (runtime / "jars").mkdir()
    (runtime / "README.md").write_text("words")
    locks.mkdir()
    windows, own = [], {"schema": image_notices.IMAGE_SOURCES, "parts": [], "java": [
        {"name": "Some Java 21", "release_sha256": hashlib.sha256(JAVA).hexdigest(), "license": "GPL-2.0-only WITH Classpath-exception-2.0", "source": PLACE}]}

    def put(name, stated, place=None, data=None, **more):
        data = data or jar("META-INF/LICENSE.txt")
        (runtime / "jars" / name).write_bytes(data)
        digest = hashlib.sha256(data).hexdigest()
        windows.append({"path": f"Fiji/jars/{name}", "sha256": digest, "licenses": stated, "source": place})
        if more:
            own["parts"].append({"path": f"jars/{name}", "sha256": digest, **more})

    def parts():
        (locks / "corresponding-source.lock.json").write_text(json.dumps({"schema": corresponding_source.LOCK_SCHEMA, "files": windows}))
        (locks / "image-sources.json").write_text(json.dumps(own))
        sources = image_notices.Sources()
        return image_notices.fiji_parts(runtime, locks, tmp_path / "texts", sources), json.loads(sources.text())["parts"]

    return SimpleNamespace(runtime=runtime, own=own, put=put, parts=parts)


def test_the_parts_of_fiji_have_a_license_and_those_that_ask_for_it_a_source(fiji):
    fiji.put("free.jar", ["MIT"])
    fiji.put("gpl.jar", ["GNU General Public License v3+"], PLACE)
    fiji.put("reviewed.jar", [], licenses=["LGPL-2.1-only"], source=PLACE)
    lines, published = fiji.parts()
    assert [line for line in lines if line.startswith("- ")] == ["- Some Java 21", "- jars/free.jar", "- jars/gpl.jar", "- jars/reviewed.jar"]
    assert [part["name"] for part in published] == ["Some Java 21", "jars/gpl.jar", "jars/reviewed.jar"]
    assert published[1]["files"] == [{"url": PLACE["url"], "sha256": PLACE["sha256"]}]


@pytest.mark.parametrize(("licenses", "more"), [(["GNU General Public License v3+"], {}), ([], {}), (["EPL-1.0"], {"licenses": ["MPL-2.0"]})])
def test_a_part_of_fiji_that_asks_for_a_source_and_has_none_ends_the_build(fiji, licenses, more):
    fiji.put("gpl.jar", licenses, **more)
    with pytest.raises(image_notices.NoticeError, match="^image_source_unknown: jars/gpl.jar$"):
        fiji.parts()


@pytest.mark.parametrize(("file", "said"), [
    ("META-INF/COPYING", "It is released under a tri EPL/GPL/LGPL license."), ("org/native/THIRD_PARTY_LICENSES", "x" * 9000 + "\nMozilla Public License Version 2.0"),
    ("LEGAL", "GNU Lesser General Public License"),
    ("META-INF/maven/a/b/pom.xml", "<licenses><license><name>Eclipse Public License 1.0</name></license></licenses>")])
def test_a_wrong_license_in_the_lock_is_noticed_by_what_the_jar_itself_says(fiji, file, said):
    """As that of JRuby, which has the licenses of two libraries inside it there."""
    fiji.put("fat.jar", ["The Apache Software License, Version 2.0"], data=jar(file, said=said))
    with pytest.raises(image_notices.NoticeError, match=f"^image_source_unknown: jars/fat.jar: {file}$"):
        fiji.parts()
    fiji.own["parts"].append({"path": "jars/fat.jar", "text_only": [file]})
    assert len(fiji.parts()[1]) == 1, "somebody has looked at this very file"
    fiji.own["parts"][0] = {"path": "jars/fat.jar", "licenses": ["EPL-2.0 OR GPL-2.0-only"], "source": PLACE, "further": [{**PLACE, "url": "https://files.example/a.patch"}]}
    lines, published = fiji.parts()
    assert [entry["url"] for entry in published[1]["files"]] == [PLACE["url"], "https://files.example/a.patch"] and "  Source: https://files.example/a.patch" in lines


def test_a_newer_part_of_fiji_or_another_java_ends_the_build(fiji):
    fiji.put("gpl.jar", ["GPL-3.0-only"], PLACE)
    path = fiji.runtime / "jars/gpl.jar"
    before = path.read_bytes()
    path.write_bytes(jar("LICENSE", "newer"))
    with pytest.raises(image_notices.NoticeError, match="^image_license_unknown: jars/gpl.jar$"):
        fiji.parts()
    path.write_bytes(before)
    for name in ("jars/native.so.1", "fiji.bat"):  # what the engine does not read has nothing to do there
        (fiji.runtime / name).write_text("words")
        with pytest.raises(image_notices.NoticeError, match=f"^image_license_unknown: {name}$"):
            fiji.parts()
        (fiji.runtime / name).unlink()
    (fiji.runtime / "java/linux64/some-21/release").write_bytes(b"another")
    with pytest.raises(image_notices.NoticeError, match="^image_source_unknown: some-21$"):
        fiji.parts()


def test_a_jar_without_a_license_text_needs_a_common_one_its_source_or_one_of_ours(fiji, tmp_path):
    bare = jar("a/LicenseReader.class")
    fiji.put("apache.jar", ["Apache License, Version 2.0"], data=bare)
    fiji.put("sourced.jar", ["BSD-3-Clause"], data=bare, reviewed="words")
    with pytest.raises(image_notices.NoticeError, match="^image_license_text_missing: jars/sourced.jar$"):
        fiji.parts()
    fiji.own["parts"][0]["source"] = PLACE
    fiji.put("named.jar", ["BSD-3-Clause"], data=bare, text="own.txt")
    with pytest.raises(image_notices.NoticeError, match="^image_license_text_missing: jars/named.jar$"):
        fiji.parts()
    (tmp_path / "texts").mkdir()
    (tmp_path / "texts/own.txt").write_text("words")
    assert [part["name"] for part in fiji.parts()[1]] == ["Some Java 21", "jars/sourced.jar"]


def test_each_jar_that_the_engine_reads_has_a_known_license_and_source():
    """The locks of the repository: what an image takes of Fiji, without the image."""
    locks = image_notices.FIJI_LOCKS
    read = {name: json.loads((locks / f"{name}.lock.json").read_text()) for name in ("classpath", "images", "runtime")}
    jars = {*read["classpath"]["jars"], *read["images"]["jars"], *(entry["path"] for entry in read["runtime"]["plugins"])} - prepare_engine.WITHOUT_USE
    windows = {entry["path"].removeprefix("plugin:").removeprefix("Fiji/"): entry for entry in corresponding_source.load_lock()["files"]}
    own = {part["path"]: part for part in json.loads((locks / "image-sources.json").read_text())["parts"]}
    assert set(own) <= jars <= set(windows)
    for name in jars:
        entry, more = windows[name], own.get(name, {})
        assert more.get("sha256", entry["sha256"]) == entry["sha256"], name
        source = more.get("source") or entry["source"]
        for one in more.get("further", []):
            assert re.fullmatch("[0-9a-f]{64}", one["sha256"]) and one["url"].startswith("https://"), name
        assert source or corresponding_source.classify(more.get("licenses") or entry["licenses"]) == corresponding_source.NONE, name
        assert not source or re.fullmatch("[0-9a-f]{64}", source["sha256"]) and source["url"].startswith("https://"), name


# What is published beside the image


def debian(name="tool", version="1:1.0-1"):
    """What snapshot.debian.org answers for one source package."""
    files = {"tool_1.0.orig.tar.xz": b"source", "tool_1.0-1.debian.tar.xz": b"changes"}
    dsc = "Format: 3.0\nChecksums-Sha256:\n" + "".join(f" {hashlib.sha256(data).hexdigest()} {len(data)} {file}\n" for file, data in files.items()) + "Files:\n x\n"
    files["tool_1.0-1.dsc"] = dsc.encode()
    sums = {hashlib.sha1(data).hexdigest(): (file, data) for file, data in files.items()}  # noqa: S324
    place = f"https://snapshot.debian.org/mr/package/{name}/{version.replace(':', '%3A')}/srcfiles?fileinfo=1"
    return {place: json.dumps({"fileinfo": {sum_: [{"name": file, "archive_name": "debian-debug", "path": ""}] for sum_, (file, _) in sums.items()}}).encode(),
            **{f"https://snapshot.debian.org/file/{sum_}": data for sum_, (_, data) in sums.items()}}


def listed_sources():
    sources = image_notices.Sources()
    sources.debian("tool", "1:1.0-1")
    sources.file("jars/a.jar", "GPL-3.0-only", ("https://codeload.github.com/a/b/tar.gz/refs/tags/v1", hashlib.sha256(b"archive").hexdigest()))
    return sources


ANSWERS = {**debian(), "https://codeload.github.com/a/b/tar.gz/refs/tags/v1": b"archive"}


def test_the_listed_sources_are_fetched_whole(tmp_path):
    text = listed_sources().text()
    assert image_sources.fetch(text, tmp_path / "out", ANSWERS.get) > 0
    found = {path.relative_to(tmp_path / "out").as_posix() for path in (tmp_path / "out").rglob("*") if path.is_file()}
    assert found == {"README.txt", "THIRD_PARTY_SOURCES.json", "sources/jars_a.jar/v1.tar.gz", *(
        f"sources/debian_tool_1_1.0-1/{name}" for name in ("tool_1.0-1.dsc", "tool_1.0.orig.tar.xz", "tool_1.0-1.debian.tar.xz"))}


@pytest.mark.parametrize("missing", list(ANSWERS))
def test_a_source_that_cannot_be_had_or_is_another_one_stops(tmp_path, missing):
    with pytest.raises(image_sources.FetchError, match="^image_source_missing: "):
        image_sources.fetch(listed_sources().text(), tmp_path / "out", {**ANSWERS, missing: None}.get)
    if "/mr/" not in missing:
        with pytest.raises(image_sources.FetchError, match="^image_source_(missing|invalid): "):
            image_sources.fetch(listed_sources().text(), tmp_path / "again", {**ANSWERS, missing: b"another"}.get)


def test_a_source_package_without_all_the_files_that_it_names_stops(tmp_path):
    [place] = [url for url in ANSWERS if "/mr/" in url]
    answer = json.loads(ANSWERS[place])
    answer["fileinfo"] = {key: value for key, value in answer["fileinfo"].items() if "orig" not in value[0]["name"]}
    with pytest.raises(image_sources.FetchError, match="^image_source_invalid: tool"):
        image_sources.fetch(listed_sources().text(), tmp_path / "out", {**ANSWERS, place: json.dumps(answer).encode()}.get)


def test_the_tag_changes_with_the_parts_alone(tmp_path):
    first = listed_sources()
    again = image_notices.Sources()
    for part in reversed(first.parts.values()):
        again.parts[part["name"]] = part
    assert again.tag() == first.tag() == image_notices.tag(first.text()) and re.fullmatch("sources-[0-9a-f]{16}", first.tag())
    again.debian("tool", "1:1.0-2")
    assert again.tag() != first.tag()


def test_maven_central_is_asked_after_its_mirror():
    assert image_sources.places("https://repo1.maven.org/maven2/a/b.jar") == [
        "https://maven.scijava.org/content/groups/public/a/b.jar", "https://repo1.maven.org/maven2/a/b.jar"]
    assert image_sources.places("https://files.example/a") == ["https://files.example/a"]


def test_a_debian_package_with_a_gpl_part_has_its_source_published(tmp_path):
    for name, text in {"tool": "GNU General Public License", "free": "Expat", "fonts-noto-cjk": "OFL, debian/*: GPL-3+"}.items():
        (tmp_path / name).mkdir()
        (tmp_path / name / "copyright").write_text(text)
    sources = image_notices.Sources()
    image_notices.debian_packages("".join(f"{name}\t1\t{name}\t1\n" for name in ("tool", "free", "fonts-noto-cjk")), tmp_path, sources)
    assert list(sources.parts) == ["debian tool 1"]


def test_debians_mirrors_are_asked_before_the_archive_of_all_versions(tmp_path):
    """The archive refuses who asks for much. A mirror that has another file, or none, is passed over."""
    [place] = [url for url in ANSWERS if "/mr/" in url]
    answer = json.loads(ANSWERS[place])
    contents = {sha1: ANSWERS[f"https://snapshot.debian.org/file/{sha1}"] for sha1 in answer["fileinfo"]}
    for sha1, seen in answer["fileinfo"].items():
        seen[0] |= {"archive_name": "debian-security", "path": "/pool/t"}
    mirror = {f"https://security.debian.org/debian-security/pool/t/{seen[0]['name']}": contents[sha1] for sha1, seen in answer["fileinfo"].items()}
    asked: list[str] = []

    def get(answers):
        return lambda url: asked.append(url) or answers.get(url)

    rest = {url: data for url, data in ANSWERS.items() if "snapshot" not in url} | {place: json.dumps(answer).encode()}
    image_sources.fetch(listed_sources().text(), tmp_path / "out", get({**rest, **mirror}))
    assert not [url for url in asked if "snapshot.debian.org/file" in url]
    [orig] = [url for url in mirror if "orig" in url]
    image_sources.fetch(listed_sources().text(), tmp_path / "again", get({**ANSWERS, **rest, **mirror, orig: b"newer"}))
    assert len([url for url in asked if "snapshot.debian.org/file" in url]) == 1
