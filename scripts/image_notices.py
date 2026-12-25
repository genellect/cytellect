#!/usr/bin/env python3
"""What a published image holds: each package with its version, its license and where the source of exactly that version is
(docs/oss.md). Runs in the image while it is built (infra/Dockerfile.python), on what is installed there, so that no list has
to be kept by hand.

    python image_notices.py --lock uv.lock --output THIRD_PARTY_NOTICES.txt

The build ends here when a package brings no license text, or when its license asks for its source and none is known.
"""
from __future__ import annotations

import argparse
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corresponding_source as cs  # noqa: E402

OWN = "https://github.com/genellect/cytellect/tree/{commit}"
# The source of a package that publishes no archive of it.
ELSEWHERE = {
    # Its archive at PyPI, psycopg-c, has only the C code that is generated from this.
    "psycopg-binary": "https://github.com/psycopg/psycopg/tree/{version}",
}
DEBIAN_NOTICES = Path("/usr/share/doc")
IMAGES = Path("fixtures/public/allowlist.json")  # In the folder that the build runs in, where the image has them.
HEAD = """The software in this image

Cytellect's own code is licensed under AGPL-3.0 (LICENSE). Its source is {own}
Every other package keeps its own license and is here as its publisher released it. Where a license asks for the source with
the program, it is at the place that stands below the package, in exactly this version.

The license texts are in the image: those of a Python package in its folder *.dist-info below {packages}, with the
licenses of the libraries it has inside where it names them, those of a Debian package in {debian}/<package>/copyright,
and the GNU licenses in /usr/share/common-licenses. psycopg and psycopg-binary (LGPL-3.0) are used as libraries and can be
replaced there.
"""


class NoticeError(Exception):
    pass


def taken_over(package: importlib.metadata.Distribution) -> list[str]:
    """The packages of a Linux distribution whose libraries the wheel holds, as its builder listed them."""
    lists = [Path(str(package.locate_file(file))) for file in package.files or [] if file.match("*.dist-info/sboms/auditwheel.cdx.json")]
    found = [component.get("purl", "") for path in lists for component in json.loads(path.read_text(encoding="utf-8"))["components"]]
    return sorted(purl for purl in found if purl and not purl.startswith("pkg:pypi/"))


def python_packages(distributions: Iterable[importlib.metadata.Distribution], sources: dict, commit: str) -> list[str]:
    lines = []
    for package in sorted(distributions, key=lambda package: package.metadata["Name"].lower()):
        name, version = package.metadata["Name"], package.version
        normalized = re.sub(r"[-_.]+", "-", name).lower()
        texts = [Path(str(package.locate_file(file))) for file in package.files or [] if cs.is_license_file(str(file))]
        texts = [path for path in texts if path.is_file()]
        if not texts:
            raise NoticeError(f"image_license_text_missing: {name}")
        licenses = cs.package_licenses(package.metadata, (path.read_bytes() for path in texts))
        archive = sources.get((normalized, version))
        if normalized == "cytellect":
            source = OWN.format(commit=commit)
        elif archive:
            source = f"{archive['url']}\n    SHA-256 {archive['sha256']}"
        elif normalized in ELSEWHERE:
            source = ELSEWHERE[normalized].format(version=version)
        elif cs.classify(licenses) != cs.NONE:
            raise NoticeError(f"image_source_unknown: {name}")
        else:
            source = f"https://pypi.org/project/{name}/{version}/"
        inside = sorted({Path(str(file)).name for file in package.files or [] if re.search(r"\.libs/[^/]+\.so", str(file))})
        origins = taken_over(package)
        lines += [f"- {name} {version}", f"  License: {'; '.join(dict.fromkeys(licenses)) or 'see its license files'}",
                  *([f"  Libraries inside: {', '.join(inside)}"] if inside else []),
                  *([f"  Some of them from: {', '.join(origins)}"] if origins else []), f"  Source: {source}"]
    return lines


def debian_packages(listing: str, notices: Path = DEBIAN_NOTICES) -> list[str]:
    """`listing` has a line for each package: its name and version, and those of its source."""
    lines = []
    for row in sorted(listing.splitlines()):
        name, version, source, source_version = row.split("\t")
        if not (notices / name / "copyright").exists():
            raise NoticeError(f"image_license_text_missing: {name}")
        lines += [f"- {name} {version}", f"  Source: https://snapshot.debian.org/package/{source}/{source_version}/"]
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    commit = os.environ.get("CYTELLECT_CODE_REVISION", "")
    try:
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise NoticeError("image_code_revision_missing: build with --build-arg CYTELLECT_CODE_REVISION=<commit>")
        python = python_packages(importlib.metadata.distributions(), cs.sdists(arguments.lock.read_text(encoding="utf-8")), commit)
        listing = subprocess.run(["dpkg-query", "-W", "-f", r"${Package}\t${Version}\t${source:Package}\t${source:Version}\n"],
                                 check=True, capture_output=True, text=True).stdout
        debian = debian_packages(listing)
    except NoticeError as error:
        print(error, file=sys.stderr)
        return 1
    version = platform.python_version()
    arguments.output.write_text("\n".join([
        HEAD.format(own=OWN.format(commit=commit), packages=Path(sys.prefix) / "lib", debian=DEBIAN_NOTICES),
        "Python", "", f"- CPython {version}", "  License: PSF-2.0; the text and those of what it has inside are in "
        f"{Path(os.__file__).parent / 'LICENSE.txt'}", f"  Source: https://www.python.org/ftp/python/{version}/", "",
        "Python packages", "", *python, "", "Debian packages", "", *debian, "",
        *(["Images of the tests", "", f"The source and the license of each are in {IMAGES}.", ""] if IMAGES.exists() else [])]),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
