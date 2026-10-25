"""Authorize and record work without conflating hours, obligations or repairs."""

from datetime import date, datetime, time, timedelta
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.breakdowns.models import BreakdownIncident
from apps.breakdowns.permissions import MANAGE as MANAGE_BREAKDOWNS
from apps.business_settings.models import WorkCategory
from apps.core.business import require_permission
from apps.core.context import acting_as
from apps.core.exceptions import NotFoundError, ValidationError
from apps.equipments.availability import sync_availability_status
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.operators.models import Operator
from apps.rentals.models import EquipmentAssignment, Rental, RentalItem
from apps.workdays.models import PlannedWorkDay, WorkEntry
from apps.workdays.permissions import MANAGE_WORKDAYS


def validate_minutes(*, base: int, extension: int, expected_extension: int = 0) -> None:
    """Validate quarter-hour measures without deriving a category from them."""
    for minutes in (base, extension, expected_extension):
        if type(minutes) is not int or minutes < 0 or minutes % 15:
            raise ValidationError("Minutes must be nonnegative integers in 15-minute increments.")
    if base + extension > 1440 or expected_extension > 1440:
        raise ValidationError("A work entry cannot contain more than 24 hours.")


def validate_work_date(*, rental: Rental, work_date: date) -> None:
    """Enforce inclusive agreement dates and prohibit future operational work."""
    if work_date < rental.start_date:
        raise ValidationError("Work cannot precede the rental start date.")
    if work_date > timezone.localdate():
        raise ValidationError("Actual work cannot be recorded in the future.")
    if rental.planned_end_date and work_date > rental.planned_end_date:
        raise ValidationError("Extend the fixed rental before recording later work.")
    if rental.status != "ACTIVE":
        raise ValidationError("Only active rentals accept work entries.")


def validate_assignment_date(*, assignment: EquipmentAssignment, work_date: date) -> None:
    """Reject date-only attribution across an intraday handover."""
    start = timezone.make_aware(datetime.combine(work_date, time.min))
    end = start + timedelta(days=1)
    if assignment.effective_from >= end or (
        assignment.effective_until and assignment.effective_until <= start
    ):
        raise ValidationError("The assignment does not cover the work date.")
    transitions = EquipmentAssignment.all_objects.filter(
        rental_item=assignment.rental_item, effective_from__gt=start, effective_from__lt=end
    )
    if (
        transitions.exists()
        and WorkEntry.objects.filter(
            planned_work_day__rental_item=assignment.rental_item,
            work_date=work_date,
            voided_at__isnull=True,
            attribution_reviewed_at__isnull=True,
        )
        .exclude(assignment=assignment)
        .exists()
    ):
        raise ValidationError(
            "This date contains a handover. Record work on an unambiguous date or review its attribution."
        )


