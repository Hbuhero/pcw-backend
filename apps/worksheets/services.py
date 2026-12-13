"""Change a rental's work sheet. Every write locks the sheet and checks its revision.

The revision is an optimistic lock: the editor sends the revision it loaded, and a
mismatch (someone else saved in between) is refused with 10600 instead of silently
overwriting their marks. Commands that change the machines or prices on a rental go
through ``apps.rentals.services`` first — they lock equipment before the rental, the
order every hire writer uses — and only then open the sheet.
"""

import logging
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from datetime import date, timedelta
from decimal import Decimal, InvalidOperation
from typing import NotRequired, TypedDict
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.core.business import require_permission
from apps.core.context import acting_as
from apps.core.exceptions import NotFoundError, ValidationError
from apps.core.validators import validate_rate_amount
from apps.rentals import services as rental_services
from apps.rentals.enums import RentalStatusChoices
from apps.rentals.models import HirePeriod, Rental, RentalItem
from apps.rentals.permissions import MANAGE_RENTALS
from apps.worksheets.enums import BILLABLE_MARKS, DayMarkChoices
from apps.worksheets.models import (
    DayMark,
    DayRemark,
    ExtraHours,
    LineTerms,
    LowbedTrip,
    OffHire,
    SiteMove,
    UnitReturn,
    Worksheet,
)
from apps.worksheets.permissions import MANAGE_WORKDAYS

logger = logging.getLogger(__name__)

MAX_TEXT = 1000
MAX_TRIPS = 1000


class MarkChange(TypedDict):
    item_uid: UUID
    equipment_uid: UUID
    work_date: date
    mark: str | None
    hours: NotRequired[Decimal | None]


class ExtraHoursChange(TypedDict):
    item_uid: UUID
    work_date: date
    hours: Decimal | None


class RateChange(TypedDict):
    item_uid: UUID
    daily_rate: Decimal


# ── Locking and shared rules ─────────────────────────────────────────────────


@contextmanager
def _editing(
    *, actor: AbstractBaseUser, rental_uid: UUID, expected_revision: int | None
) -> Iterator[tuple[Rental, Worksheet]]:
    """In one transaction as ``actor``: lock the rental and its sheet, check the revision,
    and bump it when the block succeeds."""
    with transaction.atomic(), acting_as(actor):
        rental = Rental.objects.select_for_update().filter(uid=rental_uid).first()
        if rental is None:
            raise NotFoundError("Rental not found.", code=10500)
        if rental.status == RentalStatusChoices.CANCELLED.value:
            raise ValidationError("A cancelled rental has no work sheet to change.")
        Worksheet.objects.get_or_create(rental=rental)
        sheet = Worksheet.objects.select_for_update().get(rental=rental)
        if expected_revision is not None and sheet.revision != expected_revision:
            raise ValidationError("The work sheet was changed by someone else. Reload it.", code=10600)
        yield rental, sheet
        sheet.revision += 1
        sheet.save(update_fields=["revision", "updated_at"])


def _line(rental: Rental, item_uid: UUID) -> RentalItem:
    item = rental.items.select_related("equipment", "currency").filter(uid=item_uid).first()
    if item is None:
        raise NotFoundError("Rental line not found on this rental.", code=10601)
    return item


def _units(item: RentalItem) -> dict[UUID, tuple[int, date]]:
    """Each machine that works the line → (equipment pk, the first day it worked it)."""
    units: dict[UUID, tuple[int, date]] = {}
    for period in (
        HirePeriod.objects.filter(rental_item=item).select_related("equipment").order_by("start_date")
    ):
        units.setdefault(period.equipment.uid, (period.equipment_id, period.start_date))
    return units


def _unit(item: RentalItem, equipment_uid: UUID) -> tuple[int, date]:
    unit = _units(item).get(equipment_uid)
    if unit is None:
        raise ValidationError("That machine does not work this rental line.")
    return unit


def _active_equipment_pk(item: RentalItem, on: date) -> int | None:
    covering = list(
        HirePeriod.objects.filter(rental_item=item, start_date__lte=on)
        .filter(Q(end_date__isnull=True) | Q(end_date__gte=on))
        .order_by("start_date", "uid")
        .values_list("equipment_id", flat=True)
    )
    return covering[-1] if covering else None


