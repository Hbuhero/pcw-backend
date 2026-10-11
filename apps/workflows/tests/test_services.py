"""Configuration-side tests: workflow CRUD, design saves, linting, import/export."""

import uuid

import pytest

from apps.core.exceptions import DuplicateError, NotFoundError, ValidationError
from apps.rbac.models import Role
from apps.workflows import selectors, services
from apps.workflows.enums import WorkflowStatusChoices
from apps.workflows.models import WorkflowStep, WorkflowTransition

pytestmark = pytest.mark.django_db


@pytest.fixture
def reviewer():
    return Role.objects.create(name="Reviewer")


@pytest.fixture
def director():
    return Role.objects.create(name="Director")


@pytest.fixture
def workflow():
    return services.create_workflow(key="leave-approval", name="Leave approval")


def design(reviewer, director):
    """A small, valid three-step design used across tests."""
    return [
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
                {"action": "APPROVE", "to_step": "Director Approval", "roles": [reviewer.uid]},
                {
                    "action": "RETURN",
                    "to_step": "Submission",
                    "roles": [reviewer.uid],
                    "requires_comment": True,
                },
                {"action": "REJECT", "to_step": None, "roles": [reviewer.uid], "requires_comment": True},
            ],
        },
        {
            "name": "Director Approval",
            "order": 3,
            "entity_status": "AWAITING_DIRECTOR",
            "transitions": [
                {"action": "APPROVE", "to_step": None, "roles": ["Director"]},  # by name
                {"action": "REJECT", "to_step": None, "roles": [director.uid], "requires_comment": True},
            ],
        },
    ]


# ── Workflow CRUD ───────────────────────────────────────────────────────────
def test_create_workflow_defaults_to_draft(workflow):
    assert workflow.status == WorkflowStatusChoices.DRAFT.value
    assert workflow.key == "leave-approval"


def test_create_workflow_rejects_duplicate_key(workflow):
    with pytest.raises(DuplicateError):
        services.create_workflow(key="leave-approval", name="Another")


def test_create_workflow_requires_key_and_name():
    with pytest.raises(ValidationError):
        services.create_workflow(key="", name="X")
    with pytest.raises(ValidationError):
        services.create_workflow(key="x", name="  ")


def test_update_workflow_key_only_while_draft(workflow, reviewer, director):
    services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))
    services.publish_workflow(uid=workflow.uid)
    with pytest.raises(ValidationError):
        services.update_workflow(uid=workflow.uid, key="renamed")

    services.revert_workflow_to_draft(uid=workflow.uid)
    updated = services.update_workflow(uid=workflow.uid, key="renamed")
    assert updated.key == "renamed"


# ── Lifecycle ───────────────────────────────────────────────────────────────
def test_revert_to_draft_restores_archived_workflow(workflow):
    services.archive_workflow(uid=workflow.uid)
    restored = services.revert_workflow_to_draft(uid=workflow.uid)
    assert restored.status == WorkflowStatusChoices.DRAFT.value


def test_revert_to_draft_rejects_workflow_already_in_draft(workflow):
    with pytest.raises(ValidationError):
        services.revert_workflow_to_draft(uid=workflow.uid)


# ── Design save ─────────────────────────────────────────────────────────────
def test_save_design_builds_steps_and_transitions(workflow, reviewer, director):
    saved = services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))

    steps = list(saved.steps.all())
    assert [s.name for s in steps] == ["Submission", "Review", "Director Approval"]

    review = next(s for s in steps if s.name == "Review")
    assert review.sla_hours == 48
    actions = {t.action: t for t in review.transitions.all()}
    assert set(actions) == {"APPROVE", "RETURN", "REJECT"}
    assert actions["APPROVE"].to_step.name == "Director Approval"
    assert actions["RETURN"].to_step.name == "Submission"
    assert actions["REJECT"].to_step is None
    assert actions["REJECT"].requires_comment is True
    assert [r.name for r in actions["APPROVE"].roles.all()] == ["Reviewer"]


