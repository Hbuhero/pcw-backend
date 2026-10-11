"""Runtime engine tests: start, available actions, act, signals, guards."""

import uuid

import pytest

from apps.core.exceptions import (
    DuplicateError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from apps.rbac.models import Role, UserRole
from apps.users.models import User
from apps.workflows import engine, services
from apps.workflows.enums import WorkflowItemStatusChoices
from apps.workflows.models import WorkflowItem
from apps.workflows.signals import workflow_advanced, workflow_closed, workflow_started

pytestmark = pytest.mark.django_db


@pytest.fixture
def reviewer_role():
    return Role.objects.create(name="Reviewer")


@pytest.fixture
def director_role():
    return Role.objects.create(name="Director")


def _user(email, *roles):
    user = User.objects.create(email=email)
    for role in roles:
        UserRole.objects.create(user=user, role=role)
    return user


@pytest.fixture
def requester():
    return _user("requester@example.com")


@pytest.fixture
def reviewer(reviewer_role):
    return _user("reviewer@example.com", reviewer_role)


@pytest.fixture
def director(director_role):
    return _user("director@example.com", director_role)


@pytest.fixture
def published(reviewer_role, director_role):
    """A published Submission → Review → Director Approval workflow."""
    workflow = services.create_workflow(key="leave-approval", name="Leave approval")
    services.save_workflow_design(
        workflow_uid=workflow.uid,
        steps=[
            {
                "name": "Submission",
                "order": 1,
                "entity_status": "SUBMITTED",
                "transitions": [{"action": "SUBMIT", "to_step": "Review", "roles": []}],
            },
            {
                "name": "Review",
                "order": 2,
                "entity_status": "IN_REVIEW",
                "sla_hours": 48,
                "transitions": [
                    {"action": "APPROVE", "to_step": "Director Approval", "roles": [reviewer_role.uid]},
                    {
                        "action": "RETURN",
                        "to_step": "Submission",
                        "roles": [reviewer_role.uid],
                        "requires_comment": True,
                    },
                    {
                        "action": "REJECT",
                        "to_step": None,
                        "roles": [reviewer_role.uid],
                        "requires_comment": True,
                    },
                ],
            },
            {
                "name": "Director Approval",
                "order": 3,
                "entity_status": "AWAITING_DIRECTOR",
                "transitions": [
                    {"action": "APPROVE", "to_step": None, "roles": [director_role.uid]},
                    {
                        "action": "REJECT",
                        "to_step": None,
                        "roles": [director_role.uid],
                        "requires_comment": True,
                    },
                ],
            },
        ],
    )
    return services.publish_workflow(uid=workflow.uid)


@pytest.fixture
def entity_uid():
    return uuid.uuid4()


def start(published, entity_uid, user=None):
    return engine.start(
        workflow_key="leave-approval", entity_uid=entity_uid, entity_type="leave-request", user=user
    )


# ── start ───────────────────────────────────────────────────────────────────
def test_start_places_item_on_first_step(published, entity_uid, requester):
    item = start(published, entity_uid, requester)
    assert item.current_step.name == "Submission"
    assert item.status == WorkflowItemStatusChoices.IN_PROGRESS.value
    assert item.created_by == requester
    event = item.events.get()
    assert event.action == "SUBMIT"
    assert event.to_step_name == "Submission"


def test_start_sets_due_date_from_step_sla(published, entity_uid, requester, reviewer):
    item = start(published, entity_uid, requester)
    assert item.due_at is None  # Submission has no SLA
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    item.refresh_from_db()
    assert item.due_at is not None  # Review carries a 48h SLA


def test_start_requires_published_workflow(entity_uid, reviewer_role):
    workflow = services.create_workflow(key="draft-flow", name="Draft")
    services.save_workflow_design(
        workflow_uid=workflow.uid,
        steps=[
            {
                "name": "A",
                "order": 1,
                "transitions": [{"action": "APPROVE", "to_step": None, "roles": [reviewer_role.uid]}],
            }
        ],
    )
    with pytest.raises(NotFoundError):
        engine.start(workflow_key="draft-flow", entity_uid=entity_uid)


def test_start_rejects_second_open_item(published, entity_uid, requester):
    start(published, entity_uid, requester)
    with pytest.raises(DuplicateError):
        start(published, entity_uid, requester)


def test_start_emits_signal_with_entity_status(published, entity_uid, requester):
    seen = []
    receiver = lambda sender, **kw: seen.append(kw)  # noqa: E731
    workflow_started.connect(receiver, weak=False)
    try:
        start(published, entity_uid, requester)
    finally:
        workflow_started.disconnect(receiver)
    assert seen and seen[0]["entity_status"] == "SUBMITTED"


# ── available_actions ───────────────────────────────────────────────────────
def test_available_actions_filters_by_role(published, entity_uid, requester, reviewer, director):
    start(published, entity_uid, requester)
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)

    assert {t.action for t in engine.available_actions(entity_uid=entity_uid, user=reviewer)} == {
        "APPROVE",
        "RETURN",
        "REJECT",
    }
    assert engine.available_actions(entity_uid=entity_uid, user=director) == []
    # Monitoring view (no user) sees everything at the step.
    assert len(engine.available_actions(entity_uid=entity_uid)) == 3


