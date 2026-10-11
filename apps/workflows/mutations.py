"""GraphQL mutations for the workflow domain.

Mutations are deliberately thin: validate the presence of required arguments,
delegate to the services / engine, and wrap the outcome in the standard
envelope.

Configuration (guarded by workflow RBAC permissions):
  * Workflow          — create / update / delete
  * Design            — saveWorkflowDesign (the whole graph, atomically)
  * Lifecycle         — publish / revertToDraft / archive

Runtime (any authenticated user — the engine enforces per-transition roles):
  * startWorkflow / executeWorkflowAction
"""

import logging

import graphene

from apps.core.decorators import authenticated, has_permission, log_errors_and_warnings
from apps.core.graphql.context import username
from apps.core.graphql.response import Response
from apps.core.utils import Utils
from apps.workflows import engine, services
from apps.workflows.enums import WorkflowActionEnum
from apps.workflows.inputs import SaveWorkflowDesignInput, WorkflowFromTemplateInput, WorkflowInput
from apps.workflows.permissions import (
    APPROVE_WORKFLOW,
    CREATE_WORKFLOW,
    DELETE_WORKFLOW,
    EDIT_WORKFLOW,
    MANAGE_STEPS,
)
from apps.workflows.types import WorkflowItemType, WorkflowType

logger = logging.getLogger(__name__)


# ════════════════════════════════════════════════════════════════════════════
# Workflow
# ════════════════════════════════════════════════════════════════════════════
class CreateWorkflow(graphene.Mutation):
    class Arguments:
        input = WorkflowInput(required=True)

    Output = Response.get_response_type(WorkflowType)

    @classmethod
    @has_permission(permissions=[CREATE_WORKFLOW])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["key", "name"]):
            return Response.build_response(code=9005, info=info)
        logger.info("[CreateWorkflow] %s by %s", input.key, username(info))
        workflow = services.create_workflow(
            key=input.key, name=input.name, description=input.description or ""
        )
        return Response.build_response(code=9001, info=info, data=workflow)


class CreateWorkflowFromTemplate(graphene.Mutation):
    """A new DRAFT whose steps, actions and roles are copied from a shipped design.

    The message names any template roles this environment lacks (they are
    left open on the copied actions) so the analyst knows exactly what to
    assign in the designer before publishing.
    """

    class Arguments:
        input = WorkflowFromTemplateInput(required=True)

    Output = Response.get_response_type(WorkflowType)

    @classmethod
    @has_permission(permissions=[CREATE_WORKFLOW])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["template_key", "key", "name"]):
            return Response.build_response(code=9005, info=info)
        logger.info(
            "[CreateWorkflowFromTemplate] %s from %s by %s", input.key, input.template_key, username(info)
        )
        workflow, missing = services.create_workflow_from_template(
            template_key=input.template_key,
            key=input.key,
            name=input.name,
            description=input.description,
        )
        message = f"Draft created from “{input.template_key}” with {workflow.steps.count()} step(s)."
        if missing:
            message += (
                f" These roles do not exist here and were left open: {', '.join(missing)} — "
                "assign roles in the designer before publishing."
            )
        return Response.build_response(code=9001, info=info, data=workflow, custom_message=message)


class UpdateWorkflow(graphene.Mutation):
    class Arguments:
        input = WorkflowInput(required=True)

    Output = Response.get_response_type(WorkflowType)

    @classmethod
    @has_permission(permissions=[EDIT_WORKFLOW])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)
        workflow = services.update_workflow(
            uid=input.uid, key=input.key, name=input.name, description=input.description
        )
        return Response.build_response(code=9001, info=info, data=workflow)