def _within_rental(rental: Rental, day: date) -> None:
    if type(day) is not date:
        raise ValidationError("Choose a valid date.")
    if day < rental.start_date:
        raise ValidationError(f"{day:%d %b %Y} is before the rental started.")
    if rental.ended_on and day > rental.ended_on:
        raise ValidationError(f"{day:%d %b %Y} is after the rental ended.")


def _off_hire_on(item: RentalItem, day: date) -> bool:
    return (
        OffHire.objects.filter(rental_item=item, start_date__lte=day)
        .filter(Q(end_date__isnull=True) | Q(end_date__gte=day))
        .exists()
    )


def _require_on_hire(item: RentalItem, day: date) -> None:
    if _off_hire_on(item, day):
        raise ValidationError(f"{item.equipment.code} is off hire on {day:%d %b %Y}.")


def _current_or_later(day: date | None, label: str) -> None:
    """Dialog entries are for this month onward; earlier months stay as they were reported."""
    if type(day) is not date:
        raise ValidationError(f"Choose a valid {label}.")
    if day < timezone.localdate().replace(day=1):
        raise ValidationError(f"Choose a {label} in the current month or later.")


def _hours(value, *, minimum: Decimal, maximum: Decimal, label: str) -> Decimal:
    try:
        hours = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValidationError(f"Enter valid {label}.") from error
    if not hours.is_finite() or hours < minimum or hours > maximum or (hours * 2) % 1:
        raise ValidationError(f"Enter {label} from {minimum:g} to {maximum:g} in half-hour steps.")
    return hours.quantize(Decimal("0.1"))


def _text(value: str | None, *, label: str, limit: int = 200) -> str:
    text = (value or "").strip()
    if len(text) > limit:
        raise ValidationError(f"{label} cannot exceed {limit} characters.")
    return text


def _clear_line_days(
    item: RentalItem, start: date, end: date | None, equipment_pk: int | None = None
) -> None:
    """Remove a line's cell values in a span (or for one machine); they are values, not records."""
    span = Q(work_date__gte=start) & (Q(work_date__lte=end) if end else Q())
    moves = Q(moved_on__gte=start) & (Q(moved_on__lte=end) if end else Q())
    marks = DayMark.objects.filter(span, rental_item=item)
    site_moves = SiteMove.objects.filter(moves, rental_item=item)
    if equipment_pk is not None:
        marks, site_moves = (
            marks.filter(equipment_id=equipment_pk),
            site_moves.filter(equipment_id=equipment_pk),
        )
        rows = [*marks, *site_moves]
    else:
        rows = [*marks, *site_moves, *ExtraHours.objects.filter(span, rental_item=item)]
        rows += list(DayRemark.objects.filter(span, rental_item=item))
    for row in rows:
        row.hard_delete()


# ── Grid edits (saved together with "Save changes") ──────────────────────────


def _apply_mark(rental: Rental, item: RentalItem, change: MarkChange) -> None:
    day = change["work_date"]
    equipment_pk, started = _unit(item, change["equipment_uid"])
    existing = DayMark.objects.filter(rental_item=item, equipment_id=equipment_pk, work_date=day).first()
    mark = change.get("mark")
    if mark is None:
        if existing is not None:
            existing.hard_delete()
        return
    if mark not in DayMarkChoices.values():
        raise ValidationError("Choose full day, half day, breakdown or hourly work.")
    _within_rental(rental, day)
    if day < started:
        raise ValidationError(f"The machine starts on this line on {started:%d %b %Y}.")
    _require_on_hire(item, day)

    hours = None
    if mark == DayMarkChoices.HOURLY.value and change.get("hours") not in (None, ""):
        hours = _hours(change["hours"], minimum=Decimal(0), maximum=Decimal(8), label="hours worked")
    if mark in BILLABLE_MARKS:
        # A line bills one machine a day: a new billable mark replaces another machine's.
        for other in DayMark.objects.filter(rental_item=item, work_date=day, mark__in=BILLABLE_MARKS).exclude(
            equipment_id=equipment_pk
        ):
            other.hard_delete()
    if mark == DayMarkChoices.HOURLY.value:
        # Hourly days are short days; they cannot also have hours above eight.
        for extra in ExtraHours.objects.filter(rental_item=item, work_date=day):
            extra.hard_delete()

    row = existing or DayMark(rental_item=item, equipment_id=equipment_pk, work_date=day)
    row.mark, row.hours = mark, hours
    row.save()


