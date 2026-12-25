"""The dashboard reads the work sheet: who worked, and which lines are not marked yet."""

from datetime import datetime, time, timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.business_settings.models import Currency
from apps.customers.models import Customer
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.rentals import services as rental_services
from apps.rentals.models import Rental
from apps.worksheets.models import DayMark, ExtraHours, OffHire
from apps.worksheets.selectors import unmarked_lines_queryset

pytestmark = pytest.mark.django_db

SUMMARY = """query($day:Date!){ getDashboardSummary(workDate:$day){
  code data { activeRentals workingEquipment missingLogs } } }"""
RECENT = """query($day:Date!,$searchDto:SearchDataDto!){
  getDashboardRecentWorkPageable(workDate:$day,searchDto:$searchDto){
    code content { rentalUid rentalTitle equipmentCode mark extraHours } page { totalElements } } }"""
UNMARKED = """query($day:Date!,$searchDto:SearchDataDto!){
  getDashboardUnmarkedLinePageable(workDate:$day,searchDto:$searchDto){
    code content { itemUid rentalUid rentalTitle lineEquipmentName equipmentCode } page { totalElements } } }"""
ATTENTION = """query($day:Date!,$searchDto:SearchDataDto!){
  getDashboardAttentionPageable(kind:"MISSING",workDate:$day,searchDto:$searchDto){
    code content { label destination } } }"""
PAGE = {"searchDto": {"pageableParam": {"pageNumber": 1, "itemsPerPage": 10}}}


@pytest.fixture
def day():
    return timezone.localdate()


@pytest.fixture
def lines(admin, day):
    """Two lines, EX-1 and EX-2, on hire since three days ago."""
    Currency.objects.create(code="TZS", name="Tanzanian Shilling", decimal_places=0)
    machines = [
        Equipment.objects.create(code=code, name=code, daily_rate=Decimal(30000), currency="TZS")
        for code in ("EX-1", "EX-2", "SPARE")
    ]
    rental = rental_services.create_rental(
        actor=admin,
        customer_uid=Customer.objects.create(name="CRJE", phone="+255700000001").uid,
        site_name="Quarry",
        start_date=day - timedelta(days=3),
        operator_payment_mode="THROUGH_COMPANY",
        items=[{"equipment_uid": machine.uid} for machine in machines[:2]],
    )
    return {item.equipment.code: item for item in rental.items.select_related("equipment", "rental")}


def _unmarked(admin, day):
    return {row.equipment.code for row in unmarked_lines_queryset(actor=admin, day=day)}


def _down(equipment, start, end=None):
    EquipmentUnavailability.objects.create(
        equipment=equipment, started_at=start, ended_at=end, reason="Breakdown"
    )


def _midnight(day):
    return timezone.make_aware(datetime.combine(day, time.min), timezone.get_default_timezone())


def test_summary_and_panels_follow_the_sheet(gql, admin, lines, day):
    first = lines["EX-1"]
    DayMark.objects.create(rental_item=first, equipment=first.equipment, work_date=day, mark="FULL")
    variables = {"day": day.isoformat()}

    summary = gql(SUMMARY, variables, user=admin)["data"]
    assert summary == {"activeRentals": 1, "workingEquipment": 1, "missingLogs": 1}

    recent = gql(RECENT, variables | PAGE, user=admin)
    assert recent["page"]["totalElements"] == 1
    row = recent["content"][0]
    assert (row["equipmentCode"], row["mark"]) == ("EX-1", "FULL")
    assert row["rentalTitle"] == "CRJE · Quarry"
    assert row["extraHours"] is None

    unmarked = gql(UNMARKED, variables | PAGE, user=admin)["content"]
    assert [entry["itemUid"] for entry in unmarked] == [str(lines["EX-2"].uid)]

    attention = gql(ATTENTION, variables | PAGE, user=admin)["content"]
    assert attention == [{"label": "EX-2", "destination": f"/work-logs/{first.rental.uid}"}]


def test_a_day_worked_by_the_hour_is_filled_in_and_working(gql, admin, lines, day):
    ExtraHours.objects.create(rental_item=lines["EX-2"], work_date=day, hours=Decimal(3))
    summary = gql(SUMMARY, {"day": day.isoformat()}, user=admin)["data"]
    assert summary == {"activeRentals": 1, "workingEquipment": 1, "missingLogs": 1}


def test_a_breakdown_mark_is_filled_in_but_not_working(gql, admin, lines, day):
    first = lines["EX-1"]
    DayMark.objects.create(rental_item=first, equipment=first.equipment, work_date=day, mark="BREAKDOWN")
    summary = gql(SUMMARY, {"day": day.isoformat()}, user=admin)["data"]
    assert (summary["workingEquipment"], summary["missingLogs"]) == (0, 1)


def test_off_hire_lines_are_not_expected(admin, lines, day):
    OffHire.objects.create(rental_item=lines["EX-1"], start_date=day)
    assert _unmarked(admin, day) == {"EX-2"}
    assert _unmarked(admin, day - timedelta(days=1)) == {"EX-1", "EX-2"}


def test_only_a_whole_day_down_excuses_a_line(admin, lines, day):
    _down(lines["EX-1"].equipment, _midnight(day))
    _down(lines["EX-2"].equipment, _midnight(day) + timedelta(hours=9))
    assert _unmarked(admin, day) == {"EX-2"}


def test_a_replacement_keeps_its_line_expected(gql, admin, lines, day):
    line = lines["EX-1"]
    rental_services.hand_over_item(
        actor=admin,
        item_uid=line.uid,
        equipment_uid=Equipment.objects.get(code="SPARE").uid,
        from_date=day - timedelta(days=1),
    )
    _down(line.equipment, _midnight(day - timedelta(days=1)))
    rows = gql(UNMARKED, {"day": day.isoformat()} | PAGE, user=admin)["content"]
    assert {(row["lineEquipmentName"], row["equipmentCode"]) for row in rows} == {
        ("EX-1", "SPARE"),
        ("EX-2", "EX-2"),
    }


def test_days_outside_the_hire_are_not_expected(admin, lines, day):
    assert _unmarked(admin, day + timedelta(days=1)) == set()
    assert _unmarked(admin, day - timedelta(days=4)) == set()
    rental = Rental.objects.get()
    rental_services.end_rental(actor=admin, uid=rental.uid, ended_on=day - timedelta(days=1))
    assert _unmarked(admin, day) == set()
    assert _unmarked(admin, day - timedelta(days=1)) == {"EX-1", "EX-2"}


def test_work_figures_need_the_work_log_permission(gql, user, grant, lines, day):
    grant(user, "can_view_rentals")
    variables = {"day": day.isoformat()}
    summary = gql(SUMMARY, variables, user=user)["data"]
    assert summary == {"activeRentals": 1, "workingEquipment": None, "missingLogs": None}
    denied = gql(UNMARKED, variables | PAGE, user=user)
    assert denied["code"] != 9001 and not denied["content"]
    assert gql(RECENT, variables | PAGE, user=user)["code"] == denied["code"]
