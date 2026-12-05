"""Customer register: company names, representative, TIN and VRN rules."""

from unittest import mock

import pytest
from django.db import IntegrityError

from apps.core.exceptions import DuplicateError, ValidationError
from apps.customers import services
from apps.customers.models import Customer

pytestmark = pytest.mark.django_db

SAVE = """
mutation Save($input: CustomerInput!) {
  createUpdateCustomer(input: $input) {
    code message data { uid name tin vrn representativeName representativePhone }
  }
}
"""


@pytest.fixture
def register(admin):
    """``register(**overrides)`` → a customer created through the service with valid details."""

    def create(**overrides):
        fields = {
            "name": "Dar Roads & Bridges Co.",
            "phone": "+255754100202",
            "representative_name": "Baraka Mushi",
            "representative_phone": "0754200202",
        }
        fields.update(overrides)
        return services.create_customer(actor=admin, **fields)

    return create


def edit(admin, customer, **overrides):
    fields = {
        "name": customer.name,
        "phone": customer.phone,
        "representative_name": customer.representative_name,
        "representative_phone": customer.representative_phone,
    }
    fields.update(overrides)
    return services.update_customer(actor=admin, uid=customer.uid, **fields)


# ── name and representative ──────────────────────────────────────────────────
def test_create_stores_a_company_name_and_representative(register):
    customer = register(name="  Mwanza Builders 2020 Ltd  ")
    customer.refresh_from_db()
    assert customer.name == "Mwanza Builders 2020 Ltd"
    assert customer.representative_name == "Baraka Mushi"
    assert customer.representative_phone == "+255754200202"
    assert (customer.tin, customer.vrn) == ("", "")


def test_name_cannot_exceed_its_column(register):
    with pytest.raises(ValidationError) as error:
        register(name="A" * 201)
    assert error.value.code == 9002


@pytest.mark.parametrize("value", ["", "   ", None])
def test_representative_name_is_required(register, value):
    with pytest.raises(ValidationError) as error:
        register(representative_name=value)
    assert error.value.code == 9005


def test_representative_name_must_look_like_a_name(register):
    with pytest.raises(ValidationError) as error:
        register(representative_name="Baraka 2")
    assert error.value.code == 9002


@pytest.mark.parametrize("value", ["", None, "12345"])
def test_representative_phone_is_required_and_valid(register, value):
    with pytest.raises(ValidationError) as error:
        register(representative_phone=value)
    assert error.value.code == 9021


def test_representative_phone_may_repeat_across_customers(register):
    register()
    other = register(phone="+255754100203")
    assert other.representative_phone == "+255754200202"


# ── TIN ──────────────────────────────────────────────────────────────────────
def test_tin_is_optional_and_trimmed(register):
    assert register(tin=" 123-456-789 ").tin == "123-456-789"


@pytest.mark.parametrize("value", ["123456789", "123 456 789", "12-345-6789", "123-456-78A", "123-456-7890"])
def test_tin_must_be_written_as_the_frontend_expects(register, value):
    with pytest.raises(ValidationError) as error:
        register(tin=value)
    assert error.value.code == 9002


def test_tin_is_unique_even_against_a_deleted_customer(register, admin):
    first = register(tin="123-456-789")
    services.delete_customer(actor=admin, uid=first.uid)
    with pytest.raises(DuplicateError) as error:
        register(phone="+255754100203", tin="123-456-789")
    assert error.value.code == 10002


def test_customers_without_a_tin_do_not_collide(register):
    register()
    assert register(phone="+255754100203").tin == ""


# ── VRN ──────────────────────────────────────────────────────────────────────
def test_vrn_is_optional_and_trimmed(register):
    assert register(vrn=" 40-012345-A ").vrn == "40-012345-A"


@pytest.mark.parametrize(
    "value", ["40012345A", "40-012345-a", "4-012345-A", "40-0123456-A", "40-012345-AB", "40-012345"]
)
def test_vrn_follows_the_tra_format(register, value):
    with pytest.raises(ValidationError) as error:
        register(vrn=value)
    assert error.value.code == 9002


