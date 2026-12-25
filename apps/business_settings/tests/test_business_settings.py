"""GraphQL tests for the currency register."""

from decimal import Decimal
from uuid import uuid4

import pytest
from django.utils import timezone

from apps.breakdowns.models import Breakdown
from apps.business_settings import services
from apps.business_settings.models import Currency
from apps.core.exceptions import ValidationError
from apps.equipments.models import Equipment, EquipmentUnavailability

pytestmark = pytest.mark.django_db

PAGE = {
    "searchDto": {
        "pageableParam": {
            "pageNumber": 1,
            "itemsPerPage": 20,
            "sortBy": "code",
            "sortDirection": "ASC",
        }
    }
}

CURRENCY_PAGE = """
query CurrencyPage($searchDto: SearchDataDto!, $filters: CurrencyFilterInput) {
  getCurrencyPageable(searchDto: $searchDto, filters: $filters) {
    code
    content { uid code name symbol active }
    page { totalElements }
  }
}
"""

GET_CURRENCY = """
query Currency($uid: UUID!) {
  getCurrency(uid: $uid) {
    code
    data { uid code name symbol decimalPlaces active }
  }
}
"""

SAVE_CURRENCY = """
mutation SaveCurrency($input: CurrencyInput!) {
  saveCurrency(input: $input) {
    code
    data { uid code name symbol decimalPlaces active }
  }
}
"""

DEACTIVATE_CURRENCY = """
mutation DeactivateCurrency($uid: UUID!) {
  deactivateCurrency(uid: $uid) {
    code
    data { uid active }
  }
}
"""


def test_get_currency_pageable_with_filters(gql, admin):
    usd = Currency.objects.create(code="USD", name="US Dollar", symbol="$", decimal_places=2)
    Currency.objects.create(code="EUR", name="Euro", symbol="€", decimal_places=2)
    inactive = Currency.objects.create(
        code="TZS", name="Tanzanian Shilling", symbol="TSh", decimal_places=2, active=False
    )

    all_active = gql(CURRENCY_PAGE, PAGE, user=admin)
    assert all_active["code"] == 9001
    assert [row["code"] for row in all_active["content"]] == ["EUR", "USD"]
    assert all_active["page"]["totalElements"] == 2

    by_uid = gql(CURRENCY_PAGE, {**PAGE, "filters": {"uid": str(usd.uid)}}, user=admin)
    assert [row["code"] for row in by_uid["content"]] == ["USD"]

    for search, expected in (("USD", "USD"), ("Euro", "EUR"), ("$", "USD")):
        result = gql(CURRENCY_PAGE, {**PAGE, "filters": {"search": search}}, user=admin)
        assert [row["code"] for row in result["content"]] == [expected]

    with_inactive = gql(CURRENCY_PAGE, {**PAGE, "filters": {"includeInactive": True}}, user=admin)
    assert [row["code"] for row in with_inactive["content"]] == ["EUR", "TZS", "USD"]
    assert with_inactive["page"]["totalElements"] == 3

    combined = gql(
        CURRENCY_PAGE,
        {
            **PAGE,
            "filters": {
                "uid": str(inactive.uid),
                "search": "Shilling",
                "includeInactive": True,
            },
        },
        user=admin,
    )
    assert [row["code"] for row in combined["content"]] == ["TZS"]


def test_get_currency(gql, admin):
    currency = Currency.objects.create(code="USD", name="US Dollar", symbol="$", decimal_places=2)

    found = gql(GET_CURRENCY, {"uid": str(currency.uid)}, user=admin)
    assert found["code"] == 9001
    assert found["data"] == {
        "uid": str(currency.uid),
        "code": "USD",
        "name": "US Dollar",
        "symbol": "$",
        "decimalPlaces": 2,
        "active": True,
    }

    missing = gql(GET_CURRENCY, {"uid": str(uuid4())}, user=admin)
    assert missing["code"] == 10400
    assert missing["data"] is None


def test_create_currency(gql, admin):
    created = gql(
        SAVE_CURRENCY,
        {
            "input": {
                "code": " usd ",
                "name": " US Dollar ",
                "symbol": " $ ",
                "decimalPlaces": 2,
            }
        },
        user=admin,
    )

    assert created["code"] == 9001
    assert created["data"]["code"] == "USD"
    assert created["data"]["name"] == "US Dollar"
    assert created["data"]["symbol"] == "$"

    currency = Currency.objects.get(uid=created["data"]["uid"])
    assert currency.decimal_places == 2
    assert currency.created_by_id == admin.pk


