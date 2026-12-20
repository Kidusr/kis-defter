"""Rows of the ledger database as dataclasses."""
from dataclasses import dataclass
from typing import Optional


@dataclass
class Merchant:
    telegram_id: int
    business_name: str
    tier: str = "FREE"
    created_at: Optional[str] = None


@dataclass
class TransactionRecord:
    id: Optional[int]
    merchant_id: int
    transaction_type: str  # "INCOME" or "EXPENSE"
    amount: float
    item_description: str
    payment_method: str  # "CASH", "TELEBIRR" or "CBE_BIRR"
    raw_transcript: str
    created_at: Optional[str] = None  # UTC, as written by SQLite


@dataclass
class DailySummaryRecord:
    id: Optional[int]
    merchant_id: int
    summary_date: str
    total_income: float
    total_expense: float
    net_profit: float
    telebirr_total: float
    cash_total: float
    cbe_birr_total: float = 0.0
    is_dispatched: bool = False
    created_at: Optional[str] = None
