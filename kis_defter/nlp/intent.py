"""
Sale or expense, decided from the verb.

Verbs are matched by stem rather than exact spelling because speech and the speech model produce many
forms of the same verb: ገዛሁ, ገዛው, ገዛሁኝ, የገዛሁት; ሸጥኩ, ሸጥቁ, ተሸጠ, ሸጥኳቸው.
"""
from typing import Optional, Tuple

from kis_defter.nlp.models import TransactionType
from kis_defter.nlp.normalizer import clean_amharic_text

INCOME, EXPENSE = TransactionType.INCOME, TransactionType.EXPENSE

# Checked in order; the first stem that matches decides. More specific stems come first: ተከፈለኝ
# ("I was paid") and the third-person ከፈለ ("he paid", a customer paying the merchant) must be tested
# before the first-person ከፈል ("I paid").
_STEMS = [
    ("ተከፈለኝ", INCOME), ("ከፈለኝ", INCOME),
    ("ከፈለ", INCOME), ("ከፍለ", INCOME), ("ከፈሉ", INCOME), ("ከፍላለች", INCOME), ("ከፍሏል", INCOME),
    ("ሸጥ", INCOME), ("ሸጠ", INCOME), ("ሸጣ", INCOME), ("ሸጡ", INCOME), ("ሽያጭ", INCOME),
    ("ተቀበል", INCOME), ("ተቀብ", INCOME), ("አገኘሁ", INCOME), ("ገቢ", INCOME), ("አስገባ", INCOME),
    ("ገዛ", EXPENSE), ("ገዝ", EXPENSE), ("ግዥ", EXPENSE), ("ግዢ", EXPENSE),
    ("ከፈል", EXPENSE), ("ከፍያ", EXPENSE), ("ከፍዬ", EXPENSE),
    ("ወጪ", EXPENSE), ("አወጣ", EXPENSE), ("ሰጠሁ", EXPENSE),
]
# Prefixes stripped before matching: የ (relative clause), ተ (passive), እ (first person).
_VERB_PREFIXES = ("የ", "ተ", "እ")

UNCERTAIN = 0.5  # confidence returned when no verb decides the type


def verb_type(token: str) -> Optional[TransactionType]:
    """INCOME or EXPENSE if the token is a sale or purchase verb, otherwise None."""
    forms = [token] + [token[len(p):] for p in _VERB_PREFIXES if token.startswith(p) and len(token) > len(p) + 1]
    for stem, kind in _STEMS:
        if any(form.startswith(stem) for form in forms):
            return kind
    return None


class IntentClassifier:
    def classify(self, text: str) -> Tuple[TransactionType, float]:
        """
        Count sale and purchase verbs and return the majority with a confidence score.

        With no verb, or a tie, the result is INCOME with confidence 0.5 so the caller can ask the merchant.
        """
        kinds = [verb_type(token) for token in clean_amharic_text(text).split()]
        income, expense = kinds.count(INCOME), kinds.count(EXPENSE)
        if income == expense:
            return INCOME, UNCERTAIN
        winner, votes = (INCOME, income) if income > expense else (EXPENSE, expense)
        return winner, round(min(0.99, 0.7 + 0.1 * votes), 2)
