import graphene
from django.contrib.auth import get_user_model
from django.db.models import Q
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.audit.types import AuditLogType
from apps.core.business import validate_pageable
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.enums import AccountStatusChoices, AccountTypeChoices
from apps.core.graphql.context import current_user
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.maintenance import selectors
from apps.maintenance.inputs import MaintenanceFilterInput
from apps.maintenance.permissions import VIEW
from apps.maintenance.types import MaintenanceAssigneeType, MaintenanceSummaryType, MaintenanceTaskType


def _maintenance_filters(filters) -> Q:
    criteria = Q()
    if filters is None:
        return criteria
    for name, lookup in (
        ("equipment_uid", "equipment__uid"),
        ("assignee_uid", "assignee_user__uid"),
        ("task_type", "task_type"),
        ("status", "status"),
        ("due_date", "due_date"),
    ):
        value = getattr(filters, name, None)
        if value is not None:
            criteria &= Q(**{lookup: value})
    if filters.overdue:
        criteria &= Q(status__in=["SCHEDULED", "IN_PROGRESS"], due_date__lt=timezone.localdate())
    if (filters.search or "").strip():
        term = filters.search.strip()
        criteria &= (
            Q(reference__icontains=term) | Q(title__icontains=term) | Q(equipment__code__icontains=term)
        )
    return criteria


class Query(graphene.ObjectType):
    get_maintenance_task = Response(MaintenanceTaskType, uid=graphene.UUID(required=True))
    get_maintenance_task_pageable = Page(
        MaintenanceTaskType, search_dto=SearchDataDto(required=True), filters=MaintenanceFilterInput()
    )
    get_maintenance_summary = Response(MaintenanceSummaryType, filters=MaintenanceFilterInput())
    get_maintenance_history_pageable = Page(
        AuditLogType, uid=graphene.UUID(required=True), search_dto=SearchDataDto(required=True)
    )
    get_maintenance_assignee_pageable = Page(
        MaintenanceAssigneeType, search_dto=SearchDataDto(required=True), search=graphene.String()
    )

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_maintenance_task(root, info, uid):
        return Response.build_response(
            code=9001, info=info, data=selectors.get_maintenance_task(actor=current_user(info), uid=uid)
        )

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_maintenance_task_pageable(root, info, search_dto, filters=None):
        validate_pageable(
            search_dto, sortable={"id", "created_at", "due_date", "reference"}, searchable=set()
        )
        rows = selectors.maintenance_queryset(actor=current_user(info), filters=_maintenance_filters(filters))
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_maintenance_summary(root, info, filters=None):
        data = selectors.maintenance_summary(actor=current_user(info), filters=_maintenance_filters(filters))
        return Response.build_response(code=9001, info=info, data=data)

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_maintenance_history_pageable(root, info, uid, search_dto):
        row = selectors.get_maintenance_task(actor=current_user(info), uid=uid)
        validate_pageable(search_dto, sortable={"id", "created_at"}, searchable=set())
        rows = AuditLog.objects.filter(app_label="maintenance", object_uid=str(row.uid))
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_maintenance_assignee_pageable(root, info, search_dto, search=None):
        validate_pageable(search_dto, sortable={"id", "created_at", "email"}, searchable=set())
        rows = get_user_model().objects.filter(
            is_active=True,
            deleted=False,
            account_status=AccountStatusChoices.ACTIVE.value,
            account_type__in=[AccountTypeChoices.System.value, AccountTypeChoices.Internal.value],
        )
        if (search or "").strip():
            rows = rows.filter(
                Q(first_name__icontains=search.strip()) | Q(last_name__icontains=search.strip())
            )
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)
