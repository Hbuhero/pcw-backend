"""Deterministic, non-persisted billing preview calculations."""

from datetime import datetime, time, timedelta
from decimal import Decimal

from django.db.models import Q
from django.utils import timezone

from apps.core.exceptions import NotFoundError
from apps.equipments.models import EquipmentUnavailability
from apps.rentals.models import Rental
from apps.workdays.enums import ShiftTypeChoices
from apps.workdays.models import WorkShift
from apps.workdays.services import group_actual_minutes


def billable_units(minutes):
    if minutes <= 0:
        return Decimal("0")
    if minutes < 300:
        return Decimal("0.5")
    return Decimal("1")


def shift_group_minutes(root):
    if root.type == ShiftTypeChoices.EXTENSION.value:
        return root.actual_minutes
    return group_actual_minutes(root)


def shift_group_units(shift):
    if shift.voided_at:
        return Decimal("0")
    if shift.continuation_of_id:
        shift = shift.continuation_of
    if shift.type == ShiftTypeChoices.EXTENSION.value:
        return billable_units(shift.actual_minutes)
    return billable_units(shift_group_minutes(shift))


def billing_preview(rental_uid):
    rental = Rental.objects.filter(uid=rental_uid).first()
    if rental is None:
        raise NotFoundError("Rental not found", code=10700)
    items = []
    warnings = []
    unfinished_root_uids = []
    for item in rental.items.all().order_by("created_at", "uid"):
        shifts = WorkShift.objects.filter(rental_item=item, voided_at__isnull=True).select_related(
            "work_day", "equipment_assignment__equipment", "caused_by_breakdown"
        )
        roots = list(shifts.filter(continuation_of__isnull=True))
        day_minutes = sum(shift_group_minutes(s) for s in roots if s.type == ShiftTypeChoices.DAY.value)
        night_minutes = sum(shift_group_minutes(s) for s in roots if s.type == ShiftTypeChoices.NIGHT.value)
        day_units = sum(
            (billable_units(shift_group_minutes(s)) for s in roots if s.type == ShiftTypeChoices.DAY.value),
            Decimal("0"),
        )
        night_units = sum(
            (billable_units(shift_group_minutes(s)) for s in roots if s.type == ShiftTypeChoices.NIGHT.value),
            Decimal("0"),
        )
        extension_minutes = sum(s.actual_minutes for s in roots if s.type == ShiftTypeChoices.EXTENSION.value)
        extension_units = Decimal(extension_minutes // 480) + billable_units(extension_minutes % 480)
        units = day_units + night_units + extension_units
        subtotal = (units * item.agreed_rate).quantize(Decimal("0.01"))
        item_shifts = list(shifts)
        groups = []
        for root in roots:
            minutes = shift_group_minutes(root)
            contributions = list(
                shifts.filter(Q(pk=root.pk) | Q(continuation_of=root)).order_by(
                    "work_day__work_date", "created_at"
                )
            )
            groups.append(
                {
                    "root": root,
                    "actual_minutes": minutes,
                    "expected_minutes": root.expected_minutes,
                    "billable_units": None
                    if root.type == ShiftTypeChoices.EXTENSION.value
                    else billable_units(minutes),
                    "contributions": contributions,
                }
            )
        if any(s.started_at is None for s in item_shifts):
            warnings.append(f"{item.uid}: date-only work has no exact timestamps; verify actual attribution.")
        for shift in (s for s in item_shifts if s.started_at is None):
            day_start = timezone.make_aware(
                datetime.combine(shift.work_day.work_date, time.min), timezone.get_current_timezone()
            )
            day_end = day_start + timedelta(days=1)
            if (
                EquipmentUnavailability.objects.filter(
                    equipment=shift.equipment_assignment.equipment, started_at__lt=day_end
                )
                .filter(Q(ended_at__isnull=True) | Q(ended_at__gt=day_start))
                .exists()
            ):
                warnings.append(
                    f"{shift.uid}: date-only work overlaps equipment downtime; verify exact timing."
                )
            if shift.caused_by_breakdown_id:
                warnings.append(
                    f"{shift.uid}: date-only resumed work needs timing review against its breakdown handover."
                )
        incomplete = [
            s
            for s in roots
            if s.type in (ShiftTypeChoices.DAY.value, ShiftTypeChoices.NIGHT.value)
            and shift_group_minutes(s) < s.expected_minutes
        ]
        if incomplete:
            unfinished_root_uids.extend(str(s.uid) for s in incomplete)
            warnings.append(
                f"{item.uid}: one or more ordinary shift groups are unfinished and require review."
            )
        items.append(
            {
                "rental_item": item,
                "day_minutes": day_minutes,
                "day_units": day_units,
                "night_minutes": night_minutes,
                "night_units": night_units,
                "extension_minutes": extension_minutes,
                "extension_units": extension_units,
                "total_units": units,
                "daily_rate": item.agreed_rate,
                "subtotal": subtotal,
                "groups": groups,
            }
        )
    combined = sum((row["subtotal"] for row in items), Decimal("0")).quantize(Decimal("0.01"))
    return {
        "rental": rental,
        "billing_revision": rental.billing_revision,
        "items": items,
        "subtotal": combined,
        "provisional": bool(warnings),
        "warnings": warnings,
        "unfinished_root_uids": unfinished_root_uids,
        "ready_for_completion": all(item.status != "ACTIVE" for item in rental.items.all()),
    }