def create_work_entry(
    *,
    actor: AbstractBaseUser,
    item_uid: UUID,
    assignment_uid: UUID,
    operator_uid: UUID,
    work_date: date,
    mode: str,
    actual_base_minutes: int,
    actual_extension_minutes: int = 0,
    category_uid: UUID | None = None,
    expected_extension_minutes: int = 0,
    breakdown_uid: UUID | None = None,
    occurred_at: datetime | None = None,
    notes: str = "",
    complete_plan: bool = False,
) -> WorkEntry:
    """Record one contribution; a breakdown and its downtime commit with it."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    if mode == "BREAKDOWN":
        require_permission(actor=actor, permission=MANAGE_BREAKDOWNS)
    if mode not in ("NORMAL", "BREAKDOWN", "RESUME"):
        raise ValidationError("Choose NORMAL, BREAKDOWN or RESUME.")
    if mode == "NORMAL" and breakdown_uid is not None:
        raise ValidationError("Use resumed work to contribute to an interrupted planned day.")
    validate_minutes(
        base=actual_base_minutes,
        extension=actual_extension_minutes,
        expected_extension=expected_extension_minutes,
    )
    if mode != "BREAKDOWN" and actual_base_minutes + actual_extension_minutes == 0:
        raise ValidationError("Normal and resumed work require a positive actual contribution.")
    item = RentalItem.objects.select_related("rental").filter(uid=item_uid).first()
    assignment = (
        EquipmentAssignment.objects.select_related("equipment")
        .filter(uid=assignment_uid, rental_item=item)
        .first()
    )
    if item is None or assignment is None:
        raise NotFoundError("Select an assignment belonging to the rental item.")

    with transaction.atomic(), acting_as(actor):
        equipment = Equipment.objects.select_for_update().get(pk=assignment.equipment_id)
        if not equipment.active:
            raise ValidationError("Inactive equipment cannot record new work.")
        rental = Rental.objects.select_for_update().get(pk=item.rental_id)
        assignment = EquipmentAssignment.objects.select_for_update().get(pk=assignment.pk)
        validate_work_date(rental=rental, work_date=work_date)
        validate_assignment_date(assignment=assignment, work_date=work_date)
        operator = Operator.objects.filter(uid=operator_uid, active=True).first()
        if operator is None:
            raise ValidationError("Select an active operator.")

        # Reuse the originating obligation for resumed work and further failures.
        incident = None
        if breakdown_uid is not None:
            incident = (
                BreakdownIncident.objects.select_related("source_work_entry__planned_work_day")
                .filter(uid=breakdown_uid)
                .first()
            )
            if incident is None or incident.source_work_entry.planned_work_day.rental_item_id != item.pk:
                raise ValidationError("The breakdown must belong to this rental item.")
            plan = PlannedWorkDay.objects.select_for_update().get(
                pk=incident.source_work_entry.planned_work_day_id
            )
            incident = BreakdownIncident.objects.select_for_update().get(pk=incident.pk)
            if timezone.localdate(incident.occurred_at) > work_date:
                raise ValidationError("Resumed work cannot precede its breakdown.")
        else:
            if mode == "RESUME":
                raise ValidationError("Select the breakdown being resumed.")
            category = WorkCategory.objects.filter(uid=category_uid, active=True).first()
            if category is None:
                raise ValidationError("Select an active work category.")
            plan, _ = PlannedWorkDay.objects.get_or_create(
                rental_item=item,
                planned_date=work_date,
                defaults={"category": category, "expected_extension_minutes": expected_extension_minutes},
            )
            plan = PlannedWorkDay.objects.select_for_update().get(pk=plan.pk)
            if plan.category_id != category.pk:
                raise ValidationError("Correct the existing planned category before using another one.")
            if mode == "BREAKDOWN" and plan.expected_extension_minutes != expected_extension_minutes:
                raise ValidationError("Correct the planned extension expectation before changing it.")
        if plan.completed_at is not None:
            raise ValidationError("Reopen the planned day with a reason before adding contributions.")

        # A normal/resume entry must have an operationally ready performer.
        start = timezone.make_aware(datetime.combine(work_date, time.min))
        end = start + timedelta(days=1)
        blocks = EquipmentUnavailability.objects.filter(equipment=equipment, started_at__lt=end).filter(
            Q(ended_at__isnull=True) | Q(ended_at__gt=start)
        )
        if mode != "BREAKDOWN" and blocks.exists():
            raise ValidationError(
                "Downtime overlaps this work date. Review the exact attribution before saving."
            )
        if mode == "BREAKDOWN":
            if not notes.strip():
                raise ValidationError("Describe the breakdown.")
            if occurred_at is None:
                raise ValidationError("Supply the breakdown occurrence time.")
            if timezone.is_naive(occurred_at):
                raise ValidationError("The occurrence time must include a timezone.")
            if (
                timezone.localdate(occurred_at) != work_date
                or occurred_at > timezone.now()
                or occurred_at < assignment.effective_from
            ):
                raise ValidationError(
                    "Breakdown time must fall on the work date, after assignment start, and not in the future."
                )
            if assignment.effective_until and occurred_at >= assignment.effective_until:
                raise ValidationError("Breakdown time is outside the assignment.")

        entry = WorkEntry.objects.create(
            planned_work_day=plan,
            assignment=assignment,
            operator=operator,
            work_date=work_date,
            mode=mode,
            actual_base_minutes=actual_base_minutes,
            actual_extension_minutes=actual_extension_minutes,
            resumes_breakdown=incident if mode == "RESUME" else None,
            notes=notes.strip(),
        )
        if mode == "BREAKDOWN":
            block = EquipmentUnavailability.objects.create(
                equipment=equipment, started_at=occurred_at, reason="Breakdown", notes=notes.strip()
            )
            BreakdownIncident.objects.create(
                equipment=equipment,
                source_work_entry=entry,
                occurred_at=occurred_at,
                description=notes.strip(),
                expected_category=plan.category,
                expected_extension_minutes_snapshot=plan.expected_extension_minutes,
                unavailability=block,
            )
            sync_availability_status(equipment=equipment, actor=actor)
        elif complete_plan:
            plan.completed_at = timezone.now()
            plan.completed_by = actor
            plan.save()
        return entry


def update_work_entry(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    correction_reason: str,
    actual_base_minutes: int | None = None,
    actual_extension_minutes: int | None = None,
    notes: str | None = None,
    assignment_uid: UUID | None = None,
    work_date: date | None = None,
    operator_uid: UUID | None = None,
    review_attribution: bool = False,
) -> WorkEntry:
    """Correct contribution and explicitly reviewed attribution within the same item."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    if not correction_reason.strip():
        raise ValidationError("Explain the work correction.")
    previous = (
        WorkEntry.objects.select_related("assignment", "planned_work_day__rental_item")
        .filter(uid=uid)
        .first()
    )
    if previous is None:
        raise NotFoundError("Work entry not found.")
    destination = previous.assignment
    if assignment_uid is not None:
        destination = EquipmentAssignment.objects.filter(
            uid=assignment_uid,
            rental_item_id=previous.planned_work_day.rental_item_id,
        ).first()
        if destination is None:
            raise ValidationError("The corrected assignment must belong to the same rental item.")
    if (assignment_uid is not None or work_date is not None) and not review_attribution:
        raise ValidationError("Explicitly confirm the review of physical attribution.")
    with transaction.atomic(), acting_as(actor):
        list(
            Equipment.objects.select_for_update()
            .filter(
                pk__in=[previous.assignment.equipment_id, destination.equipment_id],
            )
            .order_by("pk")
        )
        rental = Rental.objects.select_for_update().get(pk=previous.planned_work_day.rental_item.rental_id)
        PlannedWorkDay.objects.select_for_update().get(pk=previous.planned_work_day_id)
        entry = WorkEntry.objects.select_for_update().get(pk=previous.pk)
        if entry.assignment_id != previous.assignment_id:
            raise ValidationError("This entry's attribution changed. Reload it before correcting it.")
        if entry.voided_at:
            raise ValidationError("A voided entry cannot be corrected.")
        actual_base_minutes = (
            entry.actual_base_minutes if actual_base_minutes is None else actual_base_minutes
        )
        actual_extension_minutes = (
            entry.actual_extension_minutes if actual_extension_minutes is None else actual_extension_minutes
        )
        validate_minutes(base=actual_base_minutes, extension=actual_extension_minutes)
        if entry.mode != "BREAKDOWN" and actual_base_minutes + actual_extension_minutes == 0:
            raise ValidationError("Normal and resumed work require a positive contribution.")
        if review_attribution:
            corrected_date = work_date or entry.work_date
            validate_work_date(rental=rental, work_date=corrected_date)
            start = timezone.make_aware(datetime.combine(corrected_date, time.min))
            end = start + timedelta(days=1)
            destination = EquipmentAssignment.objects.select_for_update().get(pk=destination.pk)
            if destination.effective_from >= end or (
                destination.effective_until and destination.effective_until <= start
            ):
                raise ValidationError("The corrected assignment does not cover the selected date.")
            if entry.mode == "BREAKDOWN" and (
                destination.pk != entry.assignment_id or corrected_date != entry.work_date
            ):
                raise ValidationError(
                    "Incident source attribution cannot change independently of its incident history."
                )
            if entry.resumes_breakdown_id and corrected_date < timezone.localdate(
                entry.resumes_breakdown.occurred_at
            ):
                raise ValidationError("Resumed work cannot precede its incident.")
            entry.assignment = destination
            entry.work_date = corrected_date
            entry.attribution_reviewed_at = timezone.now()
        if operator_uid is not None:
            operator = Operator.objects.filter(uid=operator_uid).first()
            if operator is None or (not operator.active and operator.pk != entry.operator_id):
                raise ValidationError("Select an active operator for the correction.")
            entry.operator = operator
        entry.actual_base_minutes = actual_base_minutes
        entry.actual_extension_minutes = actual_extension_minutes
        if notes is not None:
            entry.notes = notes.strip()
        entry.correction_reason = correction_reason.strip()
        entry.save()
        return entry


