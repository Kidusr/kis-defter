"""
Payment SMS forwarded or pasted to the bot (telebirr, CBE Birr, bank).

Merchants already get an SMS for every mobile-money or bank payment, so forwarding it records the
payment without a voice note. The patterns cover the common English wording ("You have received
ETB 500.00 from ...", "has been credited with ETB ...", "You have transferred ETB ... to ...",
"debited with ETB ...") and should be checked against real messages.
"""
import re
from typing import Optional

from kis_defter.nlp.models import ParsedTransaction, PaymentMethod, TransactionType

_NUMBER = r"([0-9][0-9,]*(?:\.[0-9]{1,2})?)"
_AMOUNT = re.compile(rf"(?:ETB|Birr|ብር)\s*{_NUMBER}|{_NUMBER}\s*(?:ETB|Birr|ብር)", re.IGNORECASE)
_INCOME = re.compile(r"\b(received|credited|deposited|paid to you|has been sent to you)\b|ተቀብለዋል|ገቢ ተደርጓል",
                     re.IGNORECASE)
_EXPENSE = re.compile(r"\b(transferred|sent|paid|debited|withdrawn|purchased|bought)\b|ከፍለዋል|ልከዋል|ወጪ ተደርጓል",
                      re.IGNORECASE)
_PROVIDER = re.compile(r"telebirr|cbe|e-money|account|balance|transaction|ቴሌብር", re.IGNORECASE)
_TELEBIRR = re.compile(r"telebirr|e-money|ቴሌብር", re.IGNORECASE)
_PARTY = re.compile(r"\b(?:from|to)\s+([A-Z][A-Za-z.'-]+(?:\s+[A-Z][A-Za-z.'-]+){0,2})")
_TXN_ID = re.compile(
    r"\b(?:transaction (?:number|id|no\.?)|txn ?id|ref(?:erence)?(?: no\.?)?)\s*(?:is|:)?\s*([A-Z0-9]{6,})",
    re.IGNORECASE,
)


def looks_like_payment_sms(text: str) -> bool:
    has_direction = _INCOME.search(text) or _EXPENSE.search(text)
    return bool(_AMOUNT.search(text) and has_direction and _PROVIDER.search(text))


def parse_payment_sms(text: str) -> Optional[ParsedTransaction]:
    if not looks_like_payment_sms(text):
        return None
    match = _AMOUNT.search(text)
    amount = float((match.group(1) or match.group(2)).replace(",", ""))

    # The first direction word decides: "You have received ... balance after the transfer ..." is income.
    income, expense = _INCOME.search(text), _EXPENSE.search(text)
    is_income = income is not None and (expense is None or income.start() < expense.start())

    method = PaymentMethod.TELEBIRR if _TELEBIRR.search(text) else PaymentMethod.CBE_BIRR
    label = "telebirr" if method is PaymentMethod.TELEBIRR else "ባንክ"
    party, txn = _PARTY.search(text), _TXN_ID.search(text)
    item = f"{label} ({party.group(1)})" if party else f"{label} ክፍያ"
    if txn:
        item += f" #{txn.group(1)}"

    return ParsedTransaction(
        transaction_type=TransactionType.INCOME if is_income else TransactionType.EXPENSE,
        amount=amount,
        item_description=item,
        payment_method=method,
        raw_transcript=text.strip()[:500],
        confidence=0.95,
        payment_detected=True,
    )
