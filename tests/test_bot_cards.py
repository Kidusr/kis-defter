import unittest
from datetime import datetime

from kis_defter.bot.cards import format_nightly_closing_report, format_receipt_card
from kis_defter.bot.ethiopian_date import format_amharic_datetime, gregorian_to_ethiopian
from kis_defter.db.models import DailySummaryRecord, TransactionRecord


class TestEthiopianCalendar(unittest.TestCase):
    def test_known_dates(self):
        self.assertEqual(gregorian_to_ethiopian(2025, 9, 11), (2018, 1, 1))  # Ethiopian New Year
        self.assertEqual(gregorian_to_ethiopian(2023, 9, 12), (2016, 1, 1))  # New Year after a leap year
        self.assertEqual(gregorian_to_ethiopian(2026, 1, 7), (2018, 4, 29))  # Ethiopian Christmas
        self.assertEqual(gregorian_to_ethiopian(2026, 9, 10), (2018, 13, 5))  # last day of ጳጉሜን

    def test_format(self):
        self.assertEqual(format_amharic_datetime(datetime(2026, 10, 3, 14, 45)), "መስከረም 23, 2019 | 02:45 PM")


class TestCards(unittest.TestCase):
    def test_receipt(self):
        tx = TransactionRecord(1, 999, "INCOME", 800.0, "ኬክ (2)", "TELEBIRR", "", "2026-10-03 11:45:00")
        text, keyboard = format_receipt_card(tx)
        self.assertIn("✅ ሽያጭ ተመዝግቧል!", text)
        self.assertIn("📦 ዕቃ: ኬክ (2)", text)
        self.assertIn("💰 ዋጋ: 800 ብር", text)
        self.assertIn("📱 ክፍያ: ቴሌብር (telebirr)", text)
        self.assertIn("መስከረም 23, 2019 | 02:45 PM", text)  # stored in UTC, shown in local time
        self.assertEqual([b["callback_data"] for b in keyboard[0]], ["edit_1", "undo_1"])

    def test_receipt_in_foreign_currency(self):
        tx = TransactionRecord(2, 999, "EXPENSE", 50.0, "ስፖቲፋይ [USD]", "CASH", "", "2026-10-03 11:45:00")
        self.assertIn("💰 ዋጋ: 50 USD", format_receipt_card(tx)[0])

    def test_nightly_report(self):
        summary = DailySummaryRecord(1, 999, "2026-10-03", total_income=4250.0, total_expense=1800.0,
                                     net_profit=2450.0, telebirr_total=3100.0, cash_total=1150.0)
        expenses = [{"item": "ማሸጊያ", "amount": 350.0}, {"item": "ጥሬ እቃ", "amount": 1450.0}]
        text, keyboard = format_nightly_closing_report(summary, expenses, growth_pct=15.0)
        self.assertIn("📊 የዛሬው የሂሳብ መዝገብ (መስከረም 23)", text)
        self.assertIn("🟢 ጠቅላላ ገቢ:       4,250 ብር", text)
        self.assertIn("🔴 ጠቅላላ ወጪ:       1,800 ብር", text)
        self.assertIn("💎 የተጣራ ትርፍ:     +2,450 ብር", text)
        self.assertIn("15% ጨምሯል", text)
        self.assertEqual(keyboard[0][0]["callback_data"], "report_week")
