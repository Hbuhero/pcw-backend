"""Work sheet rules through the services, and the API through gql()."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.utils import timezone

from apps.business_settings.models import Currency
from apps.core.exceptions import ValidationError
from apps.customers.models import Customer
from apps.equipments.models import Equipment
from apps.rentals import services as rental_services
from apps.worksheets import services
from apps.worksheets.models import DayMark, DayRemark, ExtraHours, LowbedTrip, OffHire
from apps.worksheets.selectors import worksheet_view

pytestmark = pytest.mark.django_db


@pytest.fixture
def month_start():
    return timezone.localdate().replace(day=1)


@pytest.fixture
def sheet(admin, month_start):
    Currency.objects.create(code="TZS", name="Tanzanian Shilling", symbol="TSh", decimal_places=0)
    customer = Customer.objects.create(name="CRJE", phone="+255700000001", tin="123-456-789")
    ex1 = Equipment.objects.create(
        code="INO", name="Excavator 320E", daily_rate=Decimal(30000), currency="TZS"
    )
    roller = Equipment.objects.create(code="SAKAI", name="Roller", daily_rate=Decimal(50000), currency="TZS")
    Equipment.objects.create(code="KUBWA", name="Excavator 320D", daily_rate=Decimal(30000), currency="TZS")
    rental = rental_services.create_rental(
        actor=admin,
        customer_uid=customer.uid,
        site_name="Quarry",
        period_type="OPEN_ENDED",
        start_date=month_start,
        operator_payment_mode="THROUGH_COMPANY",
        items=[{"equipment_uid": ex1.uid}, {"equipment_uid": roller.uid}],
    )
    items = list(rental.items.order_by("created_at"))
    return {"rental": rental, "ex": items[0], "roller": items[1], "admin": admin}


def view(sheet, start, end=None):
    return worksheet_view(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        date_from=start,
        date_to=end or start + timedelta(days=30),
    )


def mark(sheet, item, day, value, equipment=None):
    current = view(sheet, day).revision
    return services.save_cells(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=current,
        marks=[
            {
                "item_uid": item.uid,
                "equipment_uid": (equipment or item.equipment).uid,
                "work_date": day,
                "mark": value,
            }
        ],
    )


def test_view_lists_lines_units_and_customer_tin(sheet, month_start):
    result = view(sheet, month_start)
    assert [line.code for line in result.lines] == ["INO", "SAKAI"]
    assert result.lines[0].units[0].own and result.lines[0].units[0].active
    assert result.rental.customer.tin == "123-456-789"
    assert result.vat_percent == 18


def test_marks_bill_one_machine_a_day(sheet, month_start):
    ex = sheet["ex"]
    kubwa = Equipment.objects.get(code="KUBWA")
    services.replace_machine(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        item_uid=ex.uid,
        equipment_uid=kubwa.uid,
        start_date=month_start,
    )
    mark(sheet, ex, month_start, "FULL")
    mark(sheet, ex, month_start, "HALF", equipment=kubwa)
    marks = DayMark.objects.filter(rental_item=ex, work_date=month_start)
    assert [(row.equipment.code, row.mark) for row in marks] == [("KUBWA", "HALF")]

    revision = view(sheet, month_start).revision
    services.save_cells(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=revision,
        extra_hours=[{"item_uid": ex.uid, "work_date": month_start, "hours": Decimal(2)}],
    )
    assert ExtraHours.objects.filter(rental_item=ex).count() == 1


def test_a_days_hours_use_the_lines_price_or_their_own(sheet, month_start):
    def price(**prices):
        services.set_extra_hours_day(
            actor=sheet["admin"],
            rental_uid=sheet["rental"].uid,
            expected_revision=None,
            item_uid=sheet["ex"].uid,
            work_date=month_start,
            hours=Decimal(3),
            **prices,
        )
        row = view(sheet, month_start).extra_hours[0]
        return row.hour_price, row.day_price

    assert price(hour_price=Decimal(6000)) == (Decimal(6000), None)
    assert price() == (None, None)

    # An older flat charge stands until the day is priced again.
    ExtraHours.objects.filter(rental_item=sheet["ex"]).update(day_price=Decimal(20000))
    assert view(sheet, month_start).extra_hours[0].day_price == Decimal(20000)
    assert price(hour_price=Decimal(6000)) == (Decimal(6000), None)


def test_a_stale_revision_is_refused(sheet, month_start):
    mark(sheet, sheet["ex"], month_start, "FULL")
    with pytest.raises(ValidationError) as error:
        services.save_cells(
            actor=sheet["admin"],
            rental_uid=sheet["rental"].uid,
            expected_revision=0,
            marks=[
                {
                    "item_uid": sheet["ex"].uid,
                    "equipment_uid": sheet["ex"].equipment.uid,
                    "work_date": month_start,
                    "mark": None,
                }
            ],
        )
    assert error.value.code == 10600


def test_off_hire_clears_days_and_blocks_marks(sheet, month_start):
    roller = sheet["roller"]
    mark(sheet, roller, month_start + timedelta(days=2), "FULL")
    services.set_remark(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        item_uid=roller.uid,
        work_date=month_start + timedelta(days=2),
        text="Trench",
    )
    services.record_off_hire(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        item_uid=roller.uid,
        last_day_on_site=month_start,
        back_on_site=None,
    )
    assert not DayMark.objects.filter(rental_item=roller).exists()
    assert not DayRemark.objects.filter(rental_item=roller).exists()
    with pytest.raises(ValidationError):
        mark(sheet, roller, month_start + timedelta(days=3), "FULL")

    services.record_back_on_hire(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        item_uid=roller.uid,
        back_on_site=month_start + timedelta(days=5),
    )
    off = OffHire.objects.get(rental_item=roller)
    assert (off.start_date, off.end_date) == (
        month_start + timedelta(days=1),
        month_start + timedelta(days=4),
    )
    mark(sheet, roller, month_start + timedelta(days=5), "FULL")


def test_trips_and_clear_month(sheet, month_start):
    services.log_trip(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        trip_date=month_start,
        equipment_uid=sheet["ex"].equipment.uid,
        trip_count=2,
        price_per_trip=Decimal(150000),
        origin="Yard",
        destination="Quarry",
    )
    assert view(sheet, month_start).trips[0].total == Decimal(300000)
    mark(sheet, sheet["ex"], month_start, "FULL")
    services.clear_month(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        year=month_start.year,
        month=month_start.month,
    )
    assert not LowbedTrip.objects.exists()
    assert not DayMark.objects.exists()


def test_add_machine_creates_a_line(sheet, month_start):
    loader = Equipment.objects.create(
        code="WL-01", name="Wheel loader", daily_rate=Decimal(70000), currency="TZS"
    )
    services.add_machine(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        equipment_uid=loader.uid,
        daily_rate=Decimal(65000),
        start_date=month_start,
    )
    lines = view(sheet, month_start).lines
    assert [line.code for line in lines] == ["INO", "SAKAI", "WL-01"]
    assert lines[-1].daily_rate == Decimal(65000)


GET_SHEET = """
query Sheet($rentalUid: UUID!, $from: Date!, $to: Date!) {
  getWorksheet(rentalUid: $rentalUid, dateFrom: $from, dateTo: $to) {
    code
    data { customerName customerTin revision lines { code units { code active } } marks { mark workDate } }
  }
}
"""

SAVE_CELLS = """
mutation Save($input: SaveWorksheetCellsInput!) {
  saveWorksheetCells(input: $input) { code data { revision } }
}
"""


def test_api_reads_and_saves(gql, sheet, month_start):
    admin = sheet["admin"]
    variables = {"rentalUid": str(sheet["rental"].uid), "from": str(month_start), "to": str(month_start)}
    loaded = gql(GET_SHEET, variables, user=admin)
    assert loaded["code"] == 9001
    assert loaded["data"]["customerTin"] == "123-456-789"
    saved = gql(
        SAVE_CELLS,
        {
            "input": {
                "rentalUid": str(sheet["rental"].uid),
                "expectedRevision": loaded["data"]["revision"],
                "marks": [
                    {
                        "itemUid": str(sheet["ex"].uid),
                        "equipmentUid": str(sheet["ex"].equipment.uid),
                        "workDate": str(month_start),
                        "mark": "FULL",
                    }
                ],
                "rates": [{"itemUid": str(sheet["ex"].uid), "dailyRate": "35000"}],
            }
        },
        user=admin,
    )
    assert saved["code"] == 9001 and saved["data"]["revision"] == 1
    reloaded = gql(GET_SHEET, variables, user=admin)
    assert reloaded["data"]["marks"] == [{"mark": "FULL", "workDate": str(month_start)}]
    sheet["ex"].refresh_from_db()
    assert sheet["ex"].agreed_daily_rate == Decimal(35000)


LIST_SHEETS = """
query List($searchDto: SearchDataDto!, $filters: WorksheetFilterInput) {
  getWorksheetPageable(searchDto: $searchDto, filters: $filters) {
    code content { rentalUid customerName status equipmentCodes lastWorkOn } page { totalElements }
  }
}
"""


def test_the_register_lists_each_rental_once(gql, user, sheet, month_start):
    admin = sheet["admin"]

    def listed(as_user=admin, **filters):
        page = {"pageNumber": 1, "itemsPerPage": 10, "sortBy": "startDate"}
        return gql(LIST_SHEETS, {"searchDto": {"pageableParam": page}, "filters": filters}, user=as_user)

    row = listed()["content"][0]
    assert (row["equipmentCodes"], row["lastWorkOn"]) == (["INO", "SAKAI"], None)
    mark(sheet, sheet["ex"], month_start, "FULL")
    services.set_extra_hours_day(
        actor=admin,
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        item_uid=sheet["roller"].uid,
        work_date=month_start + timedelta(days=1),
        hours=Decimal(2),
    )
    found = listed(search="sakai", status="ACTIVE")
    assert found["page"]["totalElements"] == 1
    assert found["content"][0]["lastWorkOn"] == str(month_start + timedelta(days=1))
    assert listed(status="ENDED")["content"] == []
    assert listed(search="nobody")["content"] == []
    assert listed(as_user=user)["code"] != 9001


def test_api_requires_work_log_permission(gql, user, sheet, month_start):
    variables = {"rentalUid": str(sheet["rental"].uid), "from": str(month_start), "to": str(month_start)}
    assert gql(GET_SHEET, variables, user=user)["code"] != 9001


def test_roles_keep_their_work_log_access(make_role, catalogue):
    """The codes outlived the app that first declared them; only the unused export went."""
    from apps.rbac.models import Permission, PermissionGroup

    role = make_role("Clerk", ["can_view_workdays", "can_write_workdays"])
    # As the database looks before the first seed after the move.
    PermissionGroup.objects.filter(name="Work Log").update(app_label="workdays")
    export = Permission.objects.create(
        code="can_export_workdays", name="Export", group=PermissionGroup.objects.get(name="Work Log")
    )
    catalogue.sync_catalogue()

    kept = role.role_permissions.values_list("permission__code", flat=True)
    assert set(kept) == {"can_view_workdays", "can_write_workdays"}
    assert PermissionGroup.objects.get(name="Work Log").app_label == "worksheets"
    assert not Permission.objects.filter(pk=export.pk).exists()
