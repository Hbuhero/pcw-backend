"""Record work days and the entries that fill them; a resume entry finishes an interrupted day."""

from datetime import date, datetime, time, timedelta
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.models import Q, Sum
from django.utils import timezone

from apps.core.business import require_permission
from apps.core.context import acting_as
from apps.core.exceptions import NotFoundError, ValidationError
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.operators.models import Operator
from apps.rentals.models import HirePeriod, Rental, RentalItem
from apps.workdays.models import WorkDay, WorkEntry, WorkEntryKindChoices
from apps.workdays.permissions import MANAGE_WORKDAYS
from apps.workdays.rules import SHIFT_MINUTES


def _day_bounds(work_date: date) -> tuple[datetime, datetime]:
    start = timezone.make_aware(datetime.combine(work_date, time.min), timezone.get_default_timezone())
    return start, start + timedelta(days=1)


def _validate_minutes(*values: int) -> None:
    for minutes in values:
        if type(minutes) is not int or minutes < 0 or minutes % 15:
            raise ValidationError("Minutes must be nonnegative whole numbers in 15-minute steps.")


def _validate_entry_minutes(*, day: int, night: int, extension: int) -> None:
    _validate_minutes(day, night, extension)
    if day > SHIFT_MINUTES or night > SHIFT_MINUTES:
        raise ValidationError("Normal hours are at most 8 per shift; record the rest as extension.")
    if day + night + extension > 1440:
        raise ValidationError("An entry cannot contain more than 24 hours.")
    if day + night + extension == 0:
        raise ValidationError("Record some hours, or void the entry.")


def _validate_expected(*, day: int, night: int, extension: int) -> None:
    _validate_minutes(day, night, extension)
    if day > SHIFT_MINUTES or night > SHIFT_MINUTES:
        raise ValidationError("Expected normal hours are at most 8 per shift.")


def _validate_reportable(*, rental: Rental, work_date: date) -> None:
    if rental.status == "CANCELLED":
        raise ValidationError("A cancelled rental has no work to record.")
    if type(work_date) is not date or work_date > timezone.localdate():
        raise ValidationError("Work cannot be recorded in the future.")


def _hire_covering(
    *, item: RentalItem, work_date: date, equipment_id: int | None = None
) -> HirePeriod | None:
    periods = HirePeriod.objects.filter(rental_item=item, start_date__lte=work_date).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=work_date)
    )
    if equipment_id is not None:
        periods = periods.filter(equipment_id=equipment_id)
    return periods.order_by("-start_date").first()


def _validate_performer(*, item: RentalItem, equipment: Equipment, work_date: date) -> None:
    """The machine is on hire to this item that day, and not down for the whole of it."""
    if not equipment.active:
        raise ValidationError("Inactive equipment cannot record new work.")
    if _hire_covering(item=item, work_date=work_date, equipment_id=equipment.pk) is None:
        raise ValidationError(f"Equipment {equipment.code} is not on hire to this item on {work_date}.")
    start, end = _day_bounds(work_date)
    whole_day_down = EquipmentUnavailability.objects.filter(
        equipment=equipment, started_at__lte=start
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gte=end))
    if whole_day_down.exists():
        raise ValidationError(f"Equipment {equipment.code} was down for the whole of {work_date}.")


def _validate_shift_caps(*, work_day: WorkDay, day: int, night: int, exclude_pk: int | None = None) -> None:
    """A day holds at most one shift of normal hours each; resumed hours count toward the same day."""
    logged = (
        work_day.entries.filter(voided_at__isnull=True)
        .exclude(pk=exclude_pk)
        .aggregate(day=Sum("day_minutes"), night=Sum("night_minutes"))
    )
    for shift, already, adding in (("day", logged["day"] or 0, day), ("night", logged["night"] or 0, night)):
        if already + adding <= SHIFT_MINUTES:
            continue
        remaining = SHIFT_MINUTES - already
        if remaining <= 0:
            raise ValidationError(
                f"This day's {shift} shift already has 8 normal hours; record the rest as extension."
            )
        raise ValidationError(
            f"Only {remaining / 60:g}h of {shift}-shift normal hours remain on this day; "
            "record the rest as extension."
        )


