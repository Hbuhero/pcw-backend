"""Maintenance owns its own downtime and leaves everyone else's alone."""

from decimal import Decimal

import pytest
from django.utils import timezone

from apps.business_settings.models import Currency
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.equipments.selectors import get_availability
from apps.maintenance import services

pytestmark = pytest.mark.django_db


def test_maintenance_closes_only_its_own_block(admin):
    Currency.objects.create(code="USD", name="US Dollar", decimal_places=2)
    equipment = Equipment.objects.create(
        code="OPS-B", name="Machine", daily_rate=Decimal("900"), currency="USD"
    )
    task = services.save_maintenance_task(
        actor=admin,
        uid=None,
        equipment_uid=equipment.uid,
        task_type="SERVICE",
        title="Routine hydraulic inspection",
        due_date=timezone.localdate(),
        currency_code="USD",
    )
    assert task.unavailability_id is None

    start = timezone.now()
    services.transition_maintenance(actor=admin, uid=task.uid, action="START", performed_at=start)
    other = EquipmentUnavailability.objects.create(
        equipment=equipment, started_at=start, reason="Separate issue"
    )
    services.transition_maintenance(
        actor=admin,
        uid=task.uid,
        action="COMPLETE",
        performed_at=timezone.now(),
        performed_work="Inspection completed",
    )

    task.refresh_from_db()
    other.refresh_from_db()
    assert task.status == "COMPLETED"
    assert task.unavailability.ended_at is not None
    assert other.ended_at is None
    assert not get_availability(equipment.uid, timezone.now()).operationally_ready
