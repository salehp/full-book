"""Small helpers for money, dates and the words shown in evidence."""

from __future__ import annotations

import calendar
import re
from datetime import date


def dollars(cents: int) -> float:
    """Whole cents to a dollar amount with two decimal places."""
    return round(cents / 100, 2)


def to_cents(amount: float) -> int:
    return round(amount * 100)


def money(cents: int) -> str:
    """214_000_00 -> "$214,000"; 981_250 -> "$9,812.50"; negatives get a minus sign."""
    sign = "-" if cents < 0 else ""
    whole, part = divmod(abs(cents), 100)
    if part == 0:
        return f"{sign}${whole:,}"
    return f"{sign}${whole:,}.{part:02d}"


def percent(fraction: float, places: int = 1) -> str:
    """0.056 -> "5.6%"."""
    return f"{fraction * 100:.{places}f}%"


def long_date(d: date) -> str:
    """2027-01-20 -> "January 20, 2027"."""
    return f"{calendar.month_name[d.month]} {d.day}, {d.year}"


def slug(text: str) -> str:
    """ "Larkspur Securities" -> "larkspur-securities"."""
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")


def shift_months(d: date, months: int) -> date:
    """Move a date by whole months. The day is pulled back if the month is shorter."""
    index = d.year * 12 + (d.month - 1) + months
    year, month = divmod(index, 12)
    month += 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def plural(count: int, word: str) -> str:
    return f"{count} {word}" if count == 1 else f"{count} {word}s"