class DeleteWorkflow(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(WorkflowType)

    @classmethod
    @has_permission(permissions=[DELETE_WORKFLOW])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        logger.info("[DeleteWorkflow] %s by %s", uid, username(info))
        workflow = services.delete_workflow(uid=uid)
        return Response.build_response(code=9001, info=info, data=workflow)


# ════════════════════════════════════════════════════════════════════════════
# Design
# ════════════════════════════════════════════════════════════════════════════
class SaveWorkflowDesign(graphene.Mutation):
    """Save the whole design (steps + transitions) in one atomic call.

    Steps are matched by name — existing steps keep their identity (running
    items stay attached), new names are created, missing ones are removed
    (blocked if an item sits on them). Transition targets reference steps by
    name, so a brand-new design saves in a single round-trip.
    """

    class Arguments:
        input = SaveWorkflowDesignInput(required=True)

    Output = Response.get_response_type(WorkflowType)

    @classmethod
    @has_permission(permissions=[MANAGE_STEPS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["workflow_uid", "steps"]):
            return Response.build_response(code=9005, info=info)
        logger.info("[SaveWorkflowDesign] %s by %s", input.workflow_uid, username(info))
        workflow = services.save_workflow_design(workflow_uid=input.workflow_uid, steps=input.steps)
        return Response.build_response(code=9001, info=info, data=workflow)


# ════════════════════════════════════════════════════════════════════════════
# Lifecycle
# ════════════════════════════════════════════════════════════════════════════
class PublishWorkflow(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(WorkflowType)

    @classmethod
    @has_permission(permissions=[APPROVE_WORKFLOW])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        logger.info("[PublishWorkflow] %s by %s", uid, username(info))
        workflow = services.publish_workflow(uid=uid)
        return Response.build_response(
            code=9001, info=info, data=workflow, custom_message="Workflow validated and published."
        )


class RevertWorkflowToDraft(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(WorkflowType)

    @classmethod
    @has_permission(permissions=[APPROVE_WORKFLOW])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        workflow = services.revert_workflow_to_draft(uid=uid)
        return Response.build_response(code=9001, info=info, data=workflow)


class ArchiveWorkflow(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(WorkflowType)

    @classmethod
    @has_permission(permissions=[EDIT_WORKFLOW])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        logger.info("[ArchiveWorkflow] %s by %s", uid, username(info))
        workflow = services.archive_workflow(uid=uid)
        return Response.build_response(code=9001, info=info, data=workflow)


# ════════════════════════════════════════════════════════════════════════════
# Runtime — the engine as an API
# ════════════════════════════════════════════════════════════════════════════
class StartWorkflow(graphene.Mutation):
    """Enter an entity into a published workflow.

    Open to any authenticated user: whether a *specific* entity may be started
    is the calling feature's business rule, and the engine still refuses
    duplicates and unpublished workflows.
    """

    class Arguments:
        workflow_key = graphene.String(required=True)
        entity_uid = graphene.UUID(required=True)
        entity_type = graphene.String()

    Output = Response.get_response_type(WorkflowItemType)

    @classmethod
    @authenticated()
    @log_errors_and_warnings
    def mutate(cls, root, info, workflow_key, entity_uid, entity_type=None):
        logger.info("[StartWorkflow] %s · %s by %s", workflow_key, entity_uid, username(info))
        item = engine.start(
            workflow_key=workflow_key,
            entity_uid=entity_uid,
            entity_type=entity_type or "",
            user=info.context.user,
        )
        return Response.build_response(code=9001, info=info, data=item)


class ExecuteWorkflowAction(graphene.Mutation):
    """Perform an action on an entity's open item.

    Authorisation is the transition's own role list, enforced inside the
    engine — no extra RBAC permission needed here.
    """

    class Arguments:
        entity_uid = graphene.UUID(required=True)
        action = WorkflowActionEnum(required=True)
        comment = graphene.String()

    Output = Response.get_response_type(WorkflowItemType)

    @classmethod
    @authenticated()
    @log_errors_and_warnings
    def mutate(cls, root, info, entity_uid, action, comment=None):
        logger.info("[ExecuteWorkflowAction] %s · %s by %s", entity_uid, action, username(info))
        item, event = engine.act(
            entity_uid=entity_uid, action=action, user=info.context.user, comment=comment or ""
        )
        message = (
            f"{event.action} recorded — item is now "
            f"{'at ' + item.current_step.name if item.current_step_id else item.status}."
        )
        return Response.build_response(code=9001, info=info, data=item, custom_message=message)


class Mutation(graphene.ObjectType):
    # Workflow
    create_workflow = CreateWorkflow.Field(description="permissions=['can_create_workflow']")
    create_workflow_from_template = CreateWorkflowFromTemplate.Field(
        description="A new DRAFT copied from a shipped design in the catalogue "
        "(getWorkflowTemplates). permissions=['can_create_workflow']"
    )
    update_workflow = UpdateWorkflow.Field(description="permissions=['can_edit_workflow']")
    delete_workflow = DeleteWorkflow.Field(description="permissions=['can_delete_workflow']")
    # Design
    save_workflow_design = SaveWorkflowDesign.Field(
        description="Save the whole design atomically (steps matched by name). "
        "permissions=['can_manage_workflow_steps']"
    )
    # Lifecycle
    publish_workflow = PublishWorkflow.Field(
        description="Lint the design and make it live. permissions=['can_approve_workflow']"
    )
    revert_workflow_to_draft = RevertWorkflowToDraft.Field(
        description="Take a workflow off-line for redesign. permissions=['can_approve_workflow']"
    )
    archive_workflow = ArchiveWorkflow.Field(description="permissions=['can_edit_workflow']")
    # Runtime
    start_workflow = StartWorkflow.Field(
        description="Enter an entity into a published workflow (authenticated)."
    )
    execute_workflow_action = ExecuteWorkflowAction.Field(
        description="Perform an action on an entity's open item (roles enforced by the engine)."
    )
