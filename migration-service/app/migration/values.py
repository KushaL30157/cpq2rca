"""Parsing helpers for Bulk API CSV values (always strings; empty string = null)."""
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation


def text(v) -> str | None:
    if v is None:
        return None
    v = str(v).strip()
    return v or None


def boolean(v) -> bool:
    return str(v).strip().lower() == "true"


def number(v) -> Decimal | None:
    v = text(v)
    if v is None:
        return None
    try:
        parsed = Decimal(v)
        return parsed if parsed.is_finite() else None
    except InvalidOperation:
        return None


def day(v) -> date | None:
    v = text(v)
    return date.fromisoformat(v[:10]) if v else None


def fmt(d: Decimal | None) -> str | None:
    """Decimal -> plain string for CSV ('90', '324.5'), no exponent."""
    if d is None:
        return None
    s = format(d.normalize(), "f")
    return s


def add_months_minus_day(start: date, months: int) -> date:
    """start + months - 1 day, e.g. 2026-12-01 + 12 -> 2027-11-30 (D-53)."""
    m = start.month - 1 + months
    y, m = start.year + m // 12, m % 12 + 1
    # clamp the day for short months
    for d in (start.day, 30, 29, 28):
        try:
            return date(y, m, d) - timedelta(days=1)
        except ValueError:
            continue
    raise ValueError("invalid date")
