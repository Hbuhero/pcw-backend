"""Agreed prices, allocation and the rental lifecycle, through the services and the API."""

from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, time, timedelta
from decimal import Decimal
from threading import Barrier
from types import SimpleNamespace
from uuid import uuid4

import pytest
from django.db import close_old_connections
from django.utils import timezone

from apps.business_settings.models import Currency
from apps.core.exceptions import PermissionDeniedError, ValidationError
from apps.customers.models import Customer
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.equipments.selectors import get_availability
from apps.rentals import selectors, services
from apps.rentals.models import HirePeriod, Rental
from apps.rentals.services import NewRentalItem, RentalItemChange

pytestmark = pytest.mark.django_db


@pytest.fixture
def rental_setup(admin, monkeypatch):
    now = datetime(2026, 10, 20, 9, tzinfo=UTC)
    monkeypatch.setattr(timezone, "now", lambda: now)
    currency, _ = Currency.objects.update_or_create(
        code="USD", defaults={"name": "US Dollar", "decimal_places": 2, "active": True}
    )
    customer = Customer.objects.create(name="Building Company", phone="+255755123456")
    equipment = Equipment.objects.create(
        code="RENT-01", name="Excavator", daily_rate=Decimal("200"), currency="USD"
    )
    return SimpleNamespace(
        customer=customer,
        equipment=equipment,
        currency=currency,
        now=now,
        start_date=timezone.localdate(now),
    )


def _create(actor, setup, *, amount=None, currency_code=None, start_date=None, equipment=None):
    machine = equipment or setup.equipment
    return services.create_rental(
        actor=actor,
        customer_uid=setup.customer.uid,
        site_name="Main site",
        period_type="OPEN_ENDED",
        start_date=start_date or setup.start_date,
        operator_payment_mode="THROUGH_COMPANY",
        items=[
            NewRentalItem(
                equipment_uid=machine.uid,
                agreed_daily_rate=amount,
                currency_code=currency_code,
            )
        ],
    )


@pytest.mark.parametrize(
    ("amount", "expected"),
    [(None, Decimal("200")), (Decimal("175"), Decimal("175")), (Decimal("0"), Decimal("0"))],
)
def test_creation_uses_explicit_or_catalogue_price(admin, rental_setup, amount, expected):
    rental = _create(admin, rental_setup, amount=amount)
    item = rental.items.get()

    assert item.agreed_daily_rate == expected
    assert item.currency_id == "USD"
    assert rental.reference == f"RNT-{rental.uid.hex.upper()}"
    period = item.hire_periods.get()
    assert (period.start_date, period.end_date) == (rental_setup.start_date, None)
    assert period.equipment_id == rental_setup.equipment.pk


def test_missing_catalogue_price_can_be_resolved_later(admin, rental_setup):
    machine = rental_setup.equipment
    machine.daily_rate = None
    machine.currency = None
    machine.save()
    rental = _create(admin, rental_setup, currency_code="USD")
    item = rental.items.get()
    assert item.agreed_daily_rate is None

    services.update_rental(
        actor=admin,
        uid=rental.uid,
        supplied_fields=frozenset(),
        items=[
            RentalItemChange(
                uid=item.uid,
                agreed_daily_rate=Decimal("185"),
            )
        ],
    )
    item.refresh_from_db()
    assert item.agreed_daily_rate == Decimal("185")
    assert selectors.rental_summary(actor=admin)["items_with_missing_prices"] == 0


def test_catalogue_edits_and_metadata_patches_preserve_the_agreement(admin, rental_setup):
    rental = _create(admin, rental_setup, amount=Decimal("175"))
    Equipment.objects.filter(pk=rental_setup.equipment.pk).update(daily_rate=Decimal("999"))
    services.update_rental(
        actor=admin,
        uid=rental.uid,
        supplied_fields=frozenset({"notes"}),
        notes="Customer called",
    )

    rental.refresh_from_db()
    assert rental.notes == "Customer called"
    assert rental.items.get().agreed_daily_rate == Decimal("175")
    assert rental.items.get().currency_id == "USD"


def test_copied_currency_cannot_be_relabelled_but_negotiated_currency_is_allowed(admin, rental_setup):
    Currency.objects.create(code="EUR", name="Euro", decimal_places=2)
    with pytest.raises(ValidationError, match="catalogue currency"):
        _create(admin, rental_setup, currency_code="EUR")
    assert not Rental.objects.exists()
    rental = _create(admin, rental_setup, amount=Decimal("170"), currency_code="EUR")
    assert rental.items.get().currency_id == "EUR"


