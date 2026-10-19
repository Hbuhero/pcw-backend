"""Derive operational status from downtime and reconcile its stored snapshot."""

from datetime import datetime

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.models import Case, CharField, Exists, OuterRef, Q, QuerySet, Value, When
from django.utils import timezone

from apps.equipments.enums import EquipmentAvailabilityStatusChoices
from apps.equipments.models import Equipment, EquipmentUnavailability


def availability_status_expression(*, blocks: QuerySet[EquipmentUnavailability]) -> Case:
    """Map the presence of a correlated downtime period to an operational status."""
    return Case(
        When(Exists(blocks), then=Value(EquipmentAvailabilityStatusChoices.UNAVAILABLE.value)),
        default=Value(EquipmentAvailabilityStatusChoices.AVAILABLE.value),
        output_field=CharField(max_length=12),
    )


def current_availability_status_expression(*, at: datetime) -> Case:
    """Evaluate downtime at one instant, with an inclusive start and exclusive end."""
    current_blocks = EquipmentUnavailability.objects.filter(
        equipment_id=OuterRef("pk"),
        started_at__lte=at,
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gt=at))

    return availability_status_expression(blocks=current_blocks)


def sync_availability_status(
    *,
    equipment: Equipment,
    actor: AbstractBaseUser | None = None,
) -> bool:
    """Reconcile a derived status for trusted commands/jobs, locking before reading downtime.

    Return whether the stored status changed. Update the supplied instance too;
    skip records that have been deleted since a scheduled sweep selected them.
    """
    with transaction.atomic():
        locked_equipment = Equipment.objects.select_for_update().filter(pk=equipment.pk).first()
        if locked_equipment is None:
            return False

        current_status = (
            Equipment.objects.filter(pk=equipment.pk)
            .annotate(
                evaluated_availability_status=current_availability_status_expression(at=timezone.now()),
            )
            .values_list("evaluated_availability_status", flat=True)
            .get()
        )
        equipment.availability_status = current_status
        if locked_equipment.availability_status == current_status:
            return False

        locked_equipment.availability_status = current_status
        locked_equipment.updated_by = actor
        locked_equipment.save(update_fields=["availability_status", "updated_by", "updated_at"])
        equipment.updated_by = locked_equipment.updated_by
        equipment.updated_at = locked_equipment.updated_at

    return True
