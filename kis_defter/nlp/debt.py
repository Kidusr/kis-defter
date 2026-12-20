"""
Credit (ዱቤ) messages.

"አበበ 500 ብር ዱቤ ወሰደ" records that Abebe took 500 birr of goods on credit. "አበበ 300 ብር መለሰ" or
"አበበ 300 ብር ዱቤ ከፈለ" records a repayment.
"""
import re
from dataclasses import dataclass
from typing import Optional

from kis_defter.nlp.normalizer import clean_amharic_text, number_words_to_digits

CREDIT_WORDS = {"ዱቤ", "በዱቤ", "ዱቤውን", "ብድር", "በብድር", "እዳ", "እዳውን", "ዕዳ"}
# "Returned" verbs mark a repayment on their own; "paid" verbs only do so in a message about credit,
# because without a credit word "ከፈለ" is an ordinary sale.
RETURN_STEMS = ("መለሰ", "መለሰች", "መለሱ", "መልሷል")
PAID_STEMS = ("ከፈለ", "ከፈለች", "ከፈሉ", "ተመለሰ", "ተከፈለ", "ከፍሏል", "ከፍላለች")
TAKE_STEMS = ("ወሰደ", "ወሰደች", "ወሰዱ", "ወስዷል", "ወስዳለች", "ገዛ", "ገዛች", "አለበት", "አለባት")
_NOT_A_NAME = CREDIT_WORDS | {"ብር", "አብር", "ETB", "birr", "ዛሬ", "ጠዋት", "ማታ", "ደግሞ", "ዕቃ", "እቃ"}
_AMOUNT = re.compile(r"(?:^|\s)[በለከ]?([0-9]+(?:\.[0-9]+)?)(?=\s|$)")


@dataclass
class DebtEntry:
    customer: str
    amount: float  # positive: taken on credit; negative: paid back

    @property
    def is_repayment(self) -> bool:
        return self.amount < 0


def _starts_with_any(token: str, stems) -> bool:
    return any(token.startswith(s) for s in stems)


def _is_amount(token: str) -> bool:
    bare = token[1:] if token[:1] in ("በ", "ለ", "ከ") else token
    return bare.replace(".", "", 1).isdigit()


def parse_debt(text: str) -> Optional[DebtEntry]:
    """A DebtEntry if the message is about credit, otherwise None."""
    tokens = number_words_to_digits(clean_amharic_text(text)).split()
    mentions_credit = any(t in CREDIT_WORDS or t.startswith("ዱቤ") for t in tokens)
    returned = any(_starts_with_any(t, RETURN_STEMS) for t in tokens)
    if not (mentions_credit or returned):
        return None

    match = _AMOUNT.search(" ".join(tokens))
    if not match:
        return None
    amount = float(match.group(1))
    repayment = returned or any(_starts_with_any(t, PAID_STEMS) for t in tokens)

    name = [t for t in tokens
            if not _is_amount(t) and t not in _NOT_A_NAME and not t.startswith("ዱቤ")
            and not _starts_with_any(t, RETURN_STEMS + PAID_STEMS + TAKE_STEMS)]
    customer = " ".join(name[:2])  # a first name, optionally followed by the father's name
    if not customer:
        return None
    return DebtEntry(customer=customer, amount=-amount if repayment else amount)
