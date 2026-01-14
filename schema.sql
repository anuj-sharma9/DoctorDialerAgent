PRAGMA foreign_keys = ON;

CREATE TABLE IF NOT EXISTS clinics (
    phone TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    notes TEXT,
    latest_result TEXT CHECK(latest_result IN ('YES', 'NO', 'MAYBE', 'UNKNOWN')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    updated_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS call_attempts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    phone TEXT NOT NULL,
    outcome TEXT NOT NULL CHECK(outcome IN ('YES', 'NO', 'MAYBE', 'UNKNOWN')),
    attempt_no INTEGER NOT NULL,
    receptionist_response TEXT,
    result_bucket TEXT CHECK(result_bucket IN ('YES', 'NO', 'MAYBE', 'UNKNOWN')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (phone) REFERENCES clinics(phone) ON DELETE CASCADE
);

CREATE INDEX IF NOT EXISTS idx_call_attempts_phone ON call_attempts(phone);

