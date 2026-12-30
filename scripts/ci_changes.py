"""Select CI job areas from the files a pull request changes.

Areas: python (Linux lint/types/tests/SBOM), web (contracts, Next.js, the two
Workers, public-site browser tests), lp (the landing page only: Next.js checks and
build, landing-page browser tests), fiji (real Fiji, API/browser workflow,
containers), windows (Windows setup/launcher and Python 3.14 suite; its jobs run on
main and in manual runs, not on pull requests). The web job already runs the
landing-page tests, so lp is dropped whenever web is selected.

A web source that only the landing page imports (directly or through other such files) is part
of the landing page, whatever its name: the selection follows the import graph of apps/web/src,
not a naming convention.

A change to the public-file registry (fixtures/public/allowlist.json) selects what its changed
entries select: registering a documentation image selects nothing, a landing-page font only lp.

Pushes to main, manual runs (the batch verification before merging), an unreadable diff and any
path not listed below select every area, so each main commit keeps the full evidence the Windows
release workflow requires. Hygiene checks (public tree, documentation links,
secret scan) always run.
"""
from __future__ import annotations

import json
import os
import posixpath
import re
import subprocess
import sys
from fnmatch import fnmatchcase

AREAS = ("python", "web", "lp", "fiji", "windows")
ALL = frozenset(AREAS) - {"lp"}  # the web job already covers the landing page
PY_STACK = frozenset({"python", "web", "fiji", "windows"})  # API/analysis feed contracts and every runtime

# First matching pattern wins. Order from specific to general.
RULES: tuple[tuple[str, frozenset[str]], ...] = (
    # The web tests hold the Web service's texts against this document's table of codes.
    ("docs/drafts/cloud-migration/contracts.md", frozenset({"web"})),
    ("docs/*", frozenset()),
    (".github/*.md", frozenset()),  # pull-request and issue templates; workflows and other settings stay unlisted
    (".claude/skills/*.md", frozenset()),  # agent instructions; hooks, settings and setup scripts stay unlisted
    ("LICENSE", frozenset()),
    ("NOTICE", frozenset()),
    ("apps/web/scripts/*", frozenset({"web", "fiji", "windows"})),
    # The public landing page is covered by the landing-page browser tests; its media
    # also ship in the Windows bundle, whose boundary the Python suite checks.
    ("apps/web/public/marketing/*", frozenset({"python", "lp"})),
    ("apps/web/public/lp-metrics*", frozenset({"lp"})),
    ("apps/web/src/components/PublicLanding.tsx", frozenset({"lp"})),
    ("apps/web/src/components/Landing*.tsx", frozenset({"lp"})),
    ("apps/web/src/components/HeroFilm.tsx", frozenset({"lp"})),
    ("apps/web/src/components/HeroSpace.tsx", frozenset({"lp"})),
    ("apps/web/src/components/hero-space-engine.ts", frozenset({"lp"})),
    ("apps/web/src/components/optical-landing.module.css", frozenset({"lp"})),
    ("apps/web/tests/marketing.spec.ts", frozenset({"lp"})),
    ("apps/web/tests/lp-*.spec.ts", frozenset({"lp"})),
    # The UI typeface subset. Its coverage of the UI text is checked by the always-run Python step,
    # its place in the Windows bundle by the always-run bundle test; the LP browser tests render it.
    ("apps/web/public/fonts/*", frozenset({"lp"})),
    ("apps/web/cloud-tests/*", frozenset({"web"})),
    ("apps/web/*", frozenset({"web", "fiji"})),
    ("packages/contracts/*", frozenset({"web", "fiji"})),
    # `dev.py costs` reads the tables these make; its Python test applies all of them.
    ("services/proposal-worker/migrations/*", frozenset({"python", "web"})),
    # The tests of scripts/cloud_setup.py run them.
    ("services/proposal-worker/scripts/*-lab.sql", frozenset({"python", "web"})),
    ("services/proposal-worker/*", frozenset({"web"})),
    ("services/app-worker/*", frozenset({"web"})),
    ("packages/analysis/*", PY_STACK),
    ("services/api/*", PY_STACK),
    ("services/worker/*", PY_STACK),
    ("engines/fiji/*", frozenset({"python", "fiji", "windows"})),
    ("engines/python/*", frozenset({"python", "windows"})),
    # Installer script, preflight and CI smoke; the compiled installer runs on main (windows-installer).
    ("packaging/*", frozenset({"python", "windows"})),
    ("scripts/windows/*", frozenset({"python", "windows"})),
    ("scripts/lp_film/*", frozenset()),  # offline hero-film authoring; CI never runs it
    ("scripts/*.ps1", frozenset({"python", "windows"})),
    # Pinned scanner and reviewed checksums; the scan and its boundary tests run on every change.
    ("scripts/security-tools.lock.json", frozenset()),
    # The web job checks the compiled local UI against this packager's boundary.
    ("scripts/build_local_bundle.py", PY_STACK),
    ("scripts/check_local_web_bundle.py", PY_STACK),
    # The web job checks the web imports against this container's COPY lines.
    ("scripts/check_web_container_context.py", PY_STACK),
    # The web job runs the browser tests of the Web service on it.
    ("scripts/cloud_stack.py", frozenset({"python", "web"})),
    # What places the Web service, and what its environments are made of: no other version has them.
    ("scripts/cloud_*", frozenset({"python"})),
    ("scripts/*", frozenset({"python", "fiji", "windows"})),
    # The object store of cloud_stack.py.
    ("tests/fake_s3.py", frozenset({"python", "web"})),
    ("tests/*", frozenset({"python", "fiji", "windows"})),
    ("validation/*", frozenset({"python"})),
    ("fixtures/public/allowlist.json", frozenset({"python", "lp"})),
    ("infra/Dockerfile.web", frozenset({"python", "web", "fiji"})),
    ("infra/cloud/*", frozenset({"python"})),
    ("infra/*", frozenset({"python", "fiji"})),
    ("compose.yaml", frozenset({"python", "fiji"})),
)


