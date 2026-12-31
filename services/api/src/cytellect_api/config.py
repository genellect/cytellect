import json
import math
import os
import re
import tempfile
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlsplit

from cytellect_analysis.discussion_contracts import DISCUSSION_PROMPT_VERSION
from cytellect_analysis.proposal_contracts import PROPOSAL_PROMPT_VERSION


def checkout_root(module_file: str | Path | None = None) -> Path | None:
    """The source checkout that private data must stay outside, if any.

    In a checkout this module lives at ``services/api/src/cytellect_api``, four
    levels below the repository. An installed wheel only resolves to the
    filesystem root when site-packages is itself four levels deep (Pyodide's
    ``/lib/python3.x/site-packages``); every path would then count as inside the
    repository. A filesystem root is still treated as a checkout when it holds
    the project file, so a repository copied to ``/`` keeps its protection.
    """
    candidate = Path(module_file if module_file is not None else __file__).resolve().parents[4]
    if candidate == Path(candidate.anchor) and not (candidate / "pyproject.toml").is_file():
        return None
    return candidate


def _inside_checkout(path: Path) -> bool:
    checkout = checkout_root()
    return checkout is not None and (path == checkout or path.is_relative_to(checkout))


def is_service_key(value: str) -> bool:
    """The key with which the Web service asks the relay: 32 random bytes at least, in base64url. All laboratories share it, and the
    relay keeps its hash as a plain setting, which says nothing of a key that is random and of this length."""
    return re.fullmatch(r"[A-Za-z0-9_-]{43,200}", value) is not None


def _proposal_token_from_env(runtime: str) -> str:
    """An optional Docker-mounted device credential; never a provider API key. In the Web service its own key (``is_service_key``)."""
    token = _read_proposal_token()
    if runtime == "cloud" and token and not is_service_key(token):
        raise ValueError("cloud_setting_invalid: CYTELLECT_PROPOSAL_TOKEN")
    return token


def _read_proposal_token() -> str:
    direct = os.environ.get("CYTELLECT_PROPOSAL_TOKEN", "")
    secret_file = os.environ.get("CYTELLECT_PROPOSAL_TOKEN_FILE", "")
    if not secret_file:
        return direct
    if direct:
        raise ValueError("proposal_token_sources_conflict")
    try:
        path = Path(secret_file).expanduser().resolve()
        if _inside_checkout(path) or not path.is_file():
            raise ValueError("invalid_source")
        with path.open("rb") as source:
            raw = source.read(257)
        token = raw.decode("ascii").strip()
        if len(raw) > 256 or re.fullmatch(r"[A-Za-z0-9_-]{20,200}", token) is None:
            raise ValueError("invalid_token")
        return token
    except (OSError, UnicodeError, ValueError):
        raise ValueError("proposal_token_file_invalid") from None


def _cgroup_memory_limit() -> int | None:
    """The container's memory limit, which /proc/meminfo does not show (Docker's mem_limit)."""
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            value = Path(path).read_text(encoding="ascii").strip()
        except OSError:
            continue
        if value.isdigit() and int(value) < 1 << 60:
            return int(value)
    return None


def automatic_worker_concurrency(memory_mb: int) -> int:
    """Jobs at once on a researcher's own PC: one core is left for the screen and the API, 2 GiB of memory for the
    system, and each job may use its whole memory limit (`memory_mb`, the Fiji JVM included). Between 1 and 4."""
    import psutil

    total = psutil.virtual_memory().total
    limit = _cgroup_memory_limit()
    if limit is not None:
        total = min(total, limit)
    by_memory = (total - 2 * 1024**3) // (memory_mb * 1024**2)
    by_cores = (os.cpu_count() or 1) - 1
    return max(1, min(4, by_memory, by_cores))


def worker_concurrency(value: str, memory_mb: int) -> int:
    if value.strip().lower() == "auto":
        return automatic_worker_concurrency(memory_mb)
    count = int(value)
    if not 1 <= count <= 16:
        raise ValueError("worker_concurrency_invalid")
    return count