def set_plan_completion(
    *, actor: AbstractBaseUser, uid: UUID, completed: bool, reason: str = ""
) -> PlannedWorkDay:
    """Complete or explicitly reopen an obligation independently of repair state."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    previous = PlannedWorkDay.objects.select_related("rental_item").filter(uid=uid).first()
    if previous is None:
        raise NotFoundError("Planned day not found.")
    if not completed and not reason.strip():
        raise ValidationError("Explain why the planned day must be reopened.")
    with transaction.atomic(), acting_as(actor):
        Rental.objects.select_for_update().get(pk=previous.rental_item.rental_id)
        plan = PlannedWorkDay.objects.select_for_update().get(pk=previous.pk)
        if completed and not plan.entries.filter(voided_at__isnull=True).exists():
            raise ValidationError("Record work before completing the planned day.")
        plan.completed_at = timezone.now() if completed else None
        plan.completed_by = actor if completed else None
        if not completed:
            plan.correction_reason = reason.strip()
        plan.save()
        return plan


def void_work_entry(*, actor: AbstractBaseUser, uid: UUID, reason: str) -> WorkEntry:
    """Retain an invalid contribution while excluding it from totals."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    if not reason.strip():
        raise ValidationError("Explain why this entry is being voided.")
    previous = (
        WorkEntry.objects.select_related("assignment", "planned_work_day__rental_item")
        .filter(uid=uid)
        .first()
    )
    if previous is None:
        raise NotFoundError("Work entry not found.")
    with transaction.atomic(), acting_as(actor):
        Equipment.objects.select_for_update().get(pk=previous.assignment.equipment_id)
        Rental.objects.select_for_update().get(pk=previous.planned_work_day.rental_item.rental_id)
        plan = PlannedWorkDay.objects.select_for_update().get(pk=previous.planned_work_day_id)
        entry = WorkEntry.objects.select_for_update().get(pk=previous.pk)
        if BreakdownIncident.objects.filter(source_work_entry=entry).exists():
            raise ValidationError(
                "This entry owns incident history. Correct it without discarding that history."
            )
        entry.voided_at = timezone.now()
        entry.void_reason = reason.strip()
        entry.save()
        plan.completed_at = None
        plan.completed_by = None
        plan.save()
        return entry