@pytest.mark.parametrize("amount", ["-1", "NaN", "Infinity", "0.001", "10000000000000000"])
def test_invalid_amount_rolls_back_the_agreement(admin, rental_setup, amount):
    with pytest.raises(ValidationError):
        _create(admin, rental_setup, amount=Decimal(amount))
    assert not Rental.objects.exists()
    assert not HirePeriod.objects.exists()


def test_duplicate_equipment_cannot_create_partial_items(admin, rental_setup):
    item = NewRentalItem(equipment_uid=rental_setup.equipment.uid)
    with pytest.raises(ValidationError):
        services.create_rental(
            actor=admin,
            customer_uid=rental_setup.customer.uid,
            site_name="Site",
            period_type="OPEN_ENDED",
            start_date=rental_setup.start_date,
            operator_payment_mode="PAID_ON_SITE",
            items=[item, item],
        )
    assert not Rental.objects.exists()


def test_invalid_item_patch_rolls_back_metadata_and_preserves_other_items(admin, rental_setup):
    rental = _create(admin, rental_setup)
    item = rental.items.get()
    with pytest.raises(ValidationError):
        services.update_rental(
            actor=admin,
            uid=rental.uid,
            supplied_fields=frozenset({"notes"}),
            notes="Must roll back",
            items=[{"uid": item.uid, "agreed_daily_rate": None}],
        )
    rental.refresh_from_db()
    assert rental.notes == ""
    assert rental.items.get().agreed_daily_rate == Decimal("200")


def test_permission_is_enforced_for_direct_reads_and_writes(user, rental_setup):
    with pytest.raises(PermissionDeniedError):
        _create(user, rental_setup)
    with pytest.raises(PermissionDeniedError):
        selectors.rental_summary(actor=user)


def test_fixed_rentals_are_rejected(admin, rental_setup):
    with pytest.raises(ValidationError, match="open-ended"):
        services.create_rental(
            actor=admin,
            customer_uid=rental_setup.customer.uid,
            site_name="Another site",
            period_type="FIXED",
            start_date=rental_setup.start_date,
            operator_payment_mode="THROUGH_COMPANY",
            items=[NewRentalItem(equipment_uid=rental_setup.equipment.uid)],
        )


def test_future_hire_blocks_allocation_without_being_on_hire_now(admin, rental_setup):
    rental = _create(admin, rental_setup, start_date=rental_setup.start_date + timedelta(days=2))
    current = get_availability(rental_setup.equipment.uid, rental_setup.now)
    assert current.on_hire is False
    assert current.hired is True
    assert current.available_for_assignment is False

    with pytest.raises(ValidationError) as error:
        _create(admin, rental_setup)
    assert error.value.code == 10503

    services.cancel_rental(actor=admin, uid=rental.uid, reason="Job cancelled")
    after = get_availability(rental_setup.equipment.uid, rental_setup.now)
    assert after.available_for_assignment is True


def test_availability_window_ending_before_the_hire_remains_available(admin, rental_setup):
    first_day = rental_setup.start_date + timedelta(days=2)
    _create(admin, rental_setup, start_date=first_day)
    hire_starts = timezone.make_aware(datetime.combine(first_day, time.min), timezone.get_default_timezone())

    before = get_availability(rental_setup.equipment.uid, start=rental_setup.now, until=hire_starts)
    across = get_availability(
        rental_setup.equipment.uid, start=rental_setup.now, until=hire_starts + timedelta(seconds=1)
    )
    assert before.available_for_assignment is True
    assert across.available_for_assignment is False
    assert across.on_hire is False


def test_start_date_change_moves_the_hire_without_clashing_with_itself(admin, rental_setup):
    rental = _create(admin, rental_setup)
    changed_start = rental.start_date + timedelta(days=1)

    services.update_rental(
        actor=admin,
        uid=rental.uid,
        supplied_fields=frozenset({"start_date"}),
        start_date=changed_start,
    )

    rental.refresh_from_db()
    assert rental.start_date == changed_start
    assert rental.items.get().hire_periods.get().start_date == changed_start
    assert get_availability(rental_setup.equipment.uid, rental_setup.now).on_hire is False


