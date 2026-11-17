"""Shared SQLite connection policy for production and local application databases."""

from __future__ import annotations

import logging
import sqlite3
from pathlib import Path

LOGGER = logging.getLogger(__name__)
SQLITE_TIMEOUT_SECONDS = 30.0
SQLITE_CACHE_SIZE_KIB = 65_536


def connect_sqlite(
    database: str | Path,
    *,
    timeout: float = SQLITE_TIMEOUT_SECONDS,
) -> sqlite3.Connection:
    """Open a writable SQLite connection with WAL and incremental-space reclamation.

    Existing databases are migrated once: changing auto_vacuum requires VACUUM
    to rewrite the database header. VACUUM preserves SQL data and schema.
    """
    path = Path(database).expanduser()
    path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(
        path,
        timeout=max(SQLITE_TIMEOUT_SECONDS, float(timeout)),
    )
    try:
        connection.execute("PRAGMA busy_timeout = 30000")
        connection.execute("PRAGMA journal_mode = WAL")
        connection.execute("PRAGMA synchronous = NORMAL")
        connection.execute(f"PRAGMA cache_size = -{SQLITE_CACHE_SIZE_KIB}")

        auto_vacuum = connection.execute("PRAGMA auto_vacuum").fetchone()[0]
        if auto_vacuum != 2:
            LOGGER.warning(
                "Migrating SQLite database %s to auto_vacuum=INCREMENTAL; "
                "a one-time VACUUM will rebuild the database.",
                path,
            )
            connection.execute("PRAGMA auto_vacuum = INCREMENTAL")
            connection.commit()
            connection.execute("VACUUM")
            LOGGER.info("SQLite auto_vacuum migration completed for %s", path)
        return connection
    except Exception:
        connection.close()
        raise


def reclaim_incremental_space(connection: sqlite3.Connection) -> None:
    """Reclaim free pages after retention deletes without a full database rebuild."""
    connection.execute("PRAGMA incremental_vacuum(5000)")
    connection.execute("PRAGMA wal_checkpoint(TRUNCATE)")
