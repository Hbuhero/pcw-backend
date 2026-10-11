"""GraphQL output types (response DTOs) for the workflow domain.

Choice fields are declared with their graphene Enum so the schema exposes the
typed enums, and the design is surfaced as one nested document — a single
``getWorkflow`` returns the workflow with every step and every transition, so
the configuration UI renders from one query.
"""

import graphene
from graphene_django import DjangoObjectType

from apps.rbac.types import RoleType
from apps.workflows.enums import WorkflowActionEnum, WorkflowItemStatusEnum, WorkflowStatusEnum
from apps.workflows.models import (
    Workflow,
    WorkflowEvent,
    WorkflowItem,
    WorkflowStep,
    WorkflowTransition,
)


class WorkflowTransitionType(DjangoObjectType):
    """One rule: who may do what at a step, and where the item goes."""

    action = WorkflowActionEnum()
    roles = graphene.List(RoleType)
    to_step_uid = graphene.UUID()
    to_step_name = graphene.String()
    is_terminal = graphene.Boolean(description="True when this action ends the workflow.")

    class Meta:
        model = WorkflowTransition
        fields = ("uid", "action", "requires_comment", "created_at")

    def resolve_roles(self, info):
        return self.roles.all()

    def resolve_to_step_uid(self, info):
        return self.to_step.uid if self.to_step_id else None

    def resolve_to_step_name(self, info):
        return self.to_step.name if self.to_step_id else None

    def resolve_is_terminal(self, info):
        return self.to_step_id is None


class WorkflowStepType(DjangoObjectType):
    transitions = graphene.List(WorkflowTransitionType)

    class Meta:
        model = WorkflowStep
        fields = ("uid", "name", "order", "entity_status", "sla_hours", "created_at")

    def resolve_transitions(self, info):
        return self.transitions.all()


class WorkflowType(DjangoObjectType):
    status = WorkflowStatusEnum()
    step_count = graphene.Int()
    steps = graphene.List(WorkflowStepType)

    class Meta:
        model = Workflow
        fields = ("uid", "key", "name", "description", "status", "active", "is_system", "created_at")

    def resolve_steps(self, info):
        return self.steps.all()

    def resolve_step_count(self, info):
        # Uses the annotation from workflows_queryset when present, else counts.
        annotated = getattr(self, "steps_count", None)
        return annotated if annotated is not None else self.steps.count()


class WorkflowActionInfoType(graphene.ObjectType):
    """One entry of the static verb catalogue (for designer dropdowns)."""

    action = WorkflowActionEnum()
    ends_workflow_as = WorkflowItemStatusEnum(
        description="Final item status when used to end the workflow; null = must have a target step."
    )


# ── Catalogue templates (shipped designs, code-free view) ───────────────────
class WorkflowTemplateTransitionType(graphene.ObjectType):
    """One action of a shipped design. Roles are NAMES — resolved when copied."""

    action = WorkflowActionEnum()
    to_step = graphene.String(description="Target step name; null = this action ends the workflow.")
    is_terminal = graphene.Boolean()
    roles = graphene.List(graphene.String, description="Role names; empty = the service decides who.")
    requires_comment = graphene.Boolean()


class WorkflowTemplateStepType(graphene.ObjectType):
    name = graphene.String()
    order = graphene.Int()
    entity_status = graphene.String()
    sla_hours = graphene.Int()
    transitions = graphene.List(WorkflowTemplateTransitionType)


class WorkflowTemplateType(graphene.ObjectType):
    """A catalogue entry: the BA annotation, the shipped design and its install state.

    Backed by ``selectors.WorkflowTemplateRow`` (attribute names match).
    """

    key = graphene.String()
    name = graphene.String()
    description = graphene.String()
    area = graphene.String(description='Catalogue grouping, e.g. "Projects".')
    governs = graphene.String(description="The real-world process this workflow drives.")
    starts_when = graphene.String(description="The user/system action that opens an item.")
    worked_by = graphene.String(description="Who acts on the open items.")
    on_missing = graphene.String(description="Exact behaviour when the workflow is absent/unpublished.")
    notes = graphene.String(description="Design constraints the code relies on (step names, semantics).")
    declared_by = graphene.String(description="The app that declares this design.")
    seed_command = graphene.String(description="The management command that installs it.")
    is_system = graphene.Boolean(
        description="Run by an app for its own process — never offered in a workflow picker."
    )
    step_count = graphene.Int()
    steps = graphene.List(WorkflowTemplateStepType)
    installed_uid = graphene.UUID(description="The live workflow under this key; null = not installed.")
    installed_status = WorkflowStatusEnum(description="Status of the live workflow; null = not installed.")
    installed_step_count = graphene.Int()


# ── Runtime views ───────────────────────────────────────────────────────────
class WorkflowItemType(DjangoObjectType):
    status = WorkflowItemStatusEnum()
    workflow_uid = graphene.UUID()
    workflow_key = graphene.String()
    workflow_name = graphene.String()
    current_step_uid = graphene.UUID()
    current_step_name = graphene.String()
    is_overdue = graphene.Boolean()

    class Meta:
        model = WorkflowItem
        fields = (
            "uid",
            "entity_uid",
            "entity_type",
            "status",
            "due_at",
            "closed_at",
            "created_at",
        )

    def resolve_workflow_uid(self, info):
        return self.workflow.uid

    def resolve_workflow_key(self, info):
        return self.workflow.key

    def resolve_workflow_name(self, info):
        return self.workflow.name

    def resolve_current_step_uid(self, info):
        return self.current_step.uid if self.current_step_id else None

    def resolve_current_step_name(self, info):
        return self.current_step.name if self.current_step_id else None

    def resolve_is_overdue(self, info):
        from django.utils import timezone

        return bool(self.due_at and self.due_at < timezone.now() and self.closed_at is None)


class WorkflowEventType(DjangoObjectType):
    action = WorkflowActionEnum()
    actor_name = graphene.String()
    entity_uid = graphene.UUID()

    class Meta:
        model = WorkflowEvent
        fields = (
            "uid",
            "action",
            "from_step_name",
            "to_step_name",
            "comment",
            "role_name",
            "created_at",
        )

    def resolve_actor_name(self, info):
        return str(self.created_by) if self.created_by_id else "System"

    def resolve_entity_uid(self, info):
        return self.item.entity_uid


class AvailableActionType(graphene.ObjectType):
    """A button the current user may press on an entity right now."""

    action = WorkflowActionEnum()
    to_step_name = graphene.String(description="Where the item would go; null = the workflow ends.")
    is_terminal = graphene.Boolean()
    requires_comment = graphene.Boolean()


class EntityWorkflowStateType(graphene.ObjectType):
    """Everything a screen needs to render an entity's workflow panel."""

    item = graphene.Field(WorkflowItemType, description="The open (or latest) run; null if never started.")
    available_actions = graphene.List(
        AvailableActionType, description="Actions the current user may take now."
    )
    history = graphene.List(WorkflowEventType, description="Chronological audit trail.")
