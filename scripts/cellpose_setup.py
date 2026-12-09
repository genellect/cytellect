"""Provision a fixed, isolated Cellpose runtime and reusable model cache.

Run only at install/build time. Inference has no package/model downloads.
The runtime and model cache must remain outside the application checkout.
"""
from __future__ import annotations

import argparse
import hashlib
import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path


def digest(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


# Rate limits, gateway errors and dropped connections are retried with backoff;
# any other HTTP status stops provisioning.
TRANSIENT_HTTP = frozenset({408, 425, 429, 500, 502, 503, 504})
NCL_DOWNLOAD_PREFIX = "https://huggingface.co/Genellect/Cytellect/resolve/"


def transfer(url: str, partial: Path, attempt: int, *, token: str | None = None) -> bool:
    """Write one response to partial, resuming it; False after a transient failure."""
    offset = partial.stat().st_size if partial.exists() else 0
    request = urllib.request.Request(url, headers={"Range": f"bytes={offset}-"} if offset else {})
    if token is not None:
        if not url.startswith(NCL_DOWNLOAD_PREFIX):
            raise RuntimeError("cellpose_ncl_download_url_invalid")
        # The Hub redirects to signed storage URLs. Keep the token on the Hub request only.
        request.add_unredirected_header("Authorization", f"Bearer {token}")
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            append = offset > 0 and response.status == 206
            with partial.open("ab" if append else "wb") as stream:
                shutil.copyfileobj(response, stream, 1024 * 1024)
        return True
    except urllib.error.HTTPError as error:
        if token is not None and error.code in (401, 403, 404):
            raise RuntimeError("cellpose_ncl_download_access_denied") from None
        if error.code not in TRANSIENT_HTTP:
            raise
        wait = error.headers.get("Retry-After", "")
    except (urllib.error.URLError, http.client.HTTPException, ConnectionError, TimeoutError):
        wait = ""
    time.sleep(min(int(wait), 120) if wait.isdigit() else min(5 * 2 ** attempt, 60))
    return False


def provision_model(model_cache: Path, artifact: dict, *, restricted: bool = False, token: str = "") -> Path:
    model_cache.mkdir(parents=True, exist_ok=True)
    target = model_cache / artifact["id"]
    if target.exists():
        if target.stat().st_size != artifact["size"] or digest(target) != artifact["sha256"]:
            raise RuntimeError("cellpose_cached_model_integrity_failed")
        return target
    if restricted and (not token or not token.isascii() or any(c.isspace() or not c.isprintable() for c in token)):
        raise RuntimeError("cellpose_ncl_download_requires_CYTELLECT_HF_TOKEN")
    # Fixed URL supplied by the repository manifest, never by a submitted job.
    partial = model_cache / (artifact["id"] + ".partial")
    try:
        for attempt in range(6):
            if not transfer(artifact["url"], partial, attempt, token=token if restricted else None):
                continue
            if partial.stat().st_size == artifact["size"] and digest(partial) == artifact["sha256"]:
                os.replace(partial, target)
                return target
            if partial.stat().st_size >= artifact["size"]:
                partial.unlink()
        raise RuntimeError("cellpose_download_integrity_failed")
    finally:
        partial.unlink(missing_ok=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path)
    parser.add_argument("--model-cache", type=Path, required=True)
    parser.add_argument("--python", default=sys.executable, help="Python 3.12 interpreter, already installed")
    parser.add_argument("--uv", default="uv")
    parser.add_argument("--model-only", action="store_true")
    parser.add_argument("--model", choices=("cpsam_v2", "ncl-r1-step0375", "ncl-r1-step0750"), default="cpsam_v2")
    parser.add_argument("--all-models", action="store_true", help="Provision every registered checkpoint at build time")
    parser.add_argument("--runtime-only", action="store_true",
                        help="Docker build: provision fixed packages/model independently of the job adapter")
    parser.add_argument("--variant", choices=("cpu", "cuda"), default="cpu",
                        help="cuda: the remote GPU service image (Linux, with --runtime-only)")
    args = parser.parse_args()
    if args.runtime_only and os.name == "nt":
        parser.error("runtime-only is for Docker builds; Windows setup must verify the job adapter")
    if args.variant == "cuda" and not args.runtime_only:
        parser.error("The CUDA variant is only built into the remote GPU service image")
    repo = Path(__file__).resolve().parents[1]
    assets = repo / "engines" / "cellpose"
    destination, cache = args.destination.resolve(), args.model_cache.resolve()
    for target in (destination, cache):
        if target == repo or repo in target.parents:
            parser.error("Runtime/model binaries must be outside the checkout")
    cuda = args.variant == "cuda"
    manifest = "gpu.lock.json" if cuda else "provisioning.lock.json" if args.runtime_only else "runtime.lock.json"
    lock = json.loads((assets / manifest).read_text(encoding="utf-8"))
    expected_schema = ("cytellect-cellpose-provisioning/1" if args.runtime_only and not cuda
                       else "cytellect-cellpose-runtime/1")
    if lock.get("schema") != expected_schema:
        raise RuntimeError("cellpose_provisioning_manifest_invalid")
    requirements = assets / ("requirements-cuda.lock" if cuda else "requirements.lock")
    backend = "cu126" if cuda else "cpu"
    if cuda and (lock.get("requirements_file") != requirements.name or lock.get("torch_backend") != backend):
        raise RuntimeError("cellpose_provisioning_manifest_invalid")
    if not args.runtime_only and digest(assets / "runner.py") != lock["runner_sha256"]:
        raise RuntimeError("cellpose_adapter_integrity_failed")
    if digest(requirements) != lock["requirements_sha256"]:
        raise RuntimeError("cellpose_package_lock_integrity_failed")
    candidates = lock.get("ncl_candidates", {})
    profiles = {lock["model"]["id"]: lock["model"], **candidates}
    # Keep the token out of venv and package installation child processes.
    token = os.environ.pop("CYTELLECT_HF_TOKEN", "").strip()
    selected = list(profiles) if args.all_models else [args.model]
    for model_id in selected:
        if model_id not in profiles:
            raise RuntimeError("cellpose_model_identity_mismatch")
        provision_model(cache, profiles[model_id], restricted=model_id in candidates, token=token)
    artifact = profiles[args.model]
    model = cache / artifact["id"]
    if args.model_only:
        print("Pinned Cellpose model verified", flush=True)
        return
    query = subprocess.run([args.python, "-I", "-c", "import sys;print('%d.%d'%sys.version_info[:2])"],
                           capture_output=True, text=True, check=True)
    if query.stdout.strip() != "3.12":
        parser.error("Cellpose runtime requires the pinned Python 3.12 minor version")
    executable = destination / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    if not destination.exists():
        if os.name == "nt":
            # Preserve the official Python venv launchers, instead of generating
            # an unsigned uv redirector that application control may reject.
            subprocess.run([args.python, "-I", "-m", "venv", "--without-pip", str(destination)], check=True)
        else:
            subprocess.run([args.uv, "venv", str(destination), "--python", args.python], check=True)
    elif not executable.is_file():
        parser.error("Destination exists and is not an isolated Python runtime")
    subprocess.run([args.uv, "pip", "sync", str(requirements),
                    "--python", str(executable), "--require-hashes", "--torch-backend", backend], check=True)
    with tempfile.TemporaryDirectory(prefix="cytellect-cellpose-verify-", dir=destination.parent) as temporary:
        script = Path(temporary) / "verify.py"
        script.write_text("import importlib.metadata,json; print(json.dumps({name:importlib.metadata.version(name) "
                          f"for name in {list(lock['packages'])!r}" + "}))", encoding="utf-8")
        installed = subprocess.run([str(executable), "-I", str(script)], capture_output=True, text=True, check=True)
        if json.loads(installed.stdout) != lock["packages"]:
            raise RuntimeError("cellpose_runtime_version_mismatch")
    receipt = {"schema": lock["schema"], "python": lock["python"], "packages": lock["packages"],
               "model_sha256": artifact["sha256"], "model_size": model.stat().st_size,
               "models": {name: profiles[name]["sha256"] for name in selected},
               "requirements_sha256": lock["requirements_sha256"]}
    if not args.runtime_only:
        receipt["runner_sha256"] = lock["runner_sha256"]
    (destination / "cytellect-runtime.json").write_text(json.dumps(receipt, indent=2), encoding="utf-8")
    print("Pinned isolated Cellpose runtime and reusable model verified", flush=True)


if __name__ == "__main__":
    main()
