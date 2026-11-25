"""Work registers, missing-log obligations and unit totals derived from logged hours."""

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db.models import (
    Case,
    CharField,
    Count,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    Sum,
    Value,
    When,
)
from django.db.models.functions import Coalesce
from django.utils import timezone

from apps.core.business import require_permission
from apps.core.exceptions import NotFoundError
from apps.equipments.models import EquipmentUnavailability
from apps.rentals.models import HirePeriod, RentalItem
from apps.workdays import rules
from apps.workdays.models import WorkDay, WorkEntry
from apps.workdays.permissions import VIEW_WORKDAYS

LIVE = Q(entries__voided_at__isnull=True)


def work_entries_queryset(*, actor: AbstractBaseUser, filters: Q | None = None) -> QuerySet[WorkEntry]:
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    rows = WorkEntry.objects.select_related(
        "work_day__rental_item__rental__customer",
        "work_day__rental_item__equipment",
        "equipment",
        "operator",
        "created_by",
        "updated_by",
    ).annotate(total_minutes=F("day_minutes") + F("night_minutes") + F("extension_minutes"))
    return rows.filter(filters).distinct() if filters is not None else rows


def get_work_entry(*, actor: AbstractBaseUser, uid: UUID) -> WorkEntry:
    row = work_entries_queryset(actor=actor).filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Work entry not found.")
    return row


def work_days_queryset(*, actor: AbstractBaseUser, filters: Q | None = None) -> QuerySet[WorkDay]:
    """Days with their logged normal and extension minutes; units are derived from these sums."""
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    rows = WorkDay.objects.select_related("rental_item__rental__customer", "rental_item__equipment").annotate(
        logged_day_minutes=Coalesce(Sum("entries__day_minutes", filter=LIVE), 0),
        logged_night_minutes=Coalesce(Sum("entries__night_minutes", filter=LIVE), 0),
        logged_extension_minutes=Coalesce(Sum("entries__extension_minutes", filter=LIVE), 0),
    )
    if filters is not None:
        rows = rows.filter(pk__in=WorkDay.objects.filter(filters).values("pk"))
    return rows


def get_work_day(*, actor: AbstractBaseUser, uid: UUID) -> WorkDay:
    row = work_days_queryset(actor=actor, filters=Q(uid=uid)).first()
    if row is None:
        raise NotFoundError("Work day not found.")
    return row


def interrupted_days_queryset(*, actor: AbstractBaseUser, item_uid: UUID) -> QuerySet[WorkDay]:
    """Days a breakdown interrupted, which resume entries can still finish."""
    return work_days_queryset(actor=actor, filters=Q(rental_item__uid=item_uid, breakdowns__isnull=False))


def _whole_day_down(work_date: date):
    start = timezone.make_aware(datetime.combine(work_date, time.min), timezone.get_default_timezone())
    return EquipmentUnavailability.objects.filter(
        equipment_id=OuterRef("equipment_id"), started_at__lte=start
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gte=start + timedelta(days=1)))


def missing_logs_queryset(
    *, actor: AbstractBaseUser, work_date: date, missing_only: bool = True, filters: Q | None = None
) -> QuerySet[RentalItem]:
    """Items on hire that day: LOGGED with a work day, DOWN when every machine was down, else MISSING."""
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    covering = HirePeriod.objects.filter(rental_item=OuterRef("pk"), start_date__lte=work_date).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=work_date)
    )
    ready = covering.filter(~Exists(_whole_day_down(work_date)))
    latest = covering.order_by("-start_date")
    rows = (
        RentalItem.objects.select_related("rental__customer", "equipment")
        .filter(Exists(covering), rental__deleted=False)
        .exclude(rental__status="CANCELLED")
        .annotate(
            logged=Exists(WorkDay.objects.filter(rental_item=OuterRef("pk"), work_date=work_date)),
            has_ready_machine=Exists(ready),
            actual_equipment_uid=Subquery(latest.values("equipment__uid")[:1]),
            actual_equipment_code=Subquery(latest.values("equipment__code")[:1]),
            actual_equipment_name=Subquery(latest.values("equipment__name")[:1]),
            hire_period_uid=Subquery(latest.values("uid")[:1]),
        )
        .annotate(
            log_state=Case(
                When(logged=True, then=Value("LOGGED")),
                When(has_ready_machine=False, then=Value("DOWN")),
                default=Value("MISSING"),
                output_field=CharField(),
            )
        )
    )
    if work_date > timezone.localdate():
        rows = rows.none()
    if missing_only:
        rows = rows.filter(log_state="MISSING")
    return rows.filter(filters).distinct() if filters is not None else rows


def unit_totals(days: QuerySet[WorkDay]) -> dict:
    """Day units per day and shift, plus extension hours pooled across the days, then converted."""
    day_units = Decimal("0")
    extension_minutes = 0
    count = 0
    for day in days.values("logged_day_minutes", "logged_night_minutes", "logged_extension_minutes"):
        count += 1
        day_units += rules.day_units(
            day_minutes=day["logged_day_minutes"], night_minutes=day["logged_night_minutes"]
        )
        extension_minutes += day["logged_extension_minutes"]
    extension_days = rules.extension_days(extension_minutes)
    return {
        "days": count,
        "day_units": day_units,
        "extension_minutes": extension_minutes,
        "extension_days": extension_days,
        "total_units": day_units + extension_days,
    }


def work_totals(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID | None = None,
    item_uid: UUID | None = None,
    date_from: date | None = None,
    date_to: date | None = None,
) -> dict:
    criteria = Q()
    if rental_uid is not None:
        criteria &= Q(rental_item__rental__uid=rental_uid)
    if item_uid is not None:
        criteria &= Q(rental_item__uid=item_uid)
    if date_from is not None:
        criteria &= Q(work_date__gte=date_from)
    if date_to is not None:
        criteria &= Q(work_date__lte=date_to)
    return unit_totals(work_days_queryset(actor=actor, filters=criteria))


def daily_summary(
    *,
    actor: AbstractBaseUser,
    work_date: date,
    rental_uid: UUID | None = None,
    entry_filters: Q | None = None,
    item_filters: Q | None = None,
) -> dict:
    """Hours actually worked on the date, and which items still owe a log for it."""
    entries = work_entries_queryset(actor=actor, filters=Q(work_date=work_date, voided_at__isnull=True))
    items = missing_logs_queryset(actor=actor, work_date=work_date, missing_only=False)
    if entry_filters is not None:
        entries = entries.filter(entry_filters).distinct()
    if item_filters is not None:
        items = items.filter(item_filters).distinct()
    if rental_uid is not None:
        entries = entries.filter(work_day__rental_item__rental__uid=rental_uid)
        items = items.filter(rental__uid=rental_uid)
    totals = entries.aggregate(
        day_minutes=Sum("day_minutes"),
        night_minutes=Sum("night_minutes"),
        extension_minutes=Sum("extension_minutes"),
        operators=Count("operator", distinct=True),
        working_equipment=Count("equipment", distinct=True),
    )
    states = items.aggregate(
        total=Count("pk", distinct=True),
        missing=Count("pk", filter=Q(log_state="MISSING"), distinct=True),
        down=Count("pk", filter=Q(log_state="DOWN"), distinct=True),
    )
    return {
        **{key: value or 0 for key, value in totals.items()},
        **states,
        "logged": states["total"] - states["missing"] - states["down"],
    }
