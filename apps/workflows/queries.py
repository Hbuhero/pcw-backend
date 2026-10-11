"""GraphQL queries for the workflow domain.

Resolvers stay thin: read context, build filters from the search DTO + the
typed filter input, delegate to selectors/engine, and wrap in the standard
envelope. Read logic lives in ``selectors.py``; runtime resolution (what can
*this* user do now) lives in ``engine.py``.
"""

import logging

import graphene
from django.db.models import Q

from apps.core.decorators import authenticated, has_permission, log_errors_and_warnings
from apps.core.enums import to_values
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.graphql.search import GenericSpecificationSearch
from apps.core.validators import validate_date_range
from apps.workflows import engine, selectors
from apps.workflows.constants import TERMINAL_RESULTS
from apps.workflows.enums import WorkflowActionChoices
from apps.workflows.inputs import (
    WorkflowEventFilterInput,
    WorkflowFilterInput,
    WorkflowItemFilterInput,
)
from apps.workflows.models import Workflow, WorkflowEvent, WorkflowItem
from apps.workflows.permissions import VIEW_EXECUTIONS, VIEW_WORKFLOWS
from apps.workflows.types import (
    AvailableActionType,
    EntityWorkflowStateType,
    WorkflowActionInfoType,
    WorkflowEventType,
    WorkflowItemType,
    WorkflowTemplateType,
    WorkflowType,
)

logger = logging.getLogger(__name__)


