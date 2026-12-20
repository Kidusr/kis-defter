"""
The bot's behaviour, independent of Telegram: turning messages into ledger entries and building replies.

Every method takes the merchant's Telegram id and only touches that merchant's data. The Telegram runner
(__main__.py) handles transport; tests call this class directly.
"""
import time
from dataclasses import dataclass, field
from typing import Any, Dict, Optional, Tuple

from kis_defter.asr.transcriber import ASRUnavailableError, KisDefterASREngine
from kis_defter.audio.converter import AudioConversionError, AudioConverter
from kis_defter.bot import cards, reports
from kis_defter.bot.cards import Keyboard
from kis_defter.db.database import local_today
from kis_defter.db.models import TransactionRecord
from kis_defter.db.repository import TransactionRepository
from kis_defter.nlp.debt import parse_debt
from kis_defter.nlp.intent import UNCERTAIN
from kis_defter.nlp.models import ParsedTransaction
from kis_defter.nlp.parser import AmharicTransactionParser
from kis_defter.nlp.sms import parse_payment_sms


@dataclass
class Reply:
    """What the bot answers to one message, plus what it understood (for logging and tests)."""

    kind: str  # "transaction", "debt", "edit", "invalid" or "error"
    text: str
    keyboard: Keyboard = field(default_factory=list)
    transaction: Optional[TransactionRecord] = None
    parsed: Optional[ParsedTransaction] = None
    transcript: str = ""
    asr_ms: float = 0.0
    total_ms: float = 0.0
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.kind in ("transaction", "debt", "edit")


