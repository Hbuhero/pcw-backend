"""Actual-date registers and calendar-based reporting obligations."""

from datetime import date, datetime, time, timedelta
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Count, Exists, F, OuterRef, Q, QuerySet, Subquery, Sum
from django.utils import timezone

from apps.breakdowns.models import BreakdownIncident
from apps.core.business import require_permission
from apps.core.exceptions import NotFoundError
from apps.rentals.models import EquipmentAssignment, RentalItem
from apps.workdays.models import PlannedWorkDay, WorkEntry
from apps.workdays.permissions import VIEW_WORKDAYS


def work_entries_queryset(*, actor: AbstractBaseUser, filters: Q | None = None) -> QuerySet[WorkEntry]:
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    rows = WorkEntry.objects.select_related(
        "planned_work_day__rental_item__rental__customer",
        "planned_work_day__rental_item__original_equipment",
        "planned_work_day__category",
        "assignment__equipment",
        "operator",
        "resumes_breakdown",
        "created_by",
        "updated_by",
        "incident",
    )
    rows = rows.annotate(actual_total_minutes=F("actual_base_minutes") + F("actual_extension_minutes"))
    return rows.filter(filters).distinct() if filters is not None else rows


def get_work_entry(*, actor: AbstractBaseUser, uid: UUID) -> WorkEntry:
    row = work_entries_queryset(actor=actor).filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Work entry not found.")
    return row


def planned_days_queryset(*, actor: AbstractBaseUser, filters: Q | None = None) -> QuerySet[PlannedWorkDay]:
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    rows = PlannedWorkDay.objects.select_related("rental_item__rental", "category").annotate(
        actual_base_minutes=Sum("entries__actual_base_minutes", filter=Q(entries__voided_at__isnull=True)),
        actual_extension_minutes=Sum(
            "entries__actual_extension_minutes", filter=Q(entries__voided_at__isnull=True)
        ),
    )
    return rows.filter(filters).distinct() if filters is not None else rows


def expected_items_queryset(
    *, actor: AbstractBaseUser, work_date: date, missing_only: bool = True, filters: Q | None = None
) -> QuerySet[RentalItem]:
    """Count original contracted items once, regardless of substitute contributions."""
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    start = timezone.make_aware(datetime.combine(work_date, time.min))
    end = start + timedelta(days=1)
    entries = WorkEntry.objects.filter(
        planned_work_day__rental_item=OuterRef("pk"), work_date=work_date, voided_at__isnull=True
    )
    unfinished = BreakdownIncident.objects.filter(
        source_work_entry__planned_work_day__rental_item=OuterRef("pk"),
        source_work_entry__planned_work_day__completed_at__isnull=True,
        occurred_at__lt=end,
    ).order_by("occurred_at")
    assignments = (
        EquipmentAssignment.objects.filter(rental_item=OuterRef("pk"), effective_from__lt=end)
        .filter(Q(effective_until__isnull=True) | Q(effective_until__gt=start))
        .order_by("-effective_from")
    )
    rows = (
        RentalItem.objects.select_related("rental__customer", "original_equipment")
        .filter(
            rental__deleted=False,
            rental__start_date__lte=work_date,
        )
        .filter(Q(rental__planned_end_date__isnull=True) | Q(rental__planned_end_date__gte=work_date))
        .filter(Q(rental__completed_on__isnull=True) | Q(rental__completed_on__gte=work_date))
        .filter(Q(rental__cancelled_at__isnull=True) | Q(rental__cancelled_at__date__gt=work_date))
        .annotate(
            has_daily_entry=Exists(entries),
            actual_equipment_uid=Subquery(assignments.values("equipment__uid")[:1]),
            actual_equipment_code=Subquery(assignments.values("equipment__code")[:1]),
            assignment_uid=Subquery(assignments.values("uid")[:1]),
            unfinished_breakdown_uid=Subquery(unfinished.values("uid")[:1]),
        )
    )
    if work_date > timezone.localdate():
        rows = rows.none()
    if missing_only:
        rows = rows.filter(has_daily_entry=False)
    return rows.filter(filters).distinct() if filters is not None else rows


def daily_summary(
    *,
    actor: AbstractBaseUser,
    work_date: date,
    rental_uid: UUID | None = None,
    entry_filters: Q | None = None,
    item_filters: Q | None = None,
) -> dict:
    entries = work_entries_queryset(actor=actor, filters=Q(work_date=work_date, voided_at__isnull=True))
    expected = expected_items_queryset(actor=actor, work_date=work_date, missing_only=False)
    if entry_filters is not None:
        entries = entries.filter(entry_filters).distinct()
    if item_filters is not None:
        expected = expected.filter(item_filters).distinct()
    if rental_uid is not None:
        entries = entries.filter(planned_work_day__rental_item__rental__uid=rental_uid)
        expected = expected.filter(rental__uid=rental_uid)
    totals = entries.aggregate(
        base_minutes=Sum("actual_base_minutes"),
        extension_minutes=Sum("actual_extension_minutes"),
        operators=Count("operator", distinct=True),
        working_equipment=Count(
            "assignment__equipment",
            filter=Q(actual_base_minutes__gt=0) | Q(actual_extension_minutes__gt=0),
            distinct=True,
        ),
    )
    total = expected.count()
    missing = expected.filter(has_daily_entry=False).count()
    return {
        **{key: value or 0 for key, value in totals.items()},
        "total": total,
        "missing": missing,
        "logged": total - missing,
    }
