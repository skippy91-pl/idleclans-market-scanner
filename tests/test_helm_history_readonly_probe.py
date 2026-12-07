from __future__ import annotations

import hashlib
import sqlite3
from contextlib import closing
from pathlib import Path

from tools.helm_history_readonly_probe import (
    _environment_file_configured,
    inspect_database,
)


def test_environment_file_parser_matches_systemd_show_output() -> None:
    value = "/home/ubuntu/my_project/.env (ignore_errors=no)"

    assert _environment_file_configured(value, "/home/ubuntu/my_project/.env")


def test_environment_file_parser_rejects_different_path() -> None:
    value = "/home/ubuntu/other/.env (ignore_errors=no)"

    assert not _environment_file_configured(value, "/home/ubuntu/my_project/.env")


def test_environment_file_parser_handles_multiple_entries() -> None:
    value = (
        "/etc/default/helm (ignore_errors=yes)\\n"
        "/home/ubuntu/my_project/.env (ignore_errors=no)"
    )

    assert _environment_file_configured(value, "/home/ubuntu/my_project/.env")


def _create_history_database(path: Path) -> None:
    with closing(sqlite3.connect(path)) as connection, connection:
        connection.executescript(
            """
            CREATE TABLE price_history (
                id INTEGER PRIMARY KEY,
                timestamp TEXT NOT NULL
            );
            CREATE TABLE market_depth_snapshots (
                id INTEGER PRIMARY KEY,
                observed_at_utc TEXT NOT NULL
            );
            INSERT INTO price_history(timestamp) VALUES ('2026-12-06T12:00:00+00:00');
            INSERT INTO market_depth_snapshots(observed_at_utc)
                VALUES ('2026-12-06T12:05:00+00:00');
            """
        )


def test_inspect_database_reports_read_only_history_metadata(tmp_path: Path) -> None:
    database = tmp_path / "market_history.db"
    _create_history_database(database)
    before = hashlib.sha256(database.read_bytes()).hexdigest()

    report = inspect_database(database)

    after = hashlib.sha256(database.read_bytes()).hexdigest()
    assert report["status"] == "ok"
    assert report["read_only_open"] is True
    assert report["price_history_rows"] == 1
    assert report["last_price_at"] == "2026-12-06T12:00:00+00:00"
    assert report["market_depth_rows"] == 1
    assert report["last_depth_at"] == "2026-12-06T12:05:00+00:00"
    assert before == after
    assert not database.with_name(database.name + "-wal").exists()
    assert not database.with_name(database.name + "-shm").exists()


def test_inspect_database_reports_missing_database_without_creating_it(
    tmp_path: Path,
) -> None:
    database = tmp_path / "missing.db"

    report = inspect_database(database)

    assert report["status"] == "missing"
    assert report["read_only_open"] is False
    assert not database.exists()


def test_inspect_database_fails_closed_for_incomplete_schema(tmp_path: Path) -> None:
    database = tmp_path / "incomplete.db"
    with closing(sqlite3.connect(database)) as connection, connection:
        connection.execute("CREATE TABLE unrelated (value TEXT)")

    report = inspect_database(database)

    assert report["status"] == "schema_incomplete"
    assert report["read_only_open"] is True
    assert report["tables"] == ["unrelated"]


def test_inspect_database_redacts_sqlite_open_error_details(tmp_path: Path) -> None:
    database = tmp_path / "not-a-database.db"
    database.write_text("not sqlite", encoding="utf-8")

    report = inspect_database(database)

    assert report["status"] == "unavailable"
    assert report["read_only_open"] is False
    assert report["error_type"] is not None
    assert report["sqlite_errorcode"] is not None
    assert report["sqlite_errorname"] is not None
    assert str(database) not in repr(report)


def test_launcher_uses_system_state_directory_root() -> None:
    launcher = (
        Path(__file__).resolve().parents[1]
        / "tools"
        / "run_helm_history_readonly_probe.sh"
    )
    content = launcher.read_text(encoding="utf-8")

    assert 'STATE_ROOT="/var/lib"' in content
    assert "systemd-path state" not in content