class KisDefterBotService:
    def __init__(
        self,
        repository: Optional[TransactionRepository] = None,
        asr_engine: Optional[KisDefterASREngine] = None,
        nlp_parser: Optional[AmharicTransactionParser] = None,
        audio_converter: Optional[AudioConverter] = None,
    ):
        self.repo = repository or TransactionRepository()
        self.asr = asr_engine or KisDefterASREngine()
        self.nlp = nlp_parser or AmharicTransactionParser()
        self.converter = audio_converter or AudioConverter()

    # Incoming messages

    def process_message(
        self,
        merchant_id: int,
        audio_path: Optional[str] = None,
        text: Optional[str] = None,
        edit_tx_id: Optional[int] = None,
    ) -> Reply:
        """
        Handle a voice note (audio_path) or typed message (text).

        In order of precedence the message is treated as a correction to entry `edit_tx_id`, a credit
        message, a forwarded payment SMS, or an ordinary sale or expense.
        """
        started = time.perf_counter()
        asr_ms = 0.0
        if text is None:
            try:
                transcript, meta = self.asr.transcribe(self.converter.convert_oga_to_wav(audio_path))
            except (AudioConversionError, ASRUnavailableError) as exc:
                return Reply("error", cards.PROCESSING_FAILED, error=str(exc),
                             total_ms=(time.perf_counter() - started) * 1000)
            asr_ms = meta["latency_ms"]
        else:
            transcript = text

        reply = self._interpret(merchant_id, transcript, edit_tx_id)
        reply.transcript = transcript
        reply.asr_ms = asr_ms
        reply.total_ms = round((time.perf_counter() - started) * 1000, 1)
        return reply

    def _interpret(self, merchant_id: int, transcript: str, edit_tx_id: Optional[int]) -> Reply:
        if edit_tx_id is not None:
            return self._apply_edit(merchant_id, edit_tx_id, transcript)

        debt = parse_debt(transcript)
        if debt:
            customer = self.repo.resolve_customer(merchant_id, debt.customer)
            entry_id = self.repo.add_debt_entry(merchant_id, customer, debt.amount, transcript)
            balance = self.repo.debt_balance(merchant_id, customer)
            return Reply("debt", *cards.format_debt_entry(customer, debt.amount, balance, entry_id))

        parsed = parse_payment_sms(transcript) or self.nlp.parse(transcript)
        if not parsed.amount or parsed.amount <= 0:
            heard = transcript or "[ምንም ድምፅ አልተሰማም]"
            return Reply("invalid", cards.NOT_UNDERSTOOD.format(heard=heard), parsed=parsed)

        record = self.repo.log_transaction(merchant_id, parsed)
        text, keyboard = cards.format_receipt_card(record, uncertain=parsed.confidence <= UNCERTAIN)
        return Reply("transaction", text, keyboard, transaction=record, parsed=parsed)

    def _apply_edit(self, merchant_id: int, tx_id: int, transcript: str) -> Reply:
        """Overwrite only the fields the correction mentions: amount, item, payment method, or type."""
        parsed = self.nlp.parse(transcript)
        updates: Dict[str, Any] = {}
        if parsed.amount and parsed.amount > 0:
            updates["amount"] = parsed.amount
        if parsed.item_detected:
            updates["item_description"] = parsed.item_description
        if parsed.payment_detected:
            updates["payment_method"] = parsed.payment_method.value
        if parsed.confidence > UNCERTAIN:
            updates["transaction_type"] = parsed.transaction_type.value
        if not updates:
            return Reply("invalid", cards.EDIT_NOT_UNDERSTOOD, parsed=parsed)

        record = self.repo.update_transaction(tx_id, merchant_id, **updates)
        if not record:
            return Reply("invalid", cards.TRANSACTION_NOT_FOUND, parsed=parsed)
        text, keyboard = cards.format_receipt_card(record, header="✏️ ግብይቱ ተስተካክሏል!")
        return Reply("edit", text, keyboard, transaction=record, parsed=parsed)

    # Button actions

    def set_transaction_type(self, merchant_id: int, tx_id: int, tx_type: str) -> Tuple[bool, str, Keyboard]:
        if tx_type not in ("INCOME", "EXPENSE"):
            return False, cards.TRANSACTION_NOT_FOUND, []
        record = self.repo.update_transaction(tx_id, merchant_id, transaction_type=tx_type)
        if not record:
            return False, cards.TRANSACTION_NOT_FOUND, []
        return (True, *cards.format_receipt_card(record))

    def undo_transaction(self, merchant_id: int, tx_id: int) -> Tuple[bool, str]:
        record = self.repo.get_transaction(tx_id, merchant_id)
        if not record or not self.repo.delete_transaction(tx_id, merchant_id):
            return False, cards.TRANSACTION_NOT_FOUND
        return True, cards.format_undone(record)

    def undo_last(self, merchant_id: int) -> str:
        last = self.repo.get_last_transaction(merchant_id)
        if not last:
            return cards.NOTHING_TO_UNDO
        self.repo.delete_transaction(last.id, merchant_id)
        return cards.format_undone(last)

    # Credit (ዱቤ)

    def undo_debt_entry(self, merchant_id: int, entry_id: int) -> str:
        if self.repo.delete_debt_entry(entry_id, merchant_id):
            return "❌ የዱቤ መዝገቡ ተሰርዟል።"
        return "⚠️ መዝገቡ አልተገኘም ወይም አስቀድሞ ተሰርዟል።"

    def debts_overview(self, merchant_id: int) -> Tuple[str, Keyboard]:
        return cards.format_debts(self.repo.open_debts(merchant_id))

    def debt_detail(self, merchant_id: int, customer: str) -> Tuple[str, Keyboard]:
        balance = self.repo.debt_balance(merchant_id, customer)
        return cards.format_debt_detail(customer, balance, self.repo.debt_history(merchant_id, customer))

    def settle_debt(self, merchant_id: int, customer: str) -> str:
        """Record a repayment of the customer's whole balance."""
        balance = self.repo.debt_balance(merchant_id, customer)
        if balance <= 0.005:
            return f"✅ {customer} ምንም ዱቤ የለበትም።"
        self.repo.add_debt_entry(merchant_id, customer, -balance, "full repayment (button)")
        return f"✅ {customer} {cards.birr(balance)} ከፍሏል። ዱቤው ተዘግቷል።"

    # Reports

    def nightly_report(self, merchant_id: int, date_str: Optional[str] = None) -> Tuple[str, Keyboard]:
        day = date_str or local_today()
        summary = self.repo.compute_daily_summary(merchant_id, day)
        growth = self.repo.get_profit_growth_percentage(merchant_id, day)
        expenses = [{"item": t.item_description, "amount": t.amount}
                    for t in self.repo.get_transactions_for_day(merchant_id, day) if t.transaction_type == "EXPENSE"]
        text, keyboard = cards.format_nightly_closing_report(summary, expenses, growth)

        debts = self.repo.open_debts(merchant_id)
        if debts:
            text += "\n\n" + cards.format_debt_summary(debts)
            keyboard = keyboard + [[{"text": "📒 ዱቤዎችን እይ", "callback_data": "debts"}]]
        return text, keyboard

    def period_report(self, merchant_id: int, period: str) -> Dict[str, Any]:
        """Summary text, CSV export and chart for 'today', 'week' or 'month'. CSV and chart may be None."""
        start, end, title = reports.period_range(period)
        txs = self.repo.get_transactions_between(merchant_id, start, end)
        days = self.repo.daily_totals_between(merchant_id, start, end)
        return {
            "text": cards.format_period_report(title, txs, days),
            "csv": reports.transactions_csv(txs) if txs else None,
            "csv_name": f"kis-defter_{start}_{end}.csv",
            "chart": reports.profit_chart_png(days, start, end, txs) if txs and period != "today" else None,
        }
