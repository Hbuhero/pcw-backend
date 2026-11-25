"""PCW's day-unit rules, hard-coded for v1; make them settings when another company needs different ones.

A shift (day or night) under 5h is half a day; 5h–8h is a full day. Hours
beyond a shift are extension: extensions are pooled over many days, every 8h
is a day, and the remainder is judged like a shift.
"""

from decimal import Decimal

SHIFT_MINUTES = 480
HALF_DAY_BELOW_MINUTES = 300

HALF = Decimal("0.5")
FULL = Decimal("1")


def shift_units(minutes: int) -> Decimal:
    """Units for one shift's normal minutes: 0, half or full."""
    if minutes <= 0:
        return Decimal("0")
    return HALF if minutes < HALF_DAY_BELOW_MINUTES else FULL


def day_units(*, day_minutes: int, night_minutes: int) -> Decimal:
    """Units for a reported day, judging the day and night shifts separately."""
    return shift_units(day_minutes) + shift_units(night_minutes)


def extension_days(total_minutes: int) -> Decimal:
    """Convert pooled extension minutes: 26h → 3 days + a 2h remainder (half) = 3.5."""
    full_days, remainder = divmod(max(total_minutes, 0), SHIFT_MINUTES)
    return Decimal(full_days) + shift_units(remainder)
