"""Test helper: a database as an earlier version of the application left it."""

import contextlib
import sqlite3

from alembic import command
from cytellect_api.db import migrations
from sqlalchemy import create_engine


def older_database(folder, version, rows_of=None):
    """Create `folder`/cytellect.sqlite with the schema of the version whose newest migration is `version`, and with the
    rows that the current database in `rows_of` holds for its tables and columns."""
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / "cytellect.sqlite"
    engine = create_engine("sqlite:///" + path.as_posix())
    config = migrations()
    with engine.begin() as conn:
        config.attributes["connection"] = conn
        command.upgrade(config, version)
    engine.dispose()
    if rows_of is not None:
        with contextlib.closing(sqlite3.connect(path)) as older:
            older.execute("ATTACH DATABASE ? AS current", (str(rows_of / "cytellect.sqlite"),))
            tables = [name for (name,) in older.execute("SELECT name FROM main.sqlite_master WHERE type = 'table'")
                      if name != "alembic_version"]
            for table in tables:
                columns = ", ".join(f'"{column[1]}"' for column in older.execute(f'PRAGMA main.table_info("{table}")'))
                older.execute(f'INSERT INTO main."{table}" ({columns}) SELECT {columns} FROM current."{table}"')
            older.commit()
    return path
