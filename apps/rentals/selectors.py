"""Authorized rental reads without lifecycle side effects."""

from datetime import date, timedelta
from importlib import import_module
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Count, Exists, F, OuterRef, Q, QuerySet
from django.utils import timezone

from apps.core.business import require_permission
from apps.core.exceptions import NotFoundError
from apps.core.hooks import resolve_permissions
from apps.rentals.models import EquipmentAssignment, Rental, RentalItem
from apps.rentals.permissions import VIEW_RENTALS


def rentals_queryset(
    *,
    actor: AbstractBaseUser,
    filters: Q | None = None,
) -> QuerySet[Rental]:
    require_permission(actor=actor, permission=VIEW_RENTALS)
    rows = Rental.objects.select_related("customer", "created_by", "updated_by").annotate(
        has_missing_price=Exists(
            RentalItem.objects.filter(rental_id=OuterRef("pk"), agreed_daily_rate__isnull=True)
        )
    )
    return rows.filter(filters).distinct() if filters is not None else rows


def get_rental(*, actor: AbstractBaseUser, uid: UUID) -> Rental:
    rental = rentals_queryset(actor=actor).filter(uid=uid).first()
    if rental is None:
        raise NotFoundError("Rental not found.", code=10500)
    return rental


def rental_items_queryset(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    filters: Q | None = None,
) -> QuerySet[RentalItem]:
    rental = get_rental(actor=actor, uid=rental_uid)
    rows = rental.items.select_related("original_equipment", "currency", "created_by", "updated_by")
    return rows.filter(filters) if filters is not None else rows


def get_rental_item(*, actor: AbstractBaseUser, uid: UUID) -> RentalItem:
    require_permission(actor=actor, permission=VIEW_RENTALS)
    item = (
        RentalItem.objects.select_related(
            "rental", "original_equipment", "currency", "created_by", "updated_by"
        )
        .filter(uid=uid, rental__deleted=False)
        .first()
    )
    if item is None:
        raise NotFoundError("Rental item not found.", code=10501)
    return item


def assignments_queryset(
    *,
    actor: AbstractBaseUser,
    item_uid: UUID,
    filters: Q | None = None,
) -> QuerySet[EquipmentAssignment]:
    item = get_rental_item(actor=actor, uid=item_uid)
    rows = item.equipment_assignments.select_related(
        "equipment", "rental_item__rental", "replaces_assignment", "created_by", "updated_by"
    )
    return rows.filter(filters) if filters is not None else rows


def get_assignment(*, actor: AbstractBaseUser, uid: UUID) -> EquipmentAssignment:
    require_permission(actor=actor, permission=VIEW_RENTALS)
    assignment = (
        EquipmentAssignment.objects.select_related(
            "equipment", "rental_item__rental", "replaces_assignment", "created_by", "updated_by"
        )
        .filter(uid=uid, rental_item__deleted=False, rental_item__rental__deleted=False)
        .first()
    )
    if assignment is None:
        raise NotFoundError("Equipment assignment not found.", code=10502)
    return assignment


def rental_summary(*, actor: AbstractBaseUser, filters: Q | None = None) -> dict:
    rows = rentals_queryset(actor=actor, filters=filters)
    totals = rows.aggregate(
        total=Count("pk", distinct=True),
        active=Count("pk", filter=Q(status="ACTIVE"), distinct=True),
        completed=Count("pk", filter=Q(status="COMPLETED"), distinct=True),
        cancelled=Count("pk", filter=Q(status="CANCELLED"), distinct=True),
        rentals_with_missing_prices=Count("pk", filter=Q(has_missing_price=True), distinct=True),
    )
    totals["active_items"] = RentalItem.objects.filter(rental__in=rows, rental__status="ACTIVE").count()
    today = timezone.localdate()
    totals["ending_soon"] = rows.filter(
        status="ACTIVE", planned_end_date__gte=today, planned_end_date__lte=today + timedelta(days=7)
    ).count()
    totals["missing_logs"] = None
    if "can_view_workdays" in resolve_permissions(actor):
        work = import_module("apps.workdays.selectors")
        totals["missing_logs"] = (
            work.expected_items_queryset(actor=actor, work_date=today).filter(rental__in=rows).count()
        )
    totals["items_with_missing_prices"] = RentalItem.objects.filter(
        rental__in=rows, agreed_daily_rate__isnull=True
    ).count()
    return totals


def completion_review(*, actor: AbstractBaseUser, uid: UUID, completed_on: date) -> dict:
    """Report known blockers without claiming unfinished work has been checked."""
    rental = get_rental(actor=actor, uid=uid)
    blockers = [
        {
            "code": "BILLING_INTEGRATION_REQUIRED",
            "message": "Rental completion remains disabled until authoritative billing eligibility is implemented.",
        }
    ]
    work = import_module("apps.workdays.models")
    if work.PlannedWorkDay.objects.filter(rental_item__rental=rental, completed_at__isnull=True).exists():
        blockers.append(
            {
                "code": "UNFINISHED_PLANNED_WORK",
                "message": "Complete or reconcile the unfinished planned work.",
            }
        )
    if work.WorkEntry.objects.filter(
        planned_work_day__rental_item__rental=rental, voided_at__isnull=True, work_date__gt=completed_on
    ).exists():
        blockers.append(
            {
                "code": "LATER_WORK_ENTRIES",
                "message": "Recorded work exists after the proposed completion date.",
            }
        )
    if (
        EquipmentAssignment.objects.filter(rental_item__rental=rental, effective_until__isnull=True)
        .exclude(equipment_id=F("rental_item__original_equipment_id"))
        .exists()
    ):
        blockers.append(
            {"code": "ACTIVE_SUBSTITUTE", "message": "End the active replacement assignment explicitly."}
        )
    if rental.status != "ACTIVE":
        blockers.append({"code": "RENTAL_NOT_ACTIVE", "message": "Only an active rental can be completed."})
    if completed_on < rental.start_date or completed_on > timezone.localdate():
        blockers.append(
            {"code": "INVALID_COMPLETION_DATE", "message": "Select a date from start through today."}
        )
    missing_items = list(rental.items.filter(agreed_daily_rate__isnull=True).values_list("uid", flat=True))
    if missing_items:
        blockers.append({"code": "MISSING_AGREED_PRICES", "message": "Resolve the missing agreed prices."})
    return {
        "rental_uid": rental.uid,
        "completed_on": completed_on,
        "can_complete": False,
        "blockers": blockers,
        "missing_price_item_uids": missing_items,
    }
