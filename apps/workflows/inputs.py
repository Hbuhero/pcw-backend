"""GraphQL input types (input DTOs) for the workflow domain.

The design is edited as one document: ``SaveWorkflowDesign`` takes the whole
list of steps, each carrying its transitions, with target steps referenced **by
name**. That removes the old create-step / connect-steps two-phase dance — the
frontend edits locally and saves once, atomically.
"""

import graphene

from apps.workflows.enums import WorkflowActionEnum, WorkflowItemStatusEnum, WorkflowStatusEnum


# ── Workflow ────────────────────────────────────────────────────────────────
class WorkflowInput(graphene.InputObjectType):
    uid = graphene.UUID(description="Required when updating")
    key = graphene.String(description='Stable slug, e.g. "leave-approval". Required when creating.')
    name = graphene.String(description="Required when creating")
    description = graphene.String()


class WorkflowFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    key = graphene.String()
    status = graphene.Field(WorkflowStatusEnum)
    active = graphene.Boolean()


class WorkflowFromTemplateInput(graphene.InputObjectType):
    """Create a new DRAFT workflow by copying a shipped design from the catalogue."""

    template_key = graphene.String(
        required=True,
        description='Key of a shipped design (see getWorkflowTemplates), e.g. "leave-approval".',
    )
    key = graphene.String(
        required=True,
        description="The new workflow's own key. Re-use the template's key only to re-install a "
        "deleted shipped design.",
    )
    name = graphene.String(required=True)
    description = graphene.String(description="Defaults to the template's description.")


# ── Design (steps + transitions as one document) ────────────────────────────
class TransitionSpecInput(graphene.InputObjectType):
    """One rule on a step: who may do what, and where the item goes next."""

    action = graphene.Field(WorkflowActionEnum, required=True, description="The verb on the button.")
    to_step = graphene.String(
        description="Name of the target step; omit to END the workflow with this action."
    )
    roles = graphene.List(
        graphene.NonNull(graphene.UUID),
        description="Role uids allowed to act; empty = any authenticated user.",
    )
    requires_comment = graphene.Boolean(description="Force the actor to leave a comment.")


class StepSpecInput(graphene.InputObjectType):
    """One stage of the design. Steps are matched by name on save."""

    name = graphene.String(required=True)
    order = graphene.Int(required=True, description="Position in the flow; lowest = start step.")
    entity_status = graphene.String(description="Status the tracked entity should carry while at this step.")
    sla_hours = graphene.Int(description="Deadline (hours) to act at this step; omit = none.")
    transitions = graphene.List(
        graphene.NonNull(TransitionSpecInput),
        description="The actions available at this step.",
    )


class SaveWorkflowDesignInput(graphene.InputObjectType):
    workflow_uid = graphene.UUID(required=True)
    steps = graphene.List(graphene.NonNull(StepSpecInput), required=True, description="The complete design.")


# ── Runtime ─────────────────────────────────────────────────────────────────
class WorkflowItemFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    entity_uid = graphene.UUID()
    entity_type = graphene.String()
    workflow_uid = graphene.UUID()
    status = graphene.Field(WorkflowItemStatusEnum)
    overdue = graphene.Boolean(description="True = open items past their step deadline")


class WorkflowEventFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    entity_uid = graphene.UUID()
    workflow_uid = graphene.UUID()
    action = graphene.Field(WorkflowActionEnum)
    date_from = graphene.DateTime(description="created_at >= this (not in the future)")
    date_to = graphene.DateTime(description="created_at <= this (on/after dateFrom)")
