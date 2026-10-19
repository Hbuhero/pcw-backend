"""Read-side operators register selectors."""

from django.db.models import Q, QuerySet

from apps.core.exceptions import NotFoundError
from apps.operators.models import Operator


def get_operator(uid, *, include_inactive=True) -> Operator:
    qs = Operator.objects.select_related("created_by", "updated_by").filter(uid=uid)
    if not include_inactive:
        qs = qs.filter(active=True)
    row = qs.first()
    if row is None:
        raise NotFoundError("Operator not found", code=10200)
    return row


def operators_queryset(filters: Q | None = None, *, include_inactive=False) -> QuerySet[Operator]:
    qs = Operator.objects.select_related("created_by", "updated_by")
    if not include_inactive:
        qs = qs.filter(active=True)
    return qs.filter(filters) if filters is not None else qs
