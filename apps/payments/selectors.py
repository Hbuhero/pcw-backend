"""Read-side cash-account selectors."""

from django.db.models import Q, QuerySet

from apps.core.exceptions import NotFoundError
from apps.payments.models import CashAccount


def get_cash_account(uid) -> CashAccount:
    row = CashAccount.objects.select_related("created_by", "updated_by").filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Cash account not found", code=10300)
    return row


def cash_accounts_queryset(filters: Q | None = None, *, include_inactive=False) -> QuerySet[CashAccount]:
    qs = CashAccount.objects.select_related("created_by", "updated_by")
    if not include_inactive:
        qs = qs.filter(is_active=True)
    return qs.filter(filters) if filters is not None else qs
