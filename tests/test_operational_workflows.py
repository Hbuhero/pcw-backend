"""Regression scenarios for obligations, physical performers and independent downtime."""

from datetime import datetime, time, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest
from django.utils import timezone

from apps.breakdowns import services as breakdown_services
from apps.breakdowns.models import BreakdownIncident
from apps.business_settings.models import Currency, WorkCategory
from apps.core.exceptions import PermissionDeniedError, ValidationError
from apps.customers.models import Customer
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.equipments.selectors import get_availability
from apps.maintenance import services as maintenance_services
from apps.operators.models import Operator
from apps.rentals import services as rental_services
from apps.workdays import selectors, services
from apps.workdays.models import PlannedWorkDay, WorkEntry

pytestmark = pytest.mark.django_db


@pytest.fixture
def operation_setup(admin):
    today = timezone.localdate()
    currency, _ = Currency.objects.get_or_create(
        code="USD", defaults={"name": "US Dollar", "decimal_places": 2}
    )
    category = WorkCategory.objects.create(name="Full day")
    customer = Customer.objects.create(name="Operations Customer", phone="+255755123456")
    original = Equipment.objects.create(
        code="OPS-A", name="Original machine", daily_rate=Decimal("200"), currency="USD"
    )
    substitute = Equipment.objects.create(
        code="OPS-B", name="Substitute machine", daily_rate=Decimal("900"), currency="USD"
    )
    operator = Operator.objects.create(name="First Operator", phone="+255755111111")
    rental = rental_services.create_rental(
        actor=admin,
        customer_uid=customer.uid,
        site_name="Construction site",
        start_date=today - timedelta(days=4),
        planned_end_date=today + timedelta(days=1),
        operator_payment_mode="THROUGH_COMPANY",
        items=[{"equipment_uid": original.uid}],
    )
    item = rental.items.get()
    return SimpleNamespace(
        today=today,
        currency=currency,
        category=category,
        original=original,
        substitute=substitute,
        operator=operator,
        rental=rental,
        item=item,
        assignment=item.equipment_assignments.get(),
    )


def _record(
    actor,
    setup,
    *,
    mode="NORMAL",
    minutes=180,
    extension=0,
    work_date=None,
    assignment=None,
    breakdown_uid=None,
    complete=False,
):
    work_date = work_date or setup.today - timedelta(days=2)
    return services.create_work_entry(
        actor=actor,
        item_uid=setup.item.uid,
        assignment_uid=(assignment or setup.assignment).uid,
        operator_uid=setup.operator.uid,
        work_date=work_date,
        mode=mode,
        actual_base_minutes=minutes,
        actual_extension_minutes=extension,
        category_uid=setup.category.uid,
        breakdown_uid=breakdown_uid,
        occurred_at=timezone.make_aware(datetime.combine(work_date, time(10)))
        if mode == "BREAKDOWN"
        else None,
        notes="Hydraulic failure" if mode == "BREAKDOWN" else "Measured contribution",
        complete_plan=complete,
    )


def test_multiple_contributions_keep_selected_category_and_explicit_completion(admin, operation_setup):
    setup = operation_setup
    first = _record(admin, setup, minutes=180)
    second = _record(admin, setup, minutes=300, complete=True)

    first.planned_work_day.refresh_from_db()
    assert first.planned_work_day_id == second.planned_work_day_id
    assert first.planned_work_day.category_id == setup.category.pk
    assert first.planned_work_day.completed_at is not None
    assert PlannedWorkDay.objects.count() == 1

    with pytest.raises(ValidationError, match="Reopen"):
        _record(admin, setup, minutes=15)

    services.set_plan_completion(
        actor=admin, uid=first.planned_work_day.uid, completed=False, reason="Another operator contributed"
    )
    third = _record(admin, setup, minutes=15)
    assert third.planned_work_day_id == first.planned_work_day_id


