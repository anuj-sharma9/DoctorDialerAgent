

"""
SQLite-backed helpers that the AI agent can call via Deepgram function-calling.

Why SQLite?
    * Built into Python so there's no extra service to run while prototyping.
    * Schema lives in `schema.sql`, so we can migrate to Postgres/MySQL later by
      reusing the same CREATE TABLE definitions.

Schema overview (see `schema.sql` for details):
    * clinics        – one row per phone number (primary key), stores latest notes.
    * call_attempts  – history of every call attempt/outcome for a clinic.
"""

from __future__ import annotations

import json
import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator, Literal, Optional

BASE_DIR = Path(__file__).resolve().parent
DEFAULT_DB_PATH = BASE_DIR / "data" / "clinics.db"
SCHEMA_PATH = BASE_DIR / "schema.sql"
DB_PATH = Path(os.getenv("CLINICS_DB_PATH", DEFAULT_DB_PATH))
CALL_CONTEXT_PATH = BASE_DIR / "call_context.json"

_SCHEMA_SQL = None


def _load_schema() -> str:
    """Read and cache the SQL schema so new connections auto-migrate tables."""
    global _SCHEMA_SQL
    if _SCHEMA_SQL is None:
        if not SCHEMA_PATH.exists():
            raise FileNotFoundError(
                f"Schema file not found at {SCHEMA_PATH}. Did you run the schema setup?"
            )
        _SCHEMA_SQL = SCHEMA_PATH.read_text()
    return _SCHEMA_SQL


@contextmanager
def _get_connection() -> Iterator[sqlite3.Connection]:
    """Open a SQLite connection (ensuring schema + row factory) for each operation."""
    DB_PATH.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    try:
        conn.executescript(_load_schema())
        yield conn
        conn.commit()
    finally:
        conn.close()


ResultType = Literal["YES", "NO", "MAYBE", "UNKNOWN"]


def ensure_clinic_stub(name: str, phone: str) -> dict:
    """Insert a placeholder clinic + initial call_attempt if phone not seen yet."""
    normalized_phone = (phone or "").strip()
    if not normalized_phone:
        raise ValueError("phone is required to seed clinic record.")
    clinic_name = (name or "").strip() or "Unknown Clinic"

    with _get_connection() as conn:
        exists = conn.execute(
            "SELECT 1 FROM clinics WHERE phone = ?", (normalized_phone,)
        ).fetchone()
        if exists:
            return {"status": "exists", "phone": normalized_phone, "name": clinic_name}

        conn.execute(
            """
            INSERT INTO clinics (phone, name, notes, latest_result)
            VALUES (?, ?, ?, ?)
            """,
            (normalized_phone, clinic_name, "", "UNKNOWN"),
        )

        conn.execute(
            """
            INSERT INTO call_attempts (phone, outcome, attempt_no, receptionist_response, result_bucket)
            VALUES (?, 'UNKNOWN', 1, '', 'UNKNOWN')
            """,
            (normalized_phone,),
        )

    return {
        "status": "created",
        "phone": normalized_phone,
        "name": clinic_name,
        "latest_result": "UNKNOWN",
    }


def _load_context_phone() -> Optional[str]:
    """Fallback helper to grab the last dialed phone number from call_context.json."""
    if not CALL_CONTEXT_PATH.exists():
        return None
    try:
        data = json.loads(CALL_CONTEXT_PATH.read_text())
    except json.JSONDecodeError:
        return None
    phone = data.get("phone_number")
    if isinstance(phone, str) and phone.strip():
        return phone.strip()
    return None


def update_clinic(
    name: str,
    phone: Optional[str],
    receptionist_response: Optional[str],
    result: Optional[ResultType],
) -> dict:
    """Update an existing clinic + latest attempt with the receptionist's answer."""

    normalized_phone = (phone or "").strip()
    if not normalized_phone:
        normalized_phone = _load_context_phone() or ""
    if not normalized_phone:
        raise ValueError(
            "Phone number is required to add a clinic record. "
            "Pass it explicitly or ensure call_context.json includes phone_number."
        )

    clinic_name = (name or "").strip() or "Unknown Clinic"
    latest_response = (receptionist_response or "").strip()
    normalized_result = (result or "UNKNOWN").upper()
    if normalized_result not in {"YES", "NO", "MAYBE", "UNKNOWN"}:
        raise ValueError("result must be one of: YES, NO, MAYBE, UNKNOWN")

    with _get_connection() as conn:
        existing = conn.execute(
            "SELECT phone FROM clinics WHERE phone = ?", (normalized_phone,)
        ).fetchone()
        if not existing:
            raise ValueError(f"Clinic with phone {normalized_phone} not found. Seed must exist before update.")

        conn.execute(
            """
            UPDATE clinics
            SET name = ?, notes = ?, latest_result = ?, updated_at = CURRENT_TIMESTAMP
            WHERE phone = ?
            """,
            (clinic_name, latest_response, normalized_result, normalized_phone),
        )

        latest_attempt = conn.execute(
            """
            SELECT MAX(attempt_no) FROM call_attempts WHERE phone = ?
            """,
            (normalized_phone,),
        ).fetchone()[0]

        if latest_attempt is None:
            raise ValueError(f"No call_attempts found for phone {normalized_phone}; seed must exist.")

        conn.execute(
            """
            UPDATE call_attempts
            SET outcome = ?, receptionist_response = ?, result_bucket = ?
            WHERE phone = ? AND attempt_no = ?
            """,
            (
                normalized_result,
                latest_response,
                normalized_result,
                normalized_phone,
                latest_attempt,
            ),
        )

        clinic_row = conn.execute(
            "SELECT phone, name, notes, latest_result, created_at, updated_at FROM clinics WHERE phone = ?",
            (normalized_phone,),
        ).fetchone()

    return dict(clinic_row) if clinic_row else {
        "phone": normalized_phone,
        "name": clinic_name,
        "notes": receptionist_response,
        "latest_result": normalized_result,
    }


FUNCTION_MAP = {
    # "add_clinic": add_clinic,
    "update_clinic": update_clinic
}