"""Operator register: identity, next of kin, licence uniqueness and qualified equipment."""

from datetime import date, timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.core.exceptions import DuplicateError, ValidationError
from apps.equipments.models import Equipment
from apps.operators import selectors, services
from apps.operators.models import Operator, OperatorEquipment

pytestmark = pytest.mark.django_db


@pytest.fixture
def machines():
    return [Equipment.objects.create(code=f"OP-{n}", name=f"Machine {n}") for n in range(1, 4)]


@pytest.fixture
def register(admin):
    """``register(**overrides)`` → an operator created through the service with valid details."""

    def create(**overrides):
        fields = {
            "name": "Juma Mwakalinga",
            "phone": "+255765200301",
            "date_of_birth": date(1990, 4, 1),
            "licence_number": "4000123401",
            "next_of_kin_name": "Asha Mwakalinga",
            "next_of_kin_phone": "+255765300301",
            "equipment_uids": (),
        }
        fields.update(overrides)
        return services.create_operator(actor=admin, **fields)

    return create


def linked_codes(operator):
    return sorted(
        OperatorEquipment.objects.filter(operator=operator).values_list("equipment__code", flat=True)
    )


# ── create ───────────────────────────────────────────────────────────────────
@pytest.mark.parametrize("field", ["date_of_birth", "licence_number"])
def test_create_requires_each_new_detail(register, field):
    with pytest.raises(ValidationError) as error:
        register(**{field: None})
    assert error.value.code == 9005


def test_next_of_kin_is_optional_and_can_be_cleared(admin, register):
    operator = register(next_of_kin_name=None, next_of_kin_phone="")
    assert (operator.next_of_kin_name, operator.next_of_kin_phone) == ("", "")
    other = register(phone="+255765200399", licence_number="X-9")
    services.update_operator(
        actor=admin, uid=other.uid, name=other.name, next_of_kin_name="", next_of_kin_phone=""
    )
    other.refresh_from_db()
    assert (other.next_of_kin_name, other.next_of_kin_phone) == ("", "")


def test_create_stores_details_and_trims_licence(register, machines):
    operator = register(licence_number="  4000 1234  ", equipment_uids=[machines[0].uid, machines[1].uid])
    operator.refresh_from_db()
    assert operator.licence_number == "4000 1234"
    assert operator.date_of_birth == date(1990, 4, 1)
    assert operator.next_of_kin_name == "Asha Mwakalinga"
    assert operator.next_of_kin_phone == "+255765300301"
    assert linked_codes(operator) == ["OP-1", "OP-2"]


def test_date_of_birth_cannot_be_in_the_future(register):
    with pytest.raises(ValidationError):
        register(date_of_birth=timezone.localdate() + timedelta(days=1))


def test_any_past_date_of_birth_is_accepted(register):
    assert register(date_of_birth=timezone.localdate()).date_of_birth == timezone.localdate()


def test_next_of_kin_phone_must_differ_from_operator_phone(register):
    with pytest.raises(ValidationError) as error:
        register(next_of_kin_phone="+255765200301")
    assert error.value.code == 10202


# ── licence uniqueness ───────────────────────────────────────────────────────
def test_licence_is_unique(register):
    register()
    with pytest.raises(DuplicateError) as error:
        register(name="Other Person", phone="+255765200399", next_of_kin_phone="+255765300399")
    assert error.value.code == 10201


def test_deactivated_operator_keeps_the_licence(admin, register):
    first = register()
    services.update_operator(actor=admin, uid=first.uid, name=first.name, active=False)
    with pytest.raises(DuplicateError):
        register(name="Other Person", phone="+255765200399", next_of_kin_phone="+255765300399")


def test_deleted_operator_frees_the_licence(admin, register):
    first = register()
    services.delete_operator(actor=admin, uid=first.uid)
    second = register(name="Other Person", phone="+255765200399", next_of_kin_phone="+255765300399")
    assert second.licence_number == first.licence_number


def test_update_to_a_taken_licence_is_refused(admin, register):
    register()
    other = register(
        name="Other Person", phone="+255765200399", licence_number="X-2", next_of_kin_phone="+255765300399"
    )
    with pytest.raises(DuplicateError):
        services.update_operator(actor=admin, uid=other.uid, name=other.name, licence_number="4000123401")


def test_update_keeping_own_licence_is_allowed(admin, register):
    operator = register()
    services.update_operator(
        actor=admin, uid=operator.uid, name=operator.name, licence_number=operator.licence_number
    )


# ── update semantics ─────────────────────────────────────────────────────────
def test_omitted_fields_are_kept(admin, register, machines):
    operator = register(equipment_uids=[machines[0].uid])
    services.update_operator(actor=admin, uid=operator.uid, name="Juma Mwakalinga")
    operator.refresh_from_db()
    assert operator.licence_number == "4000123401"
    assert operator.next_of_kin_name == "Asha Mwakalinga"
    assert linked_codes(operator) == ["OP-1"]


