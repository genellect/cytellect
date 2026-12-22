"""Run a dependency audit, and fail CI only when the change under test changed the dependencies.

A known-vulnerability audit (pip-audit, pnpm audit) fails as soon as a new advisory is published
against a version already locked on main. Failing then stops every unrelated pull request, and main,
for a reason none of them introduced; Dependabot alerts already tell the owner. So:

- the audit passes: pass;
- the audit fails and the change modified one of the dependency files: fail (it added or kept a
  vulnerable version on purpose, or the audit could not run on new dependencies);
- the audit fails and the dependency files are unchanged since the base commit: a warning, not a
  failure.

Without a usable base commit (a new branch, a shallow checkout) the audit result stands as it is.

Usage: dependency_audit_gate.py --base SHA --paths uv.lock pyproject.toml -- uv run pip-audit ...
"""
from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys


def changed(base: str, paths: list[str]) -> bool | None:
    """Whether the paths differ between base and HEAD; None when base cannot be compared."""
    if not re.fullmatch(r"[0-9a-f]{40}", base) or set(base) == {"0"}:
        return None
    if subprocess.run(["git", "cat-file", "-e", f"{base}^{{commit}}"], capture_output=True).returncode != 0:
        return None
    result = subprocess.run(["git", "diff", "--quiet", base, "HEAD", "--", *paths], capture_output=True)
    if result.returncode not in (0, 1):
        return None
    return result.returncode == 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--base", default="", help="commit the change is compared with (empty: none)")
    parser.add_argument("--paths", nargs="+", required=True, help="files that define the audited dependencies")
    parser.add_argument("command", nargs=argparse.REMAINDER, help="the audit command, after --")
    args = parser.parse_args(argv)
    command = args.command[1:] if args.command[:1] == ["--"] else args.command
    if not command:
        parser.error("give the audit command after --")
    code = subprocess.run(command).returncode
    if code == 0:
        return 0
    modified = changed(args.base, args.paths)
    if modified is False:
        message = (f"The audit reported known vulnerabilities (or could not run) for dependencies this change did "
                   f"not modify ({', '.join(args.paths)}). Not failing unrelated changes; see Dependabot alerts.")
        prefix = "::warning title=Dependency audit::" if os.environ.get("GITHUB_ACTIONS") == "true" else "warning: "
        print(prefix + message, flush=True)
        return 0
    return code


if __name__ == "__main__":
    sys.exit(main())
