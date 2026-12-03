"""SQLite checkpoint persistence shared by the LangGraph runtimes."""

from __future__ import annotations

import os
import sqlite3
from pathlib import Path

from langgraph.checkpoint.sqlite import SqliteSaver

PROJECT_DIR = Path(__file__).resolve().parents[1]
DEFAULT_DB_PATH = PROJECT_DIR / "data" / "sessions.db"


def checkpoint_db_path() -> Path:
    override = os.getenv("FACTORIO_CHECKPOINT_DB")
    if override:
        return Path(override).expanduser()
    return DEFAULT_DB_PATH


def create_sqlite_checkpointer(path: Path | str | None = None) -> SqliteSaver:
    """Open the shared SQLite checkpointer, creating the database if needed."""
    db_path = Path(path) if path is not None else checkpoint_db_path()
    db_path.parent.mkdir(parents=True, exist_ok=True)
    connection = sqlite3.connect(db_path, check_same_thread=False)
    connection.execute("PRAGMA journal_mode=WAL")
    saver = SqliteSaver(connection)
    saver.setup()
    return saver