def test_cancelling_frees_the_machine_but_does_not_repair_it(admin, rental_setup):
    rental = _create(admin, rental_setup)
    EquipmentUnavailability.objects.create(
        equipment=rental_setup.equipment, started_at=rental_setup.now, reason="Maintenance"
    )
    services.cancel_rental(actor=admin, uid=rental.uid, reason="No work required")

    after = get_availability(rental_setup.equipment.uid, rental_setup.now)
    assert after.on_hire is False
    assert after.operationally_ready is False
    assert after.available_for_assignment is False


def test_price_can_change_after_the_rental_ends_before_invoice_integration(admin, rental_setup):
    rental = _create(admin, rental_setup)
    services.end_rental(actor=admin, uid=rental.uid, ended_on=rental.start_date)
    item = rental.items.get()
    services.update_rental(
        actor=admin,
        uid=rental.uid,
        supplied_fields=frozenset(),
        items=[RentalItemChange(uid=item.uid, agreed_daily_rate=Decimal("150"))],
    )
    item.refresh_from_db()
    assert item.agreed_daily_rate == Decimal("150")


def test_combined_api_preserves_omissions_and_distinguishes_nulls(gql, admin, rental_setup):
    mutation = """
        mutation Save($input: RentalInput!) {
          createUpdateRental(input: $input) {
            code data { uid reference notes items { uid agreedDailyRate currencyCode } }
          }
        }
    """
    created = gql(
        mutation,
        {
            "input": {
                "customerUid": str(rental_setup.customer.uid),
                "siteName": "Main site",
                "periodType": "OPEN_ENDED",
                "startDate": rental_setup.start_date.isoformat(),
                "operatorPaymentMode": "THROUGH_COMPANY",
                "items": [{"equipmentUid": str(rental_setup.equipment.uid), "agreedDailyRate": "0"}],
            }
        },
        user=admin,
    )
    assert created["code"] == 9001
    uid = created["data"]["uid"]
    item = created["data"]["items"][0]
    assert Decimal(item["agreedDailyRate"]) == 0

    updated = gql(mutation, {"input": {"uid": uid, "notes": "Updated"}}, user=admin)
    assert updated["code"] == 9001
    assert Decimal(updated["data"]["items"][0]["agreedDailyRate"]) == 0
    for payload in (
        {"uid": None},
        {"uid": uid, "items": None},
        {"uid": uid, "items": [{"uid": item["uid"], "agreedDailyRate": None}]},
        {"uid": uid, "items": [{"uid": item["uid"], "currencyCode": None}]},
        {"uid": uid, "items": [{"agreedDailyRate": "100"}]},
        {"uid": uid, "siteName": None},
    ):
        assert gql(mutation, {"input": payload}, user=admin)["code"] == 9005

    for payload in (
        {"uid": uid, "siteName": "   "},
        {"uid": uid, "items": [{"uid": item["uid"], "currencyCode": "   "}]},
        {"uid": uid, "items": [{"uid": item["uid"], "equipmentUid": str(rental_setup.equipment.uid)}]},
    ):
        assert gql(mutation, {"input": payload}, user=admin)["code"] == 9002
    assert gql(mutation, {"input": {"uid": str(uuid4()), "notes": "Unknown"}}, user=admin)["code"] == 10500


def test_register_summary_matches_distinct_filtered_rentals(gql, admin, rental_setup):
    rental = _create(admin, rental_setup)
    response = gql(
        """
        query Rentals($searchDto: SearchDataDto!) {
          getRentalPageable(filters: {search: "Main"}, searchDto: $searchDto) {
            code content { uid } page { totalElements }
          }
        }
        """,
        {"searchDto": {"pageableParam": {"pageNumber": 1, "itemsPerPage": 10}}},
        user=admin,
    )
    summary = gql(
        'query { getRentalSummary(filters: {search: "Main"}) { code data { total active } } }',
        user=admin,
    )
    assert response["code"] == summary["code"] == 9001
    assert response["content"][0]["uid"] == str(rental.uid)
    assert response["page"]["totalElements"] == summary["data"]["total"] == 1


@pytest.mark.django_db(transaction=True)
def test_competing_allocations_serialize_on_equipment(admin, rental_setup):
    barrier = Barrier(2)

    def allocate():
        close_old_connections()
        try:
            barrier.wait(timeout=10)
            try:
                return _create(admin, rental_setup).reference
            except ValidationError as error:
                return error.code
        finally:
            close_old_connections()

    with ThreadPoolExecutor(max_workers=2) as executor:
        results = list(executor.map(lambda _: allocate(), range(2)))
    assert sum(isinstance(result, str) for result in results) == 1
    assert 10503 in results
    assert Rental.objects.count() == 1
