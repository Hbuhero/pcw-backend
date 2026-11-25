"""Report and resolve equipment breakdowns; each owns the downtime that blocks work on its machine."""

from datetime import date, datetime
from decimal import Decimal
from typing import NotRequired, TypedDict
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.breakdowns.models import Breakdown
from apps.breakdowns.permissions import MANAGE
from apps.business_settings.models import Currency
from apps.core.business import require_permission
from apps.core.context import acting_as
from apps.core.exceptions import NotFoundError, ValidationError
from apps.core.validators import validate_rate_amount
from apps.equipments.availability import sync_availability_status
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.rentals.models import HirePeriod, Rental
from apps.rentals.permissions import MANAGE_RENTALS
from apps.rentals.services import end_hire_period, save_hire_period
from apps.workdays import services as work_services
from apps.workdays.models import WorkDay


def _validate_past(value: datetime | None, label: str) -> datetime:
    if not isinstance(value, datetime) or timezone.is_naive(value):
        raise ValidationError(f"{label} must be a timezone-aware date and time.")
    if value > timezone.now():
        raise ValidationError(f"{label} cannot be in the future.")
    return value


def _repair_cost(
    *, amount: Decimal | None, currency_code: str | None
) -> tuple[Decimal | None, Currency | None]:
    if amount is None:
        return None, None
    currency = Currency.objects.filter(code=(currency_code or "").strip().upper(), active=True).first()
    if currency is None:
        raise ValidationError("Select an active currency for the repair cost.")
    return validate_rate_amount(amount, decimal_places=currency.decimal_places, label="Repair cost"), currency


def _lock_breakdown(uid: UUID) -> Breakdown:
    previous = Breakdown.objects.filter(uid=uid).first()
    if previous is None:
        raise NotFoundError("Breakdown not found.")
    Equipment.objects.select_for_update().get(pk=previous.equipment_id)
    return (
        Breakdown.objects.select_for_update()
        .select_related("equipment", "unavailability")
        .get(pk=previous.pk)
    )


class BreakdownDayWork(TypedDict):
    item_uid: UUID
    operator_uid: NotRequired[UUID | None]
    day_minutes: NotRequired[int]
    night_minutes: NotRequired[int]
    extension_minutes: NotRequired[int]
    expected: NotRequired[dict[str, int] | None]


def _record_interrupted_day(
    *, actor: AbstractBaseUser, equipment: Equipment, occurred_at: datetime, work: BreakdownDayWork
) -> WorkDay:
    """The day the breakdown interrupts, with the hours worked before it; runs in the caller's transaction."""
    work_date = timezone.localdate(occurred_at, timezone.get_default_timezone())
    minutes = {key: work.get(key) or 0 for key in ("day_minutes", "night_minutes", "extension_minutes")}
    expected = work.get("expected")
    if any(minutes.values()):
        if not work.get("operator_uid"):
            raise ValidationError("Select the operator who worked before the breakdown.")
        entry = work_services.create_work_entry(
            actor=actor,
            item_uid=work["item_uid"],
            work_date=work_date,
            equipment_uid=equipment.uid,
            operator_uid=work["operator_uid"],
            expected=expected,
            **minutes,
        )
        return entry.work_day
    existing = WorkDay.objects.filter(rental_item__uid=work["item_uid"], work_date=work_date).first()
    if existing is not None and expected is None:
        return existing
    expected = expected or {"day": 480, "night": 0, "extension": 0}
    return work_services.save_work_day(
        actor=actor,
        item_uid=work["item_uid"],
        work_date=work_date,
        expected_day_minutes=expected["day"],
        expected_night_minutes=expected["night"],
        expected_extension_minutes=expected["extension"],
    )


def _title(value: str | None) -> str:
    title = (value or "").strip()
    if not title:
        raise ValidationError("Give the breakdown a short name.")
    if len(title) > 160:
        raise ValidationError("Keep the breakdown name under 160 characters.")
    return title


