"""Authorized rental reads without lifecycle side effects."""

from datetime import timedelta
from importlib import import_module
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Count, Exists, OuterRef, Q, QuerySet
from django.utils import timezone

from apps.core.business import require_permission
from apps.core.exceptions import NotFoundError
from apps.core.hooks import resolve_permissions
from apps.rentals.models import HirePeriod, Rental, RentalItem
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
    rows = rental.items.select_related("equipment", "currency", "created_by", "updated_by")
    return rows.filter(filters) if filters is not None else rows


def get_rental_item(*, actor: AbstractBaseUser, uid: UUID) -> RentalItem:
    require_permission(actor=actor, permission=VIEW_RENTALS)
    item = (
        RentalItem.objects.select_related("rental", "equipment", "currency", "created_by", "updated_by")
        .filter(uid=uid, rental__deleted=False)
        .first()
    )
    if item is None:
        raise NotFoundError("Rental item not found.", code=10501)
    return item


def hire_periods_queryset(*, actor: AbstractBaseUser, filters: Q | None = None) -> QuerySet[HirePeriod]:
    require_permission(actor=actor, permission=VIEW_RENTALS)
    rows = HirePeriod.objects.select_related(
        "equipment", "rental_item__rental__customer", "rental_item__equipment", "created_by", "updated_by"
    ).filter(rental_item__rental__deleted=False)
    return rows.filter(filters) if filters is not None else rows


def get_hire_period(*, actor: AbstractBaseUser, uid: UUID) -> HirePeriod:
    period = hire_periods_queryset(actor=actor, filters=Q(uid=uid)).first()
    if period is None:
        raise NotFoundError("Hire period not found.", code=10502)
    return period


def rental_summary(*, actor: AbstractBaseUser, filters: Q | None = None) -> dict:
    rows = rentals_queryset(actor=actor, filters=filters)
    totals = rows.aggregate(
        total=Count("pk", distinct=True),
        active=Count("pk", filter=Q(status="ACTIVE"), distinct=True),
        ended=Count("pk", filter=Q(status="ENDED"), distinct=True),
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
            work.missing_logs_queryset(actor=actor, work_date=today).filter(rental__in=rows).count()
        )
    totals["items_with_missing_prices"] = RentalItem.objects.filter(
        rental__in=rows, agreed_daily_rate__isnull=True
    ).count()
    return totals
