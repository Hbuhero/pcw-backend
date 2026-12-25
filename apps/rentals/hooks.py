"""How rentals ask about recorded work without importing the work log above them.

The app that owns the work log fills this in from its ``AppConfig.ready()``, the
same inversion ``apps.core.hooks`` uses. An unfilled hook raises: answering "no
work" by default would let a worked rental be cancelled.
"""

from datetime import date
from typing import Protocol

from django.core.exceptions import ImproperlyConfigured

from apps.rentals.models import HirePeriod, Rental


class WorkLog(Protocol):
    def has_work(self, *, rental: Rental) -> bool:
        """Whether anything chargeable or reported was recorded on the rental."""
        ...

    def first_work_after(self, *, rental: Rental, day: date) -> date | None:
        """The earliest day after ``day`` holding recorded work, if any."""
        ...

    def first_billable_day_after(self, *, period: HirePeriod, day: date) -> date | None:
        """The earliest day after ``day``, within the hire, that its machine is billed for."""
        ...


_work_log: WorkLog | None = None


def set_work_log(provider: WorkLog | None) -> None:
    """Register the work log (called once, by the app that owns it)."""
    global _work_log
    _work_log = provider


def work_log() -> WorkLog:
    if _work_log is None:
        raise ImproperlyConfigured("No work log is registered; rentals cannot check for recorded work.")
    return _work_log
