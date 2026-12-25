"""Downtime status, interval evaluation and rental eligibility remain consistent."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.business_settings.models import Currency
from apps.equipments import selectors, services
from apps.equipments.enums import EquipmentAvailabilityStatusChoices as AvailabilityStatus
from apps.equipments.tasks import refresh_availability_statuses

pytestmark = pytest.mark.django_db


@pytest.fixture
def clock(monkeypatch):
    clock_values = {"now": datetime(2026, 10, 19, 9, tzinfo=UTC)}
    monkeypatch.setattr(timezone, "now", lambda: clock_values["now"])
    return clock_values


@pytest.fixture
def equipment(admin, clock):
    Currency.objects.update_or_create(
        code="USD",
        defaults={"name": "US Dollar", "decimal_places": 2, "active": True},
    )
    return services.create_equipment(
        actor=admin,
        code="EX-AVAIL",
        name="Availability Excavator",
        model="CAT 320",
        daily_rate=Decimal("200"),
        currency="USD",
    )


def _current_block(*, actor, equipment, clock, reason="Maintenance"):
    return services.create_equipment_unavailability(
        actor=actor,
        equipment_uid=equipment.uid,
        started_at=clock["now"] - timedelta(hours=2),
        reason=reason,
    )


def test_registering_current_downtime_changes_status_without_deactivation(admin, equipment, clock):
    period = _current_block(actor=admin, equipment=equipment, clock=clock)
    equipment.refresh_from_db()
    availability = selectors.get_availability(equipment.uid, clock["now"])

    assert equipment.availability_status == AvailabilityStatus.UNAVAILABLE.value
    assert equipment.active is True
    assert period.is_current is True
    assert availability.evaluated_availability_status == AvailabilityStatus.UNAVAILABLE.value
    assert availability.operationally_ready is False
    assert availability.available_for_assignment is False


def test_ending_one_of_multiple_blocks_keeps_equipment_unavailable(admin, equipment, clock):
    first = _current_block(actor=admin, equipment=equipment, clock=clock)
    second = _current_block(actor=admin, equipment=equipment, clock=clock, reason="Inspection")

    services.end_equipment_unavailability(
        actor=admin,
        uid=first.uid,
        ended_at=clock["now"],
        reason="Maintenance completed",
    )
    equipment.refresh_from_db()
    assert equipment.availability_status == AvailabilityStatus.UNAVAILABLE.value

    services.end_equipment_unavailability(
        actor=admin,
        uid=second.uid,
        ended_at=clock["now"],
        reason="Inspection completed",
    )
    equipment.refresh_from_db()
    assert equipment.availability_status == AvailabilityStatus.AVAILABLE.value


def test_scheduled_boundaries_update_snapshots_and_preserve_historical_queries(admin, equipment, clock):
    started_at = clock["now"] + timedelta(hours=1)
    ended_at = started_at + timedelta(hours=1)
    services.create_equipment_unavailability(
        actor=admin,
        equipment_uid=equipment.uid,
        started_at=started_at,
        ended_at=ended_at,
        reason="Scheduled inspection",
    )
    equipment.refresh_from_db()

    assert equipment.availability_status == AvailabilityStatus.AVAILABLE.value
    assert selectors.get_availability(equipment.uid, clock["now"], started_at).operationally_ready is True
    assert selectors.get_availability(equipment.uid, clock["now"]).operationally_ready is False

    clock["now"] = started_at
    assert (
        selectors.get_equipment(equipment.uid).evaluated_availability_status
        == AvailabilityStatus.UNAVAILABLE.value
    )
    assert refresh_availability_statuses.run() == 1
    equipment.refresh_from_db()
    assert equipment.availability_status == AvailabilityStatus.UNAVAILABLE.value

    clock["now"] = ended_at
    assert refresh_availability_statuses.run() == 1
    equipment.refresh_from_db()
    assert equipment.availability_status == AvailabilityStatus.AVAILABLE.value

    historical = selectors.get_availability(equipment.uid, started_at, ended_at)
    assert historical.evaluated_availability_status == AvailabilityStatus.UNAVAILABLE.value
    assert historical.operationally_ready is False


def test_read_api_evaluates_current_status_before_the_next_scheduled_refresh(gql, admin, equipment, clock):
    started_at = clock["now"] + timedelta(hours=1)
    services.create_equipment_unavailability(
        actor=admin,
        equipment_uid=equipment.uid,
        started_at=started_at,
        reason="Planned maintenance",
    )
    clock["now"] = started_at

    result = gql(
        """
        query Equipment($uid: UUID!) {
          getEquipment(uid: $uid) { code data { availabilityStatus active } }
        }
        """,
        {"uid": str(equipment.uid)},
        user=admin,
    )

    assert result["code"] == 9001
    assert result["data"] == {"availabilityStatus": "UNAVAILABLE", "active": True}
    equipment.refresh_from_db()
    assert equipment.availability_status == AvailabilityStatus.AVAILABLE.value


def test_historical_downtime_does_not_block_current_status(admin, equipment, clock):
    period = services.create_equipment_unavailability(
        actor=admin,
        equipment_uid=equipment.uid,
        started_at=clock["now"] - timedelta(days=2),
        ended_at=clock["now"] - timedelta(days=1),
        reason="Completed maintenance",
    )
    equipment.refresh_from_db()

    assert equipment.availability_status == AvailabilityStatus.AVAILABLE.value
    assert selectors.get_unavailability(period.uid).is_current is False
    assert (
        selectors.unavailability_queryset(
            equipment.uid,
            date_from=period.started_at,
            date_to=period.ended_at,
        )
        .filter(pk=period.pk)
        .exists()
    )
    assert (
        not selectors.unavailability_queryset(
            equipment.uid,
            date_from=period.ended_at,
            date_to=clock["now"],
        )
        .filter(pk=period.pk)
        .exists()
    )


# def test_ending_work_keeps_the_physical_hold_separate_from_downtime(equipment, clock):
#     customer = Customer.objects.create(name="Building Company")
#     rental = Rental.objects.create(
#         number="RNT-AVAIL",
#         customer=customer,
#         start_date=clock["now"].date(),
#         currency="USD",
#         operator_payment_mode="FIELD_DIRECT",
#     )
#     item = RentalItem.objects.create(
#         rental=rental,
#         agreed_rate=Decimal("200"),
#         currency="USD",
#         start_date=rental.start_date,
#     )
#     EquipmentAssignment.objects.create(
#         equipment=equipment,
#         rental_item=item,
#         effective_from=clock["now"] - timedelta(hours=2),
#         effective_until=clock["now"],
#     )
#
#     availability = selectors.get_availability(equipment.uid, clock["now"])
#
#     assert availability.evaluated_availability_status == AvailabilityStatus.AVAILABLE.value
#     assert availability.operationally_ready is True
#     assert availability.assigned is False
#     assert availability.physically_held is True
#     assert availability.available_for_assignment is False


# def test_repair_readiness_retains_other_downtime_blocks(admin, equipment, clock):
#     manual = _current_block(actor=admin, equipment=equipment, clock=clock)
#     incident = breakdown_services.report_breakdown(
#         actor=admin,
#         equipment_uid=equipment.uid,
#         occurred_at=clock["now"] - timedelta(hours=1),
#         description="Hydraulic failure",
#     )
#     equipment.refresh_from_db()
#     assert equipment.availability_status == AvailabilityStatus.UNAVAILABLE.value
#
#     incident = breakdown_services.mark_repair_completed(
#         actor=admin,
#         incident_uid=incident.uid,
#         expected_version=incident.version,
#         occurred_at=clock["now"] - timedelta(minutes=30),
#     )
#     incident = breakdown_services.mark_returned_to_site(
#         actor=admin,
#         incident_uid=incident.uid,
#         expected_version=incident.version,
#     )
#     equipment.refresh_from_db()
#     assert equipment.availability_status == AvailabilityStatus.UNAVAILABLE.value
#
#     breakdown_services.mark_equipment_ready(
#         actor=admin,
#         incident_uid=incident.uid,
#         expected_version=incident.version,
#     )
#     equipment.refresh_from_db()
#     assert equipment.availability_status == AvailabilityStatus.UNAVAILABLE.value
#
#     services.end_equipment_unavailability(
#         actor=admin,
#         uid=manual.uid,
#         ended_at=clock["now"],
#         reason="Maintenance completed",
#     )
#     equipment.refresh_from_db()
#     assert equipment.availability_status == AvailabilityStatus.AVAILABLE.value
#
#
# def test_breakdown_downtime_cannot_be_ended_through_the_manual_command(admin, equipment, clock):
#     incident = breakdown_services.report_breakdown(
#         actor=admin,
#         equipment_uid=equipment.uid,
#         occurred_at=clock["now"] - timedelta(hours=1),
#         description="Hydraulic failure",
#     )
#
#     with pytest.raises(ValidationError):
#         services.end_equipment_unavailability(
#             actor=admin,
#             uid=incident.unavailable_period.uid,
#             ended_at=clock["now"],
#             reason="Attempted manual closure",
#         )
#
#     equipment.refresh_from_db()
#     assert equipment.availability_status == AvailabilityStatus.UNAVAILABLE.value
