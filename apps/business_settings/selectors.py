"""Read-side currency register selectors."""

from django.db.models import Q, QuerySet

from apps.business_settings.models import Currency, WorkCategory
from apps.core.exceptions import NotFoundError


def get_currency(uid, *, include_inactive=True) -> Currency:
    qs = Currency.objects.select_related("created_by", "updated_by").filter(uid=uid)
    if not include_inactive:
        qs = qs.filter(active=True)
    row = qs.first()
    if row is None:
        raise NotFoundError("Currency not found", code=10400)
    return row


def currencies_queryset(filters: Q | None = None, *, include_inactive=False) -> QuerySet[Currency]:
    qs = Currency.objects.select_related("created_by", "updated_by")
    if not include_inactive:
        qs = qs.filter(active=True)
    return qs.filter(filters) if filters is not None else qs


def get_work_category(uid) -> WorkCategory:
    row = WorkCategory.objects.filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Work category not found")
    return row


def work_categories_queryset(filters: Q | None = None, *, include_inactive=False) -> QuerySet[WorkCategory]:
    rows = WorkCategory.objects.all()
    if not include_inactive:
        rows = rows.filter(active=True)
    return rows.filter(filters) if filters is not None else rows
