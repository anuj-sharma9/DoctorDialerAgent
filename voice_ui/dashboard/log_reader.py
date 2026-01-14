from __future__ import annotations

from pathlib import Path
from typing import List, Sequence

from django.conf import settings

LOGS_DIR = (Path(settings.BASE_DIR).parent / "logs").resolve()
DATA_DB = (Path(settings.BASE_DIR).parent / "data" / "clinics.db").resolve()


def _tail(path: Path, limit: int) -> List[str]:
    if not path.exists():
        return []
    try:
        with path.open("r", errors="ignore") as f:
            lines = f.readlines()
    except OSError:
        return []
    return [line.rstrip("\n") for line in lines[-limit:]]


def latest_dialer_logs(limit: int = 60) -> List[str]:
    if not LOGS_DIR.exists():
        return []
    dialer_logs = sorted(
        LOGS_DIR.glob("dialer*.log"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )
    for log_path in dialer_logs:
        lines = _tail(log_path, limit)
        if lines:
            return [f"[{log_path.name}]"] + lines
    return []


def voice_logs(limit: int = 60) -> List[str]:
    return _tail(LOGS_DIR / "voice.log", limit)


def fetch_clinics(limit: int = 200) -> Sequence[dict]:
    try:
        import sqlite3
    except ImportError:  # pragma: no cover
        return []

    if not DATA_DB.exists():
        return []

    conn = sqlite3.connect(DATA_DB)
    conn.row_factory = sqlite3.Row
    try:
        rows = conn.execute(
            """
            SELECT
                clinics.phone AS phone,
                clinics.name AS name,
                clinics.latest_result AS latest_result,
                clinics.notes AS notes,
                clinics.updated_at AS updated_at,
                COUNT(call_attempts.id) AS total_attempts
            FROM clinics
            LEFT JOIN call_attempts ON clinics.phone = call_attempts.phone
            GROUP BY clinics.phone, clinics.name, clinics.latest_result, clinics.notes, clinics.updated_at
            ORDER BY clinics.updated_at DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
        return [dict(row) for row in rows]
    finally:
        conn.close()


def delete_clinic(phone: str) -> bool:
    try:
        import sqlite3
    except ImportError:  # pragma: no cover
        return False

    if not DATA_DB.exists():
        return False

    conn = sqlite3.connect(DATA_DB)
    try:
        conn.execute("DELETE FROM call_attempts WHERE phone = ?", (phone,))
        conn.execute("DELETE FROM clinics WHERE phone = ?", (phone,))
        conn.commit()
        return True
    finally:
        conn.close()

