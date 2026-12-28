#!/usr/bin/env python3
"""What a published image holds: each package with its version, its license and where the source of exactly that version is
(docs/oss.md). Runs in the image while it is built (infra/Dockerfile.python), on what is installed there. By hand is kept here
only what the publishers do not say of the libraries inside their packages.

    python image_notices.py --lock uv.lock --register fixtures/public/allowlist.json --output THIRD_PARTY_NOTICES.txt

The build ends here when a package brings no license text, when nothing says under which license a library inside it is, or when
a license asks for a source and its place is not known.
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
# Where the files of our own package are in the repository, by whose paths the register names those that others made.
OWN_SOURCES = ("packages/analysis/src/", "services/api/src/", "services/worker/src/", "services/showcase/src/")
# The source of a package that publishes no archive of it.
ELSEWHERE = {
    # Its archive at PyPI, psycopg-c, has only the C code that is generated from this.
    "psycopg-binary": "https://github.com/psycopg/psycopg/tree/{version}",
}
# The text of the license that a package names and does not bring, where the image has it.
WITHOUT_TEXT = {"types-certifi": ("Apache-2.0", "/usr/share/common-licenses/Apache-2.0")}

# The libraries inside a package. These packages have the licenses of theirs among their own files, but for those in LICENSES.
DECLARING = {"imagecodecs", "numpy", "pillow", "scipy"}
# The libraries of which the package that brings them says nothing: the license, and its text, in Debian's package of the same
# library or in scripts/image_licenses, from where it gets to the end of the list.
DOC = "/usr/share/doc/{}/copyright"
KERBEROS, OPENSSL = ("MIT", DOC.format("libkrb5-3")), ("Apache-2.0", "/usr/share/common-licenses/Apache-2.0")
LICENSES = {
    "libpq": ("PostgreSQL", "libpq.txt"), "libldap": ("OLDAP-2.8", "openldap.txt"), "liblber": ("OLDAP-2.8", "openldap.txt"),
    "libsasl2": ("BSD-Attribution-HPND-disclaimer", "cyrus-sasl.txt"), "libssl": OPENSSL, "libcrypto": OPENSSL,
    "libkrb5": KERBEROS, "libgssapi_krb5": KERBEROS, "libk5crypto": KERBEROS, "libkrb5support": KERBEROS,
    "libcom_err": ("MIT", DOC.format("libcom-err2")), "libgomp": ("GPL-3.0-or-later WITH GCC-exception-3.1", DOC.format("gcc-12-base")),
    "libkeyutils": ("LGPL-2.1-or-later", DOC.format("libkeyutils1")), "libcrypt": ("LGPL-2.1-or-later", DOC.format("libcrypt1")),
}
# The source of each library whose license asks for it. The name of a library inside a wheel holds the first characters of the
# SHA-256 of the original file, so another build has another name and needs a line of its own (docs/oss.md says how to find it).
SOURCES = {
    "libcrypt-bc2db45e": "https://github.com/besser82/libxcrypt/releases/download/v4.5.2/libxcrypt-4.5.2.tar.xz\n"
                         "        SHA-256 71513a31c01a428bccd5367a32fd95f115d6dac50fb5b60c779d5c7942aec071",
    "libkeyutils-dfe70bd6": "https://vault.centos.org/7.9.2009/os/Source/SPackages/keyutils-1.5.8-3.el7.src.rpm",
    "libquadmath-2284e583": "https://vault.almalinux.org/8.10/BaseOS/Source/Packages/gcc-8.5.0-28.el8_10.alma.1.src.rpm",
    "libquadmath-96973f99": "https://vault.centos.org/7.9.2009/os/Source/SPackages/gcc-4.8.5-44.el7.src.rpm",
}
ASKING = {name.rsplit("-", 1)[0] for name in SOURCES}

TEXTS = Path(__file__).resolve().parent / "image_licenses"
DEBIAN_NOTICES = Path("/usr/share/doc")
IMAGES = Path("fixtures/public/allowlist.json")  # In the folder that the build runs in, where the image has them.
HEAD = """The software in this image

Cytellect's own code is licensed under AGPL-3.0 (LICENSE). Its source is {own}
Every other package keeps its own license and is here as its publisher released it. Where a license asks for the source with
the program, the place of exactly this version stands below the package, or below the library inside it.

