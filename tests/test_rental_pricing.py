"""Agreement prices survive catalogue changes and equipments handovers."""

from datetime import timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.billing.services import billing_preview
from apps.business_settings.models import Currency
from apps.core.exceptions import NotFoundError, PermissionDeniedError, ValidationError
from apps.customers.models import Customer
from apps.equipments import services as equipment_services
from apps.equipments.selectors import get_availability
from apps.operators.models import Operator
from apps.rentals import services
from apps.rentals.models import EquipmentAssignment, Rental
from apps.workdays.services import record_work_day

pytestmark = pytest.mark.django_db


@pytest.fixture
def rental_setup(admin):
    Currency.objects.update_or_create(
        code="USD",
        defaults={"name": "US Dollar", "decimal_places": 2, "active": True},
    )
    equipment = equipment_services.create_equipment(
        actor=admin,
        code="EX-001",
        name="Excavator",
        daily_rate=Decimal("200.00"),
        currency="USD",
    )
    return SimpleNamespace(
        equipment=equipment,
        customer=Customer.objects.create(name="Building Company", phone="+255755123456"),
        operator=Operator.objects.create(name="Machine Operator"),
        start_date=timezone.localdate() - timedelta(days=1),
    )


def _create_rental(*, actor, setup, **price_terms):
    return services.create_rental(
        actor=actor,
        customer_uid=setup.customer.uid,
        start_date=setup.start_date,
        operator_payment_mode="FIELD_DIRECT",
        items=[
            {
                "equipment_uid": setup.equipment.uid,
                "operator_uid": setup.operator.uid,
                **price_terms,
            }
        ],
    )


@pytest.mark.parametrize(
    ("terms", "expected_rate", "expected_negotiated"),
    [
        ({}, Decimal("200.00"), False),
        ({"agreed_rate": Decimal("200.000")}, Decimal("200.00"), False),
        ({"agreed_rate": Decimal("175.00"), "is_rate_negotiated": True}, Decimal("175.00"), True),
        ({"agreed_rate": Decimal("0"), "is_rate_negotiated": True}, Decimal("0"), True),
        ({"agreed_rate": Decimal("200"), "is_rate_negotiated": True}, Decimal("200"), True),
    ],
)
def test_create_rental_preserves_explicit_price_terms(
    admin,
    rental_setup,
    terms,
    expected_rate,
    expected_negotiated,
):
    rental = _create_rental(actor=admin, setup=rental_setup, **terms)
    item = rental.items.get()

    assert item.agreed_rate == expected_rate
    assert item.is_rate_negotiated is expected_negotiated
    assert item.currency == "USD"


@pytest.mark.parametrize(
    "terms",
    [
        {"agreed_rate": Decimal("175")},
        {"is_rate_negotiated": True},
        {"agreed_rate": Decimal("-1"), "is_rate_negotiated": True},
        {"agreed_rate": Decimal("NaN"), "is_rate_negotiated": True},
        {"agreed_rate": Decimal("Infinity"), "is_rate_negotiated": True},
        {"agreed_rate": Decimal("0.001"), "is_rate_negotiated": True},
        {"agreed_rate": Decimal("10000000000000000"), "is_rate_negotiated": True},
    ],
)
def test_invalid_agreement_does_not_create_a_rental_or_reserve_equipment(admin, rental_setup, terms):
    with pytest.raises(ValidationError):
        _create_rental(actor=admin, setup=rental_setup, **terms)

    assert not Rental.objects.exists()
    assert not EquipmentAssignment.objects.exists()


def test_catalogue_change_does_not_reprice_recorded_work(admin, rental_setup):
    rental = _create_rental(
        actor=admin,
        setup=rental_setup,
        agreed_rate=Decimal("175"),
        is_rate_negotiated=True,
    )
    item = rental.items.get()
    assignment = item.equipment_assignments.get()
    record_work_day(
        actor=admin,
        rental_uid=rental.uid,
        work_date=rental_setup.start_date,
        expected_billing_revision=rental.billing_revision,
        shifts=[
            {
                "rental_item_uid": item.uid,
                "equipment_assignment_uid": assignment.uid,
                "operator_uid": rental_setup.operator.uid,
                "type": "DAY",
                "actual_minutes": 480,
            }
        ],
    )

    equipment_services.update_equipment(
        actor=admin,
        uid=rental_setup.equipment.uid,
        daily_rate=Decimal("300"),
    )
    item.refresh_from_db()
    preview = billing_preview(rental.uid)

    assert item.agreed_rate == Decimal("175")
    assert item.is_rate_negotiated is True
    assert preview["items"][0]["daily_rate"] == Decimal("175")
    assert preview["subtotal"] == Decimal("175.00")


def test_replacement_keeps_the_agreed_price(admin, rental_setup):
    rental = _create_rental(
        actor=admin,
        setup=rental_setup,
        agreed_rate=Decimal("175"),
        is_rate_negotiated=True,
    )
    item = rental.items.get()
    previous = item.equipment_assignments.get()
    replacement = equipment_services.create_equipment(
        actor=admin,
        code="EX-002",
        name="Replacement Excavator",
        daily_rate=Decimal("400"),
        currency="USD",
    )

    successor = services.replace_rental_equipment(
        actor=admin,
        rental_item_uid=item.uid,
        expected_version=rental.version,
        current_equipment_assignment_uid=previous.uid,
        expected_billing_revision=rental.billing_revision,
        replacement_equipment_uid=replacement.uid,
        effective_at=timezone.now(),
    )
    item.refresh_from_db()

    assert successor.replaces_assignment_id == previous.pk
    assert item.agreed_rate == Decimal("175")
    assert item.is_rate_negotiated is True


