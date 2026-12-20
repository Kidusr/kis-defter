"""Types produced by the transaction parser."""
from dataclasses import dataclass
from enum import Enum
from typing import Any, Dict, Optional

UNKNOWN_ITEM = "ዕቃ / አገልግሎት"  # "goods / service", used when no item was mentioned


class TransactionType(str, Enum):
    INCOME = "INCOME"
    EXPENSE = "EXPENSE"

    @property
    def amharic_label(self) -> str:
        return "ሽያጭ (ገቢ)" if self is TransactionType.INCOME else "ወጪ"


class PaymentMethod(str, Enum):
    CASH = "CASH"
    TELEBIRR = "TELEBIRR"
    CBE_BIRR = "CBE_BIRR"

    @property
    def amharic_label(self) -> str:
        return {
            PaymentMethod.CASH: "ጥሬ ገንዘብ (Cash)",
            PaymentMethod.TELEBIRR: "ቴሌብር (telebirr)",
            PaymentMethod.CBE_BIRR: "ባንክ / ሲቢኢ (CBE)",
        }[self]


@dataclass
class ParsedTransaction:
    transaction_type: TransactionType
    amount: float
    item_description: str
    quantity: Optional[int] = None
    payment_method: PaymentMethod = PaymentMethod.CASH
    raw_transcript: str = ""
    confidence: float = 1.0
    payment_detected: bool = False  # False when the payment method is only the cash default

    @property
    def item_detected(self) -> bool:
        return self.item_description not in ("", UNKNOWN_ITEM)

    def to_dict(self) -> Dict[str, Any]:
        return {
            "transaction_type": self.transaction_type.value,
            "amount": self.amount,
            "item_description": self.item_description,
            "quantity": self.quantity,
            "payment_method": self.payment_method.value,
            "raw_transcript": self.raw_transcript,
            "confidence": self.confidence,
        }
