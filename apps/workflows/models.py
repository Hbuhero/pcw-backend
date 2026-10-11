"""A small, reusable approval-workflow engine.

Five tables, one concept::

    Workflow  ─┬─ WorkflowStep (an ordered stage)
               │      └─ WorkflowTransition  "at this step, these ROLES may
               │                              perform this ACTION, and the item
               │                              then moves THERE (or ends)"
               ├─ WorkflowItem  (runtime: one entity's journey, live position)
               └─ WorkflowEvent (audit: append-only trail of every action)

Design decisions that keep the engine simple and portable:

* **One wiring concept.** A transition carries the who (roles), the what
  (action verb) and the where (``to_step``; ``NULL`` = the workflow ends) in a
  single row. There is no separate action catalogue, no step↔step pointer
  fields and no action↔action pointer fields.
* **Steps are an ordered list, not a free graph.** ``order`` gives the start
  step (lowest) and a natural reading order; branching and loops still work
  because every transition names its explicit target step.
* **No coupling to this project's domains.** The workflow ``key`` is a slug
  (``"leave-approval"``), the tracked entity is a loose ``entity_uid`` +
  ``entity_type`` pair, and the role model is swappable through the
  ``WORKFLOW_ROLE_MODEL`` setting (same pattern as ``AUTH_USER_MODEL``) — so
  the app can be dropped into any Django project that has *some* role model.
* **Runtime is engine-only.** ``WorkflowItem`` / ``WorkflowEvent`` are written
  exclusively by :mod:`apps.workflows.engine`; host apps react to its signals.
"""

from django.conf import settings
from django.db import models

from apps.core.models import BaseModel
from apps.workflows.enums import WorkflowActionChoices, WorkflowItemStatusChoices, WorkflowStatusChoices

# Swappable role dependency (defaults to this project's RBAC role). A future
# project points this at its own role model in settings and changes nothing else.
WORKFLOW_ROLE_MODEL = getattr(settings, "WORKFLOW_ROLE_MODEL", "rbac.Role")


# ── Configuration (designed by admins / business analysts) ──────────────────
class Workflow(BaseModel):
    """One approval process design, e.g. "Leave approval".

    ``key`` is a free-form slug that host code uses to start items
    (``engine.start(workflow_key="leave-approval", …)``); it is unique among
    live rows. ``status`` is the design lifecycle: DRAFT → PUBLISHED →
    ARCHIVED. Only PUBLISHED workflows accept new items.
    """

    key = models.SlugField(
        max_length=100,
        db_index=True,
        help_text='Stable process identifier, e.g. "leave-approval". Unique while live.',
    )
    name = models.CharField(max_length=255)
    description = models.CharField(max_length=600, blank=True)
    status = models.CharField(
        max_length=20,
        choices=WorkflowStatusChoices.choices(),
        default=WorkflowStatusChoices.DRAFT.value,
    )
    is_system = models.BooleanField(
        default=False,
        help_text=(
            "Declared by an app (its workflows.py) to run one of that app's own "
            "processes. A system workflow is never offered where a person picks "
            "a workflow for a record."
        ),
    )

    class Meta:
        db_table = "workflows"
        ordering = ["-created_at"]
        verbose_name = "Workflow"
        verbose_name_plural = "Workflows"
        constraints = [
            models.UniqueConstraint(
                fields=["key"], condition=models.Q(deleted=False), name="unique_active_workflow_key"
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.key})"


class WorkflowStep(BaseModel):
    """A stage of a workflow. The step with the lowest ``order`` is the start.

    ``entity_status`` is the label the business object should carry while it
    sits here (e.g. "IN_REVIEW"); the engine hands it to signal receivers, it
    never writes to the host entity itself. ``sla_hours`` is the stage
    deadline — how long the item may wait here before it is overdue.
    """

    workflow = models.ForeignKey(Workflow, related_name="steps", on_delete=models.CASCADE)
    name = models.CharField(max_length=100, help_text='e.g. "Review", "Director Approval"')
    order = models.PositiveIntegerField(help_text="Position in the flow; the lowest order is the start.")
    entity_status = models.CharField(
        max_length=100,
        blank=True,
        help_text="Status the tracked entity should carry while at this step.",
    )
    sla_hours = models.PositiveIntegerField(
        null=True, blank=True, help_text="Deadline (hours) to act at this step; empty = no deadline."
    )

    class Meta:
        db_table = "workflow_steps"
        ordering = ["order"]
        verbose_name = "Workflow step"
        verbose_name_plural = "Workflow steps"
        constraints = [
            models.UniqueConstraint(
                fields=["workflow", "name"],
                condition=models.Q(deleted=False),
                name="unique_step_name_per_workflow",
            ),
            models.UniqueConstraint(
                fields=["workflow", "order"],
                condition=models.Q(deleted=False),
                name="unique_step_order_per_workflow",
            ),
        ]

    def __str__(self):
        return f"{self.name} · {self.workflow.key}"