def report_breakdown(
    *,
    actor: AbstractBaseUser,
    equipment_uid: UUID,
    occurred_at: datetime,
    title: str,
    description: str,
    work_day_uid: UUID | None = None,
    work: BreakdownDayWork | None = None,
) -> Breakdown:
    """Record a failure and start its downtime; naming the work day marks that day as interrupted.

    ``work`` records the interrupted day (and any hours worked before the failure) in the
    same transaction, so a refused breakdown never leaves hours behind to be entered twice.
    """
    require_permission(actor=actor, permission=MANAGE)
    occurred_at = _validate_past(occurred_at, "The breakdown time")
    title = _title(title)
    if not (description or "").strip():
        raise ValidationError("Describe the breakdown.")
    equipment = Equipment.objects.filter(uid=equipment_uid).first()
    if equipment is None:
        raise NotFoundError("Equipment not found.", code=10100)

    with transaction.atomic(), acting_as(actor):
        equipment = Equipment.objects.select_for_update().get(pk=equipment.pk)
        if Breakdown.objects.filter(equipment=equipment, resolved_at__isnull=True).exists():
            raise ValidationError(
                f"Equipment {equipment.code} already has an open breakdown. Resolve it first."
            )
        if work is not None:
            work_day_uid = _record_interrupted_day(
                actor=actor, equipment=equipment, occurred_at=occurred_at, work=work
            ).uid
        work_day = None
        if work_day_uid is not None:
            work_day = WorkDay.objects.select_related("rental_item").filter(uid=work_day_uid).first()
            if work_day is None:
                raise NotFoundError("Work day not found.")
            Rental.objects.select_for_update().get(pk=work_day.rental_item.rental_id)
            if timezone.localdate(occurred_at, timezone.get_default_timezone()) != work_day.work_date:
                raise ValidationError("The breakdown must happen on the work day it interrupts.")
            on_hire = HirePeriod.objects.filter(
                rental_item=work_day.rental_item, equipment=equipment, start_date__lte=work_day.work_date
            ).filter(Q(end_date__isnull=True) | Q(end_date__gte=work_day.work_date))
            if not on_hire.exists():
                raise ValidationError(
                    f"Equipment {equipment.code} was not working for that item on that day."
                )

        block = EquipmentUnavailability.objects.create(
            equipment=equipment, started_at=occurred_at, reason="Breakdown", notes=description.strip()
        )
        breakdown = Breakdown.objects.create(
            equipment=equipment,
            work_day=work_day,
            occurred_at=occurred_at,
            title=title,
            description=description.strip(),
            unavailability=block,
        )
        sync_availability_status(equipment=equipment, actor=actor)
        return breakdown


def resolve_breakdown(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    resolved_at: datetime,
    repair_notes: str | None = None,
    repair_cost: Decimal | None = None,
    currency_code: str | None = None,
) -> Breakdown:
    """Mark the machine working again; its downtime ends and work can resume."""
    require_permission(actor=actor, permission=MANAGE)
    resolved_at = _validate_past(resolved_at, "The resolution time")
    with transaction.atomic(), acting_as(actor):
        breakdown = _lock_breakdown(uid)
        if breakdown.resolved_at is not None:
            raise ValidationError("This breakdown is already resolved.")
        if resolved_at <= breakdown.occurred_at:
            raise ValidationError("Resolution must follow the breakdown.")
        block = breakdown.unavailability
        block.ended_at = resolved_at
        block.end_reason = "Breakdown resolved"
        block.save()
        breakdown.resolved_at = resolved_at
        if repair_notes is not None:
            breakdown.repair_notes = repair_notes.strip()
        if repair_cost is not None:
            breakdown.repair_cost, breakdown.currency = _repair_cost(
                amount=repair_cost, currency_code=currency_code
            )
        breakdown.save()
        sync_availability_status(equipment=breakdown.equipment, actor=actor)
        return breakdown


