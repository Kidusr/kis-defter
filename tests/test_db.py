from kis_defter.db.database import local_today
from kis_defter.nlp.models import ParsedTransaction, PaymentMethod, TransactionType

from support import LedgerTestCase


def entry(kind, amount, item, method=PaymentMethod.CASH):
    return ParsedTransaction(kind, amount, item, None, method)


class TestRepository(LedgerTestCase):
    def test_merchant_is_created_once(self):
        first = self.repo.get_or_create_merchant(1, "ቴዲ ኪዮስክ")
        again = self.repo.get_or_create_merchant(1, "another name")
        self.assertEqual((first.business_name, again.business_name), ("ቴዲ ኪዮስክ", "ቴዲ ኪዮስክ"))
        self.assertEqual(self.repo.list_merchant_ids(), [1])

    def test_log_update_and_delete(self):
        record = self.repo.log_transaction(self.merchant_id, entry(TransactionType.INCOME, 800.0, "ኬክ (2)"))
        self.assertIsNotNone(record.created_at)

        updated = self.repo.update_transaction(record.id, self.merchant_id, amount=900.0, raw_transcript="ignored")
        self.assertEqual(updated.amount, 900.0)
        self.assertEqual(updated.raw_transcript, "")  # only the editable fields can change

        self.assertTrue(self.repo.delete_transaction(record.id, self.merchant_id))
        self.assertFalse(self.repo.delete_transaction(record.id, self.merchant_id))

    def test_daily_summary_and_growth(self):
        today = local_today()
        self.repo.log_transaction(self.merchant_id, entry(TransactionType.INCOME, 3100.0, "ኬክ", PaymentMethod.TELEBIRR))
        self.repo.log_transaction(self.merchant_id, entry(TransactionType.INCOME, 1150.0, "ዳቦ"))
        self.repo.log_transaction(self.merchant_id, entry(TransactionType.EXPENSE, 350.0, "ማሸጊያ"))
        self.repo.log_transaction(self.merchant_id,
                                  entry(TransactionType.EXPENSE, 1450.0, "ጥሬ እቃ", PaymentMethod.TELEBIRR))

        summary = self.repo.compute_daily_summary(self.merchant_id, today)
        self.assertEqual((summary.total_income, summary.total_expense, summary.net_profit), (4250.0, 1800.0, 2450.0))
        self.assertEqual((summary.telebirr_total, summary.cash_total), (3100.0, 1150.0))

        with self.repo.db.get_connection() as conn:
            conn.execute("INSERT INTO daily_summaries (merchant_id, summary_date, net_profit) "
                         "VALUES (?, date(?, '-1 day'), 2000)", (self.merchant_id, today))
        self.assertEqual(self.repo.get_profit_growth_percentage(self.merchant_id, today), 22.5)
