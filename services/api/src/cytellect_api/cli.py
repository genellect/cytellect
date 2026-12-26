import argparse
import json
import os
import sys
from pathlib import Path
from typing import Any

from .config import Settings, configure_private_tmp
from .db import Store


def main():
    try:
        if os.environ.get("CYTELLECT_RUNTIME") == "cloud":
            from .cloud.start import prepare

            prepare()
        return run()
    except ValueError as error:
        # The name of a setting that the Web service needs (cloud/start.py, config.check_cloud_settings), and never its value.
        if not str(error).startswith(("cloud_setting_", "cloud_secrets_")):
            raise
        print(error, file=sys.stderr)
        return 2


def run():
    if len(sys.argv) > 1 and sys.argv[1] == "local":
        from .local import main as local_main

        return local_main(sys.argv[2:])
    if len(sys.argv) > 1 and sys.argv[1] == "cloud":
        from .cloud.cli import main as cloud_main

        return cloud_main(sys.argv[2:])
    parser = argparse.ArgumentParser(prog="cytellect")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("local", help="Start the private loopback UI and supervised worker")
    sub.add_parser("cloud", help="Commands of the Web service")
    invite = sub.add_parser("invite")
    invite.add_argument("--hours", type=int, default=24)
    sub.add_parser("cleanup")
    schema = sub.add_parser("openapi")
    schema.add_argument("--output", type=Path, required=True)
    schema.add_argument("--recipe-defaults", type=Path)
    serve = sub.add_parser("serve")
    serve.add_argument("--port", type=int, default=8000)
    serve.add_argument("--host", default="127.0.0.1")
    sub.add_parser("migrate")
    args = parser.parse_args()
    settings = Settings.from_env()
    configure_private_tmp(settings)
    if args.command == "invite":
        if not 1 <= args.hours <= 168:
            parser.error("hours must be 1..168")
        # The operator receives this once. Never send stdout to central logs.
        print(Store.open(settings).invite(args.hours * 3600))
    elif args.command == "migrate":
        if settings.database_url:
            parser.error("this database is prepared by `cytellect cloud migrate`")
        Store.open(settings)
    elif args.command == "cleanup":
        from cytellect_worker.main import cleanup

        cleanup(Store.open(settings))
    elif args.command == "openapi":
        from .app import create_app

        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(create_app(settings).openapi(), indent=2), encoding="utf-8")
        if args.recipe_defaults:
            from cytellect_analysis.contracts import Recipe

            args.recipe_defaults.parent.mkdir(parents=True, exist_ok=True)
            args.recipe_defaults.write_text(Recipe().model_dump_json(indent=2) + "\n", encoding="utf-8")
    else:
        import uvicorn

        options: dict[str, Any] = {}
        if settings.runtime == "cloud":
            # Cloud Run ends a container 10 seconds after it asked it to stop. After 8 the server drops the asynchronous requests
            # that are still open. A synchronous one runs in a thread: it goes on until it is done or the container is ended.
            options = {"log_config": None, "server_header": False, "timeout_graceful_shutdown": 8}
        uvicorn.run(
            "cytellect_api.app:create_app", factory=True, host=args.host, port=args.port, access_log=False, **options
        )


if __name__ == "__main__":
    sys.exit(main())