class Query(graphene.ObjectType):
    # ── Configuration ───────────────────────────────────────────────────────
    get_workflows_pageable = Page(
        WorkflowType,
        search_dto=SearchDataDto(required=True),
        filtering=WorkflowFilterInput(),
        description="Paginated, searchable workflows. permissions=['can_view_workflows']",
    )
    get_workflow = Response(
        WorkflowType,
        uid=graphene.UUID(required=True),
        description="A workflow with its full design (steps + transitions). "
        "permissions=['can_view_workflows']",
    )
    get_workflow_action_catalog = Response(
        WorkflowActionInfoType,
        description="The static verb catalogue for designer dropdowns (which verbs may end "
        "a workflow, and as what). permissions=['can_view_workflows']",
    )
    get_workflow_templates = Response(
        WorkflowTemplateType,
        description="The workflow catalogue: every shipped design with its BA annotation "
        "(governs / starts when / worked by / if missing), its steps and actions (roles by "
        "name), and what is installed under its key. Backs the Catalogue tab and the "
        "'start from a template' option. permissions=['can_view_workflows']",
    )

    # ── Runtime (monitoring + actor views) ──────────────────────────────────
    get_workflow_items_pageable = Page(
        WorkflowItemType,
        search_dto=SearchDataDto(required=True),
        filtering=WorkflowItemFilterInput(),
        description="Paginated workflow items (runtime monitor). "
        "permissions=['can_view_workflow_executions']",
    )
    get_workflow_events_pageable = Page(
        WorkflowEventType,
        search_dto=SearchDataDto(required=True),
        filtering=WorkflowEventFilterInput(),
        description="Paginated audit events. permissions=['can_view_workflow_executions']",
    )
    get_entity_workflow_state = Response(
        EntityWorkflowStateType,
        entity_uid=graphene.UUID(required=True),
        description="An entity's workflow panel: open item, the current user's available "
        "actions, and the chronological history. Any authenticated user.",
    )

    # ── resolvers: configuration ────────────────────────────────────────────
    @staticmethod
    @has_permission(permissions=[VIEW_WORKFLOWS])
    @log_errors_and_warnings
    def resolve_get_workflows_pageable(root, info, search_dto, filtering=None):
        filters = GenericSpecificationSearch.build_search_filters(search_dto, model=Workflow)
        if filtering is not None:
            if filtering.uid is not None:
                filters &= Q(uid=filtering.uid)
            if filtering.key is not None:
                filters &= Q(key=filtering.key)
            if filtering.status is not None:
                filters &= Q(status=to_values(filtering.status))
            if filtering.active is not None:
                filters &= Q(active=filtering.active)
        data = selectors.workflows_queryset(filters)
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=data)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKFLOWS])
    @log_errors_and_warnings
    def resolve_get_workflow(root, info, uid):
        return Response.build_response(code=9001, info=info, data=selectors.workflow_detail(uid))

    @staticmethod
    @has_permission(permissions=[VIEW_WORKFLOWS])
    @log_errors_and_warnings
    def resolve_get_workflow_action_catalog(root, info):
        catalog = [
            WorkflowActionInfoType(action=member.value, ends_workflow_as=TERMINAL_RESULTS.get(member.value))
            for member in WorkflowActionChoices
        ]
        return Response.build_response(code=9001, info=info, data_list=catalog)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKFLOWS])
    @log_errors_and_warnings
    def resolve_get_workflow_templates(root, info):
        return Response.build_response(code=9001, info=info, data_list=selectors.workflow_templates())

    # ── resolvers: runtime ──────────────────────────────────────────────────
    @staticmethod
    @has_permission(permissions=[VIEW_EXECUTIONS])
    @log_errors_and_warnings
    def resolve_get_workflow_items_pageable(root, info, search_dto, filtering=None):
        filters = GenericSpecificationSearch.build_search_filters(search_dto, model=WorkflowItem)
        if filtering is not None:
            if filtering.uid is not None:
                filters &= Q(uid=filtering.uid)
            if filtering.entity_uid is not None:
                filters &= Q(entity_uid=filtering.entity_uid)
            if filtering.entity_type is not None:
                filters &= Q(entity_type=filtering.entity_type)
            if filtering.workflow_uid is not None:
                filters &= Q(workflow__uid=filtering.workflow_uid)
            if filtering.status is not None:
                filters &= Q(status=to_values(filtering.status))
            if filtering.overdue:
                filters &= selectors.overdue_filter()
        data = selectors.items_queryset(filters)
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=data)

    @staticmethod
    @has_permission(permissions=[VIEW_EXECUTIONS])
    @log_errors_and_warnings
    def resolve_get_workflow_events_pageable(root, info, search_dto, filtering=None):
        filters = GenericSpecificationSearch.build_search_filters(search_dto, model=WorkflowEvent)
        if filtering is not None:
            if filtering.uid is not None:
                filters &= Q(uid=filtering.uid)
            if filtering.entity_uid is not None:
                filters &= Q(item__entity_uid=filtering.entity_uid)
            if filtering.workflow_uid is not None:
                filters &= Q(item__workflow__uid=filtering.workflow_uid)
            if filtering.action is not None:
                filters &= Q(action=to_values(filtering.action))
            validate_date_range(filtering.date_from, filtering.date_to)
            if filtering.date_from is not None:
                filters &= Q(created_at__gte=filtering.date_from)
            if filtering.date_to is not None:
                filters &= Q(created_at__lte=filtering.date_to)
        data = selectors.events_queryset(filters).order_by("-created_at")
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=data)

    @staticmethod
    @authenticated()
    @log_errors_and_warnings
    def resolve_get_entity_workflow_state(root, info, entity_uid):
        item = selectors.open_item_for_entity(entity_uid)
        history = list(selectors.events_for_entity(entity_uid))
        if item is None and not history:
            return Response.build_response(code=9003, info=info)
        available = [
            AvailableActionType(
                action=t.action,
                to_step_name=t.to_step.name if t.to_step_id else None,
                is_terminal=t.to_step_id is None,
                requires_comment=t.requires_comment,
            )
            for t in engine.available_actions(entity_uid=entity_uid, user=info.context.user)
        ]
        state = EntityWorkflowStateType(item=item, available_actions=available, history=history)

        return Response.build_response(code=9001, info=info, data=state)