def _require_extra_allowed(rental: Rental, item: RentalItem, day: date) -> None:
    _within_rental(rental, day)
    _require_on_hire(item, day)
    if all(started > day for _, started in _units(item).values()):
        raise ValidationError("No machine worked this line yet on that day.")
    if DayMark.objects.filter(rental_item=item, work_date=day, mark=DayMarkChoices.HOURLY.value).exists():
        raise ValidationError("Extra hours are unavailable on an hourly day.")


def _apply_extra_hours(rental: Rental, item: RentalItem, change: ExtraHoursChange) -> None:
    day = change["work_date"]
    existing = ExtraHours.objects.filter(rental_item=item, work_date=day).first()
    if change.get("hours") in (None, "") or Decimal(str(change["hours"])) == 0:
        if existing is not None:
            existing.hard_delete()
        return
    hours = _hours(change["hours"], minimum=Decimal("0.5"), maximum=Decimal(16), label="extra hours")
    _require_extra_allowed(rental, item, day)
    row = existing or ExtraHours(rental_item=item, work_date=day)
    row.hours = hours
    row.save()


def save_cells(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int,
    marks: Sequence[MarkChange] = (),
    extra_hours: Sequence[ExtraHoursChange] = (),
    rates: Sequence[RateChange] = (),
) -> Worksheet:
    """Apply the grid's unsaved edits as one change: marks first, then extra hours, then rates."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    if not marks and not extra_hours and not rates:
        raise ValidationError("There are no changes to save.")
    with transaction.atomic(), acting_as(actor):
        if rates:
            rental_services.update_rental(
                actor=actor,
                uid=rental_uid,
                supplied_fields=frozenset(),
                items=[{"uid": rate["item_uid"], "agreed_daily_rate": rate["daily_rate"]} for rate in rates],
            )
        with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (
            rental,
            sheet,
        ):
            lines: dict[UUID, RentalItem] = {}

            def line(uid: UUID) -> RentalItem:
                if uid not in lines:
                    lines[uid] = _line(rental, uid)
                return lines[uid]

            for change in marks:
                _apply_mark(rental, line(change["item_uid"]), change)
            for change in extra_hours:
                _apply_extra_hours(rental, line(change["item_uid"]), change)
    logger.info(
        "[worksheets] %s saved %s marks, %s extra-hour cells", rental.reference, len(marks), len(extra_hours)
    )
    return sheet


# ── Dialog commands (each saves on confirm) ──────────────────────────────────


def set_remark(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID | None,
    work_date: date,
    text: str,
) -> Worksheet:
    """Write a day's remark for a line, or for the lowbed column when no line is given; empty clears it."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    text = _text(text, label="A remark", limit=MAX_TEXT)
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        item = _line(rental, item_uid) if item_uid else None
        existing = DayRemark.objects.filter(rental=rental, rental_item=item, work_date=work_date).first()
        if not text:
            if existing is not None:
                existing.hard_delete()
            return sheet
        _within_rental(rental, work_date)
        if item is not None:
            _require_on_hire(item, work_date)
        row = existing or DayRemark(rental=rental, rental_item=item, work_date=work_date)
        row.text = text
        row.save()
    return sheet


def set_extra_hours_day(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    work_date: date,
    hours: Decimal,
    day_price: Decimal | None,
) -> Worksheet:
    """Set a day's extra hours and, optionally, one total charge for them."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    hours = _hours(hours, minimum=Decimal("0.5"), maximum=Decimal(16), label="extra hours")
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        item = _line(rental, item_uid)
        _require_extra_allowed(rental, item, work_date)
        if day_price is not None:
            day_price = validate_rate_amount(
                day_price, decimal_places=item.currency.decimal_places, label="Day charge"
            )
        row = ExtraHours.objects.filter(rental_item=item, work_date=work_date).first() or ExtraHours(
            rental_item=item, work_date=work_date
        )
        row.hours, row.day_price = hours, day_price
        row.save()
    return sheet


def set_extra_hour_rate(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    rate: Decimal | None,
) -> Worksheet:
    """A line's price per extra hour; none means the daily rate ÷ 8. Day charges still win."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        item = _line(rental, item_uid)
        if rate is not None:
            rate = validate_rate_amount(
                rate, decimal_places=item.currency.decimal_places, label="Extra-hour price"
            )
        terms = LineTerms.objects.filter(rental_item=item).first() or LineTerms(rental_item=item)
        terms.extra_hour_rate = rate
        terms.save()
    return sheet


