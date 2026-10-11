"""The workflow runtime engine — the reusable service host apps call.

Three verbs cover the whole runtime::

    engine.start(workflow_key="leave-approval", entity_uid=leave.uid, entity_type="leave-request")
    engine.available_actions(entity_uid=leave.uid, user=request.user)
    engine.act(entity_uid=leave.uid, action="APPROVE", user=request.user, comment="LGTM")

The engine owns every write to :class:`~apps.workflows.models.WorkflowItem` and
:class:`~apps.workflows.models.WorkflowEvent`. It never touches host-app tables;
after each move it emits the signals in :mod:`apps.workflows.signals` so domain
apps update their own entities (status stamping, notifications, …) without the
engine knowing they exist.

Porting note: :func:`user_role_pks` is the single integration point that binds
the engine to a project's RBAC — it resolves "which roles does this user hold"
through the ``user.user_roles`` related manager. A project with a different
user↔role link adapts that one function.
"""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

from apps.core.exceptions import (
    DuplicateError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from apps.workflows.constants import START_ACTION, TERMINAL_RESULTS
from apps.workflows.enums import WorkflowActionChoices, WorkflowItemStatusChoices, WorkflowStatusChoices
from apps.workflows.models import Workflow, WorkflowEvent, WorkflowItem, WorkflowTransition
from apps.workflows.signals import workflow_advanced, workflow_closed, workflow_started

logger = logging.getLogger(__name__)

IN_PROGRESS = WorkflowItemStatusChoices.IN_PROGRESS.value


def user_role_pks(user) -> set:
    """The pks of the roles a user holds (this project's RBAC link).

    The one place the engine touches the host RBAC schema — adapt here when
    porting to a project whose user↔role relation is shaped differently.
    """
    if user is None or not getattr(user, "is_authenticated", False):
        return set()
    return set(user.user_roles.filter(deleted=False).values_list("role_id", flat=True))


def actors_for_step(step) -> list:
    """The people who may act at ``step`` — every holder of a role wired on any
    of its transitions, deduplicated.

    This is what a host app fans "you have something to decide" out to, so the
    audience always matches the *configured* design rather than a hard-coded
    role list that drifts the moment an admin edits a step in the designer.
    Open (role-less) transitions contribute nobody: "anyone may" is not a
    mailing list. Sits beside :func:`user_role_pks` because it is the other
    place the engine reads the host's user↔role link.
    """
    if step is None:
        return []
    from django.contrib.auth import get_user_model

    role_pks = {
        pk
        for pk in WorkflowTransition.objects.filter(step=step).values_list("roles", flat=True)
        if pk is not None
    }
    if not role_pks:
        return []
    return list(
        get_user_model()
        .objects.filter(
            user_roles__role_id__in=role_pks,
            user_roles__deleted=False,
            is_active=True,
            deleted=False,
        )
        .distinct()
    )


def actors_for_item(item) -> list:
    """Who can move ``item`` right now (empty once it has closed)."""
    return actors_for_step(item.current_step) if getattr(item, "current_step_id", None) else []


def _due_at_for(step):
    return timezone.now() + timedelta(hours=step.sla_hours) if step and step.sla_hours else None


def get_open_item(entity_uid) -> WorkflowItem | None:
    return (
        WorkflowItem.objects.filter(entity_uid=entity_uid, status=IN_PROGRESS)
        .select_related("workflow", "current_step")
        .first()
    )


@transaction.atomic
def start(*, workflow_key: str, entity_uid, entity_type: str = "", user=None) -> WorkflowItem:
    """Enter an entity into the published workflow registered under ``workflow_key``."""
    workflow = Workflow.objects.filter(key=workflow_key, status=WorkflowStatusChoices.PUBLISHED.value).first()
    if workflow is None:
        raise NotFoundError(f"No published workflow found for key '{workflow_key}'")
    if WorkflowItem.objects.filter(entity_uid=entity_uid, status=IN_PROGRESS).exists():
        raise DuplicateError("This entity already has a workflow in progress")

    first_step = workflow.steps.order_by("order").first()
    if first_step is None:  # publish validation makes this unreachable; guard anyway
        raise ValidationError("Workflow has no steps and cannot accept items", code=9007)

    actor = user if getattr(user, "is_authenticated", False) else None
    item = WorkflowItem.objects.create(
        workflow=workflow,
        entity_uid=entity_uid,
        entity_type=entity_type or "",
        current_step=first_step,
        due_at=_due_at_for(first_step),
        created_by=actor,  # explicit — engine calls may come from tasks, not requests
    )
    event = WorkflowEvent.objects.create(
        item=item,
        action=START_ACTION,
        to_step=first_step,
        to_step_name=first_step.name,
        created_by=actor,
    )
    logger.info("[engine.start] %s · %s entered '%s'", workflow.key, entity_uid, first_step.name)
    workflow_started.send(sender=Workflow, item=item, event=event, entity_status=first_step.entity_status)
    return item


def available_actions(*, entity_uid, user=None) -> list[WorkflowTransition]:
    """The transitions the given user may execute on the entity right now.

    With ``user=None`` every transition of the current step is returned (the
    monitoring view); with a user, transitions are filtered to those whose
    roles overlap the user's (open transitions — no roles — always pass).
    """
    item = get_open_item(entity_uid)
    if item is None:
        return []
    transitions = list(
        WorkflowTransition.objects.filter(step=item.current_step)
        .select_related("to_step")
        .prefetch_related("roles")
    )
    if user is None or getattr(user, "is_superuser", False):
        return transitions
    held = user_role_pks(user)
    return [t for t in transitions if not t.roles.exists() or held.intersection(r.pk for r in t.roles.all())]


@transaction.atomic
def act(*, entity_uid, action, user=None, comment: str = "") -> tuple[WorkflowItem, WorkflowEvent]:
    """Execute an action on an entity's open workflow item.

    Locks the item row for the duration of the move, so two approvers clicking
    at the same moment cannot double-advance the flow — the second caller sees
    the new step and gets a clean "not available" error instead.
    """
    action = getattr(action, "value", action)
    if action not in WorkflowActionChoices.values():
        raise ValidationError(f"Unknown workflow action: {action}", code=9002)

    # Lock the bare row: select_related here would LEFT-JOIN the nullable
    # current_step, and Postgres refuses FOR UPDATE on the outer side of a join.
    item = WorkflowItem.objects.select_for_update().filter(entity_uid=entity_uid, status=IN_PROGRESS).first()
    if item is None:
        raise NotFoundError("No workflow in progress for this entity")

    current = item.current_step
    if current is None:
        raise ValidationError("This item has no current step", code=9002)
    transition = (
        WorkflowTransition.objects.filter(step=current, action=action)
        .select_related("to_step")
        .prefetch_related("roles")
        .first()
    )
    if transition is None:
        raise ValidationError(f"'{action}' is not available at step '{current.name}'", code=9002)

    role_name = _authorize(transition, user)
    comment = (comment or "").strip()
    if transition.requires_comment and not comment:
        raise ValidationError(f"A comment is required when performing {action}", code=9005)

    from_step = current
    if transition.to_step is None:  # the workflow ends here
        item.status = TERMINAL_RESULTS[action]
        item.current_step = None
        item.due_at = None
        item.closed_at = timezone.now()
        entity_status = item.status
    else:
        item.current_step = transition.to_step
        item.due_at = _due_at_for(transition.to_step)
        entity_status = transition.to_step.entity_status
    item.save()

    event = WorkflowEvent.objects.create(
        item=item,
        action=action,
        from_step=from_step,
        to_step=transition.to_step,
        from_step_name=from_step.name,
        to_step_name=transition.to_step.name if transition.to_step else "",
        comment=comment,
        role_name=role_name,
        created_by=user if getattr(user, "is_authenticated", False) else None,
    )
    logger.info(
        "[engine.act] %s · %s · %s: '%s' → '%s'",
        item.workflow.key,
        entity_uid,
        action,
        from_step.name,
        transition.to_step.name if transition.to_step else f"END ({item.status})",
    )
    signal = workflow_closed if transition.to_step is None else workflow_advanced
    signal.send(sender=Workflow, item=item, event=event, entity_status=entity_status)
    return item, event


def _authorize(transition: WorkflowTransition, user) -> str:
    """Check the user may fire the transition; return the role name they act under."""
    allowed = {role.pk: role.name for role in transition.roles.all()}
    if not allowed:  # open transition — any authenticated user (e.g. originator SUBMIT)
        return ""
    if getattr(user, "is_superuser", False):
        return next(iter(allowed.values()))
    held = user_role_pks(user)
    for pk, name in allowed.items():
        if pk in held:
            return name
    raise PermissionDeniedError(
        f"Your roles are not allowed to perform {transition.action} at '{transition.step.name}'"
    )
