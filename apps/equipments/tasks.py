"""Maintain operational status when scheduled downtime boundaries pass."""

from celery import shared_task
from django.db.models import F
from django.utils import timezone

from apps.equipments.availability import current_availability_status_expression, sync_availability_status
from apps.equipments.models import Equipment


@shared_task(name="equipments.refresh_availability_statuses")
def refresh_availability_statuses() -> int:
    """Reconcile changed snapshots; each update rechecks downtime under its equipments lock."""
    candidates = (
        Equipment.objects.annotate(
            evaluated_availability_status=current_availability_status_expression(at=timezone.now()),
        )
        .exclude(
            availability_status=F("evaluated_availability_status"),
        )
        .only("pk")
        .order_by("pk")
    )

    changed_count = 0
    for equipment in candidates.iterator(chunk_size=200):
        if sync_availability_status(equipment=equipment):
            changed_count += 1

    return changed_count
