"""Rentals ask the work sheet before they are cancelled, moved, ended or handed over."""

from datetime import timedelta
from decimal import Decimal

import pytest
from django.core.exceptions import ImproperlyConfigured

from apps.core.exceptions import ValidationError
from apps.equipments.models import Equipment
from apps.rentals import hooks
from apps.rentals import services as rental_services
from apps.worksheets import services
from apps.worksheets.tests.test_worksheets import mark, month_start, sheet  # noqa: F401 — fixtures

pytestmark = pytest.mark.django_db


def _extra_hours(sheet, day):  # noqa: F811
    services.set_extra_hours_day(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        item_uid=sheet["ex"].uid,
        work_date=day,
        hours=Decimal(2),
        day_price=None,
    )


def _trip(sheet, day):  # noqa: F811
    services.log_trip(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        trip_date=day,
        equipment_uid=sheet["ex"].equipment.uid,
        trip_count=1,
        price_per_trip=Decimal(1000),
        origin="Yard",
        destination="Quarry",
    )


def _breakdown_mark(sheet, day):  # noqa: F811
    mark(sheet, sheet["ex"], day, "BREAKDOWN")


def _remark(sheet, day):  # noqa: F811
    services.set_remark(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        item_uid=sheet["ex"].uid,
        work_date=day,
        text="Rained all day",
    )


def _replace(sheet, day):  # noqa: F811
    return services.replace_machine(
        actor=sheet["admin"],
        rental_uid=sheet["rental"].uid,
        expected_revision=None,
        item_uid=sheet["ex"].uid,
        equipment_uid=Equipment.objects.get(code="KUBWA").uid,
        start_date=day,
    )


@pytest.mark.parametrize("record", [_breakdown_mark, _extra_hours, _trip])
def test_recorded_work_holds_the_rental(sheet, month_start, record):  # noqa: F811
    admin, rental = sheet["admin"], sheet["rental"]
    worked = month_start + timedelta(days=1)
    record(sheet, worked)

    with pytest.raises(ValidationError, match="recorded work"):
        rental_services.cancel_rental(actor=admin, uid=rental.uid, reason="Wrong customer")
    with pytest.raises(ValidationError, match="recorded work"):
        rental_services.update_rental(
            actor=admin,
            uid=rental.uid,
            supplied_fields=frozenset({"start_date"}),
            start_date=month_start - timedelta(days=1),
        )
    with pytest.raises(ValidationError, match=f"{worked:%d %b %Y}"):
        rental_services.end_rental(actor=admin, uid=rental.uid, ended_on=month_start)
    rental.refresh_from_db()
    assert (rental.status, rental.start_date) == ("ACTIVE", month_start)


def test_a_rental_can_end_on_its_last_worked_day(sheet, month_start):  # noqa: F811
    mark(sheet, sheet["ex"], month_start, "FULL")
    ended = rental_services.end_rental(actor=sheet["admin"], uid=sheet["rental"].uid, ended_on=month_start)
    assert ended.status == "ENDED"


def test_a_remark_is_not_work(sheet, month_start):  # noqa: F811
    _remark(sheet, month_start)
    cancelled = rental_services.cancel_rental(
        actor=sheet["admin"], uid=sheet["rental"].uid, reason="Never started"
    )
    assert cancelled.status == "CANCELLED"


def test_a_machine_is_released_over_blank_days_but_not_before_its_work(sheet, month_start):  # noqa: F811
    period = sheet["ex"].hire_periods.get()
    last_day = month_start + timedelta(days=3)
    mark(sheet, sheet["ex"], last_day, "HALF")

    with pytest.raises(ValidationError, match="INO has work marked"):
        rental_services.release_hire_period(
            actor=sheet["admin"], uid=period.uid, last_day=last_day - timedelta(days=1)
        )
    released = rental_services.release_hire_period(actor=sheet["admin"], uid=period.uid, last_day=last_day)
    assert released.end_date == last_day


@pytest.mark.parametrize("value", ["FULL", "HALF"])
def test_a_replacement_cannot_start_before_work_already_marked(sheet, month_start, value):  # noqa: F811
    mark(sheet, sheet["ex"], month_start + timedelta(days=2), value)
    with pytest.raises(ValidationError, match="INO has work marked"):
        _replace(sheet, month_start + timedelta(days=1))
    assert sheet["ex"].hire_periods.get().end_date is None


def test_hours_hold_the_machine_that_worked_them(sheet, month_start):  # noqa: F811
    _extra_hours(sheet, month_start + timedelta(days=2))
    with pytest.raises(ValidationError, match="INO has work marked"):
        _replace(sheet, month_start + timedelta(days=1))


def test_a_broken_machine_marked_later_can_still_be_replaced(sheet, month_start):  # noqa: F811
    mark(sheet, sheet["ex"], month_start + timedelta(days=2), "BREAKDOWN")
    mark(sheet, sheet["roller"], month_start + timedelta(days=2), "FULL")  # another line's work

    _replace(sheet, month_start + timedelta(days=1))
    assert set(sheet["ex"].hire_periods.values_list("equipment__code", flat=True)) == {"INO", "KUBWA"}


def test_an_unregistered_work_log_fails_loudly(monkeypatch):
    monkeypatch.setattr(hooks, "_work_log", None)
    with pytest.raises(ImproperlyConfigured):
        hooks.work_log()
