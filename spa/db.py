"""Relational persistence and schema migrations for Wa3y multi-user production mode.

Supports per-user profiles, declared treatments, clinician threads, server-side media
metadata, authentication sessions, explicit doctor-patient consent links, and audit logs.
"""
from __future__ import annotations

import datetime as dt
import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Optional

MIGRATIONS: list[tuple[int, str, str]] = [
    (
        1,
        "initial_multi_user_production_schema",
        """
        CREATE TABLE IF NOT EXISTS users (
            id TEXT PRIMARY KEY,
            email TEXT NOT NULL UNIQUE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('patient', 'doctor')),
            display_name TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);

        CREATE TABLE IF NOT EXISTS sessions (
            token_hash TEXT PRIMARY KEY,
            user_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            created_at TEXT NOT NULL,
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions(user_id);

        CREATE TABLE IF NOT EXISTS share_codes (
            code TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            expires_at TEXT NOT NULL,
            used_by_doctor_id TEXT,
            used_at TEXT,
            created_at TEXT NOT NULL,
            FOREIGN KEY (patient_id) REFERENCES users(id) ON DELETE CASCADE
        );

        CREATE TABLE IF NOT EXISTS doctor_patient_links (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            doctor_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'revoked')),
            share_code TEXT,
            created_at TEXT NOT NULL,
            revoked_at TEXT,
            UNIQUE (doctor_id, patient_id)
        );
        CREATE INDEX IF NOT EXISTS idx_dpl_doctor ON doctor_patient_links(doctor_id, status);
        CREATE INDEX IF NOT EXISTS idx_dpl_patient ON doctor_patient_links(patient_id, status);

        CREATE TABLE IF NOT EXISTS patient_profiles (
            patient_id TEXT PRIMARY KEY,
            display_name TEXT NOT NULL DEFAULT '',
            age INTEGER,
            diabetes_type TEXT,
            weight_kg REAL,
            height_cm REAL,
            region TEXT NOT NULL DEFAULT '',
            language TEXT NOT NULL DEFAULT 'ar-TN',
            flare_definition TEXT NOT NULL DEFAULT 'fatigue >= 6',
            allergies_text TEXT NOT NULL DEFAULT '',
            updated_at TEXT NOT NULL
        );

        CREATE TABLE IF NOT EXISTS patient_treatments (
            id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            name TEXT NOT NULL,
            dose_text TEXT NOT NULL DEFAULT '',
            frequency_text TEXT NOT NULL DEFAULT '',
            route TEXT NOT NULL DEFAULT '',
            since TEXT NOT NULL DEFAULT '',
            prescribed_by TEXT NOT NULL DEFAULT '',
            active INTEGER NOT NULL DEFAULT 1,
            sort_order INTEGER NOT NULL DEFAULT 0,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (patient_id, id)
        );

        CREATE TABLE IF NOT EXISTS doctor_messages (
            seq INTEGER PRIMARY KEY AUTOINCREMENT,
            msg_id TEXT NOT NULL,
            doctor_id TEXT NOT NULL,
            patient_id TEXT NOT NULL,
            role TEXT NOT NULL CHECK (role IN ('doctor', 'ai')),
            payload_json TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_dm_pair ON doctor_messages(doctor_id, patient_id, seq);

        CREATE TABLE IF NOT EXISTS media_files (
            id TEXT PRIMARY KEY,
            patient_id TEXT NOT NULL,
            kind TEXT NOT NULL CHECK (kind IN ('audio', 'photo')),
            category TEXT NOT NULL DEFAULT 'autre',
            label_fr TEXT NOT NULL DEFAULT '',
            mime TEXT NOT NULL,
            size_bytes INTEGER NOT NULL,
            sha256 TEXT NOT NULL,
            local_ref TEXT NOT NULL,
            created_at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_media_patient ON media_files(patient_id);

        CREATE TABLE IF NOT EXISTS audit_logs (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            actor_user_id TEXT NOT NULL,
            actor_role TEXT NOT NULL,
            action TEXT NOT NULL,
            target_patient_id TEXT,
            detail_json TEXT NOT NULL DEFAULT '{}',
            ip_address TEXT NOT NULL DEFAULT '',
            at TEXT NOT NULL
        );
        CREATE INDEX IF NOT EXISTS idx_audit_target ON audit_logs(target_patient_id, at);
        CREATE INDEX IF NOT EXISTS idx_audit_actor ON audit_logs(actor_user_id, at);
        """,
    ),
]


def utc_now_iso() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


class AppDatabase:
    """Thread-safe SQLite database with versioned migrations for production multi-user tables."""

    def __init__(self, path: str | Path = ":memory:"):
        self.path = str(path)
        if self.path != ":memory:":
            Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(self.path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._conn.execute("PRAGMA foreign_keys = ON")
            if self.path != ":memory:":
                self._conn.execute("PRAGMA journal_mode = WAL")
            self._migrate_locked()

    def _migrate_locked(self) -> None:
        self._conn.execute(
            "CREATE TABLE IF NOT EXISTS schema_migrations ("
            "version INTEGER PRIMARY KEY, name TEXT NOT NULL, applied_at TEXT NOT NULL)"
        )
        applied = {
            row["version"]
            for row in self._conn.execute("SELECT version FROM schema_migrations").fetchall()
        }
        for version, name, sql in MIGRATIONS:
            if version in applied:
                continue
            self._conn.executescript(sql)
            self._conn.execute(
                "INSERT INTO schema_migrations(version, name, applied_at) VALUES (?,?,?)",
                (version, name, utc_now_iso()),
            )
        self._conn.commit()

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def __enter__(self) -> "AppDatabase":
        return self

    def __exit__(self, *_args: Any) -> None:
        self.close()

    # ------------------------------------------------------------------ audit
    def log_audit(
        self,
        actor_user_id: str,
        actor_role: str,
        action: str,
        target_patient_id: Optional[str] = None,
        detail: Optional[dict[str, Any]] = None,
        ip_address: str = "",
    ) -> None:
        with self._lock:
            self._conn.execute(
                "INSERT INTO audit_logs(actor_user_id, actor_role, action, target_patient_id, detail_json, ip_address, at) "
                "VALUES (?,?,?,?,?,?,?)",
                (
                    actor_user_id,
                    actor_role,
                    action,
                    target_patient_id,
                    json.dumps(detail or {}, ensure_ascii=False, default=str),
                    ip_address[:64],
                    utc_now_iso(),
                ),
            )
            self._conn.commit()

    def get_audit_logs(
        self,
        *,
        target_patient_id: Optional[str] = None,
        actor_user_id: Optional[str] = None,
        limit: int = 50,
    ) -> list[dict[str, Any]]:
        q = (
            "SELECT a.id, a.actor_user_id, a.actor_role, a.action, a.target_patient_id, "
            "a.detail_json, a.ip_address, a.at, u.display_name AS actor_name "
            "FROM audit_logs a LEFT JOIN users u ON u.id = a.actor_user_id WHERE 1=1"
        )
        args: list[Any] = []
        if target_patient_id:
            q += " AND a.target_patient_id=?"
            args.append(target_patient_id)
        if actor_user_id:
            q += " AND a.actor_user_id=?"
            args.append(actor_user_id)
        q += " ORDER BY a.id DESC LIMIT ?"
        args.append(max(1, min(limit, 200)))
        with self._lock:
            rows = self._conn.execute(q, args).fetchall()
        out = []
        for r in rows:
            d = dict(r)
            try:
                d["detail"] = json.loads(d.pop("detail_json") or "{}")
            except ValueError:
                d["detail"] = {}
            out.append(d)
        return out
