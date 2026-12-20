"""Gregorian to Ethiopian calendar conversion and Amharic date formatting."""
from datetime import datetime
from typing import Tuple

ETHIOPIAN_MONTHS = [
    "", "መስከረም", "ጥቅምት", "ኅዳር", "ታኅሣሥ", "ጥር", "የካቲት",
    "መጋቢት", "ሚያዝያ", "ግንቦት", "ሰኔ", "ሐምሌ", "ነሐሴ", "ጳጉሜን",
]

# One year before the Ethiopian epoch (JDN 1724221, 1 Meskerem year 1), so that the leap day falls at the
# end of each 4-year cycle in the arithmetic below.
_ETHIOPIAN_EPOCH_JDN = 1723856


def gregorian_to_ethiopian(year: int, month: int, day: int) -> Tuple[int, int, int]:
    """Convert a Gregorian date to (year, month, day) in the Ethiopian calendar via the Julian day number."""
    a = (14 - month) // 12
    y = year + 4800 - a
    m = month + 12 * a - 3
    jdn = day + (153 * m + 2) // 5 + 365 * y + y // 4 - y // 100 + y // 400 - 32045

    # The Ethiopian calendar has twelve 30-day months and a 13th month of 5 or 6 days, in 4-year cycles.
    r = (jdn - _ETHIOPIAN_EPOCH_JDN) % 1461
    n = r % 365 + 365 * (r // 1460)
    eth_year = 4 * ((jdn - _ETHIOPIAN_EPOCH_JDN) // 1461) + r // 365 - r // 1460
    return eth_year, n // 30 + 1, n % 30 + 1


def format_amharic_date_only(dt: datetime) -> str:
    """'መስከረም 23'"""
    _, month, day = gregorian_to_ethiopian(dt.year, dt.month, dt.day)
    return f"{ETHIOPIAN_MONTHS[month]} {day}"


def format_amharic_datetime(dt: datetime) -> str:
    """'መስከረም 23, 2019 | 02:45 PM'"""
    year, month, day = gregorian_to_ethiopian(dt.year, dt.month, dt.day)
    return f"{ETHIOPIAN_MONTHS[month]} {day}, {year} | {dt.strftime('%I:%M %p')}"
