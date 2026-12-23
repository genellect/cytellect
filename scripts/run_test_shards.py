"""Run pytest as parallel shards on one machine and rebuild the receipt of one full run.

    uv run python scripts/run_test_shards.py tests -m "not fiji" [--shards N]
        [--junitxml FILE --scientific-collection FILE | --part I/N --shard-output DIR]

Every other argument goes to pytest unchanged. Each shard is the same command with
``--shard=I/N`` (whole test modules, tests/conftest.py) and its own temporary and data
directories. merge_test_shards.merge accepts the shards only when they cover the collection
exactly once, so scientific_review.py checks the merged receipt like a single run. N defaults to
the CPU count, at most 4; with 1, pytest runs once without sharding. A shard that receives no
test fails the run, as pytest does when nothing is selected: it is meant for the whole suite.

With ``--part I/N``, this machine runs its share of the shards of N machines that each pass the same
``--shards``, and writes each shard's stripped receipt to ``DIR/<shard>/`` for
``merge_test_shards.py merge`` once every part has ended (the python job in CI).
"""
from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

from merge_test_shards import merge, strip

MAX_SHARDS = 4


def default_shards() -> int:
    return max(1, min(MAX_SHARDS, os.cpu_count() or 1))


def shard_command(pytest_args: list[str], index: int, count: int, work: Path) -> list[str]:
    return [sys.executable, "-m", "pytest", *pytest_args, f"--shard={index}/{count}",
            f"--basetemp={work / 'tmp'}", f"--junitxml={work / 'junit.xml'}",
            f"--scientific-collection={work / 'collection.json'}"]


def warnings_summary(output: str) -> str:
    """pytest's warnings section, without the test progress around it."""
    lines = output.splitlines(keepends=True)
    start = next((i for i, line in enumerate(lines) if "warnings summary" in line and line.startswith("=")), None)
    if start is None:
        return ""
    end = next((i for i in range(start + 1, len(lines)) if lines[i].startswith(("=", "-- Docs:"))), len(lines))
    return "".join(lines[start:end])


def part(value: str) -> tuple[int, int]:
    index, _, count = value.partition("/")
    if not (index.isdecimal() and count.isdecimal() and int(index) < int(count)):
        raise argparse.ArgumentTypeError("must be INDEX/COUNT with 0 <= INDEX < COUNT")
    return int(index), int(count)


def run_shards(pytest_args: list[str], indices: range, count: int, scratch: Path) -> dict[int, int]:
    """Start these shards of COUNT at once; report each as it ends and print the output of the failed ones."""
    started, running = time.monotonic(), {}
    for index in indices:
        work = scratch / str(index)
        (work / "data").mkdir(parents=True)
        log = (work / "log.txt").open("wb")
        env = {**os.environ, "CYTELLECT_DATA_DIR": str(work / "data")}
        running[index] = (subprocess.Popen(shard_command(pytest_args, index, count, work), env=env,
                                           stdout=log, stderr=subprocess.STDOUT), log)
    codes = dict.fromkeys(indices, 0)
    try:
        while running:
            time.sleep(0.5)
            for index in [index for index, (process, _) in running.items() if process.poll() is not None]:
                process, log = running.pop(index)
                log.close()
                codes[index] = process.returncode
                output = (scratch / str(index) / "log.txt").read_text(encoding="utf-8", errors="replace")
                summary = output.strip().splitlines()[-1] if output.strip() else ""
                print(f"shard {index}/{count} exit {codes[index]} after {time.monotonic() - started:.0f} s: {summary}",
                      flush=True)
                # A failed shard prints everything; a passing one keeps its warnings in the log.
                print(output if codes[index] else warnings_summary(output), end="", flush=True)
                if codes[index] == 5:  # pytest: no tests collected
                    print(f"shard {index}/{count} received no test: select more modules or pass fewer --shards", flush=True)
    finally:  # an interrupt or error must not leave shards running in a scratch directory that is being removed
        for process, log in running.values():
            process.terminate()
        for process, log in running.values():
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
            log.close()
    return codes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--shards", type=int, default=default_shards(), metavar="N")
    parser.add_argument("--junitxml", type=Path)
    parser.add_argument("--scientific-collection", type=Path)
    parser.add_argument("--part", type=part, metavar="I/N")
    parser.add_argument("--shard-output", type=Path, metavar="DIR")
    args, pytest_args = parser.parse_known_args()
    if (args.junitxml is None) != (args.scientific_collection is None):
        parser.error("--junitxml and --scientific-collection go together")
    if (args.part is None) != (args.shard_output is None):
        parser.error("--part and --shard-output go together")
    if args.part and args.junitxml:
        parser.error("a part writes --shard-output; merge_test_shards.py merge writes the receipt of the full run")
    if args.shards < 1:
        parser.error("--shards must be at least 1")
    if args.shards == 1 and not args.part:
        receipts = [f"--junitxml={args.junitxml}", f"--scientific-collection={args.scientific_collection}"] if args.junitxml else []
        return subprocess.run([sys.executable, "-m", "pytest", *pytest_args, *receipts]).returncode
    scratch = Path(tempfile.mkdtemp(prefix="cytellect-shards-"))
    try:
        part_index, parts = args.part or (0, 1)
        indices = range(part_index * args.shards, (part_index + 1) * args.shards)
        codes = run_shards(pytest_args, indices, parts * args.shards, scratch)
        produced = [(scratch / str(index) / "junit.xml", scratch / str(index) / "collection.json") for index in indices]
        if args.shard_output:
            for index, (junit, collection) in zip(indices, produced):
                if not (junit.is_file() and collection.is_file()):
                    print(f"shard {index} ended without its receipt; the parts cannot be merged.", flush=True)
                    codes[index] = codes[index] or 1
                    continue
                data, receipt = strip(junit.read_bytes(), json.loads(collection.read_text(encoding="utf-8")))
                target = args.shard_output / str(index)
                target.mkdir(parents=True, exist_ok=True)
                (target / "junit.xml").write_bytes(data)
                (target / "collection.json").write_text(json.dumps(receipt, sort_keys=True, indent=2) + "\n", encoding="utf-8")
        elif args.junitxml and all(junit.is_file() and collection.is_file() for junit, collection in produced):
            junit, collection = merge([(junit.read_bytes(), json.loads(collection.read_text(encoding="utf-8")))
                                       for junit, collection in produced])
            for target, data in ((args.junitxml, junit), (args.scientific_collection, json.dumps(collection, indent=2).encode())):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
        elif args.junitxml:
            print("A shard ended without its receipt; no merged receipt was written.", flush=True)
            return max(1, *codes.values())
        return max(codes.values())
    finally:
        shutil.rmtree(scratch, ignore_errors=True)


if __name__ == "__main__":
    sys.exit(main())
