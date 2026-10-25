from uuid import UUID

from django.apps import apps
from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Exists, OuterRef, Q, QuerySet

from apps.breakdowns.models import BreakdownIncident, RepairUpdate
from apps.breakdowns.permissions import VIEW
from apps.core.business import require_permission
from apps.core.exceptions import NotFoundError


def breakdowns_queryset(*, actor: AbstractBaseUser, filters: Q | None = None) -> QuerySet[BreakdownIncident]:
    require_permission(actor=actor, permission=VIEW)
    rows = BreakdownIncident.objects.select_related(
        "equipment",
        "expected_category",
        "source_work_entry__planned_work_day__rental_item__rental",
    )
    Assignment = apps.get_model("rentals", "EquipmentAssignment")
    assignments = Assignment.objects.filter(breakdown=OuterRef("pk"))
    rows = rows.annotate(
        has_replacements=Exists(assignments),
        has_active_replacement=Exists(assignments.filter(effective_until__isnull=True)),
    )
    return rows.filter(filters).distinct() if filters is not None else rows


def get_breakdown(*, actor: AbstractBaseUser, uid: UUID) -> BreakdownIncident:
    row = breakdowns_queryset(actor=actor, filters=Q(uid=uid)).first()
    if row is None:
        raise NotFoundError("Breakdown not found.")
    return row


def repair_updates_queryset(*, actor: AbstractBaseUser, breakdown_uid: UUID) -> QuerySet[RepairUpdate]:
    incident = get_breakdown(actor=actor, uid=breakdown_uid)
    return RepairUpdate.objects.filter(breakdown=incident).select_related(
        "breakdown", "created_by", "currency"
    )
