"""Shared SQLite connection policy for production and local application databases."""

from __future__ import annotations

import logging
import os
import sqlite3
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from typing import Any

fcntl: Any = None
try:
    import fcntl as _fcntl
except ImportError:  # pragma: no cover - exercised on non-POSIX platforms
    pass
else:
    fcntl = _fcntl

LOGGER = logging.getLogger(__name__)
SQLITE_TIMEOUT_SECONDS = 30.0
SQLITE_CACHE_SIZE_KIB = 65_536


def market_history_db_path(project_dir: str | Path) -> Path:
    """Resolve the shared market-history path, preserving the local default."""
    root = Path(project_dir).expanduser().resolve()
    configured_path = os.environ.get("MARKET_HISTORY_DB_PATH", "").strip()
    if not configured_path:
        return root / "market_history.db"

    database = Path(configured_path).expanduser()
    if not database.is_absolute():
        database = root / database
    return database.resolve()


@contextmanager
def _migration_lock(database: Path) -> Iterator[None]:
    """Serialize first-time database migrations across processes on POSIX."""
    lock_path = database.with_name(database.name + ".migrate.lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock_file:
        locked = False
        try:
            if fcntl is not None:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_EX)
                locked = True
            yield
        finally:
            if locked and fcntl is not None:
                fcntl.flock(lock_file.fileno(), fcntl.LOCK_UN)


def connect_sqlite(
    database: str | Path,
    *,
    timeout: float = SQLITE_TIMEOUT_SECONDS,
) -> sqlite3.Connection:
    """Open SQLite with WAL and run any auto-vacuum migration under a process lock.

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

        # Serialize database-header and journal-mode initialization as well as
        # migration. Otherwise two first-use connections can race while both
        # attempt to switch the same legacy database into WAL mode.
        with _migration_lock(path):
            if fcntl is None:
                LOGGER.warning(
                    "fcntl is unavailable; SQLite migration lock is not "
                    "inter-process on this platform: %s",
                    path,
                )
            connection.execute("PRAGMA journal_mode = WAL")
            connection.execute("PRAGMA synchronous = NORMAL")
            connection.execute(f"PRAGMA cache_size = -{SQLITE_CACHE_SIZE_KIB}")
            # Re-read auto_vacuum only after acquiring the process lock. A process
            # that waited for another migrator therefore observes its completed work.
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


def reclaim_incremental_space(
    connection: sqlite3.Connection,
    *,
    max_retries: int = 3,
    sleep: float = 0.1,
) -> bool:
    """Reclaim free pages and checkpoint WAL; return False if the checkpoint is incomplete."""
    try:
        connection.execute("PRAGMA incremental_vacuum(5000)")
    except sqlite3.OperationalError as exc:
        LOGGER.warning("SQLite incremental vacuum was skipped: %s", exc)
        return False

    attempts = max(1, int(max_retries))
    for attempt in range(1, attempts + 1):
        try:
            result = connection.execute("PRAGMA wal_checkpoint(TRUNCATE)").fetchone()
        except sqlite3.OperationalError as exc:
            LOGGER.warning("SQLite WAL checkpoint failed: %s", exc)
            return False

        if result is None:
            LOGGER.warning("SQLite WAL checkpoint returned no status row.")
            return False

        busy, log_frames, checkpointed = result
        if busy == 0 and (
            log_frames in (-1, 0) or log_frames == checkpointed
        ):
            return True

        LOGGER.warning(
            "SQLite WAL checkpoint incomplete (busy=%s, log_frames=%s, "
            "checkpointed=%s; attempt %s/%s).",
            busy,
            log_frames,
            checkpointed,
            attempt,
            attempts,
        )
        if attempt < attempts:
            time.sleep(max(0.0, float(sleep)))

    LOGGER.error(
        "SQLite WAL checkpoint remained incomplete after %s attempts.",
        attempts,
    )
    return False