def areas_for(path: str) -> frozenset[str]:
    if "/" not in path and path.endswith(".md"):
        return frozenset()
    for pattern, areas in RULES:
        if fnmatchcase(path, pattern):
            return areas
    return ALL  # workflows, lockfiles, manifests and anything unlisted


REGISTRY = "fixtures/public/allowlist.json"
WEB_SOURCE = "apps/web/src/"
# Directories whose files can import a web source: the app, its browser tests and its scripts.
WEB_IMPORTERS = ("apps/web/src", "apps/web/tests", "apps/web/cloud-tests", "apps/web/scripts")
SOURCE_SUFFIXES = (".ts", ".tsx", ".css", ".js", ".mjs", ".cjs")
IMPORT = re.compile(r"""(?:\bfrom\s*|\bimport\s*\(\s*|\bimport\s+)["']([^"']+)["']""")


def registry_change_areas(old: dict, new: dict) -> frozenset[str] | None:
    """The areas the changed registry entries select; None when no entry changed.

    A documentation image selects nothing and the UI typeface only lp (its coverage test runs on
    every change). Any other registered public file (the demo scenes, samples, fixtures) is also
    read by the Python suite, so it adds python to what its own path selects.
    """
    changed = {key for key in old.keys() | new.keys() if old.get(key) != new.get(key)}
    if not changed:
        return None
    selected: set[str] = set()
    for key in changed:
        if key.startswith("docs/"):
            continue
        selected |= areas_for(key) if key.startswith("apps/web/public/fonts/") else areas_for(key) | {"python"}
    return frozenset(selected)


def _registry(revision: str) -> dict | None:
    shown = subprocess.run(["git", "show", f"{revision}:{REGISTRY}"], capture_output=True, text=True, check=False)
    if shown.returncode:
        return None
    try:
        loaded = json.loads(shown.stdout)
    except json.JSONDecodeError:
        return None
    return loaded if isinstance(loaded, dict) else None


def web_sources(root: str = ".") -> dict[str, str]:
    """The web sources and their importers at this checkout, by repository path, for the import graph."""
    found = {}
    for top in WEB_IMPORTERS:
        for directory, directories, names in os.walk(os.path.join(root, top)):
            directories[:] = [name for name in directories if name != "node_modules"]
            for name in names:
                if not name.endswith(SOURCE_SUFFIXES):
                    continue
                full = os.path.join(directory, name)
                path = posixpath.normpath(os.path.relpath(full, root).replace(os.sep, "/"))
                with open(full, encoding="utf-8", errors="replace") as stream:
                    found[path] = stream.read()
    return found


def web_sources_at(revision: str) -> dict[str, str] | None:
    """The same files at a commit (the pull request's head, not the merge checkout); None if unreadable."""
    listed = subprocess.run(["git", "ls-tree", "-r", "-z", "--name-only", revision, "--", *WEB_IMPORTERS],
                            capture_output=True, check=False)
    if listed.returncode:
        return None
    paths = [path for path in listed.stdout.decode().split("\0")
             if path.endswith(SOURCE_SUFFIXES) and "/node_modules/" not in path]
    batch = subprocess.run(["git", "cat-file", "--batch"], input="".join(f"{revision}:{path}\n" for path in paths).encode(),
                           capture_output=True, check=False)
    if batch.returncode:
        return None
    found, data = {}, batch.stdout
    for path in paths:
        header_end = data.index(b"\n")
        header = data[:header_end].split()
        if len(header) != 3 or header[1] != b"blob":
            return None
        size = int(header[2])
        found[path] = data[header_end + 1:header_end + 1 + size].decode("utf-8", errors="replace")
        data = data[header_end + 2 + size:]
    return found


