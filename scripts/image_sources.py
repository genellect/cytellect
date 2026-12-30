#!/usr/bin/env python3
"""Fetches the sources that are published beside an image: those that THIRD_PARTY_SOURCES.json of the image lists
(scripts/image_notices.py, docs/oss.md).

    python image_sources.py tag THIRD_PARTY_SOURCES.json                # the tag under which they are published
    python image_sources.py fetch THIRD_PARTY_SOURCES.json --output DIR

.github/workflows/cloud-staging.yml runs it before it publishes the image. Every file is checked: by the SHA-256 of the list, and
a source package of Debian by the checksums of its .dsc, which snapshot.debian.org names by its SHA-1. That host answers which files
there are; the files themselves come from Debian's mirrors as long as these have them, as it refuses who asks too much. One file
that cannot be had ends the command, and the image is not published.
"""
from __future__ import annotations

import argparse
import functools
import hashlib
import json
import re
import sys
import urllib.parse
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import corresponding_source as cs  # noqa: E402
import image_notices  # noqa: E402

SNAPSHOT = "https://snapshot.debian.org"
MIRRORS = {"debian": "https://deb.debian.org/debian", "debian-security": "https://security.debian.org/debian-security"}
NAME = re.compile(r"[A-Za-z0-9][A-Za-z0-9._+~%-]*")
README = """The source of the parts of an image of Cytellect whose licenses ask for it (GPL, LGPL, MPL, EPL and others), of exactly the versions in
the image, each file as its publisher released it. THIRD_PARTY_SOURCES.json names the parts, their licenses and where each file is from.
Which image it is for: /app/THIRD_PARTY_NOTICES.txt in the image names the tag of these sources.
"""


class FetchError(Exception):
    pass


def places(url: str) -> list[str]:
    """Maven Central answers many machines with 429. SciJava's repository hands out the same files."""
    mirror, central = cs.MAVEN_REPOSITORIES
    return [url.replace(central, mirror), url] if url.startswith(central) else [url]


def debian(source: str, version: str, get: Callable[[str], bytes | None]) -> dict[str, bytes]:
    """The files of one source package."""
    what = f"{source} {version}"
    answer = get(f"{SNAPSHOT}/mr/package/{urllib.parse.quote(source)}/{urllib.parse.quote(version, safe='')}/srcfiles?fileinfo=1")
    if answer is None:
        raise FetchError(f"image_source_missing: {what}")
    files: dict[str, bytes] = {}
    for sha1, seen in json.loads(answer)["fileinfo"].items():
        urls = [f"{MIRRORS[one['archive_name']]}{one['path']}/{urllib.parse.quote(one['name'])}" for one in seen if one["archive_name"] in MIRRORS]
        for url in (*urls, f"{SNAPSHOT}/file/{sha1}"):
            data = get(url)
            if data is not None and hashlib.sha1(data).hexdigest() == sha1:  # noqa: S324
                files[seen[0]["name"]] = data
                break
        else:
            raise FetchError(f"image_source_missing: {what}")
    descriptions = [name for name in files if name.endswith(".dsc")]
    if len(descriptions) != 1:
        raise FetchError(f"image_source_invalid: {what}")
    text = files[descriptions[0]].decode("utf-8")
    found = re.search(r"^Checksums-Sha256:[ ]*\n((?: .*\n)+)", text, re.MULTILINE)
    listed = {row.split()[2]: row.split()[0] for row in found[1].splitlines()} if found else {}
    if not listed or {name: hashlib.sha256(data).hexdigest() for name, data in files.items() if name in listed} != listed:
        raise FetchError(f"image_source_invalid: {what}")
    return {name: files[name] for name in (descriptions[0], *listed)}


def fetch(text: str, output: Path, get: Callable[[str], bytes | None] = cs.http_get) -> int:
    """Writes the files into the new folder `output`, those of each part into one of its own. How many bytes they have."""
    document = json.loads(text)
    if document.get("schema") != image_notices.SCHEMA or not document["parts"]:
        raise FetchError("image_sources_invalid")
    output.mkdir(parents=True)
    (output / "README.txt").write_text(README, encoding="utf-8")
    (output / "THIRD_PARTY_SOURCES.json").write_text(text, encoding="utf-8")
    total = 0
    for part in document["parts"]:
        if "debian" in part:
            files = debian(*part["debian"], get)
        else:
            files = {}
            for file in part["files"]:
                data = next((data for url in places(file["url"]) if (data := get(url)) is not None), None)
                if data is None:
                    raise FetchError(f"image_source_missing: {part['name']}")
                if hashlib.sha256(data).hexdigest() != file["sha256"]:
                    raise FetchError(f"image_source_invalid: {part['name']}")
                # An archive of GitHub is named by its commit or tag alone.
                name = urllib.parse.unquote(file["url"]).rsplit("/", 1)[-1] + (".tar.gz" if "/tar.gz/" in file["url"] else "")
                files[re.sub(r"[^A-Za-z0-9._+-]+", "_", name)] = data
        folder = output / "sources" / re.sub(r"[^A-Za-z0-9._+-]+", "_", part["name"])
        folder.mkdir(parents=True)
        for name, data in files.items():
            if not NAME.fullmatch(name):
                raise FetchError(f"image_source_invalid: {part['name']}")
            (folder / name).write_bytes(data)
            total += len(data)
    return total


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for name, text in {"tag": "The tag under which these sources are published", "fetch": "Fetch the sources into a new folder"}.items():
        command = commands.add_parser(name, help=text)
        command.add_argument("list", type=Path)
        if name == "fetch":
            command.add_argument("--output", type=Path, required=True)
    arguments = parser.parse_args()
    text = arguments.list.read_text(encoding="utf-8")
    try:
        if arguments.command == "tag":
            print(image_notices.tag(text))
        else:
            # Six tries take three minutes. A host that does not answer then ends the build before its time is over.
            total = fetch(text, arguments.output, functools.partial(cs.http_get, attempts=6))
            print(f"{len(json.loads(text)['parts'])} parts, {total / 1e6:.0f} MB")
    except (FetchError, cs.SourceError) as error:
        print(error, file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