def is_origin(value: str) -> bool:
    """The address of a site as a browser writes it in Origin: in small letters, and without the port 443, which https has anyway."""
    found = re.fullmatch(r"https://(?:[a-z0-9-]+\.)*[a-z0-9-]+(?::([1-9][0-9]{0,4}))?", value)
    return found is not None and (found[1] is None or (found[1] != "443" and int(found[1]) <= 65535))


def is_cloud_database(address: str, environment: str) -> bool:
    """An address of PostgreSQL by which no connection goes without encryption (`sslmode`). In production the server proves its
    name as well, to the certificate authorities of the image."""
    from sqlalchemy.engine import make_url
    from sqlalchemy.exc import ArgumentError

    try:
        url = make_url(address)
    except (ArgumentError, ValueError):
        return False
    mode, authorities = url.query.get("sslmode"), url.query.get("sslrootcert")
    if environment == "production" and (mode, authorities) != ("verify-full", "/etc/ssl/certs/ca-certificates.crt"):
        return False
    return url.drivername == "postgresql+psycopg" and mode in ("require", "verify-ca", "verify-full")


def is_ticket_key(value: str) -> bool:
    from .cloud.tickets import key_of

    try:
        key_of(value)
    except ValueError:
        return False
    return True


def is_key_set(value: str) -> bool:
    """The public keys that the relay's statements of who asks are checked with."""
    from .cloud.identity import load_keys

    try:
        load_keys(value)
    except ValueError:
        return False
    return True


def budget_of(value: str, environment: str) -> float:
    """How many US dollars the containers of this environment may cost in a month, from `{"production": …}`. ValueError where it
    does not say so for this one."""
    given = json.loads(value)
    amount = given.get(environment) if isinstance(given, dict) else None
    if isinstance(amount, bool) or not isinstance(amount, int | float) or not 0 <= amount < math.inf:
        raise ValueError("budget_invalid")
    return float(amount)


def is_budget(value: str, environment: str) -> bool:
    try:
        budget_of(value, environment)
    except ValueError:
        return False
    return True


# What the Web service (CYTELLECT_RUNTIME=cloud) does not start without, and whether a value fits the environment it runs in.
# The change that first uses a setting adds its line (docs/drafts/cloud-migration/contracts.md §2).
CLOUD_REQUIRED: dict[str, Callable[[str, str], bool]] = {
    "CYTELLECT_ENVIRONMENT": lambda value, _: value in ("staging", "production"),
    "CYTELLECT_APP_ORIGIN": lambda value, _: is_origin(value.rstrip("/")),
    "CYTELLECT_DATABASE_URL": is_cloud_database,
    "CYTELLECT_DATA_DIR": lambda value, _: not _inside_checkout(Path(value).resolve()),
    # The object storage. The name of the bucket becomes a part of the host's, where a certificate knows no further dot.
    "CYTELLECT_OBJECT_ENDPOINT": lambda value, _: is_origin(value),
    "CYTELLECT_OBJECT_BUCKET": lambda value, _: re.fullmatch(r"[a-z0-9][a-z0-9-]{1,61}[a-z0-9]", value) is not None,
    "CYTELLECT_OBJECT_ACCESS_KEY_ID": lambda value, _: re.fullmatch(r"[!-~]+", value) is not None,
    "CYTELLECT_OBJECT_SECRET_ACCESS_KEY": lambda value, _: re.fullmatch(r"[!-~]+", value) is not None,
    # In production an analysis stays until someone deletes it, in staging until 30 days after its last use (contracts.md §1.1).
    "CYTELLECT_WORKSPACE_RETENTION_MODE": lambda value, environment: value == ("manual" if environment == "production" else "ttl"),
    "CYTELLECT_CODE_REVISION": lambda value, _: re.fullmatch(r"[0-9a-f]{40}", value) is not None,
    "CYTELLECT_IDENTITY_KEYS": lambda value, _: is_key_set(value),
    "CYTELLECT_TICKET_KEY": lambda value, _: is_ticket_key(value),
    "CYTELLECT_BUDGET_USD": is_budget,
    # The service accounts that may call the maintenance (cloud/maintenance.py).
    "CYTELLECT_MAINTENANCE_CALLERS": lambda value, _: all(re.fullmatch(r"[a-z0-9._-]+@[a-z0-9.-]+", one) for one in value.split(",")),
}
# The same of the settings that have a value (Settings) where nobody gives one: a misspelt one would leave every job waiting. Without a
# service key the AI is off.
CLOUD_OPTIONAL: dict[str, Callable[[str, str], bool]] = {
    "CYTELLECT_DISPATCH_MODE": lambda value, _: value in ("push", "pull", "off"),
    "CYTELLECT_CPU_CONTAINERS": lambda value, _: re.fullmatch(r"[1-9][0-9]{0,2}", value) is not None,
    "CYTELLECT_GPU_CONTAINERS": lambda value, _: re.fullmatch(r"0|[1-9][0-9]{0,2}", value) is not None,
    "CYTELLECT_PROPOSAL_TOKEN": lambda value, _: is_service_key(value),
}


