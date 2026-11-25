from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Q, QuerySet

from apps.breakdowns.models import Breakdown
from apps.breakdowns.permissions import VIEW
from apps.core.business import require_permission
from apps.core.exceptions import NotFoundError


def breakdowns_queryset(*, actor: AbstractBaseUser, filters: Q | None = None) -> QuerySet[Breakdown]:
    require_permission(actor=actor, permission=VIEW)
    rows = Breakdown.objects.select_related(
        "equipment", "currency", "work_day__rental_item__rental__customer", "replacement_period__equipment"
    )
    return rows.filter(filters).distinct() if filters is not None else rows


def get_breakdown(*, actor: AbstractBaseUser, uid: UUID) -> Breakdown:
    row = breakdowns_queryset(actor=actor, filters=Q(uid=uid)).first()
    if row is None:
        raise NotFoundError("Breakdown not found.")
    return row