class WorkflowTransition(BaseModel):
    """The single wiring concept: who may do what at a step, and where it leads.

    ``to_step`` empty means the workflow **ends** here; the final item status
    is derived from the verb (see ``constants.TERMINAL_RESULTS``). ``roles``
    empty means any authenticated user may act (useful for originator actions
    like SUBMIT). One row per (step, action) among live rows, so the engine can
    always resolve an incoming action unambiguously.
    """

    step = models.ForeignKey(WorkflowStep, related_name="transitions", on_delete=models.CASCADE)
    action = models.CharField(
        max_length=30,
        choices=WorkflowActionChoices.choices(),
        db_index=True,
        help_text="The verb on the button (APPROVE, REJECT, RETURN, …).",
    )
    to_step = models.ForeignKey(
        WorkflowStep,
        related_name="incoming_transitions",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        help_text="Where the item goes; empty = the workflow ends here.",
    )
    roles = models.ManyToManyField(
        WORKFLOW_ROLE_MODEL,
        related_name="workflow_transitions",
        blank=True,
        db_table="workflow_transition_roles",
        help_text="Roles allowed to perform this action; empty = any authenticated user.",
    )
    requires_comment = models.BooleanField(
        default=False, help_text="Force the actor to justify the action (e.g. on REJECT/RETURN)."
    )

    class Meta:
        db_table = "workflow_transitions"
        ordering = ["created_at"]
        verbose_name = "Workflow transition"
        verbose_name_plural = "Workflow transitions"
        constraints = [
            models.UniqueConstraint(
                fields=["step", "action"],
                condition=models.Q(deleted=False),
                name="unique_action_per_step",
            )
        ]

    @property
    def is_terminal(self) -> bool:
        return self.to_step_id is None

    def __str__(self):
        target = self.to_step.name if self.to_step_id else "END"
        return f"{self.step.name} — {self.action} → {target}"


# ── Runtime (written only by apps.workflows.engine) ──────────────────────────
class WorkflowItem(BaseModel):
    """One entity's live journey through a workflow.

    The entity is referenced loosely (``entity_uid`` + ``entity_type``) so the
    engine works for any model in any project. At most one IN_PROGRESS item may
    exist per entity (DB-enforced). ``current_step`` empties when the item
    closes; ``due_at`` mirrors the current step's SLA.
    """

    workflow = models.ForeignKey(Workflow, related_name="items", on_delete=models.PROTECT)
    entity_uid = models.UUIDField(db_index=True, help_text="uid of the tracked business object.")
    entity_type = models.CharField(
        max_length=100, blank=True, help_text='Kind of tracked object, e.g. "leave-request" (free-form).'
    )
    current_step = models.ForeignKey(
        WorkflowStep,
        related_name="current_items",
        null=True,
        blank=True,
        on_delete=models.PROTECT,
        help_text="Where the item sits now; empty once the item is closed.",
    )
    status = models.CharField(
        max_length=20,
        choices=WorkflowItemStatusChoices.choices(),
        default=WorkflowItemStatusChoices.IN_PROGRESS.value,
        db_index=True,
    )
    due_at = models.DateTimeField(
        null=True, blank=True, help_text="SLA deadline for the current step, if it has one."
    )
    closed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "workflow_items"
        ordering = ["-created_at"]
        verbose_name = "Workflow item"
        verbose_name_plural = "Workflow items"
        constraints = [
            models.UniqueConstraint(
                fields=["entity_uid"],
                condition=models.Q(deleted=False, status="IN_PROGRESS"),
                name="unique_open_item_per_entity",
            )
        ]

    def __str__(self):
        return f"{self.workflow.key} · {self.entity_uid} · {self.status}"


class WorkflowEvent(BaseModel):
    """Append-only audit trail: one row per action executed on an item.

    Step links are ``SET_NULL`` with name snapshots so the story stays readable
    even if the design is later reshaped. The actor is ``created_by`` (stamped
    automatically by :class:`~apps.core.models.AuditUserModel`); ``role_name``
    snapshots the role they acted under.
    """

    item = models.ForeignKey(WorkflowItem, related_name="events", on_delete=models.CASCADE)
    action = models.CharField(max_length=30, choices=WorkflowActionChoices.choices())
    from_step = models.ForeignKey(
        WorkflowStep, related_name="+", null=True, blank=True, on_delete=models.SET_NULL
    )
    to_step = models.ForeignKey(
        WorkflowStep, related_name="+", null=True, blank=True, on_delete=models.SET_NULL
    )
    from_step_name = models.CharField(max_length=100, blank=True)
    to_step_name = models.CharField(max_length=100, blank=True)
    comment = models.TextField(blank=True)
    role_name = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "workflow_events"
        ordering = ["created_at"]  # chronological — the history reads as a story
        verbose_name = "Workflow event"
        verbose_name_plural = "Workflow events"

    def __str__(self):
        return f"{self.action} · {self.from_step_name or 'start'} → {self.to_step_name or 'end'}"