def require_settings(required: dict[str, Callable[[str, str], bool]]) -> None:
    """Refuses to go on without one of these settings, or with one that does not fit. The error names the setting and not its
    value, which can be an address or a key."""
    environment = os.environ.get("CYTELLECT_ENVIRONMENT", "")
    for name, fits in required.items():
        value = os.environ.get(name, "")
        if not value:
            raise ValueError(f"cloud_setting_missing: {name}")
        if not fits(value, environment):
            raise ValueError(f"cloud_setting_invalid: {name}")


def check_cloud_settings() -> None:
    """Requires all that the Web service needs, in the environment that it runs in."""
    required = CLOUD_REQUIRED | {name: fits for name, fits in CLOUD_OPTIONAL.items() if os.environ.get(name)}
    if os.environ.get("CYTELLECT_ENVIRONMENT") == "staging":
        required = {**required, "CYTELLECT_RETENTION_SECONDS": lambda value, _: value == str(30 * 86400)}
    require_settings(required)
    if os.environ.get("CYTELLECT_DESKTOP_OWNER", "").lower() == "true":  # Of the version that runs on one computer.
        raise ValueError("cloud_setting_invalid: CYTELLECT_DESKTOP_OWNER")


def runtime_from_env() -> str:
    """`cloud`, with all that the Web service needs, or `local`. The API and `cytellect cloud …` both ask here. Only the Web
    service names an environment: where the runtime beside it is missing or misspelt, nothing starts."""
    runtime = os.environ.get("CYTELLECT_RUNTIME", "")
    if runtime == "cloud":
        check_cloud_settings()
    elif runtime not in ("", "local") or os.environ.get("CYTELLECT_ENVIRONMENT"):
        raise ValueError(f"cloud_setting_{'invalid' if runtime else 'missing'}: CYTELLECT_RUNTIME")
    return runtime or "local"


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    app_origin: str = "http://localhost:3000"
    secure_cookies: bool = True
    fiji_executable: str = ""
    retention_seconds: int = 86400
    job_timeout_seconds: int = 3600  # in which no step of a job was finished: how long it takes in all is not limited
    # The most one workspace takes, in bytes of uploaded files. None: as much as the disk holds (capacity.py).
    max_upload_bytes: int | None = None
    worker_memory_mb: int = 4096
    # Jobs the worker runs at once (#317 A1, requirement T05 as revised 2026-12-18). A hosted server keeps 1 until its
    # own acceptance; a researcher's own installation sets "auto" (automatic_worker_concurrency).
    worker_concurrency: int = 1
    # How new runs choose the size of the nuclear detection copy; None is the present way (run_recipes.py).
    nuclear_scale: str | None = None
    proposal_url: str = ""
    proposal_token: str = field(default="", repr=False)
    # The laboratory that a request to the service is for. Never configured: each request of the Web service sets it from the
    # owner of the analysis (proposals.effective_settings).
    proposal_lab: str | None = None
    proposal_timeout_seconds: int = 300
    # Part of the key of a saved answer, unchanged since the first release so that saved answers are still found. It does
    # not choose or check the model: the service does, and names it in each response.
    proposal_model: str = "gpt-6.1-sol"
    proposal_prompt_version: str = PROPOSAL_PROMPT_VERSION
    # Result discussions use the same service, credential and models (requirements AC-07).
    discussion_prompt_version: str = DISCUSSION_PROMPT_VERSION
    desktop_owner: bool = False
    workspace_retention_mode: str = "ttl"
    # The address of a PostgreSQL database, with its password; without one the Store uses SQLite in data_dir.
    database_url: str = field(default="", repr=False)
    # The object storage that keeps the files; without an address they are in data_dir (cloud/files.py). The address can hold the
    # number of the account.
    object_endpoint: str = field(default="", repr=False)
    object_bucket: str = field(default="", repr=False)
    object_region: str = "auto"
    object_access_key_id: str = field(default="", repr=False)
    object_secret_access_key: str = field(default="", repr=False)
    # How many bytes of files that were fetched from there stay in data_dir.
    file_cache_bytes: int = 256 * 1024**2
    # `cloud` in the Web service, `local` everywhere else (docs/drafts/cloud-migration/contracts.md §1).
    runtime: str = "local"
    # Of the Web service: `staging` or `production`. Few may ask (tests/test_cloud_app.py): both answer alike.
    environment: str = ""
    # The Git commit of this code, 40 characters, where whoever built it has named it.
    code_revision: str = ""
    # Of the Web service: how its jobs reach the containers (cloud/dispatch.py), `push` (handed over one by one), `pull` (the
    # containers fetch them) or `off`; how many containers run at once; and the key that signs their tickets (cloud/tickets.py).
    dispatch_mode: str = "push"
    cpu_containers: int = 9
    gpu_containers: int = 4
    # US dollars that they may cost in a month; None on a PC, where nothing starts any (cloud/ledger.py).
    budget_usd: float | None = None
    maintenance_callers: tuple[str, ...] = field(default=(), repr=False)
    ticket_key: str = field(default="", repr=False)
    # Of the Web service: the public keys, as a JSON Web Key Set, that say whether a statement of who asks is the relay's.
    identity_keys: str = ""

    def __post_init__(self):
        if self.runtime not in {"local", "cloud"}:
            raise ValueError("cloud_setting_invalid: CYTELLECT_RUNTIME")
        if self.workspace_retention_mode not in {"ttl", "manual"}:
            raise ValueError("workspace_retention_mode_invalid")
        # Manual retention is for a researcher's own PC (Windows launcher or Docker
        # Desktop on loopback). A laboratory's own server keeps continuous TTL deletion;
        # in the Web service the environment decides (CLOUD_REQUIRED).
        if (self.runtime == "local" and self.workspace_retention_mode == "manual"
                and urlsplit(self.app_origin).hostname not in {"127.0.0.1", "localhost", "::1"}):
            raise ValueError("workspace_retention_manual_requires_loopback")
        if self.nuclear_scale not in {None, "nuclear-size/1.1.0", "nuclear-size/1.2.0", "nuclear-size/1.3.0"}:
            raise ValueError("nuclear_scale_protocol_invalid")

    @property
    def retention_policy(self):
        return {"retention_mode": self.workspace_retention_mode,
                "retention_hours": None if self.workspace_retention_mode == "manual"
                else self.retention_seconds / 3600}

    @property
    def cookie_name(self):
        return "__Host-cytellect" if self.secure_cookies else "cytellect_dev"

    @classmethod
    def from_env(cls):
        runtime = runtime_from_env()
        configured = os.environ.get("CYTELLECT_DATA_DIR")
        if not configured:
            raise ValueError("CYTELLECT_DATA_DIR must explicitly name a private runtime volume")
        root = Path(configured).resolve()
        if _inside_checkout(root):
            raise ValueError("Research data must be outside the repository")
        return cls(
            root,
            os.environ.get("CYTELLECT_APP_ORIGIN", "http://localhost:3000").rstrip("/"),
            os.environ.get("CYTELLECT_SECURE_COOKIES", "true").lower() == "true",
            os.environ.get("CYTELLECT_FIJI_EXECUTABLE", ""),
            retention_seconds=int(os.environ.get("CYTELLECT_RETENTION_SECONDS", "86400")),
            workspace_retention_mode=os.environ.get("CYTELLECT_WORKSPACE_RETENTION_MODE", "ttl"),
            job_timeout_seconds=int(os.environ.get("CYTELLECT_JOB_TIMEOUT_SECONDS", "3600")),
            max_upload_bytes=int(limit) if (limit := os.environ.get("CYTELLECT_MAX_UPLOAD_BYTES")) else None,
            worker_memory_mb=int(os.environ.get("CYTELLECT_WORKER_MEMORY_MB", "4096")),
            worker_concurrency=worker_concurrency(os.environ.get("CYTELLECT_WORKER_CONCURRENCY", "1"),
                                                  int(os.environ.get("CYTELLECT_WORKER_MEMORY_MB", "4096"))),
            nuclear_scale=os.environ.get("CYTELLECT_NUCLEAR_SCALE") or None,
            proposal_url=os.environ.get("CYTELLECT_PROPOSAL_URL", ""),
            proposal_token=_proposal_token_from_env(runtime),
            proposal_timeout_seconds=int(os.environ.get("CYTELLECT_PROPOSAL_TIMEOUT_SECONDS", "300")),
            proposal_prompt_version=os.environ.get("CYTELLECT_PROPOSAL_PROMPT_VERSION", PROPOSAL_PROMPT_VERSION),
            discussion_prompt_version=os.environ.get("CYTELLECT_DISCUSSION_PROMPT_VERSION", DISCUSSION_PROMPT_VERSION),
            desktop_owner=os.environ.get("CYTELLECT_DESKTOP_OWNER", "false").lower() == "true",
            database_url=os.environ.get("CYTELLECT_DATABASE_URL", ""),
            object_endpoint=os.environ.get("CYTELLECT_OBJECT_ENDPOINT", ""),
            object_bucket=os.environ.get("CYTELLECT_OBJECT_BUCKET", ""),
            object_region=os.environ.get("CYTELLECT_OBJECT_REGION", "auto"),
            object_access_key_id=os.environ.get("CYTELLECT_OBJECT_ACCESS_KEY_ID", ""),
            object_secret_access_key=os.environ.get("CYTELLECT_OBJECT_SECRET_ACCESS_KEY", ""),
            file_cache_bytes=int(os.environ.get("CYTELLECT_FILE_CACHE_BYTES", str(256 * 1024**2))),
            runtime=runtime,
            environment=os.environ.get("CYTELLECT_ENVIRONMENT", ""),
            code_revision=os.environ.get("CYTELLECT_CODE_REVISION", ""),
            dispatch_mode=os.environ.get("CYTELLECT_DISPATCH_MODE") or "push",
            cpu_containers=int(os.environ.get("CYTELLECT_CPU_CONTAINERS") or 9),
            gpu_containers=int(os.environ.get("CYTELLECT_GPU_CONTAINERS") or 4),
            ticket_key=os.environ.get("CYTELLECT_TICKET_KEY", ""),
            budget_usd=budget_of(os.environ["CYTELLECT_BUDGET_USD"], os.environ["CYTELLECT_ENVIRONMENT"]) if runtime == "cloud" else None,
            maintenance_callers=tuple(os.environ.get("CYTELLECT_MAINTENANCE_CALLERS", "").split(",")) if runtime == "cloud" else (),
            identity_keys=os.environ.get("CYTELLECT_IDENTITY_KEYS", ""),
        )


def configure_private_tmp(settings: Settings) -> Path:
    """Multipart and library scratch stays in the private runtime volume."""
    root = settings.data_dir.resolve()
    if _inside_checkout(root):
        raise ValueError("Research data must be outside the repository")
    temporary = root / "tmp"
    if temporary.is_symlink() or temporary.resolve().parent != root:
        raise ValueError("Private temporary directory cannot redirect outside runtime")
    temporary.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != "nt":
        temporary.chmod(0o700)
    matplotlib_cache = temporary / "matplotlib"
    if matplotlib_cache.is_symlink() or matplotlib_cache.resolve().parent != temporary:
        raise ValueError("Private font cache cannot redirect outside runtime")
    matplotlib_cache.mkdir(exist_ok=True, mode=0o700)
    if os.name != "nt":
        matplotlib_cache.chmod(0o700)
    os.environ["MPLCONFIGDIR"] = str(matplotlib_cache)
    for variable in ("TMPDIR", "TEMP", "TMP"):
        os.environ[variable] = str(temporary)
    # tempfile caches its selected directory; assigning explicitly also protects
    # imports that queried it before application startup.
    tempfile.tempdir = str(temporary)
    return temporary
