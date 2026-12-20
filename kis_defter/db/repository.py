"""Data access for merchants, transactions, daily summaries and credit.

Every query that touches a merchant's data filters on that merchant's id, including lookups by row id,
so one merchant can never read or change another's entries.
"""
from typing import Any, Dict, List, Optional

from kis_defter.db.database import LOCAL_DATE, LOCAL_TS, DatabaseManager, local_today
from kis_defter.db.models import DailySummaryRecord, Merchant, TransactionRecord
from kis_defter.nlp.models import ParsedTransaction

_EDITABLE_FIELDS = {"transaction_type", "amount", "item_description", "payment_method"}


def _to_transaction(row) -> TransactionRecord:
    return TransactionRecord(
        id=row["id"],
        merchant_id=row["merchant_id"],
        transaction_type=row["transaction_type"],
        amount=row["amount"],
        item_description=row["item_description"],
        payment_method=row["payment_method"],
        raw_transcript=row["raw_transcript"],
        created_at=row["created_at"],
    )


class TransactionRepository:
    def __init__(self, db_manager: Optional[DatabaseManager] = None):
        self.db = db_manager or DatabaseManager()
        self.db.init_db()

    # Merchants

    def get_or_create_merchant(self, telegram_id: int, business_name: str = "የእኔ ሱቅ") -> Merchant:
        with self.db.get_connection() as conn:
            row = conn.execute(
                "SELECT telegram_id, business_name, tier, created_at FROM merchants WHERE telegram_id = ?",
                (telegram_id,),
            ).fetchone()
            if row:
                return Merchant(row["telegram_id"], row["business_name"], row["tier"], row["created_at"])
            conn.execute(
                "INSERT OR IGNORE INTO merchants (telegram_id, business_name) VALUES (?, ?)",
                (telegram_id, business_name),
            )
        return Merchant(telegram_id=telegram_id, business_name=business_name)

    def list_merchant_ids(self) -> List[int]:
        with self.db.get_connection() as conn:
            return [r["telegram_id"] for r in conn.execute("SELECT telegram_id FROM merchants")]

    # Transactions

    def log_transaction(
        self, merchant_id: int, parsed: ParsedTransaction, created_at: Optional[str] = None
    ) -> TransactionRecord:
        self.get_or_create_merchant(merchant_id)
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                """
                INSERT INTO transactions
                    (merchant_id, transaction_type, amount, item_description, payment_method, raw_transcript,
                     created_at)
                VALUES (?, ?, ?, ?, ?, ?, COALESCE(?, CURRENT_TIMESTAMP))
                """,
                (merchant_id, parsed.transaction_type.value, parsed.amount, parsed.item_description,
                 parsed.payment_method.value, parsed.raw_transcript, created_at),
            )
            row = conn.execute("SELECT * FROM transactions WHERE id = ?", (cursor.lastrowid,)).fetchone()
        return _to_transaction(row)

    def get_transaction(self, tx_id: int, merchant_id: int) -> Optional[TransactionRecord]:
        with self.db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM transactions WHERE id = ? AND merchant_id = ?", (tx_id, merchant_id)
            ).fetchone()
        return _to_transaction(row) if row else None

    def get_last_transaction(self, merchant_id: int) -> Optional[TransactionRecord]:
        with self.db.get_connection() as conn:
            row = conn.execute(
                "SELECT * FROM transactions WHERE merchant_id = ? ORDER BY id DESC LIMIT 1", (merchant_id,)
            ).fetchone()
        return _to_transaction(row) if row else None

    def update_transaction(self, tx_id: int, merchant_id: int, **updates) -> Optional[TransactionRecord]:
        """Change the given fields of a transaction. Returns None if it does not exist for this merchant."""
        fields = {k: v for k, v in updates.items() if k in _EDITABLE_FIELDS}
        if not fields:
            return None
        assignments = ", ".join(f"{name} = ?" for name in fields)
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                f"UPDATE transactions SET {assignments} WHERE id = ? AND merchant_id = ?",
                [*fields.values(), tx_id, merchant_id],
            )
            if cursor.rowcount == 0:
                return None
        return self.get_transaction(tx_id, merchant_id)

    def delete_transaction(self, tx_id: int, merchant_id: int) -> bool:
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "DELETE FROM transactions WHERE id = ? AND merchant_id = ?", (tx_id, merchant_id)
            )
            return cursor.rowcount > 0

    def get_transactions_for_day(self, merchant_id: int, date_str: Optional[str] = None) -> List[TransactionRecord]:
        day = date_str or local_today()
        return self.get_transactions_between(merchant_id, day, day)

    def get_transactions_between(self, merchant_id: int, start_date: str, end_date: str) -> List[TransactionRecord]:
        """Transactions whose local date falls in [start_date, end_date], oldest first."""
        with self.db.get_connection() as conn:
            rows = conn.execute(
                f"""
                SELECT * FROM transactions
                WHERE merchant_id = ? AND {LOCAL_DATE} BETWEEN date(?) AND date(?)
                ORDER BY created_at, id
                """,
                (merchant_id, start_date, end_date),
            ).fetchall()
        return [_to_transaction(r) for r in rows]

    def daily_totals_between(self, merchant_id: int, start_date: str, end_date: str) -> List[Dict[str, Any]]:
        """Income, expense, profit and entry count for each local day that has entries."""
        with self.db.get_connection() as conn:
            rows = conn.execute(
                f"""
                SELECT {LOCAL_DATE} AS day,
                       COALESCE(SUM(CASE WHEN transaction_type = 'INCOME' THEN amount END), 0) AS income,
                       COALESCE(SUM(CASE WHEN transaction_type = 'EXPENSE' THEN amount END), 0) AS expense,
                       COUNT(*) AS n
                FROM transactions
                WHERE merchant_id = ? AND {LOCAL_DATE} BETWEEN date(?) AND date(?)
                GROUP BY day
                ORDER BY day
                """,
                (merchant_id, start_date, end_date),
            ).fetchall()
        return [
            {"date": r["day"], "income": float(r["income"]), "expense": float(r["expense"]),
             "profit": float(r["income"] - r["expense"]), "count": r["n"]}
            for r in rows
        ]

    # Daily summaries

    def compute_daily_summary(self, merchant_id: int, date_str: Optional[str] = None) -> DailySummaryRecord:
        """Recompute one day's totals from the transactions and store them."""
        day = date_str or local_today()
        with self.db.get_connection() as conn:
            totals = conn.execute(
                f"""
                SELECT
                    COALESCE(SUM(CASE WHEN transaction_type = 'INCOME' THEN amount END), 0) AS income,
                    COALESCE(SUM(CASE WHEN transaction_type = 'EXPENSE' THEN amount END), 0) AS expense,
                    COALESCE(SUM(CASE WHEN transaction_type = 'INCOME' AND payment_method = 'TELEBIRR'
                                      THEN amount END), 0) AS telebirr,
                    COALESCE(SUM(CASE WHEN transaction_type = 'INCOME' AND payment_method = 'CASH'
                                      THEN amount END), 0) AS cash,
                    COALESCE(SUM(CASE WHEN transaction_type = 'INCOME' AND payment_method = 'CBE_BIRR'
                                      THEN amount END), 0) AS cbe
                FROM transactions
                WHERE merchant_id = ? AND {LOCAL_DATE} = date(?)
                """,
                (merchant_id, day),
            ).fetchone()
            income, expense = float(totals["income"]), float(totals["expense"])
            conn.execute(
                """
                INSERT INTO daily_summaries
                    (merchant_id, summary_date, total_income, total_expense, net_profit,
                     telebirr_total, cash_total, cbe_birr_total)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(merchant_id, summary_date) DO UPDATE SET
                    total_income = excluded.total_income,
                    total_expense = excluded.total_expense,
                    net_profit = excluded.net_profit,
                    telebirr_total = excluded.telebirr_total,
                    cash_total = excluded.cash_total,
                    cbe_birr_total = excluded.cbe_birr_total
                """,
                (merchant_id, day, income, expense, income - expense,
                 float(totals["telebirr"]), float(totals["cash"]), float(totals["cbe"])),
            )
            row = conn.execute(
                "SELECT * FROM daily_summaries WHERE merchant_id = ? AND summary_date = ?", (merchant_id, day)
            ).fetchone()
        return DailySummaryRecord(
            id=row["id"],
            merchant_id=row["merchant_id"],
            summary_date=row["summary_date"],
            total_income=row["total_income"],
            total_expense=row["total_expense"],
            net_profit=row["net_profit"],
            telebirr_total=row["telebirr_total"],
            cash_total=row["cash_total"],
            cbe_birr_total=row["cbe_birr_total"],
            is_dispatched=bool(row["is_dispatched"]),
            created_at=row["created_at"],
        )

    def get_profit_growth_percentage(self, merchant_id: int, date_str: Optional[str] = None) -> Optional[float]:
        """Percentage change in profit from the previous recorded day, or None if there is nothing to compare."""
        day = date_str or local_today()
        with self.db.get_connection() as conn:
            previous = conn.execute(
                """
                SELECT net_profit FROM daily_summaries
                WHERE merchant_id = ? AND summary_date < date(?)
                ORDER BY summary_date DESC LIMIT 1
                """,
                (merchant_id, day),
            ).fetchone()
            current = conn.execute(
                "SELECT net_profit FROM daily_summaries WHERE merchant_id = ? AND summary_date = date(?)",
                (merchant_id, day),
            ).fetchone()
        if not previous or not current or previous["net_profit"] == 0:
            return None
        before, now = float(previous["net_profit"]), float(current["net_profit"])
        return round((now - before) / abs(before) * 100.0, 1)

    # Credit (ዱቤ)

    def add_debt_entry(self, merchant_id: int, customer: str, amount: float, raw_text: str = "") -> int:
        """Record credit taken (amount > 0) or repaid (amount < 0). Returns the entry id."""
        self.get_or_create_merchant(merchant_id)
        with self.db.get_connection() as conn:
            cursor = conn.execute(
                "INSERT INTO debts (merchant_id, customer, amount, raw_text) VALUES (?, ?, ?, ?)",
                (merchant_id, customer.strip(), amount, raw_text),
            )
            return cursor.lastrowid

    def delete_debt_entry(self, entry_id: int, merchant_id: int) -> bool:
        with self.db.get_connection() as conn:
            cursor = conn.execute("DELETE FROM debts WHERE id = ? AND merchant_id = ?", (entry_id, merchant_id))
            return cursor.rowcount > 0

    def debt_balance(self, merchant_id: int, customer: str) -> float:
        with self.db.get_connection() as conn:
            row = conn.execute(
                "SELECT COALESCE(SUM(amount), 0) AS balance FROM debts WHERE merchant_id = ? AND customer = ?",
                (merchant_id, customer.strip()),
            ).fetchone()
        return float(row["balance"])

    def open_debts(self, merchant_id: int) -> List[Dict[str, Any]]:
        """Customers who still owe money, largest balance first."""
        with self.db.get_connection() as conn:
            rows = conn.execute(
                f"""
                SELECT customer, SUM(amount) AS balance, MAX({LOCAL_TS}) AS last_activity
                FROM debts
                WHERE merchant_id = ?
                GROUP BY customer
                HAVING SUM(amount) > 0.005
                ORDER BY balance DESC
                """,
                (merchant_id,),
            ).fetchall()
        return [{"customer": r["customer"], "balance": float(r["balance"]), "last_activity": r["last_activity"]}
                for r in rows]

    def debt_history(self, merchant_id: int, customer: str, limit: int = 10) -> List[Dict[str, Any]]:
        """A customer's most recent credit entries, newest first."""
        with self.db.get_connection() as conn:
            rows = conn.execute(
                f"""
                SELECT id, amount, raw_text, {LOCAL_TS} AS at FROM debts
                WHERE merchant_id = ? AND customer = ?
                ORDER BY id DESC LIMIT ?
                """,
                (merchant_id, customer, limit),
            ).fetchall()
        return [{"id": r["id"], "amount": float(r["amount"]), "text": r["raw_text"], "at": r["at"]} for r in rows]

    def resolve_customer(self, merchant_id: int, name: str) -> str:
        """
        Match a spoken name to a known customer.

        An exact match wins. Otherwise, if exactly one customer with an open balance has a name that
        extends the spoken one or is extended by it ("አበበ" and "አበበ ከበደ"), that customer is used.
        Anything else is treated as a new customer.
        """
        name = name.strip()
        with self.db.get_connection() as conn:
            known = {r["customer"] for r in conn.execute(
                "SELECT DISTINCT customer FROM debts WHERE merchant_id = ?", (merchant_id,))}
        if name in known:
            return name
        candidates = [d["customer"] for d in self.open_debts(merchant_id)
                      if d["customer"].startswith(name + " ") or name.startswith(d["customer"] + " ")]
        return candidates[0] if len(candidates) == 1 else name