def _get_operator(uid: UUID, *, keep: Operator | None = None) -> Operator:
    operator = Operator.objects.filter(uid=uid).first()
    if operator is None or (not operator.active and operator != keep):
        raise ValidationError("Select an active operator.")
    return operator


def _interruption_start(work_day: WorkDay) -> datetime | None:
    """When the day's first breakdown happened, if the breakdowns module recorded one."""
    breakdowns = getattr(work_day, "breakdowns", None)
    first = breakdowns.order_by("occurred_at").first() if breakdowns is not None else None
    return first.occurred_at if first else None


def _lock_work(*, equipment_pks: list[int], rental_id: int) -> Rental:
    """Lock machines, then the rental: the order every hire and work writer follows."""
    list(Equipment.objects.select_for_update().filter(pk__in=equipment_pks).order_by("pk"))
    return Rental.objects.select_for_update().get(pk=rental_id)


def save_work_day(
    *,
    actor: AbstractBaseUser,
    item_uid: UUID,
    work_date: date,
    expected_day_minutes: int = SHIFT_MINUTES,
    expected_night_minutes: int = 0,
    expected_extension_minutes: int = 0,
    notes: str = "",
) -> WorkDay:
    """Report a day's expected hours; a day with no entries records that the machine did not work."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    _validate_expected(
        day=expected_day_minutes, night=expected_night_minutes, extension=expected_extension_minutes
    )
    item = RentalItem.objects.select_related("rental").filter(uid=item_uid).first()
    if item is None:
        raise NotFoundError("Rental item not found.")
    with transaction.atomic(), acting_as(actor):
        rental = Rental.objects.select_for_update().get(pk=item.rental_id)
        _validate_reportable(rental=rental, work_date=work_date)
        if _hire_covering(item=item, work_date=work_date) is None:
            raise ValidationError(f"This item is not on hire on {work_date}.")
        day, _ = WorkDay.objects.get_or_create(rental_item=item, work_date=work_date)
        day.expected_day_minutes = expected_day_minutes
        day.expected_night_minutes = expected_night_minutes
        day.expected_extension_minutes = expected_extension_minutes
        day.notes = (notes or "").strip()
        day.save()
        return day


def create_work_entry(
    *,
    actor: AbstractBaseUser,
    item_uid: UUID,
    work_date: date,
    equipment_uid: UUID,
    operator_uid: UUID,
    day_minutes: int = 0,
    night_minutes: int = 0,
    extension_minutes: int = 0,
    resumes_work_day_uid: UUID | None = None,
    expected: dict[str, int] | None = None,
    notes: str = "",
) -> WorkEntry:
    """Record hours on the item's day, or as a resume finishing an earlier interrupted day.

    ``expected`` sets the day's expected hours (keys ``day``, ``night``, ``extension``)
    when the entry creates or describes its own day; resumes leave the old day's plan alone.
    """
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    _validate_entry_minutes(day=day_minutes, night=night_minutes, extension=extension_minutes)
    if expected is not None:
        if resumes_work_day_uid is not None:
            raise ValidationError(
                "A resume finishes an existing day; correct that day's expected hours instead."
            )
        _validate_expected(**expected)
    item = RentalItem.objects.select_related("rental").filter(uid=item_uid).first()
    equipment = Equipment.objects.filter(uid=equipment_uid).first()
    if item is None or equipment is None:
        raise NotFoundError("Select an existing rental item and machine.")

    with transaction.atomic(), acting_as(actor):
        rental = _lock_work(equipment_pks=[equipment.pk], rental_id=item.rental_id)
        equipment.refresh_from_db()
        _validate_reportable(rental=rental, work_date=work_date)
        _validate_performer(item=item, equipment=equipment, work_date=work_date)
        operator = _get_operator(operator_uid)

        if resumes_work_day_uid is None:
            work_day, _ = WorkDay.objects.get_or_create(rental_item=item, work_date=work_date)
            kind = WorkEntryKindChoices.NORMAL
            if expected is not None:
                work_day.expected_day_minutes = expected["day"]
                work_day.expected_night_minutes = expected["night"]
                work_day.expected_extension_minutes = expected["extension"]
                work_day.save()
        else:
            work_day = (
                WorkDay.objects.select_for_update().filter(uid=resumes_work_day_uid, rental_item=item).first()
            )
            if work_day is None:
                raise ValidationError("The interrupted day must belong to this rental item.")
            interrupted_at = _interruption_start(work_day)
            if interrupted_at is None:
                raise ValidationError("Only a day interrupted by a breakdown can be resumed.")
            if work_date < timezone.localdate(interrupted_at, timezone.get_default_timezone()):
                raise ValidationError("Resumed work cannot precede its breakdown.")
            kind = WorkEntryKindChoices.RESUME
        _validate_shift_caps(work_day=work_day, day=day_minutes, night=night_minutes)

        return WorkEntry.objects.create(
            work_day=work_day,
            kind=kind,
            work_date=work_date,
            equipment=equipment,
            operator=operator,
            day_minutes=day_minutes,
            night_minutes=night_minutes,
            extension_minutes=extension_minutes,
            notes=(notes or "").strip(),
        )


def update_work_entry(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    correction_reason: str,
    supplied_fields: frozenset[str],
    day_minutes: int | None = None,
    night_minutes: int | None = None,
    extension_minutes: int | None = None,
    equipment_uid: UUID | None = None,
    operator_uid: UUID | None = None,
    notes: str | None = None,
) -> WorkEntry:
    """Correct hours, machine, operator or notes; a wrong date is voided and recorded again."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    if not (correction_reason or "").strip():
        raise ValidationError("Explain the work correction.")
    previous = WorkEntry.objects.select_related("work_day__rental_item").filter(uid=uid).first()
    if previous is None:
        raise NotFoundError("Work entry not found.")
    equipment = (
        Equipment.objects.filter(uid=equipment_uid).first() if "equipment_uid" in supplied_fields else None
    )
    if "equipment_uid" in supplied_fields and equipment is None:
        raise NotFoundError("Equipment not found.", code=10100)

    with transaction.atomic(), acting_as(actor):
        pks = [previous.equipment_id] + ([equipment.pk] if equipment else [])
        _lock_work(equipment_pks=pks, rental_id=previous.work_day.rental_item.rental_id)
        entry = (
            WorkEntry.objects.select_for_update()
            .select_related("work_day__rental_item", "equipment")
            .get(pk=previous.pk)
        )
        if entry.voided_at:
            raise ValidationError("A voided entry cannot be corrected.")
        if "day_minutes" in supplied_fields:
            entry.day_minutes = day_minutes
        if "night_minutes" in supplied_fields:
            entry.night_minutes = night_minutes
        if "extension_minutes" in supplied_fields:
            entry.extension_minutes = extension_minutes
        _validate_entry_minutes(
            day=entry.day_minutes, night=entry.night_minutes, extension=entry.extension_minutes
        )
        _validate_shift_caps(
            work_day=entry.work_day, day=entry.day_minutes, night=entry.night_minutes, exclude_pk=entry.pk
        )
        if equipment is not None and equipment.pk != entry.equipment_id:
            equipment.refresh_from_db()
            _validate_performer(
                item=entry.work_day.rental_item, equipment=equipment, work_date=entry.work_date
            )
            entry.equipment = equipment
        if "operator_uid" in supplied_fields:
            entry.operator = _get_operator(operator_uid, keep=entry.operator)
        if "notes" in supplied_fields:
            entry.notes = (notes or "").strip()
        entry.correction_reason = correction_reason.strip()
        entry.save()
        return entry


def void_work_entry(*, actor: AbstractBaseUser, uid: UUID, reason: str) -> WorkEntry:
    """Keep an invalid entry for the record while excluding it from every total."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    if not (reason or "").strip():
        raise ValidationError("Explain why this entry is being voided.")
    previous = WorkEntry.objects.select_related("work_day__rental_item").filter(uid=uid).first()
    if previous is None:
        raise NotFoundError("Work entry not found.")
    with transaction.atomic(), acting_as(actor):
        _lock_work(equipment_pks=[previous.equipment_id], rental_id=previous.work_day.rental_item.rental_id)
        entry = WorkEntry.objects.select_for_update().get(pk=previous.pk)
        if entry.voided_at:
            raise ValidationError("This entry is already void.")
        entry.voided_at = timezone.now()
        entry.void_reason = reason.strip()
        entry.save()
        return entry