def test_zero_hour_breakdown_reports_the_day_without_completing_it(admin, operation_setup):
    setup = operation_setup
    entry = _record(admin, setup, mode="BREAKDOWN", minutes=0)
    incident = BreakdownIncident.objects.get(source_work_entry=entry)

    assert entry.planned_work_day.completed_at is None
    assert incident.expected_category_id == setup.category.pk
    assert incident.unavailability.equipment_id == setup.original.pk
    summary = selectors.daily_summary(actor=admin, work_date=entry.work_date)
    assert summary["missing"] == 0
    assert summary["base_minutes"] == 0
    assert summary["working_equipment"] == 0


def test_failure_to_create_incident_rolls_back_entry_plan_and_block(admin, operation_setup, monkeypatch):
    def fail_incident(**values):
        raise RuntimeError("Storage unavailable")

    monkeypatch.setattr(BreakdownIncident.objects, "create", fail_incident)
    with pytest.raises(RuntimeError, match="Storage unavailable"):
        _record(admin, operation_setup, mode="BREAKDOWN", minutes=0)

    assert not WorkEntry.objects.exists()
    assert not PlannedWorkDay.objects.exists()
    assert not EquipmentUnavailability.objects.exists()


def test_repair_and_readiness_are_separate_and_other_blocks_survive(admin, operation_setup):
    setup = operation_setup
    entry = _record(admin, setup, mode="BREAKDOWN")
    incident = BreakdownIncident.objects.get(source_work_entry=entry)
    other_block = EquipmentUnavailability.objects.create(
        equipment=setup.original,
        started_at=timezone.now() - timedelta(hours=3),
        reason="Independent inspection",
    )
    breakdown_services.record_repair_update(
        actor=admin,
        breakdown_uid=incident.uid,
        performed_at=timezone.now() - timedelta(hours=1),
        description="Replaced damaged line",
        resulting_status="REPAIRED",
        currency_code="USD",
    )
    incident.refresh_from_db()
    assert incident.ready_for_work_at is None
    assert incident.unavailability.ended_at is None

    breakdown_services.mark_equipment_ready(
        actor=admin,
        breakdown_uid=incident.uid,
        ready_at=timezone.now(),
        reason="Workshop checks passed",
    )
    incident.refresh_from_db()
    other_block.refresh_from_db()
    assert incident.unavailability.ended_at is not None
    assert other_block.ended_at is None
    assert not get_availability(setup.original.uid, timezone.now()).operationally_ready
    entry.planned_work_day.refresh_from_db()
    assert entry.planned_work_day.completed_at is None


def test_substitute_work_fulfils_original_plan_without_changing_agreed_price(admin, operation_setup):
    setup = operation_setup
    first = _record(admin, setup, mode="BREAKDOWN", minutes=180)
    incident = BreakdownIncident.objects.get(source_work_entry=first)
    handover = timezone.make_aware(datetime.combine(setup.today - timedelta(days=1), time.min))
    substitute = rental_services.replace_rental_equipment(
        actor=admin,
        item_uid=setup.item.uid,
        current_assignment_uid=setup.assignment.uid,
        breakdown_uid=incident.uid,
        replacement_equipment_uid=setup.substitute.uid,
        effective_at=handover,
        reason="Continue customer work during repair",
    )
    resumed = _record(
        admin,
        setup,
        mode="RESUME",
        minutes=300,
        extension=120,
        work_date=setup.today,
        assignment=substitute,
        breakdown_uid=incident.uid,
        complete=True,
    )
    setup.item.refresh_from_db()
    assert resumed.planned_work_day_id == first.planned_work_day_id
    assert (
        sum(entry.actual_base_minutes + entry.actual_extension_minutes for entry in WorkEntry.objects.all())
        == 600
    )
    assert setup.item.agreed_daily_rate == Decimal("200")
    assert incident.unavailability.ended_at is None
    setup.assignment.refresh_from_db()
    assert setup.assignment.equipment_released_at is None


