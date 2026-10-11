"""Write-side business logic (services) for workflow configuration.

Services own all configuration mutations, validate input, enforce the design
invariants, and raise :class:`~apps.core.exceptions.ApplicationError` subclasses
on failure. The GraphQL mutations stay thin; the same functions power the
import/export management commands.

The design surface is deliberately tiny:

* :func:`create_workflow` / :func:`update_workflow` / :func:`delete_workflow`
* :func:`save_workflow_design` — the whole step/transition graph is saved
  **atomically from one spec** (steps referenced by name), replacing the old
  step-by-step + connect-the-nodes editing dance.
* :func:`publish_workflow` / :func:`revert_workflow_to_draft` /
  :func:`archive_workflow` — the lifecycle, with :func:`validate_workflow_design`
  linting the graph (reachability, dead ends, terminal verbs) before anything
  goes live.
* :func:`import_workflow` / :func:`export_workflow` — the same spec as a plain
  dict (roles by name), so designs move between environments and projects.
* :func:`create_workflow_from_template` — a new DRAFT copied from a shipped
  design in the catalogue (the portal's "Start from a template").

Runtime writes (starting items, executing actions) live in
:mod:`apps.workflows.engine`, not here.
"""

import copy
import logging
import uuid

from django.db import transaction
from django.utils import timezone

from apps.core.enums import to_values
from apps.core.exceptions import DuplicateError, NotFoundError, ValidationError
from apps.rbac.models import Role
from apps.workflows import catalogue, selectors
from apps.workflows.constants import TERMINAL_RESULTS
from apps.workflows.enums import WorkflowActionChoices, WorkflowItemStatusChoices, WorkflowStatusChoices
from apps.workflows.models import Workflow, WorkflowStep, WorkflowTransition

logger = logging.getLogger(__name__)


# ════════════════════════════════════════════════════════════════════════════
# Workflow lifecycle
# ════════════════════════════════════════════════════════════════════════════
def create_workflow(*, key: str, name: str, description: str = "") -> Workflow:
    key = (key or "").strip().lower()
    name = (name or "").strip()
    if not key:
        raise ValidationError("key is required", code=9005)
    if not name:
        raise ValidationError("name is required", code=9005)
    if Workflow.objects.filter(key=key).exists():
        raise DuplicateError(f"A workflow with key '{key}' already exists")
    return Workflow.objects.create(key=key, name=name, description=description or "")


def update_workflow(*, uid, key=None, name=None, description=None) -> Workflow:
    workflow = selectors.get_workflow(uid)

    if key is not None:
        key = key.strip().lower()
        if workflow.status != WorkflowStatusChoices.DRAFT.value and key != workflow.key:
            raise ValidationError("The key can only be changed while the workflow is a draft", code=9007)
        if Workflow.objects.filter(key=key).exclude(pk=workflow.pk).exists():
            raise DuplicateError(f"A workflow with key '{key}' already exists")
        workflow.key = key
    if name is not None:
        name = name.strip()
        if not name:
            raise ValidationError("name cannot be empty", code=9005)
        workflow.name = name
    if description is not None:
        workflow.description = description

    workflow.save()
    return workflow


def delete_workflow(*, uid) -> Workflow:
    workflow = selectors.get_workflow(uid)
    if workflow.items.filter(status=WorkflowItemStatusChoices.IN_PROGRESS.value, active=True).exists():
        raise ValidationError("Workflow has items in progress and cannot be deleted", code=9007)

    # Cascade the soft delete over the owned design.
    now = timezone.now()
    WorkflowTransition.objects.filter(step__workflow=workflow).update(
        deleted=True, deleted_at=now, active=False
    )
    workflow.steps.update(deleted=True, deleted_at=now, active=False)
    workflow.delete()
    return workflow


def publish_workflow(*, uid) -> Workflow:
    """Validate the design and make the workflow live for new items."""
    workflow = selectors.get_workflow(uid)
    problems = validate_workflow_design(workflow)
    if problems:
        raise ValidationError("Design is not publishable: " + " | ".join(problems), code=9002)
    workflow.status = WorkflowStatusChoices.PUBLISHED.value
    workflow.save(update_fields=["status", "updated_at", "updated_by"])
    logger.info("[publish_workflow] '%s' published", workflow.key)
    return workflow


