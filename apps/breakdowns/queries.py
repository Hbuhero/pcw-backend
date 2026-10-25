import graphene
from django.db.models import Q

from apps.breakdowns import selectors
from apps.breakdowns.inputs import BreakdownFilterInput
from apps.breakdowns.permissions import VIEW
from apps.breakdowns.types import BreakdownSummaryType, BreakdownType, RepairUpdateType
from apps.core.business import validate_pageable
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.exceptions import NotFoundError
from apps.core.graphql.context import current_user
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.rentals.types import EquipmentAssignmentType


def _breakdown_filters(filters) -> Q:
    criteria = Q()
    if filters:
        for name, lookup in (
            ("rental_uid", "source_work_entry__planned_work_day__rental_item__rental__uid"),
            ("item_uid", "source_work_entry__planned_work_day__rental_item__uid"),
            ("equipment_uid", "equipment__uid"),
            ("repair_status", "repair_status"),
        ):
            value = getattr(filters, name, None)
            if value is not None:
                criteria &= Q(**{lookup: value})
        if filters.occurred_date:
            criteria &= Q(occurred_at__date=filters.occurred_date)
        if filters.replacement == "active":
            criteria &= Q(has_active_replacement=True)
        elif filters.replacement == "history":
            criteria &= Q(has_replacements=True, has_active_replacement=False)
        elif filters.replacement == "none":
            criteria &= Q(has_replacements=False)
        if filters.needs_readiness is not None:
            criteria &= Q(ready_for_work_at__isnull=filters.needs_readiness)
        if (filters.search or "").strip():
            term = filters.search.strip()
            criteria &= (
                Q(reference__icontains=term)
                | Q(description__icontains=term)
                | Q(equipment__code__icontains=term)
            )
    return criteria


class Query(graphene.ObjectType):
    get_breakdown_assignment_pageable = Page(
        EquipmentAssignmentType, uid=graphene.UUID(required=True), search_dto=SearchDataDto(required=True)
    )
    get_breakdown_summary = Response(BreakdownSummaryType, filters=BreakdownFilterInput())
    get_breakdown = Response(BreakdownType, uid=graphene.UUID(required=True))
    get_breakdown_pageable = Page(
        BreakdownType, search_dto=SearchDataDto(required=True), filters=BreakdownFilterInput()
    )
    get_eligible_breakdown_pageable = Page(
        BreakdownType,
        item_uid=graphene.UUID(required=True),
        work_date=graphene.Date(required=True),
        search_dto=SearchDataDto(required=True),
    )
    get_repair_update_pageable = Page(
        RepairUpdateType, breakdown_uid=graphene.UUID(required=True), search_dto=SearchDataDto(required=True)
    )
    get_repair_update = Response(RepairUpdateType, uid=graphene.UUID(required=True))
    get_work_continuation_context = Response(BreakdownType, breakdown_uid=graphene.UUID(required=True))

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_breakdown(root, info, uid):
        return Response.build_response(
            code=9001, info=info, data=selectors.get_breakdown(actor=current_user(info), uid=uid)
        )

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_work_continuation_context(root, info, breakdown_uid):
        return Response.build_response(
            code=9001, info=info, data=selectors.get_breakdown(actor=current_user(info), uid=breakdown_uid)
        )

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_breakdown_pageable(root, info, search_dto, filters=None):
        validate_pageable(
            search_dto, sortable={"id", "created_at", "occurred_at", "reference"}, searchable=set()
        )
        criteria = _breakdown_filters(filters)
        rows = selectors.breakdowns_queryset(actor=current_user(info), filters=criteria)
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_eligible_breakdown_pageable(root, info, item_uid, work_date, search_dto):
        validate_pageable(search_dto, sortable={"id", "created_at", "occurred_at"}, searchable=set())
        rows = selectors.breakdowns_queryset(
            actor=current_user(info),
            filters=Q(
                source_work_entry__planned_work_day__rental_item__uid=item_uid,
                source_work_entry__planned_work_day__completed_at__isnull=True,
                occurred_at__date__lte=work_date,
            ),
        )
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_repair_update_pageable(root, info, breakdown_uid, search_dto):
        validate_pageable(search_dto, sortable={"id", "created_at", "performed_at"}, searchable=set())
        rows = selectors.repair_updates_queryset(actor=current_user(info), breakdown_uid=breakdown_uid)
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_repair_update(root, info, uid):
        rows = selectors.breakdowns_queryset(actor=current_user(info))
        from apps.breakdowns.models import RepairUpdate

        row = (
            RepairUpdate.objects.filter(uid=uid, breakdown__in=rows)
            .select_related("breakdown", "created_by")
            .first()
        )
        if row is None:
            raise NotFoundError("Repair update not found.")
        return Response.build_response(code=9001, info=info, data=row)

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_breakdown_summary(root, info, filters=None):
        rows = selectors.breakdowns_queryset(actor=current_user(info), filters=_breakdown_filters(filters))
        data = {
            "open": rows.exclude(repair_status="REPAIRED").count(),
            "awaiting": rows.filter(repair_status="OPEN").count(),
            "replacements": rows.filter(has_active_replacement=True).count(),
            "interrupted": rows.filter(
                source_work_entry__planned_work_day__completed_at__isnull=True
            ).count(),
        }
        return Response.build_response(code=9001, info=info, data=data)

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_breakdown_assignment_pageable(root, info, uid, search_dto):
        incident = selectors.get_breakdown(actor=current_user(info), uid=uid)
        validate_pageable(search_dto, sortable={"id", "created_at", "effective_from"}, searchable=set())
        rows = incident.source_work_entry.planned_work_day.rental_item.equipment_assignments.select_related(
            "equipment",
            "rental_item__original_equipment",
            "rental_item__rental",
            "breakdown",
            "replaces_assignment",
        )
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)