The license texts are in the image: those of a Python package among its own files below {packages} (*.dist-info, licenses),
with those of the libraries inside it that have no other place in this list; those of a Debian package in
{debian}/<package>/copyright; and the GNU licenses in /usr/share/common-licenses. psycopg, psycopg-binary (LGPL-3.0) and the
LGPL libraries are only called as libraries and can be replaced there. Whoever replaces a module of Python removes the folder
__pycache__ beside it as well: Python goes on with what it compiled before.
"""


class NoticeError(Exception):
    pass


def taken_over(package: importlib.metadata.Distribution) -> list[str]:
    """The packages of a Linux distribution whose libraries the wheel holds, as its builder listed them."""
    lists = [Path(str(package.locate_file(file))) for file in package.files or [] if file.match("*.dist-info/sboms/auditwheel.cdx.json")]
    found = [component.get("purl", "") for path in lists for component in json.loads(path.read_text(encoding="utf-8"))["components"]]
    return sorted(purl for purl in found if purl and not purl.startswith("pkg:pypi/"))


def libraries(package: importlib.metadata.Distribution, texts: Path) -> list[str]:
    """The libraries inside the package, with what its license files leave open."""
    name, lines = package.metadata["Name"], []
    for library in sorted({Path(str(file)).name for file in package.files or [] if re.search(r"\.libs/[^/]+\.so", str(file))}):
        # The name of a library that auditwheel has worked on twice has two checksums: the first is that of the original.
        found = re.match(r"(.+?)(-[0-9a-f]{8})?(-[0-9a-f]{8})?\.so", library)
        kind, original = (found[1], found[1] + (found[2] or "")) if found else (library, library)
        lines.append(f"    {library}")
        if kind in LICENSES:
            license, text = LICENSES[kind]
            if not (texts / text).is_file():
                raise NoticeError(f"image_license_text_missing: {name}: {library}")
            lines.append(f"      License: {license}; its text: {text}{'' if text.startswith('/') else ' at the end of this list'}")
        elif name.lower() not in DECLARING:
            raise NoticeError(f"image_license_unknown: {name}: {library}")
        if kind in ASKING:
            if original not in SOURCES:
                raise NoticeError(f"image_source_unknown: {name}: {library}")
            lines.append(f"      Source: {SOURCES[original]}")
    return ["  Libraries inside:", *lines] if lines else []


def files_of_others(package: importlib.metadata.Distribution, register: dict) -> list[str]:
    """What is in our own package and others made. scripts/check_public_tree.py lets no such file into the repository that is not
    in the register."""
    lines = []
    for path, entry in sorted(register.items()):
        inside = next((path.removeprefix(root) for root in OWN_SOURCES if path.startswith(root)), None)
        if inside and Path(str(package.locate_file(inside))).is_file():
            lines += [f"    {inside}", f"      License: {entry['license']}", f"      Source: {entry['source']}"]
    return ["  Inside it, made by others, with their notices beside them:", *lines] if lines else []


def python_packages(distributions: Iterable[importlib.metadata.Distribution], sources: dict, commit: str, register: dict,
                    texts: Path = TEXTS) -> list[str]:
    lines = []
    for package in sorted(distributions, key=lambda package: package.metadata["Name"].lower()):
        name, version = package.metadata["Name"], package.version
        normalized = re.sub(r"[-_.]+", "-", name).lower()
        own = normalized == "cytellect"
        found = [Path(str(package.locate_file(file))) for file in package.files or [] if cs.is_license_file(str(file))]
        found = [path for path in found if path.is_file()]
        licenses = cs.package_licenses(package.metadata, (path.read_bytes() for path in found))
        named, text = WITHOUT_TEXT.get(normalized, ("", ""))
        if not found and not (named and any(named in license for license in licenses) and Path(text).is_file()):
            raise NoticeError(f"image_license_text_missing: {name}")
        archive = sources.get((normalized, version))
        if own:
            source = OWN.format(commit=commit)
        elif archive:
            source = f"{archive['url']}\n    SHA-256 {archive['sha256']}"
        elif normalized in ELSEWHERE:
            source = ELSEWHERE[normalized].format(version=version)
        elif cs.classify(licenses) != cs.NONE:
            raise NoticeError(f"image_source_unknown: {name}")
        else:
            source = f"https://pypi.org/project/{name}/{version}/"
        origins = taken_over(package)
        lines += [f"- {name} {version}", f"  License: {'; '.join(dict.fromkeys(licenses)) or 'see its license files'}{'' if found else f'; its text: {text}'}",
                  f"  Source: {source}", *(files_of_others(package, register) if own else libraries(package, texts)),
                  *([f"  Some of them from: {', '.join(origins)}"] if origins else [])]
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
    parser.add_argument("--register", type=Path, required=True, help="The public files of the repository with their licenses")
    parser.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    commit = os.environ.get("CYTELLECT_CODE_REVISION", "")
    try:
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise NoticeError("image_code_revision_missing: build with --build-arg CYTELLECT_CODE_REVISION=<commit>")
        python = python_packages(importlib.metadata.distributions(), cs.sdists(arguments.lock.read_text(encoding="utf-8")), commit,
                                 json.loads(arguments.register.read_text(encoding="utf-8")))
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
        *(["Images of the tests", "", f"The source and the license of each are in {IMAGES}.", ""] if IMAGES.exists() else []),
        "License texts", "", *(f"{path.name}\n\n{path.read_text(encoding='utf-8')}" for path in sorted(TEXTS.iterdir()))]),
        encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
