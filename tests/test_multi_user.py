"""Merchants share one bot and one database but must only ever see and change their own data."""
import threading

from support import LedgerTestCase

A, B = 1001, 2002


class TestMerchantIsolation(LedgerTestCase):
    def test_reports_and_debts_are_separate(self):
        self.say("ሁለት ኬክ በ800 ብር ሸጥኩ", A)
        self.say("ሶስት ዳቦ በ90 ብር ሸጥኩ", B)
        self.say("አበበ 500 ብር ዱቤ ወሰደ", A)
        self.say("አበበ 100 ብር ዱቤ ወሰደ", B)  # same customer name at a different shop

        week_a = self.bot.period_report(A, "week")["text"]
        self.assertIn("800", week_a)
        self.assertNotIn("90 ብር", week_a)
        self.assertNotIn("800", self.bot.period_report(B, "week")["text"])
        self.assertEqual(self.repo.debt_balance(A, "አበበ"), 500.0)
        self.assertEqual(self.repo.debt_balance(B, "አበበ"), 100.0)
        self.assertNotIn("ኬክ", self.bot.nightly_report(B)[0])

    def test_cannot_act_on_another_merchants_entries(self):
        tx = self.say("ሁለት ኬክ በ800 ብር ሸጥኩ", A).transaction
        debt_reply = self.say("አበበ 500 ብር ዱቤ ወሰደ", A)
        debt_entry_id = int(debt_reply.keyboard[0][0]["callback_data"].split("_")[1])

        # B sends A's ids, as a forged button press would.
        self.assertFalse(self.bot.undo_transaction(B, tx.id)[0])
        self.assertFalse(self.say("1 ብር", B, edit_tx_id=tx.id).ok)
        self.assertFalse(self.bot.set_transaction_type(B, tx.id, "EXPENSE")[0])
        self.assertIn("አልተገኘም", self.bot.undo_debt_entry(B, debt_entry_id))
        self.assertEqual(self.bot.undo_last(B), "ምንም የሚሰረዝ ግብይት የለም።")
        self.assertIn("ምንም ዱቤ የለበትም", self.bot.settle_debt(B, "አበበ"))

        unchanged = self.repo.get_transaction(tx.id, A)
        self.assertEqual((unchanged.amount, unchanged.transaction_type), (800.0, "INCOME"))
        self.assertEqual(self.repo.debt_balance(A, "አበበ"), 500.0)
        self.assertIsNone(self.repo.get_transaction(tx.id, B))

    def test_concurrent_merchants_do_not_mix(self):
        merchants = list(range(3001, 3009))
        entries = 25
        errors = []

        def record_sales(merchant):
            try:
                for i in range(entries):
                    self.say(f"ዳቦ በ{merchant % 100 + i} ብር ሸጥኩ", merchant)
                    if i % 5 == 0:
                        self.say(f"ደንበኛ{merchant} 10 ብር ዱቤ ወሰደ", merchant)
            except Exception as exc:
                errors.append(exc)

        threads = [threading.Thread(target=record_sales, args=(m,)) for m in merchants]
        for t in threads:
            t.start()
        for t in threads:
            t.join()

        self.assertEqual(errors, [])
        for m in merchants:
            txs = self.repo.get_transactions_between(m, "2000-01-01", "2100-01-01")
            self.assertEqual(len(txs), entries)
            self.assertEqual(sum(t.amount for t in txs), sum(m % 100 + i for i in range(entries)))
            self.assertEqual([d["customer"] for d in self.repo.open_debts(m)], [f"ደንበኛ{m}"])
            self.assertEqual(self.repo.debt_balance(m, f"ደንበኛ{m}"), 50.0)