def _resolve(importer: str, specifier: str, sources: dict[str, str]) -> str | None:
    if specifier.startswith("@/"):
        base = WEB_SOURCE + specifier[2:]
    elif specifier.startswith("."):
        base = posixpath.normpath(posixpath.join(posixpath.dirname(importer), specifier))
    else:
        return None  # a package
    for candidate in (base, *(base + suffix for suffix in (".ts", ".tsx")),
                      *(base + "/index" + suffix for suffix in (".ts", ".tsx"))):
        if candidate in sources:
            return candidate
    return None


def importers(sources: dict[str, str]) -> dict[str, set[str]]:
    """For each web source, the web sources that import it."""
    found: dict[str, set[str]] = {}
    for importer, text in sources.items():
        for specifier in IMPORT.findall(text):
            if (target := _resolve(importer, specifier, sources)) and target != importer:
                found.setdefault(target, set()).add(importer)
    return found


def _is_test(path: str) -> bool:
    return ".test." in posixpath.basename(path)


def landing_only(path: str, graph: dict[str, set[str]], seen: frozenset[str] = frozenset()) -> bool:
    """True when the landing page is the only page that reaches this web source.

    Every importer must be a landing-page file by rule, or itself landing-only. Unit tests that
    import it are run by the lp job too, so they do not count, but at least one page file must
    import it. A file nothing imports, or an import cycle, is not landing-only.
    """
    if not path.startswith(WEB_SOURCE) or _is_test(path) or path in seen:
        return False
    users = [user for user in graph.get(path, set()) if not _is_test(user)]
    return bool(users) and all(areas_for(user) == {"lp"} or landing_only(user, graph, seen | {path})
                               for user in users)


def normalize(selected: frozenset[str]) -> frozenset[str]:
    """The web job includes the landing-page tests, so lp runs only without web."""
    return selected - {"lp"} if "web" in selected else selected


def select(paths: list[str], sources: dict[str, str] | None = None, root: str = ".") -> frozenset[str]:
    if not paths:
        return ALL
    graph: dict[str, set[str]] | None = None
    selected: set[str] = set()
    for path in paths:
        areas = areas_for(path)
        if path.startswith(WEB_SOURCE) and areas == {"web", "fiji"}:
            if graph is None:
                graph = importers(web_sources(root) if sources is None else sources)
            if landing_only(path, graph):
                areas = frozenset({"lp"})
        selected |= areas
    return normalize(frozenset(selected))


def select_changes(paths: list[str], registry_areas: frozenset[str] | None = None,
                   sources: dict[str, str] | None = None, root: str = ".") -> frozenset[str]:
    """Select areas for a readable diff; a registry change selects what its changed entries select."""
    if registry_areas is not None and REGISTRY in paths:
        rest = [path for path in paths if path != REGISTRY]
        return normalize(frozenset(registry_areas) | (select(rest, sources, root) if rest else frozenset()))
    return select(paths, sources, root)


def main() -> None:
    event = os.environ.get("EVENT", "")
    base, head = os.environ.get("BASE", ""), os.environ.get("HEAD", "")
    if event != "pull_request" or not base or not head:
        selected = ALL
    else:
        diff = subprocess.run(["git", "diff", "--name-only", f"{base}...{head}"],
                              capture_output=True, text=True, check=False)
        paths = [p for p in diff.stdout.splitlines() if p]
        registry_areas = None
        if not diff.returncode and REGISTRY in paths:
            merge_base = subprocess.run(["git", "merge-base", base, head], capture_output=True, text=True, check=False)
            old, new = _registry(merge_base.stdout.strip() or base), _registry(head)
            registry_areas = registry_change_areas(old, new) if old is not None and new is not None else None
        # The import graph of the pull request's own head: the checkout is the merge with main.
        sources = web_sources_at(head) if any(path.startswith(WEB_SOURCE) for path in paths) else {}
        selected = ALL if diff.returncode or sources is None else select_changes(paths, registry_areas, sources)
    lines = [f"{area}={'true' if area in selected else 'false'}" for area in AREAS]
    print("\n".join(lines))
    output = os.environ.get("GITHUB_OUTPUT")
    if output:
        with open(output, "a", encoding="utf-8") as stream:
            stream.write("\n".join(lines) + "\n")


if __name__ == "__main__":
    sys.exit(main())
