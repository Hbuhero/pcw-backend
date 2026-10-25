"""Maintain tasks and their own equipment blocks atomically."""

from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from django.contrib.auth import get_user_model
from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.utils import timezone

from apps.breakdowns.models import BreakdownIncident
from apps.business_settings.models import Currency
from apps.core.business import require_permission
from apps.core.context import acting_as
from apps.core.exceptions import NotFoundError, ValidationError
from apps.core.validators import validate_rate_amount
from apps.equipments.availability import sync_availability_status
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.maintenance.models import MaintenanceTask
from apps.maintenance.permissions import MANAGE


def save_maintenance_task(
    *,
    actor: AbstractBaseUser,
    uid: UUID | None,
    equipment_uid: UUID,
    task_type: str,
    title: str,
    due_date: date,
    currency_code: str,
    assignee_uid: UUID | None = None,
    breakdown_uid: UUID | None = None,
    notes: str = "",
    supplied_fields: frozenset[str] | None = None,
) -> MaintenanceTask:
    """Save scheduling fields; omitted update fields retain their locked values."""
    require_permission(actor=actor, permission=MANAGE)
    previous = MaintenanceTask.objects.filter(uid=uid).first() if uid else None
    if uid and previous is None:
        raise NotFoundError("Maintenance task not found.")
    equipment = Equipment.objects.filter(uid=equipment_uid).first()
    if equipment is None:
        raise ValidationError("Select existing equipment.")

    with transaction.atomic(), acting_as(actor):
        # Lock both machines before moving a scheduled task between them.
        equipment_ids = [equipment.pk]
        if previous is not None:
            equipment_ids.append(previous.equipment_id)
        locked_equipment = {
            row.pk: row
            for row in Equipment.objects.select_for_update().filter(pk__in=equipment_ids).order_by("pk")
        }
        row = MaintenanceTask.objects.select_for_update().get(pk=previous.pk) if previous else None
        if row is not None:
            if row.status != "SCHEDULED":
                raise ValidationError("Only scheduled tasks can be revised.")
            if row.equipment_id != previous.equipment_id:
                raise ValidationError("The task's equipment changed. Reload it before saving.")
            if supplied_fields is not None:
                equipment = (
                    equipment if "equipment_uid" in supplied_fields else locked_equipment[row.equipment_id]
                )
                task_type = task_type if "task_type" in supplied_fields else row.task_type
                title = title if "title" in supplied_fields else row.title
                due_date = due_date if "due_date" in supplied_fields else row.due_date
                currency_code = currency_code if "currency_code" in supplied_fields else row.currency_id
                assignee_uid = (
                    assignee_uid
                    if "assignee_uid" in supplied_fields
                    else (row.assignee_user.uid if row.assignee_user_id else None)
                )
                breakdown_uid = (
                    breakdown_uid
                    if "breakdown_uid" in supplied_fields
                    else (row.breakdown.uid if row.breakdown_id else None)
                )
                notes = notes if "notes" in supplied_fields else row.notes
        equipment = locked_equipment[equipment.pk]

        # Validate references and the complete proposed schedule before saving.
        if not equipment.active:
            raise ValidationError("Select active equipment.")
        if task_type not in ("INSPECTION", "SERVICE", "REPAIR", "OTHER"):
            raise ValidationError("Choose a valid maintenance type.")
        if not 4 <= len(title.strip()) <= 200:
            raise ValidationError("Task title must contain 4 to 200 characters.")
        if due_date < timezone.localdate() and (row is None or due_date != row.due_date):
            raise ValidationError("Choose a due date today or later, or retain the existing overdue date.")
        currency = Currency.objects.filter(code=currency_code).first()
        if currency is None or (not currency.active and (row is None or currency.pk != row.currency.pk)):
            raise ValidationError("Select an active cost currency.")
        assignee = None
        if assignee_uid:
            assignee = get_user_model().objects.filter(uid=assignee_uid).first()
            retained = row is not None and assignee is not None and assignee.pk == row.assignee_user_id
            if not retained and (
                assignee is None or not assignee.can_authenticate or not assignee.is_staff_account
            ):
                raise ValidationError("Select an active internal or system staff account.")
        incident = None
        if breakdown_uid:
            incident = BreakdownIncident.objects.filter(uid=breakdown_uid, equipment=equipment).first()
            if incident is None:
                raise ValidationError("The linked breakdown must affect this machine.")

        if row is None:
            row = MaintenanceTask()
        row.equipment = equipment
        row.task_type = task_type
        row.title = title.strip()
        row.due_date = due_date
        row.currency = currency
        row.assignee_user = assignee
        row.breakdown = incident
        row.notes = notes.strip()
        row.save()
        return row