def test_licence_cannot_be_cleared(admin, register):
    operator = register()
    with pytest.raises(ValidationError) as error:
        services.update_operator(actor=admin, uid=operator.uid, name=operator.name, licence_number="  ")
    assert error.value.code == 9005


def test_legacy_operator_without_details_can_be_deactivated(admin):
    legacy = Operator.objects.create(name="Legacy Operator", phone="+255755111111")
    services.update_operator(actor=admin, uid=legacy.uid, name=legacy.name, active=False)
    legacy.refresh_from_db()
    assert legacy.active is False and legacy.licence_number is None


# ── qualified equipment ──────────────────────────────────────────────────────
def test_equipment_list_replaces_the_set_and_soft_deletes_removed_links(admin, register, machines):
    operator = register(equipment_uids=[machines[0].uid, machines[1].uid])
    removed = OperatorEquipment.objects.get(operator=operator, equipment=machines[0])

    services.update_operator(
        actor=admin, uid=operator.uid, name=operator.name, equipment_uids=[machines[1].uid, machines[2].uid]
    )

    assert linked_codes(operator) == ["OP-2", "OP-3"]
    removed = OperatorEquipment.all_objects.get(pk=removed.pk)
    assert removed.deleted and removed.deleted_by == admin
    assert AuditLog.objects.filter(entity="operators.OperatorEquipment", object_uid=removed.uid).count() >= 2


def test_re_adding_equipment_creates_a_new_link(admin, register, machines):
    operator = register(equipment_uids=[machines[0].uid])
    services.update_operator(actor=admin, uid=operator.uid, name=operator.name, equipment_uids=[])
    services.update_operator(
        actor=admin, uid=operator.uid, name=operator.name, equipment_uids=[machines[0].uid]
    )
    assert linked_codes(operator) == ["OP-1"]
    assert OperatorEquipment.all_objects.filter(operator=operator, equipment=machines[0]).count() == 2


def test_unknown_equipment_is_refused(register):
    with pytest.raises(ValidationError) as error:
        register(equipment_uids=[Equipment().uid])
    assert error.value.code == 10203


def test_inactive_equipment_cannot_be_newly_linked(register, machines):
    machines[0].deactivate()
    with pytest.raises(ValidationError) as error:
        register(equipment_uids=[machines[0].uid])
    assert error.value.code == 10203


def test_link_to_since_deactivated_equipment_may_stay(admin, register, machines):
    operator = register(equipment_uids=[machines[0].uid])
    machines[0].deactivate()
    services.update_operator(
        actor=admin, uid=operator.uid, name=operator.name, equipment_uids=[machines[0].uid, machines[1].uid]
    )
    assert linked_codes(operator) == ["OP-1", "OP-2"]


# ── reads ────────────────────────────────────────────────────────────────────
def test_page_reads_equipment_in_constant_queries(register, machines, django_assert_num_queries):
    for n in range(3):
        register(
            name=f"Operator {chr(65 + n)}",
            phone=f"+25576520040{n}",
            licence_number=f"L-{n}",
            next_of_kin_phone=f"+25576530040{n}",
            equipment_uids=[m.uid for m in machines],
        )
    with django_assert_num_queries(2):
        rows = list(selectors.operators_queryset())
        assert all(len(row.equipment_links.all()) == 3 for row in rows)


PAGE = """
query ($searchDto: SearchDataDto!, $filters: OperatorFilterInput) {
  getOperatorPageable(searchDto: $searchDto, filters: $filters) {
    code content { name licenceNumber dateOfBirth nextOfKinName nextOfKinPhone equipments { code } }
  }
}
"""

SAVE = """
mutation ($input: OperatorInput!) {
  createUpdateOperator(input: $input) { code data { uid licenceNumber equipments { code } } }
}
"""


def test_graphql_round_trip_and_equipment_filter(gql, admin, machines):
    created = gql(
        SAVE,
        {
            "input": {
                "name": "Neema Kisanga",
                "phone": "+255765200302",
                "dateOfBirth": "1990-07-25",
                "licenceNumber": "4000123402",
                "nextOfKinName": "Peter Kisanga",
                "nextOfKinPhone": "+255765300302",
                "equipmentUids": [str(machines[1].uid)],
            }
        },
        user=admin,
    )
    assert created["code"] == 9001
    assert created["data"]["equipments"] == [{"code": "OP-2"}]

    search = {"pageableParam": {"pageNumber": 1, "itemsPerPage": 20}}
    hit = gql(PAGE, {"searchDto": search, "filters": {"equipmentUid": str(machines[1].uid)}}, user=admin)
    miss = gql(PAGE, {"searchDto": search, "filters": {"equipmentUid": str(machines[0].uid)}}, user=admin)
    assert [row["licenceNumber"] for row in hit["content"]] == ["4000123402"]
    assert miss["content"] == []


def test_search_matches_licence(gql, admin, register):
    register()
    search = {"pageableParam": {"pageNumber": 1, "itemsPerPage": 20}}
    page = gql(PAGE, {"searchDto": search, "filters": {"search": "0001234"}}, user=admin)
    assert [row["name"] for row in page["content"]] == ["Juma Mwakalinga"]