def revert_workflow_to_draft(*, uid) -> Workflow:
    """Take a workflow off-line for redesign. Items already running are unaffected.

    Both PUBLISHED and ARCHIVED workflows may return to DRAFT — archiving
    retires a workflow from use, it does not seal it forever.
    """
    workflow = selectors.get_workflow(uid)
    if workflow.status == WorkflowStatusChoices.DRAFT.value:
        raise ValidationError("The workflow is already a draft", code=9007)
    was_archived = workflow.status == WorkflowStatusChoices.ARCHIVED.value
    workflow.status = WorkflowStatusChoices.DRAFT.value
    workflow.save(update_fields=["status", "updated_at", "updated_by"])
    if was_archived:
        logger.info("[revert_workflow_to_draft] '%s' restored from archive", workflow.key)
    return workflow


def archive_workflow(*, uid) -> Workflow:
    workflow = selectors.get_workflow(uid)
    workflow.status = WorkflowStatusChoices.ARCHIVED.value
    workflow.save(update_fields=["status", "updated_at", "updated_by"])
    logger.info("[archive_workflow] '%s' archived", workflow.key)
    return workflow


# ════════════════════════════════════════════════════════════════════════════
# Design save — the whole graph in one atomic call
# ════════════════════════════════════════════════════════════════════════════
@transaction.atomic
def save_workflow_design(*, workflow_uid, steps: list[dict]) -> Workflow:
    """Replace a workflow's steps and transitions from one spec, atomically.

    ``steps`` is a list of dicts (the GraphQL input and the JSON import both
    normalise to this shape)::

        {"name": "Review", "order": 2, "entity_status": "IN_REVIEW", "sla_hours": 48,
         "transitions": [
             {"action": "APPROVE", "to_step": "Director Approval", "roles": [uid-or-name, …]},
             {"action": "REJECT", "to_step": None, "requires_comment": True, "roles": […]},
         ]}

    Steps are matched **by name**: matched steps are updated in place (keeping
    their uid, so running items and history stay attached), new names are
    created, and steps missing from the spec are soft-deleted — unless an item
    currently sits on one, which fails the whole save. Transitions are wiped
    and rebuilt; nothing references them, so that is safe and keeps the logic
    obvious. Targets are resolved by step name after all steps exist, which
    removes the create-then-connect two-phase dance entirely.
    """
    workflow = selectors.get_workflow(workflow_uid)
    spec = _normalize_design(steps)

    existing = {step.name: step for step in workflow.steps.all()}
    kept: dict[str, WorkflowStep] = {}

    # Orders are unique per workflow; park matched steps on temporary orders so
    # in-place swaps (e.g. exchanging steps 2 and 3) never collide mid-save.
    for offset, step in enumerate(existing.values()):
        step.order = 1_000_000 + offset
        step.save(update_fields=["order", "updated_at", "updated_by"])

    for entry in spec:
        step = existing.get(entry["name"]) or WorkflowStep(workflow=workflow, name=entry["name"])
        step.order = entry["order"]
        step.entity_status = entry["entity_status"]
        step.sla_hours = entry["sla_hours"]
        step.save()
        kept[step.name] = step

    removed = [step for name, step in existing.items() if name not in kept]
    for step in removed:
        if step.current_items.filter(status=WorkflowItemStatusChoices.IN_PROGRESS.value).exists():
            raise ValidationError(
                f"Step '{step.name}' has items sitting on it and cannot be removed", code=9007
            )
    now = timezone.now()
    WorkflowTransition.all_objects.filter(step__workflow=workflow).delete()  # rebuilt below
    for step in removed:
        step.deleted = True
        step.deleted_at = now
        step.active = False
        step.save()

    for entry in spec:
        step = kept[entry["name"]]
        for tr in entry["transitions"]:
            to_step = kept[tr["to_step"]] if tr["to_step"] is not None else None
            transition = WorkflowTransition.objects.create(
                step=step,
                action=tr["action"],
                to_step=to_step,
                requires_comment=tr["requires_comment"],
            )
            transition.roles.set(_resolve_roles(tr["roles"]))

    logger.info("[save_workflow_design] '%s': %d steps saved", workflow.key, len(spec))
    return selectors.workflow_detail(workflow.uid)