def test_void_retains_evidence_and_restores_missing_log(admin, operation_setup):
    entry = _record(admin, operation_setup)
    services.void_work_entry(actor=admin, uid=entry.uid, reason="Entered against wrong work record")

    assert WorkEntry.objects.filter(uid=entry.uid).exists()
    assert selectors.daily_summary(actor=admin, work_date=entry.work_date)["missing"] == 1
    assert selectors.daily_summary(actor=admin, work_date=entry.work_date)["base_minutes"] == 0


def test_work_continues_after_the_planned_end(admin, operation_setup):
    """The planned end is a note: work is still expected and can be logged after it."""
    setup = operation_setup
    rental_services.extend_rental(
        actor=admin,
        uid=setup.rental.uid,
        planned_end_date=setup.today - timedelta(days=1),
        reason="Agreed end",
    )
    assert selectors.expected_items_queryset(actor=admin, work_date=setup.today).count() == 1
    _record(admin, setup, work_date=setup.today)

    rental_services.extend_rental(
        actor=admin, uid=setup.rental.uid, planned_end_date=None, reason="Open again"
    )
    setup.rental.refresh_from_db()
    assert setup.rental.planned_end_date is None


def test_fixed_rentals_are_rejected(admin, operation_setup):
    with pytest.raises(ValidationError, match="open-ended"):
        rental_services.create_rental(
            actor=admin,
            customer_uid=operation_setup.rental.customer.uid,
            site_name="Another site",
            period_type="FIXED",
            start_date=operation_setup.today,
            operator_payment_mode="THROUGH_COMPANY",
            items=[{"equipment_uid": operation_setup.substitute.uid}],
        )


def test_maintenance_closes_only_its_own_block(admin, operation_setup):
    setup = operation_setup
    task = maintenance_services.save_maintenance_task(
        actor=admin,
        uid=None,
        equipment_uid=setup.substitute.uid,
        task_type="SERVICE",
        title="Routine hydraulic inspection",
        due_date=setup.today,
        currency_code="USD",
    )
    assert task.unavailability_id is None
    start = timezone.now()
    maintenance_services.transition_maintenance(actor=admin, uid=task.uid, action="START", performed_at=start)
    other = EquipmentUnavailability.objects.create(
        equipment=setup.substitute, started_at=start, reason="Separate issue"
    )
    maintenance_services.transition_maintenance(
        actor=admin,
        uid=task.uid,
        action="COMPLETE",
        performed_at=timezone.now(),
        performed_work="Inspection completed",
    )
    task.refresh_from_db()
    other.refresh_from_db()
    assert task.status == "COMPLETED"
    assert task.unavailability.ended_at is not None
    assert other.ended_at is None
    assert not get_availability(setup.substitute.uid, timezone.now()).operationally_ready


def test_services_enforce_permissions_and_completion_remains_blocked(user, admin, operation_setup):
    with pytest.raises(PermissionDeniedError):
        _record(user, operation_setup)
    with pytest.raises(ValidationError, match="billing"):
        rental_services.complete_rental(
            actor=admin, uid=operation_setup.rental.uid, completed_on=operation_setup.today
        )


def test_graphql_page_and_single_record_contract(admin, operation_setup, gql):
    entry = _record(admin, operation_setup)
    page = gql(
        """query($searchDto:SearchDataDto!){getWorkEntryPageable(searchDto:$searchDto){status content{uid plannedWorkDayUid categoryName} page{totalElements}}}""",
        {
            "searchDto": {
                "pageableParam": {
                    "pageNumber": 1,
                    "itemsPerPage": 1,
                    "sortBy": "workDate",
                    "sortDirection": "DESC",
                }
            }
        },
        user=admin,
    )
    assert page["status"] is True
    assert page["page"]["totalElements"] == 1
    detail = gql(
        "query($uid:UUID!){getWorkEntry(uid:$uid){status data{uid plannedWorkDayUid}}}",
        {"uid": str(entry.uid)},
        user=admin,
    )
    assert detail["data"]["uid"] == str(entry.uid)