def save_planned_work_day(
    *,
    actor: AbstractBaseUser,
    uid: UUID | None,
    item_uid: UUID,
    planned_date: date,
    category_uid: UUID,
    expected_extension_minutes: int = 0,
    reason: str = "",
    supplied_fields: frozenset[str] | None = None,
) -> PlannedWorkDay:
    """Plan an obligation or explicitly correct its category and expectation."""
    require_permission(actor=actor, permission=MANAGE_WORKDAYS)
    item = RentalItem.objects.select_related("rental").filter(uid=item_uid).first()
    category = WorkCategory.objects.filter(uid=category_uid).first()
    if item is None or category is None:
        raise ValidationError("Select an existing rental item and active category.")
    if uid and not reason.strip():
        raise ValidationError("Explain the planned-work correction.")
    with transaction.atomic(), acting_as(actor):
        rental = Rental.objects.select_for_update().get(pk=item.rental_id)
        validate_work_date(rental=rental, work_date=planned_date)
        if uid:
            row = (
                PlannedWorkDay.objects.select_for_update()
                .filter(uid=uid, rental_item=item, planned_date=planned_date)
                .first()
            )
            if row is None:
                raise NotFoundError("Planned day not found; its item and original date cannot be changed.")
            if row.completed_at:
                raise ValidationError("Reopen the planned day before correcting it.")
            if supplied_fields is not None:
                if "category_uid" not in supplied_fields:
                    category = row.category
                if "expected_extension_minutes" not in supplied_fields:
                    expected_extension_minutes = row.expected_extension_minutes
        else:
            if PlannedWorkDay.objects.filter(rental_item=item, planned_date=planned_date).exists():
                raise ValidationError("A planned day already exists for this item and date.")
            row = PlannedWorkDay(rental_item=item, planned_date=planned_date)
        if not category.active and (not uid or category.pk != row.category_id):
            raise ValidationError("Select an active work category.")
        validate_minutes(base=0, extension=0, expected_extension=expected_extension_minutes)

        row.category = category
        row.expected_extension_minutes = expected_extension_minutes
        row.correction_reason = reason.strip()
        row.save()
        return row