def test_save_design_resolves_roles_by_name(workflow, reviewer, director):
    saved = services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))
    approval = saved.steps.get(name="Director Approval")
    approve = approval.transitions.get(action="APPROVE")
    assert [r.name for r in approve.roles.all()] == ["Director"]


def test_save_design_matches_steps_by_name_keeping_identity(workflow, reviewer, director):
    services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))
    original_uid = workflow.steps.get(name="Review").uid

    updated = design(reviewer, director)
    updated[1]["entity_status"] = "UNDER_REVIEW"
    services.save_workflow_design(workflow_uid=workflow.uid, steps=updated)

    review = workflow.steps.get(name="Review")
    assert review.uid == original_uid  # same row, updated in place
    assert review.entity_status == "UNDER_REVIEW"


def test_save_design_removes_missing_steps(workflow, reviewer, director):
    services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))

    two_steps = [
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
            "transitions": [{"action": "APPROVE", "to_step": None, "roles": [reviewer.uid]}],
        },
    ]
    services.save_workflow_design(workflow_uid=workflow.uid, steps=two_steps)

    assert workflow.steps.count() == 2
    assert WorkflowStep.all_objects.get(workflow=workflow, name="Director Approval").deleted is True


def test_save_design_supports_order_swaps(workflow, reviewer, director):
    services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))
    swapped = design(reviewer, director)
    swapped[1]["order"], swapped[2]["order"] = 3, 2
    services.save_workflow_design(workflow_uid=workflow.uid, steps=swapped)
    assert workflow.steps.get(name="Review").order == 3
    assert workflow.steps.get(name="Director Approval").order == 2


def test_save_design_rejects_duplicate_names_and_orders(workflow):
    dup_name = [
        {"name": "A", "order": 1, "transitions": [{"action": "APPROVE", "to_step": None}]},
        {"name": "A", "order": 2, "transitions": []},
    ]
    with pytest.raises(ValidationError):
        services.save_workflow_design(workflow_uid=workflow.uid, steps=dup_name)

    dup_order = [
        {"name": "A", "order": 1, "transitions": [{"action": "APPROVE", "to_step": None}]},
        {"name": "B", "order": 1, "transitions": []},
    ]
    with pytest.raises(ValidationError):
        services.save_workflow_design(workflow_uid=workflow.uid, steps=dup_order)


def test_save_design_rejects_unknown_target_step(workflow):
    steps = [{"name": "A", "order": 1, "transitions": [{"action": "APPROVE", "to_step": "Nowhere"}]}]
    with pytest.raises(ValidationError):
        services.save_workflow_design(workflow_uid=workflow.uid, steps=steps)


def test_save_design_rejects_non_terminal_verb_as_ending(workflow):
    # FORWARD has no terminal result, so it must carry a target step.
    steps = [{"name": "A", "order": 1, "transitions": [{"action": "FORWARD", "to_step": None}]}]
    with pytest.raises(ValidationError):
        services.save_workflow_design(workflow_uid=workflow.uid, steps=steps)


def test_save_design_rejects_duplicate_action_on_step(workflow):
    steps = [
        {
            "name": "A",
            "order": 1,
            "transitions": [
                {"action": "APPROVE", "to_step": None},
                {"action": "APPROVE", "to_step": None},
            ],
        }
    ]
    with pytest.raises(ValidationError):
        services.save_workflow_design(workflow_uid=workflow.uid, steps=steps)


def test_save_design_unknown_role_raises(workflow):
    steps = [
        {
            "name": "A",
            "order": 1,
            "transitions": [{"action": "APPROVE", "to_step": None, "roles": [uuid.uuid4()]}],
        }
    ]
    with pytest.raises(NotFoundError):
        services.save_workflow_design(workflow_uid=workflow.uid, steps=steps)


