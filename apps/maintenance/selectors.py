from datetime import timedelta
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Count, Q, QuerySet
from django.utils import timezone

from apps.core.business import require_permission
from apps.core.exceptions import NotFoundError
from apps.maintenance.models import MaintenanceTask
from apps.maintenance.permissions import VIEW


def maintenance_queryset(*, actor: AbstractBaseUser, filters: Q | None = None) -> QuerySet[MaintenanceTask]:
    require_permission(actor=actor, permission=VIEW)
    rows = MaintenanceTask.objects.select_related("equipment", "assignee_user", "breakdown", "currency")
    return rows.filter(filters) if filters is not None else rows


def get_maintenance_task(*, actor: AbstractBaseUser, uid: UUID) -> MaintenanceTask:
    row = maintenance_queryset(actor=actor, filters=Q(uid=uid)).first()
    if row is None:
        raise NotFoundError("Maintenance task not found.")
    return row


def maintenance_summary(*, actor: AbstractBaseUser, filters: Q | None = None) -> dict:
    today = timezone.localdate()
    return maintenance_queryset(actor=actor, filters=filters).aggregate(
        overdue=Count("pk", filter=Q(status__in=["SCHEDULED", "IN_PROGRESS"], due_date__lt=today)),
        due_soon=Count(
            "pk", filter=Q(status="SCHEDULED", due_date__gte=today, due_date__lte=today + timedelta(days=7))
        ),
        in_progress=Count("pk", filter=Q(status="IN_PROGRESS")),
    )
