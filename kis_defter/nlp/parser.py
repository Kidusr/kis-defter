"""
Turns a transcript into a transaction: type, amount, quantity, item and payment method.

Example: "ሁለት ኬክ በስምንት መቶ ብር በቴሌብር ሸጥኩ" becomes a sale of 2 ኬክ for 800 birr paid by telebirr.
"""
import re
from typing import List, Optional, Tuple

from kis_defter.nlp.intent import IntentClassifier, verb_type
from kis_defter.nlp.models import UNKNOWN_ITEM, ParsedTransaction, PaymentMethod
from kis_defter.nlp.normalizer import AMHARIC_NUMBER_WORDS, clean_amharic_text, number_words_to_digits

# Words about when or who rather than what; never part of an item name.
FILLER_WORDS = {
    'ዛሬ', 'ጠዋት', 'ማታ', 'ምሽት', 'ከሰአት', 'ቀን', 'ትናንት', 'ትላንት', 'ትላንትና', 'ትናንትና', 'አሁን',
    'እኔ', 'እኛ', 'ደግሞ', 'ደሞ', 'እና', 'ና', 'ብቻ', 'ነው', 'ነበር', 'ለደንበኛ', 'ደንበኛ',
}

# Verb forms the stem matcher does not cover but which should still be dropped from item names.
ACTION_WORDS = {'ገባ', 'የገባ', 'ተገዛ', 'ተከፈለ', 'የተከፈለ', 'ወጣ', 'የወጣ', 'የሰጠሁት'}

CURRENCY_WORDS = {'ብር', 'አብር', 'ETB', 'birr'}
LONE_PREPOSITIONS = {'በ', 'ለ', 'የ', 'ከ'}

# An amount in another currency keeps its number, and the item is tagged with the currency code.
FOREIGN_CURRENCIES = [({"ዶላር", "dollar", "dollars", "USD", "usd"}, "USD"), ({"ዩሮ", "euro", "EUR"}, "EUR")]

_NUMBER = r'([0-9]+(?:,[0-9]{3})*(?:\.[0-9]+)?)'
# Tried in order: a number followed by a currency word is the most reliable sign of a price, then a
# number after በ ("for"), then any number.
_AMOUNT_PATTERNS = [
    re.compile(rf'በ?\s*{_NUMBER}\s*(?:ብር|ETB|birr)', re.IGNORECASE),
    re.compile(rf'በ\s*{_NUMBER}'),
    re.compile(rf'\b{_NUMBER}\b'),
]
_CURRENCY = re.compile(r'\b(?:ብር|ETB|birr)\b', re.IGNORECASE)

_PAYMENT_PATTERNS = [
    (PaymentMethod.TELEBIRR, re.compile(r'(?:በ\s*)?(?:ቴሌ\s*ብር|telebirr)', re.IGNORECASE)),
    (PaymentMethod.CBE_BIRR, re.compile(r'(?:በ\s*)?(?:ሲቢኢ\s*ብር|ሲቢኢ|ንግድ\s*ባንክ|ባንክ|cbe\s*birr|cbe)', re.IGNORECASE)),
    (PaymentMethod.CASH, re.compile(r'(?:በ\s*)?(?:ጥሬ\s*ገንዘብ|ጥሬ\s*ብር|ካሽ|በእጅ|cash)', re.IGNORECASE)),
]


class AmharicTransactionParser:
    def __init__(self):
        self.intent_classifier = IntentClassifier()

    @staticmethod
    def extract_payment_method(text: str) -> Tuple[PaymentMethod, str, bool]:
        """Return the payment method, the text without it, and whether one was mentioned at all."""
        for method, pattern in _PAYMENT_PATTERNS:
            if pattern.search(text):
                return method, pattern.sub(' ', text), True
        return PaymentMethod.CASH, text, False

    @staticmethod
    def extract_amount(text: str) -> Tuple[float, str]:
        """Return the amount (0 if none) and the text with the amount and currency words removed."""
        for pattern in _AMOUNT_PATTERNS:
            match = pattern.search(text)
            if match:
                remainder = text[:match.start()] + ' ' + text[match.end():]
                return float(match.group(1).replace(',', '')), _CURRENCY.sub(' ', remainder)
        return 0.0, text

    @staticmethod
    def extract_quantity_and_item(text: str) -> Tuple[Optional[int], str]:
        """The first number left in the text is the quantity; the remaining content words are the item."""
        quantity: Optional[int] = None
        item_words: List[str] = []
        for token in text.split():
            if (verb_type(token) or token in ACTION_WORDS or token.lstrip('በ') in ACTION_WORDS
                    or token in FILLER_WORDS or token in CURRENCY_WORDS or token in LONE_PREPOSITIONS):
                continue
            if quantity is None and token.isdigit():
                quantity = int(token)
            elif quantity is None and token in AMHARIC_NUMBER_WORDS:
                quantity = AMHARIC_NUMBER_WORDS[token]
            else:
                item_words.append(token)
        item = re.sub(r'^(በ|ለ|የ)\s+', '', " ".join(item_words).strip())
        return quantity, item or UNKNOWN_ITEM

    def parse(self, raw_transcript: str) -> ParsedTransaction:
        text = number_words_to_digits(clean_amharic_text(raw_transcript))
        tx_type, confidence = self.intent_classifier.classify(text)
        payment, text_without_payment, payment_detected = self.extract_payment_method(text)
        amount, text_without_amount = self.extract_amount(text_without_payment)
        quantity, item = self.extract_quantity_and_item(text_without_amount)

        words = set(text.split())
        currency = next((code for names, code in FOREIGN_CURRENCIES if names & words), None)
        if currency:
            foreign_words = set().union(*(names for names, _ in FOREIGN_CURRENCIES))
            item = " ".join(t for t in item.split() if t not in foreign_words) or item
            item = f"{item} [{currency}]"
        if quantity and f"({quantity})" not in item:
            item = f"{item} ({quantity})"

        return ParsedTransaction(
            transaction_type=tx_type,
            amount=amount,
            item_description=item,
            quantity=quantity,
            payment_method=payment,
            raw_transcript=raw_transcript.strip(),
            confidence=confidence,
            payment_detected=payment_detected,
        )
