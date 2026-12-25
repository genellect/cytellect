"""The record of the software in a published image (scripts/image_notices.py), on small packages made for the test.
test_cloud_image.py reads that of the real image."""

import importlib.metadata
import json
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import corresponding_source  # noqa: E402
import image_notices  # noqa: E402

COMMIT = "a" * 40
SOURCES = {("with-archive", "1.0"): {"url": "https://files.example/with_archive-1.0.tar.gz", "sha256": "b" * 64}}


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


def listed(folder):
    return image_notices.python_packages(importlib.metadata.distributions(path=[str(folder)]), SOURCES, COMMIT)


def test_each_package_has_its_license_and_the_place_of_its_source(tmp_path):
    install(tmp_path, "cytellect", "0.1.0", "AGPL-3.0-only")
    install(tmp_path, "Freely-Usable", "2.0", "MIT")
    install(tmp_path, "psycopg-binary", "3.3.10", "LGPL-3.0-only")
    install(tmp_path, "with-archive", license="GPL-3.0-only")
    assert listed(tmp_path) == [
        "- cytellect 0.1.0", "  License: AGPL-3.0-only", f"  Source: https://github.com/genellect/cytellect/tree/{COMMIT}",
        "- Freely-Usable 2.0", "  License: MIT", "  Source: https://pypi.org/project/Freely-Usable/2.0/",
        "- psycopg-binary 3.3.10", "  License: LGPL-3.0-only", "  Source: https://github.com/psycopg/psycopg/tree/3.3.10",
        "- with-archive 1.0", "  License: GPL-3.0-only",
        "  Source: https://files.example/with_archive-1.0.tar.gz\n    SHA-256 " + "b" * 64]


def test_the_libraries_inside_a_package_are_named_with_their_licenses(tmp_path):
    install(tmp_path, "with-archive", license="BSD-3-Clause", files={
        "{info}/licenses/LICENSE.txt": "Name: libquadmath\nLicense: LGPL-2.1-or-later\n  Words.\nLicense: BSD-3-Clause\n",
        "with_archive.libs/libquadmath-1.so.0": "", "with_archive.libs/libown.so": "", "with_archive/data.txt": "",
        "{info}/sboms/auditwheel.cdx.json": json.dumps({"components": [
            {"purl": "pkg:pypi/with-archive@1.0"}, {"purl": "pkg:rpm/centos/libquadmath@8.5"}, {"name": "without a place"}]})})
    assert listed(tmp_path) == [
        "- with-archive 1.0", "  License: BSD-3-Clause; LGPL-2.1-or-later", "  Libraries inside: libown.so, libquadmath-1.so.0",
        "  Some of them from: pkg:rpm/centos/libquadmath@8.5",
        "  Source: https://files.example/with_archive-1.0.tar.gz\n    SHA-256 " + "b" * 64]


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
    monkeypatch.setattr("sys.argv", ["image_notices.py", "--lock", str(ROOT / "uv.lock"), "--output", str(tmp_path / "out.txt")])
    assert image_notices.main() == 1 and not (tmp_path / "out.txt").exists()
    assert capsys.readouterr().err.startswith("image_code_revision_missing: ")


def test_the_driver_of_the_database_has_an_archive_or_a_place():
    """psycopg and what it installs with `binary` are the packages of the extra `cloud` whose license asks for the source."""
    text = (ROOT / "uv.lock").read_text(encoding="utf-8")
    names = {name for name, _ in corresponding_source.sdists(text)}
    assert "psycopg" in names and "psycopg-binary" not in names and 'name = "psycopg-binary"' in text
    assert set(image_notices.ELSEWHERE) == {"psycopg-binary"}
