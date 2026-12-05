"""Read-side operators register selectors."""

from django.db.models import Prefetch, Q, QuerySet

from apps.core.exceptions import NotFoundError
from apps.operators.models import Operator, OperatorEquipment


def _with_relations(qs: QuerySet[Operator]) -> QuerySet[Operator]:
    # One extra query for a whole page's qualified equipment; removed links are hidden by the manager.
    links = OperatorEquipment.objects.select_related("equipment").order_by("equipment__code")
    return qs.select_related("created_by", "updated_by").prefetch_related(
        Prefetch("equipment_links", queryset=links)
    )


def get_operator(uid, *, include_inactive=True) -> Operator:
    qs = _with_relations(Operator.objects.filter(uid=uid))
    if not include_inactive:
        qs = qs.filter(active=True)
    row = qs.first()
    if row is None:
        raise NotFoundError("Operator not found", code=10200)
    return row


def operators_queryset(filters: Q | None = None, *, include_inactive=False) -> QuerySet[Operator]:
    qs = _with_relations(Operator.objects.all())
    if not include_inactive:
        qs = qs.filter(active=True)
    return qs.filter(filters) if filters is not None else qs