def _normalize_design(steps) -> list[dict]:
    """Validate the raw spec and normalise it to plain dicts.

    All *shape* errors (duplicate names/orders, unknown targets, verbs that
    cannot end a workflow, missing fields) are raised here so both the GraphQL
    mutation and the JSON import fail with the same precise messages.
    """
    if not steps:
        raise ValidationError("A design needs at least one step", code=9005)

    spec: list[dict] = []
    names: set[str] = set()
    orders: set[int] = set()
    for raw in steps:
        get = raw.get if isinstance(raw, dict) else lambda k, _r=raw: getattr(_r, k, None)
        name = (get("name") or "").strip()
        order = get("order")
        if not name:
            raise ValidationError("Every step needs a name", code=9005)
        if order is None or int(order) < 1:
            raise ValidationError(f"Step '{name}' needs a positive order", code=9002)
        if name in names:
            raise ValidationError(f"Duplicate step name: '{name}'", code=9006)
        if int(order) in orders:
            raise ValidationError(f"Duplicate step order: {order}", code=9006)
        names.add(name)
        orders.add(int(order))

        transitions: list[dict] = []
        for tr in get("transitions") or []:
            tget = tr.get if isinstance(tr, dict) else lambda k, _t=tr: getattr(_t, k, None)
            action = to_values(tget("action"))
            if action not in WorkflowActionChoices.values():
                raise ValidationError(f"Step '{name}': unknown action '{action}'", code=9002)
            if any(t["action"] == action for t in transitions):
                raise ValidationError(f"Step '{name}': action '{action}' appears twice", code=9006)
            to_step = tget("to_step")
            to_step = to_step.strip() if isinstance(to_step, str) and to_step.strip() else None
            if to_step is None and action not in TERMINAL_RESULTS:
                raise ValidationError(
                    f"Step '{name}': '{action}' cannot end the workflow — "
                    f"use one of {sorted(TERMINAL_RESULTS)} or give it a target step",
                    code=9002,
                )
            transitions.append(
                {
                    "action": action,
                    "to_step": to_step,
                    "roles": list(tget("roles") or []),
                    "requires_comment": bool(tget("requires_comment") or False),
                }
            )

        sla = get("sla_hours")
        spec.append(
            {
                "name": name,
                "order": int(order),
                "entity_status": (get("entity_status") or "").strip(),
                "sla_hours": int(sla) if sla is not None else None,
                "transitions": transitions,
            }
        )

    for entry in spec:
        for tr in entry["transitions"]:
            target = tr["to_step"]
            if target is not None and target not in names:
                raise ValidationError(
                    f"Step '{entry['name']}': target step '{target}' does not exist",
                    code=9003,
                )
    return spec


def _resolve_roles(refs) -> list[Role]:
    """Resolve role references given as uids (GraphQL) or names (JSON import)."""
    roles = []
    for ref in refs:
        ref_str = str(ref).strip()
        try:
            role = Role.objects.filter(uid=uuid.UUID(ref_str)).first()
        except ValueError:
            role = Role.objects.filter(name=ref_str).first()
        if role is None:
            raise NotFoundError(f"Role not found: {ref_str}")
        roles.append(role)
    return roles


# ════════════════════════════════════════════════════════════════════════════
# Templates — a new draft copied from a shipped design
# ════════════════════════════════════════════════════════════════════════════
@transaction.atomic
def create_workflow_from_template(
    *, template_key: str, key: str, name: str, description: str | None = None
) -> tuple[Workflow, list[str]]:
    """Create a DRAFT workflow whose design is copied from a catalogue template.

    Returns ``(workflow, missing_roles)``. Roles are matched **by name** against
    this environment; a role the template names but this install lacks is
    dropped from the copied transition (the action becomes "anyone signed
    in") and reported back, so the analyst assigns a real role in the
    designer instead of the whole copy failing. Publishing stays a separate,
    deliberate step — the copy is never live by itself.

    Re-using the template's own ``key`` re-installs a deleted shipped design
    and keeps its system nature; any other key is a user-owned process
    (``is_system=False``).
    """
    spec = catalogue.template_spec(template_key)
    workflow = create_workflow(
        key=key,
        name=name,
        description=spec.get("description", "") if description is None else description,
    )
    if workflow.key == spec["key"] and spec.get("is_system", True):
        workflow.is_system = True
        workflow.save(update_fields=["is_system", "updated_at"])

    steps, missing = _steps_with_known_roles(spec.get("steps") or [])
    workflow = save_workflow_design(workflow_uid=workflow.uid, steps=steps)
    logger.info(
        "[create_workflow_from_template] '%s' created from '%s' (%d roles missing)",
        workflow.key,
        template_key,
        len(missing),
    )
    return workflow, missing