def test_vrn_is_unique(register):
    register(vrn="40-012345-A")
    with pytest.raises(DuplicateError) as error:
        register(phone="+255754100203", vrn="40-012345-A")
    assert error.value.code == 10003


def test_customers_without_a_vrn_do_not_collide(register):
    register()
    assert register(phone="+255754100203").vrn == ""


# ── phone ────────────────────────────────────────────────────────────────────
def test_phone_is_unique(register):
    register()
    with pytest.raises(DuplicateError) as error:
        register(phone="0754100202")
    assert error.value.code == 10001


def test_a_lost_race_answers_the_duplicate_code_not_a_server_error(register):
    error = IntegrityError('duplicate key value violates unique constraint "uniq_customer_vrn"')
    with mock.patch.object(Customer, "save", side_effect=error), pytest.raises(DuplicateError) as raised:
        register(vrn="40-012345-A")
    assert raised.value.code == 10003


# ── update ───────────────────────────────────────────────────────────────────
def test_update_keeps_omitted_tax_numbers_and_clears_empty_ones(register, admin):
    customer = register(tin="123-456-789", vrn="40-012345-A", email="ops@darroads.example.com")

    kept = edit(admin, customer)
    assert (kept.tin, kept.vrn, kept.email) == ("123-456-789", "40-012345-A", "ops@darroads.example.com")

    cleared = edit(admin, customer, tin="", vrn="", email="")
    cleared.refresh_from_db()
    assert (cleared.tin, cleared.vrn, cleared.email) == ("", "", "")


def test_update_may_keep_its_own_tax_numbers(register, admin):
    customer = register(tin="123-456-789", vrn="40-012345-A")
    updated = edit(admin, customer, tin="123-456-789", vrn="40-012345-A", name="Dar Roads Ltd")
    assert updated.name == "Dar Roads Ltd"


def test_update_cannot_take_another_customers_vrn(register, admin):
    register(vrn="40-012345-A")
    other = register(phone="+255754100203")
    with pytest.raises(DuplicateError) as error:
        edit(admin, other, vrn="40-012345-A")
    assert error.value.code == 10003


def test_a_customer_registered_before_representatives_can_be_deactivated(admin):
    legacy = Customer.objects.create(name="Old Customer", phone="+255754100209")
    updated = edit(
        admin, legacy, representative_name="Asha Juma", representative_phone="+255754200209", active=False
    )
    assert updated.active is False and updated.representative_name == "Asha Juma"


# ── API ──────────────────────────────────────────────────────────────────────
def test_api_creates_a_customer(gql, admin):
    envelope = gql(
        SAVE,
        {
            "input": {
                "name": "Bahari Estates",
                "phone": "+255754100204",
                "tin": "101-234-504",
                "vrn": "40-012348-D",
                "representativeName": "Salim Omari",
                "representativePhone": "+255754200204",
            }
        },
        user=admin,
    )
    assert envelope["code"] == 9001
    assert envelope["data"]["vrn"] == "40-012348-D"
    assert envelope["data"]["representativePhone"] == "+255754200204"


@pytest.mark.parametrize("field", ["representativeName", "representativePhone"])
def test_api_requires_the_representative(gql, admin, field):
    payload = {
        "name": "Bahari Estates",
        "phone": "+255754100204",
        "representativeName": "Salim Omari",
        "representativePhone": "+255754200204",
    }
    del payload[field]
    envelope = gql(SAVE, {"input": payload}, user=admin)
    assert envelope["code"] == 9005
    assert "representative_" in envelope["message"]
    assert not Customer.objects.exists()


def test_api_answers_a_duplicate_tin_with_its_code(gql, admin, register):
    register(tin="123-456-789")
    envelope = gql(
        SAVE,
        {
            "input": {
                "name": "Bahari Estates",
                "phone": "+255754100204",
                "tin": "123-456-789",
                "representativeName": "Salim Omari",
                "representativePhone": "+255754200204",
            }
        },
        user=admin,
    )
    assert envelope["code"] == 10002
    assert envelope["message"] == "Another customer already has this TIN."