def test_add_item_can_agree_a_separate_negotiated_price(admin, rental_setup):
    rental = _create_rental(actor=admin, setup=rental_setup)
    equipment = equipment_services.create_equipment(
        actor=admin,
        code="CR-001",
        name="Crane",
        daily_rate=Decimal("500"),
        currency="USD",
    )

    item = services.add_rental_item(
        actor=admin,
        rental_uid=rental.uid,
        expected_version=rental.version,
        expected_billing_revision=rental.billing_revision,
        equipment_uid=equipment.uid,
        operator_uid=rental_setup.operator.uid,
        agreed_rate=Decimal("450"),
        is_rate_negotiated=True,
    )

    assert item.agreed_rate == Decimal("450")
    assert item.is_rate_negotiated is True
    assert rental.items.exclude(pk=item.pk).get().agreed_rate == Decimal("200")


def test_direct_service_call_requires_rental_permission(user, rental_setup):
    with pytest.raises(PermissionDeniedError):
        _create_rental(actor=user, setup=rental_setup)

    assert not Rental.objects.exists()


def test_reopening_keeps_the_original_agreed_rate(admin, rental_setup):
    rental = _create_rental(
        actor=admin,
        setup=rental_setup,
        agreed_rate=Decimal("175"),
        is_rate_negotiated=True,
    )
    item = rental.items.get()
    assignment = item.equipment_assignments.get()
    services.complete_rental_item(
        actor=admin,
        rental_item_uid=item.uid,
        expected_version=rental.version,
        expected_billing_revision=rental.billing_revision,
        completion_work_date=rental_setup.start_date,
    )
    rental.refresh_from_db()
    services.release_rental_equipment(
        actor=admin,
        equipment_assignment_uid=assignment.uid,
        expected_version=rental.version,
    )
    equipment_services.update_equipment(
        actor=admin,
        uid=rental_setup.equipment.uid,
        daily_rate=Decimal("300"),
    )
    rental.refresh_from_db()

    reopened = services.reopen_rental_item(
        actor=admin,
        rental_item_uid=item.uid,
        expected_version=rental.version,
        expected_billing_revision=rental.billing_revision,
    )

    assert reopened.agreed_rate == Decimal("175")
    assert reopened.is_rate_negotiated is True


@pytest.mark.parametrize(
    "price_terms",
    [{"isRateNegotiated": True}, {"agreedRate": None}, {"isRateNegotiated": None}],
)
def test_api_rejects_missing_negotiated_amount_or_explicit_nulls(gql, admin, rental_setup, price_terms):
    result = gql(
        """
        mutation CreateRental($input: CreateRentalInput!) {
          createRental(input: $input) {
            code
            data { items { agreedRate isRateNegotiated } }
          }
        }
        """,
        {
            "input": {
                "customerUid": str(rental_setup.customer.uid),
                "startDate": rental_setup.start_date.isoformat(),
                "operatorPaymentMode": "FIELD_DIRECT",
                "items": [
                    {
                        "equipmentUid": str(rental_setup.equipment.uid),
                        "operatorUid": str(rental_setup.operator.uid),
                        **price_terms,
                    }
                ],
            }
        },
        user=admin,
    )

    assert result["code"] == 9005
    assert not Rental.objects.exists()


def test_inactive_customer_cannot_start_a_rental(admin, rental_setup):
    rental_setup.customer.deactivate()

    with pytest.raises(NotFoundError):
        _create_rental(actor=admin, setup=rental_setup)

    assert not Rental.objects.exists()


def test_equipment_availability_follows_active_state(admin, rental_setup):
    equipment_services.update_equipment(
        actor=admin,
        uid=rental_setup.equipment.uid,
        active=False,
    )
    unavailable = get_availability(rental_setup.equipment.uid, timezone.now())

    assert unavailable.active is False
    assert unavailable.available_for_assignment is False

    equipment_services.update_equipment(
        actor=admin,
        uid=rental_setup.equipment.uid,
        active=True,
    )
    available = get_availability(rental_setup.equipment.uid, timezone.now())

    assert available.active is True
    assert available.available_for_assignment is True
    assert available.daily_rate == Decimal("200")


def test_price_updates_preserve_omissions_and_distinguish_explicit_nulls(admin, rental_setup):
    equipment = equipment_services.update_equipment(
        actor=admin,
        uid=rental_setup.equipment.uid,
        name="Tracked Excavator",
    )

    assert equipment.daily_rate == Decimal("200")
    assert equipment.currency == "USD"

    with pytest.raises(ValidationError):
        equipment_services.update_equipment(
            actor=admin,
            uid=equipment.uid,
            daily_rate=None,
            supplied_fields=frozenset({"daily_rate"}),
        )

    cleared = equipment_services.update_equipment(
        actor=admin,
        uid=equipment.uid,
        daily_rate=None,
        currency=None,
        supplied_fields=frozenset({"daily_rate", "currency"}),
    )

    assert cleared.daily_rate is None
    assert cleared.currency is None
    assert get_availability(cleared.uid, timezone.now()).rate_selectable is False


def test_save_equipment_passes_explicit_null_price_fields(gql, admin, rental_setup):
    result = gql(
        """
        mutation SaveEquipment($input: EquipmentInput!) {
          saveEquipment(input: $input) {
            code
            data { dailyRate currency active }
          }
        }
        """,
        {
            "input": {
                "uid": str(rental_setup.equipment.uid),
                "dailyRate": None,
                "currency": None,
            }
        },
        user=admin,
    )

    assert result["code"] == 9001
    assert result["data"] == {"dailyRate": None, "currency": None, "active": True}
