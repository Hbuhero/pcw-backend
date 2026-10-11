"""Read-side logic (selectors) for the workflow domain.

Selectors answer questions about the data and never mutate it. Resolvers,
services and the engine call these so query logic lives in one tested place.
List selectors accept an optional ``Q`` so the GraphQL layer can stack search
filters on top.
"""

import uuid
from dataclasses import asdict, dataclass

from django.db.models import Count, Q, QuerySet
from django.utils import timezone

from apps.core.exceptions import NotFoundError
from apps.workflows import catalogue
from apps.workflows.enums import WorkflowItemStatusChoices
from apps.workflows.models import Workflow, WorkflowEvent, WorkflowItem, WorkflowStep

IN_PROGRESS = WorkflowItemStatusChoices.IN_PROGRESS.value


# ── single-row fetch helpers (raise if absent) ──────────────────────────────
def get_workflow(uid) -> Workflow:
    workflow = Workflow.objects.filter(uid=uid).first()
    if workflow is None:
        raise NotFoundError("Workflow not found")
    return workflow


def get_workflow_by_key(key: str) -> Workflow:
    workflow = Workflow.objects.filter(key=key).first()
    if workflow is None:
        raise NotFoundError(f"Workflow '{key}' not found")
    return workflow


def get_step(uid) -> WorkflowStep:
    step = WorkflowStep.objects.select_related("workflow").filter(uid=uid).first()
    if step is None:
        raise NotFoundError("Workflow step not found")
    return step


# ── Workflow (configuration) ────────────────────────────────────────────────
def workflows_queryset(filters: Q | None = None) -> QuerySet[Workflow]:
    qs = Workflow.objects.all().annotate(
        steps_count=Count("steps", filter=Q(steps__deleted=False), distinct=True)
    )
    return qs.filter(filters) if filters is not None else qs


def workflow_detail(uid) -> Workflow:
    """A workflow with its whole design, prefetched for a single-query load."""
    workflow = (
        Workflow.objects.filter(uid=uid)
        .prefetch_related(
            "steps__transitions__to_step",
            "steps__transitions__roles",
        )
        .first()
    )
    if workflow is None:
        raise NotFoundError("Workflow not found")
    return workflow


# ── Catalogue templates (shipped designs + their install state) ─────────────
@dataclass(frozen=True)
class WorkflowTemplateRow(catalogue.CatalogTemplate):
    """A catalogue entry decorated with what is actually installed under its key."""

    installed_uid: uuid.UUID | None = None
    installed_status: str | None = None
    installed_step_count: int | None = None


def workflow_templates() -> list[WorkflowTemplateRow]:
    """Every shipped design (document order) with its live install state.

    One query decorates the pure catalogue: the workflow row under each
    template's key — absent (never seeded / deleted), DRAFT, PUBLISHED or
    ARCHIVED — so the portal can say "switched on", "designed but off" or
    "not installed" without a second round-trip.
    """
    templates = catalogue.catalog_templates()
    installed = {
        w.key: w
        for w in workflows_queryset(Q(key__in=[t.key for t in templates])).only("uid", "key", "status")
    }
    rows = []
    for template in templates:
        live = installed.get(template.key)
        rows.append(
            WorkflowTemplateRow(
                **asdict(template),
                installed_uid=live.uid if live else None,
                installed_status=live.status if live else None,
                installed_step_count=live.steps_count if live else None,  # type: ignore[attr-defined]  # annotated
            )
        )
    return rows


# ── Runtime (read-only views) ───────────────────────────────────────────────
def items_queryset(filters: Q | None = None) -> QuerySet[WorkflowItem]:
    qs = WorkflowItem.objects.all().select_related("workflow", "current_step")
    return qs.filter(filters) if filters is not None else qs


def overdue_filter() -> Q:
    """Open items whose current step's SLA has passed."""
    return Q(status=IN_PROGRESS, due_at__isnull=False, due_at__lt=timezone.now())


def open_item_for_entity(entity_uid) -> WorkflowItem | None:
    return items_queryset(Q(entity_uid=entity_uid, status=IN_PROGRESS)).first()


def events_for_entity(entity_uid) -> QuerySet[WorkflowEvent]:
    """The full chronological story of an entity, across every run it ever had."""
    return (
        WorkflowEvent.objects.filter(item__entity_uid=entity_uid)
        .select_related("item", "created_by")
        .order_by("created_at")
    )


def events_queryset(filters: Q | None = None) -> QuerySet[WorkflowEvent]:
    qs = WorkflowEvent.objects.all().select_related("item", "item__workflow", "created_by")
    return qs.filter(filters) if filters is not None else qs
