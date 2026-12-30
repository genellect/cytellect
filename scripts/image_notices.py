#!/usr/bin/env python3
"""What a published image holds: each package with its version, its license and where the source of exactly that version is
(docs/oss.md). Runs in the image while it is built (infra/Dockerfile.python), on what is installed there. By hand is kept here
only what the publishers do not say of the libraries inside their packages.

    python image_notices.py --lock uv.lock --register fixtures/public/allowlist.json --image ghcr.io/…/cytellect-cloud-api \
        --output THIRD_PARTY_NOTICES.txt [--fiji /opt/fiji]

Beside the output it writes THIRD_PARTY_SOURCES.json: each part whose license asks for its source, and the files that are this
source. scripts/image_sources.py fetches them, and they are published beside the image before the image is. An address of
somebody else is not enough (GPL-2, section 3: "from the same place").

The build ends here when a package brings no license text, when nothing says under which license a library inside it is, or when
a license asks for a source and there is no archive of exactly this version.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.metadata
import json
import os
import platform
import re
import subprocess
import sys
import zipfile
from collections.abc import Iterable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corresponding_source as cs  # noqa: E402

OWN = "https://github.com/genellect/cytellect/tree/{commit}"
# Where the files of our own package are in the repository, by whose paths the register names those that others made.
OWN_SOURCES = ("packages/analysis/src/", "services/api/src/", "services/worker/src/", "services/showcase/src/")
# The source of a package that publishes no archive of it, by its version.
ELSEWHERE = {
    # Its archive at PyPI, psycopg-c, has only the C code that is generated from this.
    ("psycopg-binary", "3.3.10"): ("https://codeload.github.com/psycopg/psycopg/tar.gz/refs/tags/3.3.10",
                                   "88d7bdf67b30d82fb90201b5845bfd9cac3801f7b26e22b779dcd2ea0b1d282f"),
}
# The text of the license that a package names and does not bring, where the image has it.
WITHOUT_TEXT = {"types-certifi": ("Apache Software License", "/usr/share/common-licenses/Apache-2.0")}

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
    "libcrypt-bc2db45e": ("https://github.com/besser82/libxcrypt/releases/download/v4.5.2/libxcrypt-4.5.2.tar.xz",
                          "71513a31c01a428bccd5367a32fd95f115d6dac50fb5b60c779d5c7942aec071"),
    "libkeyutils-dfe70bd6": ("https://vault.centos.org/7.9.2009/os/Source/SPackages/keyutils-1.5.8-3.el7.src.rpm",
                             "eff16e16f707fd28436afe4cf7b7c2e34b9f827e7f6beacf3c6eecbf74e9f850"),
    "libquadmath-2284e583": ("https://vault.almalinux.org/8.10/BaseOS/Source/Packages/gcc-8.5.0-28.el8_10.alma.1.src.rpm",
                             "c94dbbd2cd6d5d01a5a6822ea18f8ce34942c25a80e17b4682d547d5e652dbd0"),
    "libquadmath-96973f99": ("https://vault.centos.org/7.9.2009/os/Source/SPackages/gcc-4.8.5-44.el7.src.rpm",
                             "642c4085f6af9565e39583e54a9d7a5d9e6b93dd8c8e9474aec8a892d6c7aa36"),
}
ASKING = {name.rsplit("-", 1)[0] for name in SOURCES}

# Packages of Debian in which only what makes the package, and is not in it, is under the GPL: the fonts are under the OFL-1.1.
WITHOUT_SOURCE = {"fonts-noto-cjk"}

# Of the Fiji in an image: the locks beside its engine. image-sources.json holds what corresponding-source.lock.json, that of
# the Windows edition, leaves open for the parts that an image has (docs/oss.md).
FIJI_LOCKS = Path(__file__).resolve().parents[1] / "engines/fiji"
IMAGE_SOURCES = "cytellect-image-sources/1"
# The licenses whose text every image has in /usr/share/common-licenses, and the one that asks for no text with a program.
COMMON = re.compile(r"(?i)apache|\bgpl|\blgpl|gnu (?:lesser |library )?general public|\bmpl\b|bsl-1\.0")
LICENSE_FILES = re.compile(r"(?i)(?:licen[cs]e|notice|copying|copyright)|^about\.html$|^legal(?:\.\w+)?$")

TEXTS = Path(__file__).resolve().parent / "image_licenses"
DEBIAN_NOTICES = Path("/usr/share/doc")
IMAGES = Path("fixtures/public/allowlist.json")  # In the folder that the build runs in, where the image has them.
HEAD = """The software in this image

