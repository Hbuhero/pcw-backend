"""Repair milestones never silently complete work or release rental possession."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from django.apps import apps
from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.utils import timezone

from apps.breakdowns.models import BreakdownIncident, RepairUpdate
from apps.breakdowns.permissions import MANAGE
from apps.business_settings.models import Currency
from apps.core.business import require_permission
from apps.core.context import acting_as
from apps.core.exceptions import NotFoundError, ValidationError
from apps.core.validators import validate_rate_amount
from apps.equipments.availability import sync_availability_status
from apps.equipments.models import Equipment, EquipmentUnavailability


def _lock_incident(*, uid: UUID) -> BreakdownIncident:
    incident = (
        BreakdownIncident.objects.select_related("source_work_entry__planned_work_day__rental_item__rental")
        .filter(uid=uid)
        .first()
    )
    if incident is None:
        raise NotFoundError("Breakdown not found.")
    Equipment.objects.select_for_update().get(pk=incident.equipment_id)
    plan = incident.source_work_entry.planned_work_day
    Rental = apps.get_model("rentals", "Rental")
    PlannedWorkDay = apps.get_model("workdays", "PlannedWorkDay")
    Rental.objects.select_for_update().get(pk=plan.rental_item.rental_id)
    PlannedWorkDay.objects.select_for_update().get(pk=plan.pk)
    return (
        BreakdownIncident.objects.select_for_update()
        .select_related("equipment", "unavailability")
        .get(pk=incident.pk)
    )


def _validate_event_time(*, incident: BreakdownIncident, performed_at: datetime) -> None:
    if timezone.is_naive(performed_at):
        raise ValidationError("The event time must include a timezone.")
    if performed_at < incident.occurred_at:
        raise ValidationError("The event cannot precede the incident.")
    if performed_at > timezone.now():
        raise ValidationError("The event cannot be in the future.")
    latest = incident.repair_updates.order_by("-performed_at").first()
    if latest is not None and performed_at < latest.performed_at:
        raise ValidationError("The event cannot precede the latest repair update.")


def record_repair_update(
    *,
    actor: AbstractBaseUser,
    breakdown_uid: UUID,
    performed_at: datetime,
    description: str,
    resulting_status: str,
    currency_code: str,
    cost_amount: Decimal | None = None,
) -> BreakdownIncident:
    """Append repair evidence and update repair state in the same transaction."""
    require_permission(actor=actor, permission=MANAGE)
    if not description.strip():
        raise ValidationError("Describe the repair update.")
    if resulting_status not in ("OPEN", "UNDER_REPAIR", "REPAIRED"):
        raise ValidationError("Choose a valid repair status.")
    currency = Currency.objects.filter(code=currency_code, active=True).first()
    if currency is None:
        raise ValidationError("Select an active repair-cost currency.")
    if cost_amount is not None:
        cost_amount = validate_rate_amount(
            cost_amount, decimal_places=currency.decimal_places, label="Repair cost"
        )
    with transaction.atomic(), acting_as(actor):
        incident = _lock_incident(uid=breakdown_uid)
        _validate_event_time(incident=incident, performed_at=performed_at)
        if incident.ready_for_work_at is not None or incident.repair_status == "REPAIRED":
            raise ValidationError("Reopen the incident before recording further repair work.")
        if incident.repair_status == "UNDER_REPAIR" and resulting_status == "OPEN":
            raise ValidationError("Use the reopen command to restart an incident.")
        RepairUpdate.objects.create(
            breakdown=incident,
            performed_at=performed_at,
            resulting_status=resulting_status,
            description=description.strip(),
            cost_amount=cost_amount,
            currency=currency,
            unavailability=incident.unavailability,
        )
        incident.repair_status = resulting_status
        incident.repair_completed_at = performed_at if resulting_status == "REPAIRED" else None
        incident.save()
        return incident


def mark_equipment_ready(
    *, actor: AbstractBaseUser, breakdown_uid: UUID, ready_at: datetime, reason: str
) -> BreakdownIncident:
    """Close this incident's current block while preserving all other blockers."""
    require_permission(actor=actor, permission=MANAGE)
    if not reason.strip():
        raise ValidationError("Explain the equipment readiness decision.")
    with transaction.atomic(), acting_as(actor):
        incident = _lock_incident(uid=breakdown_uid)
        _validate_event_time(incident=incident, performed_at=ready_at)
        if incident.repair_status != "REPAIRED" or incident.repair_completed_at is None:
            raise ValidationError("Complete the physical repair before marking equipment ready.")
        if incident.ready_for_work_at is not None:
            raise ValidationError("This incident has already been released for work.")
        if ready_at < incident.repair_completed_at or ready_at <= incident.unavailability.started_at:
            raise ValidationError(
                "Readiness must follow the block start and cannot precede repair completion."
            )
        block = incident.unavailability
        block.ended_at = ready_at
        block.end_reason = reason.strip()
        block.save()
        incident.ready_for_work_at = ready_at
        incident.save()
        sync_availability_status(equipment=incident.equipment, actor=actor)
        return incident


def reopen_breakdown(
    *, actor: AbstractBaseUser, breakdown_uid: UUID, reopened_at: datetime, reason: str
) -> BreakdownIncident:
    """Restart repair state and retain previous downtime and repair evidence."""
    require_permission(actor=actor, permission=MANAGE)
    if not reason.strip():
        raise ValidationError("Explain why the breakdown is being reopened.")
    with transaction.atomic(), acting_as(actor):
        incident = _lock_incident(uid=breakdown_uid)
        _validate_event_time(incident=incident, performed_at=reopened_at)
        if incident.repair_status != "REPAIRED":
            raise ValidationError("Only a repaired incident can be reopened.")
        if incident.ready_for_work_at and reopened_at < incident.ready_for_work_at:
            raise ValidationError("Reopening cannot precede the previous readiness decision.")
        old_block = incident.unavailability
        if old_block.ended_at is None:
            if reopened_at <= old_block.started_at:
                raise ValidationError("Reopening must follow the previous downtime start.")
            old_block.ended_at = reopened_at
            old_block.end_reason = "Continued by reopened incident: " + reason.strip()
            old_block.save()
        currency = incident.source_work_entry.planned_work_day.rental_item.currency
        RepairUpdate.objects.create(
            breakdown=incident,
            performed_at=reopened_at,
            resulting_status="OPEN",
            description=reason.strip(),
            currency=currency,
            unavailability=old_block,
        )
        incident.unavailability = EquipmentUnavailability.objects.create(
            equipment=incident.equipment,
            started_at=reopened_at,
            reason="Reopened breakdown",
            notes=reason.strip(),
        )
        incident.repair_status = "OPEN"
        incident.repair_completed_at = None
        incident.ready_for_work_at = None
        incident.save()
        sync_availability_status(equipment=incident.equipment, actor=actor)
        return incident


def correct_breakdown(
    *, actor: AbstractBaseUser, uid: UUID, description: str, reason: str
) -> BreakdownIncident:
    """Correct descriptive evidence without rewriting source-work attribution."""
    require_permission(actor=actor, permission=MANAGE)
    if not description.strip() or not reason.strip():
        raise ValidationError("Supply the corrected description and its reason.")
    with transaction.atomic(), acting_as(actor):
        incident = _lock_incident(uid=uid)
        incident.description = description.strip()
        incident.correction_reason = reason.strip()
        incident.save()
        return incident