def add_machine(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    equipment_uid: UUID,
    daily_rate: Decimal | None,
    start_date: date,
) -> Worksheet:
    """Hire another machine on the rental from ``start_date``; it gets its own line and rate."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    _current_or_later(start_date, "start date")
    with transaction.atomic(), acting_as(actor):
        rental_services.add_rental_item(
            actor=actor,
            rental_uid=rental_uid,
            equipment_uid=equipment_uid,
            start_date=start_date,
            agreed_daily_rate=daily_rate,
        )
        with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (_, sheet):
            pass
    return sheet


def replace_machine(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    equipment_uid: UUID,
    start_date: date,
) -> Worksheet:
    """A replacement joins the line at its agreed rate and becomes the working machine."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    _current_or_later(start_date, "start date")
    item = RentalItem.objects.filter(uid=item_uid, rental__uid=rental_uid).first()
    if item is None:
        raise NotFoundError("Rental line not found on this rental.", code=10601)
    if equipment_uid in _units(item):
        raise ValidationError("That machine already works this line. Use Make active instead.")
    with transaction.atomic(), acting_as(actor):
        rental_services.hand_over_item(
            actor=actor,
            item_uid=item_uid,
            equipment_uid=equipment_uid,
            from_date=start_date,
            notes="Replacement",
        )
        with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (_, sheet):
            pass
    return sheet


def activate_machine(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    equipment_uid: UUID,
) -> Worksheet:
    """Put a machine that worked the line before back to work on it from today."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    today = timezone.localdate()
    item = RentalItem.objects.filter(uid=item_uid, rental__uid=rental_uid).first()
    if item is None:
        raise NotFoundError("Rental line not found on this rental.", code=10601)
    equipment_pk, started = _unit(item, equipment_uid)
    if started > today:
        raise ValidationError("This machine has not started on the line yet.")
    with transaction.atomic(), acting_as(actor):
        rental_services.hand_over_item(
            actor=actor, item_uid=item_uid, equipment_uid=equipment_uid, from_date=today
        )
        with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (_, sheet):
            for row in UnitReturn.objects.filter(rental_item=item, equipment_id=equipment_pk):
                row.hard_delete()
    return sheet


def mark_machine_returned(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    equipment_uid: UUID,
) -> Worksheet:
    """Note that an idle machine on the line went back to the yard."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        item = _line(rental, item_uid)
        equipment_pk, _ = _unit(item, equipment_uid)
        if _active_equipment_pk(item, timezone.localdate()) == equipment_pk:
            raise ValidationError("The working machine cannot be marked returned. Replace it first.")
        if not UnitReturn.objects.filter(rental_item=item, equipment_id=equipment_pk).exists():
            UnitReturn.objects.create(
                rental_item=item, equipment_id=equipment_pk, returned_on=timezone.localdate()
            )
    return sheet


