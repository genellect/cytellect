"""Time a workspace run as the researcher waits for it (#317 W0, requirement SP-09).

The registered public ActD scene of the demo (Zenodo 6643470, CC BY 4.0: 18 fields of 640 x 640, Hoechst, NPM1 and
5-EU, two groups x three runs) is registered in a new workspace, its nuclei, NPM1-defined nucleoli and nucleoplasm
are run on every field as 「適用して実行」 does (a preview run), and the run is followed as the screen follows it.
The API runs in this process; the jobs run in a real worker process (`cytellect-worker`) on the same private data
directory, with the configured concurrency, as an installation runs them.

Reported: the wait until the first field has all three regions, the whole run, the longest time in which no step
finished (the screen showed nothing new), and per region the median job time. Times and job kinds only; no image
content, path or value is printed. The images are fetched once into --cache (outside the checkout).

Usage:
    uv run python scripts/benchmark_run.py [--concurrency auto|N] [--fields 18] [--json OUT]
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
import uuid
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "services/showcase/datasets/zenodo-6643470-nucleolar.json"


def outside_checkout(path: Path) -> Path:
    resolved = path.expanduser().resolve()
    if resolved.is_relative_to(ROOT):
        raise SystemExit(f"{path} must be outside the checkout")
    return resolved


def summarise(run: dict, started: float, polled: list[tuple[float, int]], seen: dict[int, float]) -> dict:
    # A worker that does not record step times (before #317) is timed by when each step was first seen done.
    steps = [{**step, "finished": step.get("finished") or seen.get(index)} for index, step in enumerate(run["steps"])]
    finished = sorted(step["finished"] for step in steps if step.get("finished"))
    by_field: dict[str, list[float]] = {}
    for step in steps:
        by_field.setdefault(step["field_id"], []).append(step.get("finished") or float("inf"))
    complete = sorted(max(values) for values in by_field.values())
    gaps = [b - a for a, b in zip([started, *finished], finished, strict=False)]
    durations: dict[str, list[float]] = {}
    for step in steps:
        if step.get("started") and step.get("finished"):
            durations.setdefault(step["target"], []).append(step["finished"] - step["started"])
    return {
        "state": run["state"],
        "fields": len(by_field),
        "steps": len(steps),
        "first_field_seconds": round(complete[0] - started, 1),
        "run_seconds": round(finished[-1] - started, 1) if finished else None,
        "longest_without_a_finished_step_seconds": round(max(gaps), 1) if gaps else None,
        "median_job_seconds": {target: round(statistics.median(values), 2) for target, values in durations.items()},
        "screen_polls": len(polled),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--cache", type=Path, default=Path.home() / "cytellect-public-inputs" / "zenodo-6643470")
    parser.add_argument("--fields", type=int, default=18)
    parser.add_argument("--concurrency", default="auto", help="CYTELLECT_WORKER_CONCURRENCY for the worker")
    parser.add_argument("--json", type=Path, help="Also write the summary as JSON")
    parser.add_argument("--keep", action="store_true", help="Keep the temporary data directory")
    parser.add_argument("--steps", action="store_true", help="Also print each step's start and end, in seconds")
    args = parser.parse_args()
    fiji = os.environ.get("CYTELLECT_FIJI_EXECUTABLE")
    if not fiji:
        raise SystemExit("Set CYTELLECT_FIJI_EXECUTABLE (python3 scripts/dev.py doctor)")
    sys.path.insert(0, str(ROOT / "services/showcase/src"))
    from cytellect_showcase.build import Workspace, experiment_design, import_fields, open_api, prepare

    cache = outside_checkout(args.cache)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
    prepared = prepare(manifest, cache, cache / "prepared")[: args.fields]
    data = Path(tempfile.mkdtemp(prefix="cytellect-benchmark-"))
    worker = None
    try:
        api = open_api(data, "http://localhost:3000", fiji)
        env = {**os.environ, "CYTELLECT_DATA_DIR": str(data), "CYTELLECT_FIJI_EXECUTABLE": fiji,
               "CYTELLECT_SECURE_COOKIES": "false", "CYTELLECT_APP_ORIGIN": "http://localhost:3000",
               "CYTELLECT_RETENTION_SECONDS": str(api.settings.retention_seconds),
               "CYTELLECT_WORKER_CONCURRENCY": args.concurrency}
        worker = subprocess.Popen([sys.executable, "-m", "cytellect_worker.main"], env=env,
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        launched = time.monotonic()
        created = api.post("/v1/workspaces", {"title": "benchmark"})
        space = Workspace(api, created["id"])
        api.get(f"/v1/workspaces/{space.wid}/selection")
        import_fields(space, manifest, prepared)
        assignments = api.put(f"/v1/workspaces/{space.wid}/channel-assignments", {"version": 0, "assignments": [
            {"channel_id": channel["channel_id"], "stain": channel.get("stain"), "role": channel["role"]}
            for channel in manifest["channels"]]})
        space.assignments_version = assignments["version"]
        space.experiment = experiment_design(manifest, space.fields)
        space.settings = {**space.settings, "nucleolarDefinition": {
            **space.settings["nucleolarDefinition"], "source": "marker", "marker": "npm1", "algorithm": None}}
        space.persist("nucleoplasm")
        body = {"request_id": str(uuid.uuid4()), "spec_version": space.spec["version"], "target": "nucleoplasm",
                "field_ids": [item["id"] for item in space.fields], "purpose": "preview"}
        # An installation's worker has long imported its code when a run starts; this one only just started.
        time.sleep(max(0.0, 10 - (time.monotonic() - launched)))
        started = time.time()
        run = api.post(f"/v1/workspaces/{space.wid}/runs", body)
        polled: list[tuple[float, int]] = []
        seen: dict[int, float] = {}
        while run["state"] in ("queued", "running"):
            if worker.poll() is not None:
                raise SystemExit("the worker stopped")
            time.sleep(0.25)
            run = api.get(f"/v1/workspaces/{space.wid}/runs/{run['id']}")
            now = time.time()
            for index, step in enumerate(run["steps"]):
                if step["state"] in ("succeeded", "reused"):
                    seen.setdefault(index, now)
            polled.append((now, len(seen)))
        summary = {"commit": subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=ROOT, capture_output=True,
                                            text=True).stdout.strip(),
                   "concurrency": args.concurrency, "cpu_count": os.cpu_count(), **summarise(run, started, polled, seen)}
        if args.steps:
            fields = list(dict.fromkeys(step["field_id"] for step in run["steps"]))
            summary["timeline"] = [
                [fields.index(step["field_id"]), step["target"],
                 round(step["started"] - started, 2) if step.get("started") else None,
                 round(step["finished"] - started, 2) if step.get("finished") else None]
                for step in sorted(run["steps"], key=lambda value: value.get("started") or float("inf"))]
        print(json.dumps(summary, indent=2))
        if args.json:
            args.json.write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
        if run["state"] != "succeeded":
            raise SystemExit(f"run {run['state']}")
    finally:
        if worker is not None:
            worker.terminate()
            try:
                worker.wait(timeout=30)
            except subprocess.TimeoutExpired:
                worker.kill()
        if not args.keep:
            shutil.rmtree(data, ignore_errors=True)


if __name__ == "__main__":
    main()