def test_create_currency_fails_on_missing_fields_or_improper_decimal_points(gql, admin):
    # The schema itself requires these fields, so an omission never reaches the resolver.
    complete = {"code": "USD", "name": "US Dollar", "decimalPlaces": 2}
    for field in complete:
        supplied = {key: value for key, value in complete.items() if key != field}
        with pytest.raises(AssertionError, match="was not provided"):
            gql(SAVE_CURRENCY, {"input": supplied}, user=admin)

    for blank in ({"code": ""}, {"name": ""}):
        response = gql(SAVE_CURRENCY, {"input": complete | blank}, user=admin)
        assert response["code"] == 9005

    for places in (-1, 3):
        response = gql(
            SAVE_CURRENCY,
            {"input": {"code": "USD", "name": "US Dollar", "decimalPlaces": places}},
            user=admin,
        )
        assert response["code"] == 9002

    assert not Currency.objects.exists()


def test_create_currency_fails_on_existing_code(gql, admin):
    Currency.objects.create(code="USD", name="US Dollar", decimal_places=2)

    response = gql(
        SAVE_CURRENCY,
        {"input": {"code": "usd", "name": "Another dollar", "decimalPlaces": 2}},
        user=admin,
    )

    assert response["code"] == 9006
    assert Currency.objects.count() == 1


def test_update_currency(gql, admin):
    currency = Currency.objects.create(code="USD", name="US Dollar", decimal_places=2)

    updated = gql(
        SAVE_CURRENCY,
        {
            "input": {
                "uid": str(currency.uid),
                "code": "GBP",
                "name": "Pound sterling",
                "symbol": "£",
                "decimalPlaces": 0,
            }
        },
        user=admin,
    )

    assert updated["code"] == 9001
    assert updated["data"]["uid"] == str(currency.uid)
    currency.refresh_from_db()
    assert (currency.code, currency.name, currency.symbol, currency.decimal_places) == (
        "GBP",
        "Pound sterling",
        "£",
        0,
    )


def test_a_currency_used_by_a_breakdown_keeps_its_code(admin):
    currency = Currency.objects.create(code="USD", name="US Dollar", decimal_places=2)
    equipment = Equipment.objects.create(code="EX-01", name="Excavator")
    now = timezone.now()
    block = EquipmentUnavailability.objects.create(equipment=equipment, started_at=now, reason="Breakdown")
    Breakdown.objects.create(
        equipment=equipment,
        title="Leak",
        description="Hydraulic leak",
        occurred_at=now,
        unavailability=block,
        repair_cost=Decimal("50"),
        currency=currency,
    )

    with pytest.raises(ValidationError, match="Referenced currency"):
        services.update_currency(
            actor=admin, uid=currency.uid, code="GBP", name="Pound sterling", decimal_places=2
        )


def test_update_currency_fails_on_nonexisting_currency(gql, admin):
    response = gql(
        SAVE_CURRENCY,
        {
            "input": {
                "uid": str(uuid4()),
                "code": "USD",
                "name": "US Dollar",
                "decimalPlaces": 2,
            }
        },
        user=admin,
    )

    assert response["code"] == 10400
    assert not Currency.objects.exists()


def test_update_currency_fails_on_existing_code_or_improper_decimal_points(gql, admin):
    currency = Currency.objects.create(code="USD", name="US Dollar", decimal_places=2)
    Currency.objects.create(code="EUR", name="Euro", decimal_places=2)

    duplicate = gql(
        SAVE_CURRENCY,
        {
            "input": {
                "uid": str(currency.uid),
                "code": "EUR",
                "name": "Changed dollar",
                "decimalPlaces": 2,
            }
        },
        user=admin,
    )
    assert duplicate["code"] == 9006

    invalid_precision = gql(
        SAVE_CURRENCY,
        {
            "input": {
                "uid": str(currency.uid),
                "code": "USD",
                "name": "Changed dollar",
                "decimalPlaces": 3,
            }
        },
        user=admin,
    )
    assert invalid_precision["code"] == 9002

    currency.refresh_from_db()
    assert (currency.code, currency.name, currency.decimal_places) == ("USD", "US Dollar", 2)


def test_delete_currency(gql, admin):
    currency = Currency.objects.create(code="USD", name="US Dollar", decimal_places=2)

    deactivated = gql(DEACTIVATE_CURRENCY, {"uid": str(currency.uid)}, user=admin)
    assert deactivated["code"] == 9001
    assert deactivated["data"] == {"uid": str(currency.uid), "active": False}

    currency.refresh_from_db()
    assert currency.active is False
    assert currency.deactivated_at is not None

    active_page = gql(CURRENCY_PAGE, PAGE, user=admin)
    assert active_page["content"] == []
    assert gql(GET_CURRENCY, {"uid": str(currency.uid)}, user=admin)["data"]["active"] is False