def update_breakdown(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    supplied_fields: frozenset[str],
    title: str | None = None,
    description: str | None = None,
    repair_notes: str | None = None,
    repair_cost: Decimal | None = None,
    currency_code: str | None = None,
) -> Breakdown:
    """Correct the name, description and repair record; times change only by resolving."""
    require_permission(actor=actor, permission=MANAGE)
    with transaction.atomic(), acting_as(actor):
        breakdown = _lock_breakdown(uid)
        if "title" in supplied_fields:
            breakdown.title = _title(title)
        if "description" in supplied_fields:
            if not (description or "").strip():
                raise ValidationError("Describe the breakdown.")
            breakdown.description = description.strip()
        if "repair_notes" in supplied_fields:
            breakdown.repair_notes = (repair_notes or "").strip()
        if "repair_cost" in supplied_fields:
            breakdown.repair_cost, breakdown.currency = _repair_cost(
                amount=repair_cost, currency_code=currency_code
            )
        breakdown.save()
        return breakdown


def replace_broken_equipment(
    *,
    actor: AbstractBaseUser,
    breakdown_uid: UUID,
    replacement_equipment_uid: UUID,
    from_date: date,
    reason: str,
) -> Breakdown:
    """A free machine takes over the broken one's rental item from ``from_date``, at the agreed price.

    The broken machine's hire ends on ``from_date``, so it keeps any hours worked that day
    before failing; the replacement's hire starts the same day and runs to the old end.
    """
    require_permission(actor=actor, permission=MANAGE)
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    if not (reason or "").strip():
        raise ValidationError("Explain the replacement.")
    previous = Breakdown.objects.filter(uid=breakdown_uid).first()
    replacement = Equipment.objects.filter(uid=replacement_equipment_uid).first()
    if previous is None:
        raise NotFoundError("Breakdown not found.")
    if replacement is None:
        raise NotFoundError("Equipment not found.", code=10100)
    if replacement.pk == previous.equipment_id:
        raise ValidationError("Choose a different machine as the replacement.")

    with transaction.atomic(), acting_as(actor):
        # Machines first in primary-key order, then the rental: the shared lock order.
        machines = {
            row.pk: row
            for row in Equipment.objects.select_for_update()
            .filter(pk__in=[previous.equipment_id, replacement.pk])
            .order_by("pk")
        }
        replacement = machines[replacement.pk]
        breakdown = Breakdown.objects.select_for_update().select_related("equipment").get(pk=previous.pk)
        if breakdown.resolved_at is not None:
            raise ValidationError("Only a machine in an open breakdown can be replaced.")
        if breakdown.replacement_period_id is not None:
            raise ValidationError("This breakdown already has a replacement.")
        breakdown_date = timezone.localdate(breakdown.occurred_at, timezone.get_default_timezone())
        if type(from_date) is not date or not breakdown_date <= from_date <= timezone.localdate():
            raise ValidationError("The replacement must start between the breakdown day and today.")
        if not replacement.active:
            raise ValidationError(f"Equipment {replacement.code} is inactive.", code=10503)

        period = (
            HirePeriod.objects.select_related("rental_item__rental")
            .filter(equipment_id=breakdown.equipment_id, start_date__lte=from_date)
            .filter(Q(end_date__isnull=True) | Q(end_date__gte=from_date))
            .first()
        )
        if period is None:
            raise ValidationError(f"Equipment {breakdown.equipment.code} is not on hire on {from_date}.")
        rental = Rental.objects.select_for_update().get(pk=period.rental_item.rental_id)
        if rental.status != "ACTIVE":
            raise ValidationError("Only a machine on an active rental can be replaced.")
        period = HirePeriod.objects.select_for_update().get(pk=period.pk)

        old_end = period.end_date
        end_hire_period(period=period, last_day=from_date)
        breakdown.replacement_period = save_hire_period(
            HirePeriod(
                rental_item_id=period.rental_item_id,
                equipment=replacement,
                start_date=from_date,
                end_date=old_end,
                notes=f"Replaces {breakdown.equipment.code} ({breakdown.reference}): {reason.strip()}",
            )
        )
        breakdown.save(update_fields=["replacement_period"])
        return breakdown