def remove_machine(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    equipment_uid: UUID,
) -> Worksheet:
    """Take a replacement off the line with its marks and site moves; the line's own machine stays."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    item = RentalItem.objects.filter(uid=item_uid, rental__uid=rental_uid).first()
    if item is None:
        raise NotFoundError("Rental line not found on this rental.", code=10601)
    equipment_pk, _ = _unit(item, equipment_uid)
    with transaction.atomic(), acting_as(actor):
        rental_services.remove_item_equipment(actor=actor, item_uid=item_uid, equipment_uid=equipment_uid)
        with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (_, sheet):
            _clear_line_days(item, date.min, None, equipment_pk=equipment_pk)
            for row in UnitReturn.objects.filter(rental_item=item, equipment_id=equipment_pk):
                row.hard_delete()
    return sheet


def record_off_hire(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    last_day_on_site: date,
    back_on_site: date | None,
) -> Worksheet:
    """Days between the machine's last day on site and its return are off hire and cleared."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    _current_or_later(last_day_on_site, "last day on site")
    if back_on_site is not None:
        _current_or_later(back_on_site, "back-on-site date")
    start = last_day_on_site + timedelta(days=1)
    end = back_on_site - timedelta(days=1) if back_on_site else None
    if end is not None and end < start:
        raise ValidationError("Back on site must be at least two days after the last day on site.")
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        item = _line(rental, item_uid)
        _within_rental(rental, last_day_on_site)
        overlapping = OffHire.objects.select_for_update().filter(rental_item=item)
        overlapping = overlapping.filter(Q(end_date__isnull=True) | Q(end_date__gte=start))
        if end is not None:
            overlapping = overlapping.filter(start_date__lte=end)
        if overlapping.exists():
            raise ValidationError("These dates overlap another off-hire record for this line.")
        _clear_line_days(item, start, end)
        OffHire.objects.create(rental_item=item, start_date=start, end_date=end)
    return sheet


def record_back_on_hire(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    back_on_site: date,
) -> Worksheet:
    """Close the line's open off-hire the day before the machine is back."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    _current_or_later(back_on_site, "back-on-site date")
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        item = _line(rental, item_uid)
        open_off = OffHire.objects.select_for_update().filter(rental_item=item, end_date__isnull=True).first()
        if open_off is None:
            raise ValidationError("This line is not off hire.")
        if back_on_site <= open_off.start_date:
            raise ValidationError(f"Back on site must be after {open_off.start_date:%d %b %Y}.")
        open_off.end_date = back_on_site - timedelta(days=1)
        open_off.save(update_fields=["end_date", "updated_at"])
    return sheet


def delete_off_hire(
    *, actor: AbstractBaseUser, rental_uid: UUID, expected_revision: int | None, off_hire_uid: UUID
) -> Worksheet:
    """Delete an off-hire record; its days become ordinary (empty) days again."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        row = OffHire.objects.filter(uid=off_hire_uid, rental_item__rental=rental).first()
        if row is None:
            raise NotFoundError("Off-hire record not found.", code=10603)
        row.delete()
    return sheet


def clear_off_hire_range(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    date_from: date,
    date_to: date,
) -> Worksheet:
    """Return a date span to on-hire by shortening or splitting the overlapping off-hire records.

    Every day in the span must already be off hire; a mismatch is refused (10604) so a
    stray click on a working day cannot quietly erase a neighbouring off-hire record.
    """
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    if type(date_from) is not date or type(date_to) is not date:
        raise ValidationError("Choose valid dates.")
    if date_to < date_from:
        raise ValidationError("The end date must be on or after the start date.")
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        item = _line(rental, item_uid)
        overlapping = list(
            OffHire.objects.select_for_update()
            .filter(rental_item=item, start_date__lte=date_to)
            .filter(Q(end_date__isnull=True) | Q(end_date__gte=date_from))
            .order_by("start_date")
        )
        # Every day in the span must be covered by some off-hire record.
        cursor = date_from
        for row in overlapping:
            if row.start_date > cursor:
                break
            # The next uncovered day is the day after this record ends (or past the span if open).
            cursor = (row.end_date + timedelta(days=1)) if row.end_date else date_to + timedelta(days=1)
            if cursor > date_to:
                break
        if cursor <= date_to:
            raise ValidationError(
                f"{cursor:%d %b %Y} is not off hire; choose a span that is entirely off hire.",
                code=10604,
            )
        for row in overlapping:
            starts_inside = row.start_date >= date_from
            ends_inside = row.end_date is not None and row.end_date <= date_to
            if starts_inside and ends_inside:
                row.delete()
                continue
            if not starts_inside and not ends_inside:
                tail_start = date_to + timedelta(days=1)
                tail_end = row.end_date
                row.end_date = date_from - timedelta(days=1)
                row.save(update_fields=["end_date", "updated_at"])
                OffHire.objects.create(rental_item=item, start_date=tail_start, end_date=tail_end)
                continue
            if starts_inside:
                row.start_date = date_to + timedelta(days=1)
                row.save(update_fields=["start_date", "updated_at"])
            else:
                row.end_date = date_from - timedelta(days=1)
                row.save(update_fields=["end_date", "updated_at"])
    return sheet


