import unittest
from kis_defter.nlp.normalizer import normalize_homophones, parse_geez_number, replace_geez_numerals
from kis_defter.nlp.models import TransactionType, PaymentMethod
from kis_defter.nlp.intent import IntentClassifier
from kis_defter.nlp.parser import AmharicTransactionParser


class TestAmharicNLP(unittest.TestCase):
    def setUp(self):
        self.parser = AmharicTransactionParser()
        self.classifier = IntentClassifier()

    def test_homophone_normalization(self):
        self.assertEqual(normalize_homophones("ሐምሌ ኃይል"), "ሀምሌ ሃይል")
        self.assertEqual(normalize_homophones("ሠላሳ ሦስት"), "ሰላሳ ሶስት")
        self.assertEqual(normalize_homophones("ዐስር ዓመት"), "አስር ኣመት")
        self.assertEqual(normalize_homophones("ፀጉር"), "ጸጉር")

    def test_geez_numerals(self):
        self.assertEqual(parse_geez_number("፩"), 1)
        self.assertEqual(parse_geez_number("፲"), 10)
        self.assertEqual(parse_geez_number("፲፭"), 15)
        self.assertEqual(parse_geez_number("፻"), 100)
        self.assertEqual(parse_geez_number("፫፻፶"), 350)
        self.assertEqual(replace_geez_numerals("ዋጋው ፭ መቶ ብር"), "ዋጋው 5 መቶ ብር")

    def test_income_parsing(self):
        text = "ሁለት ኬክ በ800 ብር በቴሌብር ተሸጠ"
        res = self.parser.parse(text)
        self.assertEqual(res.transaction_type, TransactionType.INCOME)
        self.assertEqual(res.amount, 800.0)
        self.assertEqual(res.payment_method, PaymentMethod.TELEBIRR)
        self.assertIn("ኬክ", res.item_description)
        self.assertEqual(res.quantity, 2)

    def test_expense_parsing(self):
        text = "ማሸጊያ በ350 ብር በካሽ ገዛሁ"
        res = self.parser.parse(text)
        self.assertEqual(res.transaction_type, TransactionType.EXPENSE)
        self.assertEqual(res.amount, 350.0)
        self.assertEqual(res.payment_method, PaymentMethod.CASH)
        self.assertIn("ማሸጊያ", res.item_description)

    def test_cbe_parsing(self):
        text = "3 ሸሚዝ በ1500 ብር በባንክ ሸጥኩ"
        res = self.parser.parse(text)
        self.assertEqual(res.transaction_type, TransactionType.INCOME)
        self.assertEqual(res.amount, 1500.0)
        self.assertEqual(res.payment_method, PaymentMethod.CBE_BIRR)
        self.assertIn("ሸሚዝ", res.item_description)
        self.assertEqual(res.quantity, 3)

    def test_small_sale(self):
        text = "ቡና በ50 ብር ተሸጠ"
        res = self.parser.parse(text)
        self.assertEqual(res.transaction_type, TransactionType.INCOME)
        self.assertEqual(res.amount, 50.0)
        self.assertEqual(res.payment_method, PaymentMethod.CASH)
        self.assertIn("ቡና", res.item_description)

    def test_spoken_numbers(self):
        cases = [
            ("ማሸጊያ በሶስት መቶ ሃምሳ ብር በካሽ ገዛሁ", 350.0, None),
            ("ሶስት ሸሚዝ በአንድ ሺ አምስት መቶ ብር በባንክ ሸጥኩ", 1500.0, 3),
            ("ጥሬ እቃ በአንድ ሺ አራት መቶ ሀምሳ ብር በቴሌብር ከፈልኩ", 1450.0, None),
            ("ዳቦ በሃያ አምስት ብር ሸጥኩ", 25.0, None),
            ("ሁለት ኬክ በስምንት መቶ ብር በቴሌብር ተሸጠ", 800.0, 2),
            ("ስኳር በሁለት ሺ ብር ገዛሁ", 2000.0, None),
            ("ሻይ በአስራ አምስት ብር ተሸጠ", 15.0, None),
            ("አስር ዳቦ በመቶ ሃምሳ ብር ሸጥኩ", 150.0, 10),
            ("ሁለት መቶ ሺ ብር ተቀበልኩ", 200000.0, None),
            ("ሶስት ሊትር ዘይት በሰባት መቶ ሀያ ብር ገዛሁ", 720.0, 3),
            ("በ2 ሺ ብር ሸጥኩ", 2000.0, None),
        ]
        for text, amount, quantity in cases:
            with self.subTest(text=text):
                res = self.parser.parse(text)
                self.assertEqual(res.amount, amount)
                self.assertEqual(res.quantity, quantity)

    def test_spoken_verb_forms_and_glued_currency(self):
        # Transcripts the speech model produced for real voice notes.
        res = self.parser.parse("በ355 በካሽ ገዛው")                       # spoken form of ገዛሁ
        self.assertEqual((res.transaction_type, res.amount), (TransactionType.EXPENSE, 355.0))
        res = self.parser.parse("ለምሳ በቴሌብር መቶ አምሳብር ከፈልኩ")          # አምሳ = 50, glued to ብር
        self.assertEqual((res.transaction_type, res.amount, res.payment_method),
                         (TransactionType.EXPENSE, 150.0, PaymentMethod.TELEBIRR))
        res = self.parser.parse("ዛሬ ጠዋት 1 መኪና በስድስት ሚሊዮን ሸጥቁ")       # misheard ሸጥኩ, filler words
        self.assertEqual((res.transaction_type, res.amount, res.quantity), (TransactionType.INCOME, 6_000_000.0, 1))
        self.assertNotIn("ዛሬ", res.item_description)
        self.assertNotIn("ሸጥቁ", res.item_description)

    def test_no_verb_is_flagged_as_uncertain(self):
        res = self.parser.parse("ቡና 50 ብር")
        self.assertLess(res.confidence, 0.6)

    def test_customer_paid_is_a_sale(self):
        res = self.parser.parse("ቃሉ ለፍርፍር 250 ብር ከፍለ")
        self.assertEqual((res.transaction_type, res.amount), (TransactionType.INCOME, 250.0))
        self.assertNotIn("ከፍለ", res.item_description)

    def test_foreign_currency_is_tagged(self):
        res = self.parser.parse("ለስፖቲፋይ 50 ዶላር ከፈልኩ")
        self.assertEqual((res.transaction_type, res.amount), (TransactionType.EXPENSE, 50.0))
        self.assertTrue(res.item_description.endswith("[USD]"))
        self.assertNotIn("ዶላር", res.item_description)


if __name__ == "__main__":
    unittest.main()