# ── Linting + lifecycle ─────────────────────────────────────────────────────
def test_publish_valid_design(workflow, reviewer, director):
    services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))
    published = services.publish_workflow(uid=workflow.uid)
    assert published.status == WorkflowStatusChoices.PUBLISHED.value


def test_publish_rejects_empty_design(workflow):
    with pytest.raises(ValidationError, match="no steps"):
        services.publish_workflow(uid=workflow.uid)


def test_lint_flags_unreachable_step_and_dead_end(workflow, reviewer):
    steps = [
        {
            "name": "Start",
            "order": 1,
            "transitions": [{"action": "APPROVE", "to_step": None, "roles": [reviewer.uid]}],
        },
        {"name": "Orphan", "order": 2, "transitions": []},  # unreachable AND a dead end
    ]
    services.save_workflow_design(workflow_uid=workflow.uid, steps=steps)
    problems = services.validate_workflow_design(selectors.get_workflow(workflow.uid))
    assert any("never be reached" in p for p in problems)
    assert any("dead end" in p for p in problems)
    with pytest.raises(ValidationError):
        services.publish_workflow(uid=workflow.uid)


def test_lint_flags_design_that_cannot_finish(workflow):
    steps = [
        {"name": "A", "order": 1, "transitions": [{"action": "FORWARD", "to_step": "B"}]},
        {"name": "B", "order": 2, "transitions": [{"action": "RETURN", "to_step": "A"}]},
    ]
    services.save_workflow_design(workflow_uid=workflow.uid, steps=steps)
    problems = services.validate_workflow_design(selectors.get_workflow(workflow.uid))
    assert any("ends the workflow" in p for p in problems)


# ── Delete ──────────────────────────────────────────────────────────────────
def test_delete_workflow_cascades_soft_delete(workflow, reviewer, director):
    services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))
    services.delete_workflow(uid=workflow.uid)

    assert WorkflowStep.objects.filter(workflow=workflow).count() == 0  # hidden
    assert WorkflowStep.all_objects.filter(workflow=workflow, deleted=True).count() == 3
    assert WorkflowTransition.objects.filter(step__workflow=workflow).count() == 0


# ── Import / export ─────────────────────────────────────────────────────────
def test_export_import_roundtrip(workflow, reviewer, director):
    services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))
    spec = services.export_workflow(workflow)

    assert spec["key"] == "leave-approval"
    assert [s["name"] for s in spec["steps"]] == ["Submission", "Review", "Director Approval"]
    # Roles export by name so specs move between environments.
    review = next(s for s in spec["steps"] if s["name"] == "Review")
    approve = next(t for t in review["transitions"] if t["action"] == "APPROVE")
    assert approve["roles"] == ["Reviewer"]

    # Re-importing the export is a no-op update (idempotent by key).
    imported = services.import_workflow(spec)
    assert imported.pk == workflow.pk
    assert imported.steps.count() == 3

    # Importing under a new key clones the design.
    spec["key"] = "leave-approval-v2"
    clone = services.import_workflow(spec)
    assert clone.pk != workflow.pk
    assert clone.steps.count() == 3


def test_import_stamps_and_roundtrips_is_system(workflow, reviewer, director):
    """Module seeds mark their processes; export carries the flag back out."""
    services.save_workflow_design(workflow_uid=workflow.uid, steps=design(reviewer, director))
    spec = services.export_workflow(workflow)
    assert spec["is_system"] is False

    stamped = services.import_workflow({**spec, "is_system": True})
    stamped.refresh_from_db()
    assert stamped.pk == workflow.pk
    assert stamped.is_system is True
    assert services.export_workflow(stamped)["is_system"] is True

    # A spec without the key leaves the stored flag untouched.
    spec.pop("is_system")
    untouched = services.import_workflow(spec)
    untouched.refresh_from_db()
    assert untouched.is_system is True