def move_site(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    item_uid: UUID,
    equipment_uid: UUID,
    moved_on: date,
    site_name: str,
) -> Worksheet:
    """Record the working machine moving to a site; a known name keeps its first spelling."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    name = _text(site_name, label="A site name")
    if not name:
        raise ValidationError("Enter a site name.")
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        item = _line(rental, item_uid)
        equipment_pk, started = _unit(item, equipment_uid)
        _within_rental(rental, moved_on)
        if _active_equipment_pk(item, timezone.localdate()) != equipment_pk:
            raise ValidationError("Choose the machine currently working this line.")
        if moved_on < started:
            raise ValidationError("The move date must be on or after this machine started.")
        _require_on_hire(item, moved_on)
        known = [
            rental.site_name,
            *SiteMove.objects.filter(rental_item__rental=rental).values_list("site_name", flat=True),
        ]
        name = next((site for site in known if site and site.lower() == name.lower()), name)
        row = SiteMove.objects.filter(rental_item=item, equipment_id=equipment_pk, moved_on=moved_on).first()
        row = row or SiteMove(rental_item=item, equipment_id=equipment_pk, moved_on=moved_on)
        row.site_name = name
        row.save()
    return sheet


def log_trip(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    expected_revision: int | None,
    trip_date: date,
    equipment_uid: UUID,
    trip_count: int,
    price_per_trip: Decimal,
    origin: str,
    destination: str,
) -> Worksheet:
    """Log lowbed transport of one of the rental's machines."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    _current_or_later(trip_date, "trip date")
    if type(trip_count) is not int or not 1 <= trip_count <= MAX_TRIPS:
        raise ValidationError("Enter a whole number of trips greater than zero.")
    origin, destination = _text(origin, label="The origin"), _text(destination, label="The destination")
    if not origin or not destination:
        raise ValidationError("Enter both the origin and destination.")
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        _within_rental(rental, trip_date)
        period = (
            HirePeriod.objects.filter(rental_item__rental=rental, equipment__uid=equipment_uid)
            .select_related("rental_item__currency")
            .first()
        )
        if period is None:
            raise ValidationError("Select a machine on this rental to ship.")
        price = validate_rate_amount(
            price_per_trip,
            decimal_places=period.rental_item.currency.decimal_places,
            label="Price per trip",
        )
        LowbedTrip.objects.create(
            rental=rental,
            trip_date=trip_date,
            equipment_id=period.equipment_id,
            trip_count=trip_count,
            price_per_trip=price,
            origin=origin,
            destination=destination,
        )
    return sheet


def delete_trip(
    *, actor: AbstractBaseUser, rental_uid: UUID, expected_revision: int | None, trip_uid: UUID
) -> Worksheet:
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        trip = LowbedTrip.objects.filter(uid=trip_uid, rental=rental).first()
        if trip is None:
            raise NotFoundError("Lowbed trip not found.", code=10602)
        trip.delete()
    return sheet


def clear_month(
    *, actor: AbstractBaseUser, rental_uid: UUID, expected_revision: int | None, year: int, month: int
) -> Worksheet:
    """Remove a month's marks, extra hours, remarks, site moves and trips. Off-hire records stay."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    if type(year) is not int or type(month) is not int or not 1 <= month <= 12 or not 2000 <= year <= 2200:
        raise ValidationError("Choose a valid month.")
    first = date(year, month, 1)
    last = (first.replace(day=28) + timedelta(days=4)).replace(day=1) - timedelta(days=1)
    with _editing(actor=actor, rental_uid=rental_uid, expected_revision=expected_revision) as (rental, sheet):
        for item in rental.items.all():
            _clear_line_days(item, first, last)
        for remark in DayRemark.objects.filter(
            rental=rental, rental_item__isnull=True, work_date__range=(first, last)
        ):
            remark.hard_delete()
        for trip in LowbedTrip.objects.filter(rental=rental, trip_date__range=(first, last)):
            trip.delete()
    logger.info("[worksheets] %s cleared %s-%02d", rental.reference, year, month)
    return sheet