def test_open_transition_visible_to_any_user(published, entity_uid, requester, director):
    start(published, entity_uid, requester)
    # SUBMIT has no roles — even the director (wrong role) may fire it.
    assert {t.action for t in engine.available_actions(entity_uid=entity_uid, user=director)} == {"SUBMIT"}


def test_available_actions_empty_without_open_item(entity_uid, reviewer):
    assert engine.available_actions(entity_uid=entity_uid, user=reviewer) == []


# ── act: movement ───────────────────────────────────────────────────────────
def test_full_happy_path_to_approval(published, entity_uid, requester, reviewer, director):
    start(published, entity_uid, requester)
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    engine.act(entity_uid=entity_uid, action="APPROVE", user=reviewer)
    item, event = engine.act(entity_uid=entity_uid, action="APPROVE", user=director)

    assert item.status == WorkflowItemStatusChoices.APPROVED.value
    assert item.current_step is None
    assert item.closed_at is not None
    assert item.due_at is None
    assert event.to_step_name == ""

    story = [e.action for e in item.events.all()]
    assert story == ["SUBMIT", "SUBMIT", "APPROVE", "APPROVE"]


def test_reject_closes_as_rejected(published, entity_uid, requester, reviewer):
    start(published, entity_uid, requester)
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    item, _ = engine.act(entity_uid=entity_uid, action="REJECT", user=reviewer, comment="Not viable")
    assert item.status == WorkflowItemStatusChoices.REJECTED.value


def test_return_loops_back(published, entity_uid, requester, reviewer):
    start(published, entity_uid, requester)
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    item, event = engine.act(entity_uid=entity_uid, action="RETURN", user=reviewer, comment="Fix the budget")
    assert item.current_step.name == "Submission"
    assert event.role_name == "Reviewer"  # acted-under role snapshotted for the audit

    # The originator can resubmit and the loop continues.
    item, _ = engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    assert item.current_step.name == "Review"


def test_entity_can_restart_after_rejection(published, entity_uid, requester, reviewer):
    start(published, entity_uid, requester)
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    engine.act(entity_uid=entity_uid, action="REJECT", user=reviewer, comment="No")

    fresh = start(published, entity_uid, requester)  # a new run for the same entity
    assert fresh.status == WorkflowItemStatusChoices.IN_PROGRESS.value
    assert WorkflowItem.objects.filter(entity_uid=entity_uid).count() == 2


# ── act: guards ─────────────────────────────────────────────────────────────
def test_act_rejects_action_not_at_current_step(published, entity_uid, requester):
    start(published, entity_uid, requester)
    with pytest.raises(ValidationError, match="not available"):
        engine.act(entity_uid=entity_uid, action="APPROVE", user=requester)


def test_act_rejects_unknown_action(published, entity_uid, requester):
    start(published, entity_uid, requester)
    with pytest.raises(ValidationError, match="Unknown workflow action"):
        engine.act(entity_uid=entity_uid, action="NONSENSE", user=requester)


def test_act_without_open_item_raises(entity_uid, reviewer):
    with pytest.raises(NotFoundError):
        engine.act(entity_uid=entity_uid, action="APPROVE", user=reviewer)


def test_act_denies_user_without_the_role(published, entity_uid, requester, director):
    start(published, entity_uid, requester)
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    with pytest.raises(PermissionDeniedError):
        engine.act(entity_uid=entity_uid, action="APPROVE", user=director)


def test_superuser_bypasses_role_check(published, entity_uid, requester):
    admin = User.objects.create(email="admin@example.com", is_superuser=True)
    start(published, entity_uid, requester)
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    item, _ = engine.act(entity_uid=entity_uid, action="APPROVE", user=admin)
    assert item.current_step.name == "Director Approval"


def test_required_comment_is_enforced(published, entity_uid, requester, reviewer):
    start(published, entity_uid, requester)
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    with pytest.raises(ValidationError, match="comment is required"):
        engine.act(entity_uid=entity_uid, action="REJECT", user=reviewer, comment="   ")


def test_act_on_closed_item_raises(published, entity_uid, requester, reviewer):
    start(published, entity_uid, requester)
    engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
    engine.act(entity_uid=entity_uid, action="REJECT", user=reviewer, comment="No")
    with pytest.raises(NotFoundError):
        engine.act(entity_uid=entity_uid, action="APPROVE", user=reviewer)


# ── signals ─────────────────────────────────────────────────────────────────
def test_signals_carry_entity_status(published, entity_uid, requester, reviewer):
    advanced, closed = [], []
    on_advance = lambda sender, **kw: advanced.append(kw)  # noqa: E731
    on_close = lambda sender, **kw: closed.append(kw)  # noqa: E731
    workflow_advanced.connect(on_advance, weak=False)
    workflow_closed.connect(on_close, weak=False)
    try:
        start(published, entity_uid, requester)
        engine.act(entity_uid=entity_uid, action="SUBMIT", user=requester)
        engine.act(entity_uid=entity_uid, action="REJECT", user=reviewer, comment="No")
    finally:
        workflow_advanced.disconnect(on_advance)
        workflow_closed.disconnect(on_close)

    assert advanced[0]["entity_status"] == "IN_REVIEW"
    assert closed[0]["entity_status"] == WorkflowItemStatusChoices.REJECTED.value
    assert closed[0]["event"].comment == "No"
