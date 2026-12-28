"""The record of the software in a published image (scripts/image_notices.py), on small packages made for the test.
test_cloud_image.py reads that of the real image."""

import importlib.metadata
import json
import sys
import tomllib
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import corresponding_source  # noqa: E402
import image_notices  # noqa: E402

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
        "- psycopg-binary 3.3.10", "  License: LGPL-3.0-only", "  Source: https://github.com/psycopg/psycopg/tree/3.3.10",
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
        "      Source: https://vault.almalinux.org/8.10/BaseOS/Source/Packages/gcc-8.5.0-28.el8_10.alma.1.src.rpm",
        "  Some of them from: pkg:rpm/centos/libquadmath@8.5"]


def with_libraries(folder, *names, package="psycopg-binary"):
    """A package that says nothing of the libraries inside it."""
    install(folder, package, license="LGPL-3.0-only", files={
        "{info}/licenses/LICENSE.txt": "words", **{f"{package.replace('-', '_')}.libs/{name}": "" for name in names}})
    (folder / "texts").mkdir()
    (folder / "texts" / "libpq.txt").write_text("words")


def test_a_library_of_which_its_package_says_nothing_has_its_license_and_its_text(tmp_path, monkeypatch):
    monkeypatch.setitem(image_notices.LICENSES, "libcrypt", ("LGPL-2.1-or-later", "libpq.txt"))
    with_libraries(tmp_path, "libpq-01234567.so.5.18", "libcrypt-bc2db45e.so.1")
    assert listed(tmp_path)[3:] == [
        "  Libraries inside:", "    libcrypt-bc2db45e.so.1", "      License: LGPL-2.1-or-later; its text: libpq.txt at the end of this list",
        "      Source: " + image_notices.SOURCES["libcrypt-bc2db45e"],
        "    libpq-01234567.so.5.18", "      License: PostgreSQL; its text: libpq.txt at the end of this list"]


@pytest.mark.parametrize(("library", "package", "reason"), [
    ("libnew-01234567.so.1", "psycopg-binary", "image_license_unknown"), ("libnew.so", "psycopg-binary", "image_license_unknown"),
    ("libldap-01234567.so.2", "psycopg-binary", "image_license_text_missing"),  # The test gives that of libpq alone.
    # Another build of a library whose source has to be offered: its place has to be found first.
    ("libquadmath-01234567.so.0", "scipy", "image_source_unknown"), ("libquadmath.so.0", "scipy", "image_source_unknown"),
])
def test_a_library_of_which_nobody_knows_enough_ends_the_build(tmp_path, monkeypatch, library, package, reason):
    monkeypatch.setitem(image_notices.ELSEWHERE, "scipy", "https://source.example")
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
    install(tmp_path, "without-text", license="Apache-2.0 license", files={})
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
                                     "--register", str(ROOT / "fixtures/public/allowlist.json")])
    assert image_notices.main() == 1 and not (tmp_path / "out.txt").exists()
    assert capsys.readouterr().err.startswith("image_code_revision_missing: ")


def test_the_driver_of_the_database_has_an_archive_or_a_place():
    """psycopg and what it installs with `binary` are the packages of the extra `cloud` whose license asks for the source."""
    text = (ROOT / "uv.lock").read_text(encoding="utf-8")
    names = {name for name, _ in corresponding_source.sdists(text)}
    assert "psycopg" in names and "psycopg-binary" not in names and 'name = "psycopg-binary"' in text
    assert set(image_notices.ELSEWHERE) == {"psycopg-binary"}


def test_every_license_text_is_used():
    texts = {text for _, text in image_notices.LICENSES.values() if not text.startswith("/")}
    assert {path.name for path in image_notices.TEXTS.iterdir()} == texts and image_notices.ASKING == {"libcrypt", "libkeyutils", "libquadmath"}