def transition_maintenance(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    action: str,
    performed_at: datetime,
    reason: str = "",
    performed_work: str = "",
    cost_amount: Decimal | None = None,
) -> MaintenanceTask:
    """Start, complete or cancel a task while changing only its own downtime."""
    require_permission(actor=actor, permission=MANAGE)
    previous = MaintenanceTask.objects.filter(uid=uid).first()
    if previous is None:
        raise NotFoundError("Maintenance task not found.")
    if timezone.is_naive(performed_at):
        raise ValidationError("The transition time must include a timezone.")
    if performed_at > timezone.now():
        raise ValidationError("The transition time cannot be in the future.")
    with transaction.atomic(), acting_as(actor):
        equipment = Equipment.objects.select_for_update().get(pk=previous.equipment_id)
        row = (
            MaintenanceTask.objects.select_for_update(of=("self",))
            .select_related("currency", "unavailability")
            .get(pk=previous.pk)
        )
        if row.equipment_id != equipment.pk:
            raise ValidationError("The task's equipment changed. Reload it before changing its status.")

        if action == "START":
            if row.status != "SCHEDULED":
                raise ValidationError("Only a scheduled task can be started.")
            if performed_at < row.created_at:
                raise ValidationError("Start cannot precede task creation.")
            row.unavailability = EquipmentUnavailability.objects.create(
                equipment=equipment,
                started_at=performed_at,
                reason="Maintenance: " + row.title[:220],
            )
            row.status = "IN_PROGRESS"
            row.started_at = performed_at
        elif action in ("COMPLETE", "CANCEL"):
            if action == "COMPLETE" and row.status != "IN_PROGRESS":
                raise ValidationError("Start the task before completing it.")
            if action == "CANCEL" and row.status not in ("SCHEDULED", "IN_PROGRESS"):
                raise ValidationError("Only scheduled or in-progress tasks can be cancelled.")
            if performed_at < row.created_at or (row.started_at and performed_at <= row.started_at):
                raise ValidationError("The transition must follow task creation and any recorded start.")
            if action == "COMPLETE":
                if not performed_work.strip():
                    raise ValidationError("Describe the work performed.")
                if cost_amount is not None:
                    cost_amount = validate_rate_amount(
                        cost_amount, decimal_places=row.currency.decimal_places, label="Maintenance cost"
                    )
                row.status = "COMPLETED"
                row.completed_at = performed_at
                row.performed_work = performed_work.strip()
                row.cost_amount = cost_amount
            else:
                if not reason.strip():
                    raise ValidationError("Explain the cancellation.")
                row.status = "CANCELLED"
                row.cancelled_at = performed_at
                row.cancellation_reason = reason.strip()
            if row.unavailability_id:
                row.unavailability.ended_at = performed_at
                row.unavailability.end_reason = (
                    performed_work.strip() if action == "COMPLETE" else reason.strip()
                )
                row.unavailability.save()
        else:
            raise ValidationError("Choose a valid maintenance action.")
        row.save()
        sync_availability_status(equipment=equipment, actor=actor)
        return row
