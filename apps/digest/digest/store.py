"""ConfigStore: overlays SQLite-persisted parent overrides onto a read-only YAML config."""

from __future__ import annotations

import copy
import datetime as dt
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional

from digest.config import load_config

ALLOWED_SECTIONS = frozenset({
    "llm",
    "writer",
    "tts",
    "render",
    "dayparts",
    "schedule",
    "countdown",
    "holidays",
    "admin",
})
DEEP_MERGE_SECTIONS = frozenset({"llm", "writer", "tts", "render", "dayparts", "holidays", "admin"})
SECRET_KEYS = frozenset({"api_key", "secret_token", "client_secret"})


def _deep_merge(base: dict[str, Any], patch: dict[str, Any]) -> dict[str, Any]:
    out = copy.deepcopy(base)
    for k, v in patch.items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _deep_merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _strip_secrets(obj: Any) -> Any:
    if isinstance(obj, dict):
        return {k: _strip_secrets(v) for k, v in obj.items() if k not in SECRET_KEYS}
    if isinstance(obj, list):
        return [_strip_secrets(v) for v in obj]
    return obj


class ConfigStore:
    """Thread-safe YAML + SQLite config store (YAML remains safe to mount :ro)."""

    def __init__(self, yaml_path: Path, db_path: Path):
        self.yaml_path = Path(yaml_path)
        self.db_path = Path(db_path)
        self._lock = threading.Lock()
        self._init_db()

    def _connect(self) -> sqlite3.Connection:
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_db(self) -> None:
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS config_overrides (
                    section TEXT PRIMARY KEY,
                    value_json TEXT NOT NULL,
                    updated_at TEXT NOT NULL
                )
                """
            )
            conn.execute(
                """
                CREATE TABLE IF NOT EXISTS store_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                )
                """
            )
            conn.execute(
                "INSERT OR IGNORE INTO store_meta (key, value) VALUES ('config_version', '0')"
            )

    def yaml_mtime(self) -> float:
        try:
            return self.yaml_path.stat().st_mtime
        except FileNotFoundError:
            return 0.0

    def db_version(self) -> int:
        with self._lock, self._connect() as conn:
            row = conn.execute(
                "SELECT value FROM store_meta WHERE key = 'config_version'"
            ).fetchone()
            return int(row["value"]) if row else 0

    def version(self) -> tuple[float, int]:
        return self.yaml_mtime(), self.db_version()

    def overrides(self) -> dict[str, Any]:
        with self._lock, self._connect() as conn:
            rows = conn.execute(
                "SELECT section, value_json FROM config_overrides"
            ).fetchall()
            return {r["section"]: json.loads(r["value_json"]) for r in rows}

    def load(self) -> dict[str, Any]:
        base = load_config(self.yaml_path) if self.yaml_path.exists() else {}
        ov = self.overrides()
        out = copy.deepcopy(base)
        for section, data in ov.items():
            if section in DEEP_MERGE_SECTIONS and isinstance(data, dict) and isinstance(out.get(section), dict):
                out[section] = _deep_merge(out[section], data)
            else:
                out[section] = copy.deepcopy(data)
        return out

    def save_section(self, section: str, data: Any) -> int:
        if section not in ALLOWED_SECTIONS:
            raise ValueError(f"Unsupported config section: {section!r}")
        cleaned = _strip_secrets(data) if section in DEEP_MERGE_SECTIONS else copy.deepcopy(data)
        payload = json.dumps(cleaned, ensure_ascii=False)
        now = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        with self._lock, self._connect() as conn:
            conn.execute(
                """
                INSERT INTO config_overrides (section, value_json, updated_at)
                VALUES (?, ?, ?)
                ON CONFLICT(section) DO UPDATE SET
                    value_json = excluded.value_json,
                    updated_at = excluded.updated_at
                """,
                (section, payload, now),
            )
            conn.execute(
                """
                UPDATE store_meta SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT)
                WHERE key = 'config_version'
                """
            )
            row = conn.execute(
                "SELECT value FROM store_meta WHERE key = 'config_version'"
            ).fetchone()
            return int(row["value"]) if row else 1

    def dump_tables(self) -> list[dict[str, Any]]:
        """Return raw table schemas and rows from SQLite for the admin DB viewer."""
        with self._lock, self._connect() as conn:
            names = [
                r["name"]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
            tables: list[dict[str, Any]] = []
            for name in names:
                quoted = '"' + name.replace('"', '""') + '"'
                cur = conn.execute(f"SELECT * FROM {quoted}")
                cols = [d[0] for d in (cur.description or [])]
                rows = [list(row) for row in cur.fetchall()]
                tables.append({"name": name, "columns": cols, "rows": rows})
            return tables

    def reset_section(self, section: Optional[str] = None) -> int:
        if section is not None and section not in ALLOWED_SECTIONS:
            raise ValueError(f"Unsupported config section: {section!r}")
        with self._lock, self._connect() as conn:
            if section is None:
                conn.execute("DELETE FROM config_overrides")
            else:
                conn.execute("DELETE FROM config_overrides WHERE section = ?", (section,))
            conn.execute(
                """
                UPDATE store_meta SET value = CAST(CAST(value AS INTEGER) + 1 AS TEXT)
                WHERE key = 'config_version'
                """
            )
            row = conn.execute(
                "SELECT value FROM store_meta WHERE key = 'config_version'"
            ).fetchone()
            return int(row["value"]) if row else 1

    def dump_tables(self) -> list[dict[str, Any]]:
        """Return raw table schemas and rows from SQLite for the admin DB viewer."""
        with self._lock, self._connect() as conn:
            names = [
                r["name"]
                for r in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type = 'table' AND name NOT LIKE 'sqlite_%' ORDER BY name"
                ).fetchall()
            ]
            tables: list[dict[str, Any]] = []
            for name in names:
                quoted = '"' + name.replace('"', '""') + '"'
                cur = conn.execute(f"SELECT * FROM {quoted}")
                cols = [d[0] for d in (cur.description or [])]
                rows = [list(row) for row in cur.fetchall()]
                tables.append({"name": name, "columns": cols, "rows": rows})
            return tables
