"""SQLite connection handling, schema, and local-time helpers."""
import os
import sqlite3
from datetime import datetime, timedelta, timezone
from typing import Optional

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS merchants (
    telegram_id INTEGER PRIMARY KEY,
    business_name TEXT NOT NULL,
    tier TEXT DEFAULT 'FREE' CHECK(tier IN ('FREE', 'PRO')),
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS transactions (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    merchant_id INTEGER NOT NULL REFERENCES merchants(telegram_id) ON DELETE CASCADE,
    transaction_type TEXT NOT NULL CHECK(transaction_type IN ('INCOME', 'EXPENSE')),
    amount REAL NOT NULL,
    item_description TEXT NOT NULL,
    payment_method TEXT NOT NULL CHECK(payment_method IN ('CASH', 'TELEBIRR', 'CBE_BIRR')),
    raw_transcript TEXT NOT NULL,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS daily_summaries (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    merchant_id INTEGER NOT NULL REFERENCES merchants(telegram_id) ON DELETE CASCADE,
    summary_date TEXT NOT NULL,
    total_income REAL NOT NULL DEFAULT 0.0,
    total_expense REAL NOT NULL DEFAULT 0.0,
    net_profit REAL NOT NULL DEFAULT 0.0,
    telebirr_total REAL NOT NULL DEFAULT 0.0,
    cash_total REAL NOT NULL DEFAULT 0.0,
    cbe_birr_total REAL NOT NULL DEFAULT 0.0,
    is_dispatched BOOLEAN DEFAULT 0,
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    UNIQUE(merchant_id, summary_date)
);

-- One row per credit event. A positive amount is goods taken on credit, a negative amount a repayment,
-- so a customer's balance is the sum of their rows.
CREATE TABLE IF NOT EXISTS debts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    merchant_id INTEGER NOT NULL REFERENCES merchants(telegram_id) ON DELETE CASCADE,
    customer TEXT NOT NULL,
    amount REAL NOT NULL,
    raw_text TEXT NOT NULL DEFAULT '',
    created_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE INDEX IF NOT EXISTS idx_tx_merchant_date ON transactions(merchant_id, created_at);
CREATE INDEX IF NOT EXISTS idx_debts_merchant ON debts(merchant_id, customer);
CREATE INDEX IF NOT EXISTS idx_summaries_merchant_date ON daily_summaries(merchant_id, summary_date);
"""

# Timestamps are stored in UTC. Everything a merchant sees (days, times, the evening report) uses local
# time, which defaults to Ethiopia (UTC+3).
UTC_OFFSET_HOURS = int(os.getenv("UTC_OFFSET_HOURS", "3"))
LOCAL_TS = f"datetime(created_at, '{UTC_OFFSET_HOURS:+d} hours')"
LOCAL_DATE = f"date(created_at, '{UTC_OFFSET_HOURS:+d} hours')"


def local_now() -> datetime:
    """Current local time as a naive datetime."""
    return datetime.now(timezone.utc).replace(tzinfo=None) + timedelta(hours=UTC_OFFSET_HOURS)


def local_today() -> str:
    return local_now().strftime("%Y-%m-%d")


def to_local(utc_timestamp: str) -> datetime:
    """Convert a stored UTC timestamp such as '2026-12-20 09:30:00' to local time."""
    return datetime.strptime(utc_timestamp[:19], "%Y-%m-%d %H:%M:%S") + timedelta(hours=UTC_OFFSET_HOURS)


class _ClosingConnection(sqlite3.Connection):
    """A connection that also closes when its `with` block ends, not only commits."""

    def __exit__(self, exc_type, exc, tb):
        try:
            return super().__exit__(exc_type, exc, tb)
        finally:
            self.close()


class DatabaseManager:
    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or os.getenv("DATABASE_PATH", "kis_defter.db")

    def get_connection(self) -> sqlite3.Connection:
        # Several merchants can write at once; wait for the lock rather than fail.
        conn = sqlite3.connect(self.db_path, timeout=10, factory=_ClosingConnection, check_same_thread=False)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA foreign_keys = ON")
        return conn

    def init_db(self) -> None:
        with self.get_connection() as conn:
            # WAL lets readers (reports) run while another merchant's entry is being written.
            conn.execute("PRAGMA journal_mode = WAL")
            conn.executescript(SCHEMA_SQL)
