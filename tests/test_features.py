"""Corrections, sale/expense confirmation, credit, forwarded payment SMS and period reports."""
from kis_defter.nlp.debt import parse_debt
from kis_defter.nlp.sms import parse_payment_sms

from support import LedgerTestCase


class TestTransactions(LedgerTestCase):
    def test_sale_is_logged_with_receipt(self):
        reply = self.say("ሁለት ኬክ በ800 ብር በቴሌብር ተሸጠ")
        self.assertEqual(reply.kind, "transaction")
        self.assertEqual((reply.parsed.amount, reply.parsed.payment_method.value), (800.0, "TELEBIRR"))
        self.assertIn("ኬክ (2)", reply.text)

    def test_message_without_amount_is_not_logged(self):
        reply = self.say("ሰላም እንዴት ነህ")
        self.assertEqual(reply.kind, "invalid")
        self.assertIsNone(self.repo.get_last_transaction(self.merchant_id))

    def test_edit_changes_only_what_was_said(self):
        tx = self.say("ሁለት ኬክ በስምንት መቶ ብር በቴሌብር ሸጥኩ").transaction
        reply = self.say("900 ብር", edit_tx_id=tx.id)
        self.assertEqual(reply.kind, "edit")
        updated = self.repo.get_transaction(tx.id, self.merchant_id)
        self.assertEqual((updated.amount, updated.payment_method, updated.item_description),
                         (900.0, "TELEBIRR", "ኬክ (2)"))

    def test_unclear_type_offers_buttons(self):
        reply = self.say("ቡና 50 ብር")
        tx_id = reply.transaction.id
        self.assertIn(f"type_{tx_id}_EXPENSE", [b["callback_data"] for row in reply.keyboard for b in row])
        self.bot.set_transaction_type(self.merchant_id, tx_id, "EXPENSE")
        self.assertEqual(self.repo.get_transaction(tx_id, self.merchant_id).transaction_type, "EXPENSE")

    def test_undo(self):
        tx = self.say("ቡና በ50 ብር ሸጥኩ").transaction
        self.assertTrue(self.bot.undo_transaction(self.merchant_id, tx.id)[0])
        self.assertFalse(self.bot.undo_transaction(self.merchant_id, tx.id)[0])

    def test_period_report_and_undo_last(self):
        self.say("ሁለት ኬክ በ800 ብር በቴሌብር ሸጥኩ")
        self.say("ማሸጊያ በ350 ብር በካሽ ገዛሁ")
        report = self.bot.period_report(self.merchant_id, "week")
        self.assertIn("+450 ብር", report["text"])
        self.assertTrue(report["csv"].startswith("\ufeff".encode("utf-8")))
        self.assertTrue(report["chart"].startswith(b"\x89PNG"))
        self.assertIn("ማሸጊያ", self.bot.undo_last(self.merchant_id))
        self.assertIn("+800 ብር", self.bot.period_report(self.merchant_id, "week")["text"])


class TestCredit(LedgerTestCase):
    def test_running_balance(self):
        self.assertEqual(self.say("አበበ 500 ብር ዱቤ ወሰደ").kind, "debt")
        self.say("አበበ ሁለት መቶ ብር መለሰ")
        self.assertEqual(self.repo.debt_balance(self.merchant_id, "አበበ"), 300.0)
        self.assertIn("አበበ: 300 ብር", self.bot.debts_overview(self.merchant_id)[0])
        self.say("አበበ 300 ብር ዱቤ ከፈለ")
        self.assertEqual(self.repo.open_debts(self.merchant_id), [])

    def test_first_name_matches_full_name_and_settle_button(self):
        self.say("አበበ ከበደ 500 ብር ዱቤ ወሰደ")
        self.say("አበበ 200 ብር መለሰ")
        self.assertEqual(self.repo.debt_balance(self.merchant_id, "አበበ ከበደ"), 300.0)
        text, keyboard = self.bot.debt_detail(self.merchant_id, "አበበ ከበደ")
        self.assertIn("ቀሪ እዳ: 300 ብር", text)
        self.assertEqual(keyboard[0][0]["callback_data"], "dpay_አበበ ከበደ")
        self.bot.settle_debt(self.merchant_id, "አበበ ከበደ")
        self.assertEqual(self.repo.open_debts(self.merchant_id), [])

    def test_nightly_report_lists_open_debts(self):
        self.say("ሁለት ኬክ በ800 ብር ሸጥኩ")
        self.say("ሰላም 1000 ብር ዱቤ ወሰደች")
        text, keyboard = self.bot.nightly_report(self.merchant_id)
        self.assertIn("📒 ዱቤ: 1 ሰዎች · 1,000 ብር", text)
        self.assertIn("debts", [b["callback_data"] for row in keyboard for b in row])

    def test_parser_ignores_sales(self):
        self.assertIsNone(parse_debt("ሁለት ኬክ በ800 ብር ሸጥኩ"))
        self.assertEqual(parse_debt("አበበ ከበደ በአምስት መቶ ብር ዱቤ ወሰደ").customer, "አበበ ከበደ")


class TestPaymentSms(LedgerTestCase):
    def test_incoming_telebirr(self):
        sms = ("Dear Customer, You have received ETB 1,250.00 from Abebe Kebede(2519****5678) on 20/12/2026. "
               "Your transaction number is DCK7H2L9QX. Your current E-Money Account balance is ETB 3,410.00.")
        tx = parse_payment_sms(sms)
        self.assertEqual((tx.transaction_type.value, tx.amount, tx.payment_method.value),
                         ("INCOME", 1250.0, "TELEBIRR"))
        self.assertEqual(tx.item_description, "telebirr (Abebe Kebede) #DCK7H2L9QX")

    def test_bank_debit(self):
        tx = parse_payment_sms("Dear Customer your Account 1****4321 has been debited with ETB 400.00. CBE")
        self.assertEqual((tx.transaction_type.value, tx.amount, tx.payment_method.value),
                         ("EXPENSE", 400.0, "CBE_BIRR"))

    def test_ordinary_message_is_not_an_sms(self):
        self.assertIsNone(parse_payment_sms("ሰላም ነህ ዛሬ 500 ብር ይዘህ ና"))