def _steps_with_known_roles(steps: list[dict]) -> tuple[list[dict], list[str]]:
    """Deep-copy ``steps`` keeping only role names that exist here; list the rest."""
    wanted = {
        str(ref).strip()
        for step in steps
        for tr in step.get("transitions", [])
        for ref in tr.get("roles") or []
    }
    known = set(Role.objects.filter(name__in=wanted).values_list("name", flat=True))
    missing = sorted(wanted - known)

    copied = copy.deepcopy(steps)
    for step in copied:
        for tr in step.get("transitions", []):
            tr["roles"] = [r for r in (tr.get("roles") or []) if str(r).strip() in known]
    return copied, missing


# ════════════════════════════════════════════════════════════════════════════
# Design linting
# ════════════════════════════════════════════════════════════════════════════
def validate_workflow_design(workflow: Workflow) -> list[str]:
    """Lint the saved design; returns human-readable problems (empty = publishable).

    Catches what a per-field validator cannot: steps no path reaches, steps the
    flow can never leave, and designs with no way to finish.
    """
    steps = list(workflow.steps.prefetch_related("transitions__to_step"))
    if not steps:
        return ["the workflow has no steps"]

    problems = []
    start = min(steps, key=lambda s: s.order)
    outgoing = {step.pk: list(step.transitions.all()) for step in steps}

    # Reachability sweep from the start step.
    reachable, frontier = {start.pk}, [start.pk]
    while frontier:
        for transition in outgoing[frontier.pop()]:
            if transition.to_step_id and transition.to_step_id not in reachable:
                reachable.add(transition.to_step_id)
                frontier.append(transition.to_step_id)

    for step in steps:
        if step.pk not in reachable:
            problems.append(f"step '{step.name}' can never be reached")
        if not outgoing[step.pk]:
            problems.append(f"step '{step.name}' is a dead end (no actions defined)")

    if not any(t.to_step_id is None for ts in outgoing.values() for t in ts):
        problems.append("no action ever ends the workflow (add a terminal APPROVE/REJECT)")
    return problems


# ════════════════════════════════════════════════════════════════════════════
# Import / export — designs as plain data
# ════════════════════════════════════════════════════════════════════════════
@transaction.atomic
def import_workflow(spec: dict) -> Workflow:
    """Create or update a workflow (matched by ``key``) from an exported spec.

    A spec may carry ``is_system: true`` — apps use it to mark the processes
    they run themselves, so a picker that offers workflows to people never
    lists them.
    """
    key = (spec.get("key") or "").strip().lower()
    if not key:
        raise ValidationError("Spec needs a 'key'", code=9005)
    workflow = Workflow.objects.filter(key=key).first()
    if workflow is None:
        workflow = create_workflow(
            key=key, name=spec.get("name") or key, description=spec.get("description") or ""
        )
    else:
        update_workflow(uid=workflow.uid, name=spec.get("name"), description=spec.get("description"))
    if "is_system" in spec and workflow.is_system != bool(spec["is_system"]):
        workflow.is_system = bool(spec["is_system"])
        workflow.save(update_fields=["is_system", "updated_at"])
    return save_workflow_design(workflow_uid=workflow.uid, steps=spec.get("steps") or [])


def export_workflow(workflow: Workflow) -> dict:
    """The full design as a plain dict — the same shape :func:`import_workflow` reads."""
    detail = selectors.workflow_detail(workflow.uid)
    return {
        "key": detail.key,
        "name": detail.name,
        "description": detail.description,
        "is_system": detail.is_system,
        "steps": [
            {
                "name": step.name,
                "order": step.order,
                "entity_status": step.entity_status,
                "sla_hours": step.sla_hours,
                "transitions": [
                    {
                        "action": t.action,
                        "to_step": t.to_step.name if t.to_step else None,
                        "roles": [role.name for role in t.roles.all()],
                        "requires_comment": t.requires_comment,
                    }
                    for t in step.transitions.all()
                ],
            }
            for step in detail.steps.all()
        ],
    }