Cytellect's own code is licensed under AGPL-3.0 (LICENSE). Its source is {own}
Every other package keeps its own license and is here as its publisher released it. The place where its publisher has the source
of exactly this version stands below the package, or below the library inside it.

Where a license asks for the source with the program (GPL, LGPL, MPL, EPL and others), we publish it ourselves, beside this image and
for as long as this image is there. THIRD_PARTY_SOURCES.json lists these parts. Anybody gets all of them, without a sign-in:

    docker create --name sources {sources} none
    docker cp sources:/ sources && docker rm sources

The license texts are in the image: those of a Python package among its own files below {packages} (*.dist-info, licenses),
with those of the libraries inside it that have no other place in this list; those of a Debian package in
{debian}/<package>/copyright; and the GNU licenses in /usr/share/common-licenses. psycopg, psycopg-binary (LGPL-3.0) and the
LGPL libraries are only called as libraries and can be replaced there. Whoever replaces a module of Python removes the folder
__pycache__ beside it as well: Python goes on with what it compiled before.
"""


SCHEMA = "cytellect-published-sources/1"


FIJI = """{place} holds the parts of Fiji (https://fiji.sc, GPL-3.0) that the analysis reads, each as it was released. All else
of the distribution, such as the other JARs, the launchers, the macros and the example scripts, is taken out (scripts/prepare_engine.py). cytellect-prepared has the compiled
classes of our own engines/fiji and, taken out of jars/libtensorflow_jni-1.15.0.jar, the library of TensorFlow (Apache-2.0). The text of a
license that a JAR does not bring is among the common licenses, or in the source of the JAR."""


class NoticeError(Exception):
    pass


class Sources:
    """What has to be published beside the image, in the order of the names: the same parts give the same list."""

    def __init__(self) -> None:
        self.parts: dict[str, dict] = {}

    def file(self, name: str, license: str, *places: tuple[str, str]) -> None:
        """`places`: the address and the SHA-256 of each file."""
        self.parts[name] = {"name": name, "license": license, "files": [{"url": url, "sha256": sha256} for url, sha256 in places]}

    def debian(self, source: str, version: str) -> None:
        self.parts[f"debian {source} {version}"] = {"name": f"debian {source} {version}", "debian": [source, version]}

    def text(self) -> str:
        rows = ",\n".join("  " + json.dumps(self.parts[name], ensure_ascii=False) for name in sorted(self.parts))
        return f'{{\n "schema": "{SCHEMA}",\n "parts": [\n{rows}\n ]\n}}\n'

    def tag(self) -> str:
        return tag(self.text())


def tag(text: str) -> str:
    """The tag, in the package of the image, of the sources that such a list names."""
    return "sources-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def taken_over(package: importlib.metadata.Distribution) -> list[str]:
    """The packages of a Linux distribution whose libraries the wheel holds, as its builder listed them."""
    lists = [Path(str(package.locate_file(file))) for file in package.files or [] if file.match("*.dist-info/sboms/auditwheel.cdx.json")]
    found = [component.get("purl", "") for path in lists for component in json.loads(path.read_text(encoding="utf-8"))["components"]]
    return sorted(purl for purl in found if purl and not purl.startswith("pkg:pypi/"))


def libraries(package: importlib.metadata.Distribution, texts: Path, sources: Sources) -> list[str]:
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
            url, digest = SOURCES[original]
            sources.file(original, "LGPL-2.1-or-later", (url, digest))
            lines.append(f"      Source: {url}\n        SHA-256 {digest}")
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


def python_packages(distributions: Iterable[importlib.metadata.Distribution], archives: dict, commit: str, register: dict,
                    texts: Path = TEXTS, sources: Sources | None = None) -> list[str]:
    sources = sources or Sources()
    lines = []
    for package in sorted(distributions, key=lambda package: package.metadata["Name"].lower()):
        name, version = package.metadata["Name"], package.version
        normalized = re.sub(r"[-_.]+", "-", name).lower()
        own = normalized == "cytellect"
        found = [Path(str(package.locate_file(file))) for file in package.files or [] if cs.is_license_file(str(file))]
        found = [path for path in found if path.is_file()]
        licenses = cs.package_licenses(package.metadata, (path.read_bytes() for path in found))
        named, text = WITHOUT_TEXT.get(normalized, ("", ""))
        if not found and not (licenses == [named] and Path(text).is_file()):
            raise NoticeError(f"image_license_text_missing: {name}")
        archive = archives.get((normalized, version))
        place = (archive["url"], archive["sha256"]) if archive else ELSEWHERE.get((normalized, version))
        if own:
            source = OWN.format(commit=commit)
        elif place:
            source = f"{place[0]}\n    SHA-256 {place[1]}"
            if cs.classify(licenses) != cs.NONE:
                sources.file(f"{name} {version}", "; ".join(dict.fromkeys(licenses)), place)
        elif cs.classify(licenses) != cs.NONE:
            raise NoticeError(f"image_source_unknown: {name}")
        else:
            source = f"https://pypi.org/project/{name}/{version}/"
        origins = taken_over(package)
        lines += [f"- {name} {version}", f"  License: {'; '.join(dict.fromkeys(licenses)) or 'see its license files'}{'' if found else f'; its text: {text}'}",
                  f"  Source: {source}", *(files_of_others(package, register) if own else libraries(package, texts, sources)),
                  *([f"  Some of them from: {', '.join(origins)}"] if origins else [])]
    return lines


def debian_packages(listing: str, notices: Path = DEBIAN_NOTICES, sources: Sources | None = None) -> list[str]:
    """`listing` has a line for each package: its name and version, and those of its source."""
    lines = []
    for row in sorted(listing.splitlines()):
        name, version, source, source_version = row.split("\t")
        if not (notices / name / "copyright").exists():
            raise NoticeError(f"image_license_text_missing: {name}")
        if sources and name not in WITHOUT_SOURCE and cs.COPYLEFT.search((notices / name / "copyright").read_text(encoding="utf-8", errors="replace")):
            sources.debian(source, source_version)
        lines += [f"- {name} {version}", f"  Source: https://snapshot.debian.org/package/{source}/{source_version}/"]
    return lines


def copyleft_inside(jar: zipfile.ZipFile, passed: Iterable[str]) -> str:
    """The first file of a JAR that names a license which asks for the source: its POMs, by the licenses that they declare, and its
    license files, by their whole text. The lock can be wrong: it takes the licenses of libraries packed inside for those of the JAR."""
    for name in sorted(set(jar.namelist()) - set(passed)):
        file = name.rsplit("/", 1)[-1]
        if file == "pom.xml":
            said = "\n".join(cs.pom_licenses(jar.read(name).decode("utf-8", "replace")))
        elif LICENSE_FILES.search(file) and not name.endswith(".class"):
            said = jar.read(name).decode("utf-8", "replace")
        else:
            continue
        if cs.COPYLEFT.search(said):
            return name
    return ""


def fiji_parts(runtime: Path, locks: Path = FIJI_LOCKS, texts: Path = TEXTS, sources: Sources | None = None) -> list[str]:
    """The Java and the JARs of the Fiji in the image. Each is one that a lock knows by its SHA-256: a newer Fiji ends the build
    until somebody has looked where its sources are."""
    sources = sources or Sources()
    known = {entry["path"].removeprefix("plugin:").removeprefix("Fiji/"): entry for entry in cs.load_lock(locks / "corresponding-source.lock.json")["files"]}
    own = json.loads((locks / "image-sources.json").read_text(encoding="utf-8"))
    if own.get("schema") != IMAGE_SOURCES:
        raise NoticeError("image_sources_invalid")
    more = {part["path"]: part for part in own["parts"]}
    javas, lines = {java["release_sha256"]: java for java in own["java"]}, []
    for release in sorted((runtime / "java").glob("*/*/release")):
        java = javas.get(hashlib.sha256(release.read_bytes()).hexdigest())
        if not java:
            raise NoticeError(f"image_source_unknown: {release.parent.name}")
        sources.file(java["name"], java["license"], (java["source"]["url"], java["source"]["sha256"]))
        lines += [f"- {java['name']}", f"  License: {java['license']}; its texts: {release.parent / 'legal'}", f"  Source: {java['source']['url']}",
                  f"    SHA-256 {java['source']['sha256']}"]
    for path in sorted(runtime.rglob("*")):
        inside = path.relative_to(runtime).as_posix()
        if inside.startswith(("java/", "cytellect-prepared/")) or not path.is_file():
            continue
        data = path.read_bytes()
        if path.suffix != ".jar":
            if not inside.startswith("licenses/") and inside != "README.md":
                raise NoticeError(f"image_license_unknown: {inside}")
            continue
        digest, entry, added = hashlib.sha256(data).hexdigest(), known.get(inside, {}), more.get(inside, {})
        if entry.get("sha256") != digest or added.get("sha256", digest) != digest:
            raise NoticeError(f"image_license_unknown: {inside}")
        licenses, source = added.get("licenses") or entry["licenses"], added.get("source") or entry["source"]
        if not source and cs.classify(licenses) != cs.NONE:
            raise NoticeError(f"image_source_unknown: {inside}")
        with zipfile.ZipFile(path) as jar:
            if not source and (named := copyleft_inside(jar, added.get("text_only", []))):
                raise NoticeError(f"image_source_unknown: {inside}: {named}")
            brings = any(LICENSE_FILES.search(name.rsplit("/", 1)[-1]) and not name.endswith((".class", "/")) for name in jar.namelist())
        text = added.get("text", "")
        if text and not (texts / text).is_file() or not (brings or text or source or all(map(COMMON.search, licenses))):
            raise NoticeError(f"image_license_text_missing: {inside}")
        lines += [f"- {inside}", f"  License: {'; '.join(licenses) or 'see its source'}{f'; its text: {text} at the end of this list' if text else ''}"]
        if source:
            places = [(file["url"], file["sha256"]) for file in (source, *added.get("further", []))]
            sources.file(inside, "; ".join(licenses) or "see its files", *places)
            lines += [text for url, sha256 in places for text in (f"  Source: {url}", f"    SHA-256 {sha256}")]
    return lines


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--lock", type=Path, required=True)
    parser.add_argument("--register", type=Path, required=True, help="The public files of the repository with their licenses")
    parser.add_argument("--image", required=True, help="Its name in the registry, where the sources are published as well")
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--fiji", type=Path, help="The Fiji of the image, where it has one")
    arguments = parser.parse_args()
    commit, sources, fiji = os.environ.get("CYTELLECT_CODE_REVISION", ""), Sources(), []
    try:
        if not re.fullmatch(r"[0-9a-f]{40}", commit):
            raise NoticeError("image_code_revision_missing: build with --build-arg CYTELLECT_CODE_REVISION=<commit>")
        # Beside those of the environment there is pip, where the image keeps it.
        installed = {package.metadata["Name"]: package for place in ([str(Path(os.__file__).parent / "site-packages")], sys.path)
                     for package in importlib.metadata.distributions(path=place)}
        python = python_packages(installed.values(), cs.sdists(arguments.lock.read_text(encoding="utf-8")), commit,
                                 json.loads(arguments.register.read_text(encoding="utf-8")), sources=sources)
        listing = subprocess.run(["dpkg-query", "-W", "-f", r"${Package}\t${Version}\t${source:Package}\t${source:Version}\n"],
                                 check=True, capture_output=True, text=True).stdout
        debian = debian_packages(listing, sources=sources)
        if arguments.fiji:
            fiji = ["Fiji", "", FIJI.format(place=arguments.fiji), "", *fiji_parts(arguments.fiji, sources=sources), ""]
    except NoticeError as error:
        print(error, file=sys.stderr)
        return 1
    version = platform.python_version()
    arguments.output.write_text("\n".join([
        HEAD.format(own=OWN.format(commit=commit), sources=f"{arguments.image}:{sources.tag()}", packages=Path(sys.prefix) / "lib", debian=DEBIAN_NOTICES),
        "Python", "", f"- CPython {version}", "  License: PSF-2.0; the text and those of what it has inside are in "
        f"{Path(os.__file__).parent / 'LICENSE.txt'}", f"  Source: https://www.python.org/ftp/python/{version}/", "",
        "Python packages", "", *python, "", "Debian packages", "", *debian, "", *fiji,
        *(["Images of the tests", "", f"The source and the license of each are in {IMAGES}.", ""] if IMAGES.exists() else []),
        "License texts", "", *(f"{path.name}\n\n{path.read_text(encoding='utf-8')}" for path in sorted(TEXTS.iterdir()))]),
        encoding="utf-8")
    arguments.output.with_name("THIRD_PARTY_SOURCES.json").write_text(sources.text(), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
