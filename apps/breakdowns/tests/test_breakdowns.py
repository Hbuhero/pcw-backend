"""Reporting a breakdown records the failure and its downtime, and no hours."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.breakdowns.models import Breakdown
from apps.business_settings.models import Currency
from apps.customers.models import Customer
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.equipments.selectors import get_availability
from apps.rentals import services as rental_services
from apps.workdays.models import WorkDay

pytestmark = pytest.mark.django_db

REPORT = """mutation($input:ReportBreakdownInput!){ reportBreakdown(input:$input){
  code data { uid open rentalUid equipmentCode } } }"""
RESOLVE = "mutation($input:ResolveBreakdownInput!){ resolveBreakdown(input:$input){ code data { open } } }"
LIST = """query($searchDto:SearchDataDto!,$filters:BreakdownFilterInput){
  getBreakdownPageable(searchDto:$searchDto,filters:$filters){ code content { uid rentalUid rentalTitle } } }"""
PAGE = {"searchDto": {"pageableParam": {"pageNumber": 1, "itemsPerPage": 10}}}


@pytest.fixture
def equipment():
    Currency.objects.create(code="TZS", name="Tanzanian Shilling", decimal_places=0)
    return Equipment.objects.create(code="EX-1", name="Excavator", daily_rate=Decimal(30000), currency="TZS")


def _payload(equipment, occurred_at):
    return {
        "equipmentUid": str(equipment.uid),
        "occurredAt": occurred_at.isoformat(),
        "title": "Hydraulic leak",
        "description": "Boom cylinder",
    }


def test_report_then_resolve_opens_and_closes_the_downtime(gql, admin, equipment):
    occurred = timezone.now() - timedelta(hours=2)
    reported = gql(REPORT, {"input": _payload(equipment, occurred)}, user=admin)
    assert reported["code"] == 9001
    assert reported["data"] == {
        "uid": reported["data"]["uid"],
        "open": True,
        "rentalUid": None,
        "equipmentCode": "EX-1",
    }
    assert not get_availability(equipment.uid, timezone.now()).operationally_ready
    assert not WorkDay.objects.exists()

    again = gql(REPORT, {"input": _payload(equipment, occurred)}, user=admin)
    assert again["code"] == 9002
    assert Breakdown.objects.count() == 1

    resolved = gql(
        RESOLVE,
        {"input": {"uid": reported["data"]["uid"], "resolvedAt": timezone.now().isoformat()}},
        user=admin,
    )
    assert resolved["data"]["open"] is False
    assert get_availability(equipment.uid, timezone.now()).operationally_ready


def test_an_older_breakdown_still_names_its_rental(gql, admin, equipment):
    today = timezone.localdate()
    rental = rental_services.create_rental(
        actor=admin,
        customer_uid=Customer.objects.create(name="CRJE", phone="+255700000001").uid,
        site_name="Quarry",
        start_date=today,
        operator_payment_mode="THROUGH_COMPANY",
        items=[{"equipment_uid": equipment.uid}],
    )
    now = timezone.now()
    block = EquipmentUnavailability.objects.create(equipment=equipment, started_at=now, reason="Breakdown")
    Breakdown.objects.create(
        equipment=equipment,
        title="Old",
        description="Reported on the retired work log",
        occurred_at=now,
        unavailability=block,
        work_day=WorkDay.objects.create(rental_item=rental.items.get(), work_date=today),
    )
    rows = gql(LIST, PAGE | {"filters": {"rentalUid": str(rental.uid)}}, user=admin)["content"]
    assert [(row["rentalUid"], row["rentalTitle"]) for row in rows] == [(str(rental.uid), "CRJE · Quarry")]
