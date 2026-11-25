import graphene
from django.db.models import Q

from apps.breakdowns import selectors
from apps.breakdowns.inputs import BreakdownFilterInput
from apps.breakdowns.permissions import VIEW
from apps.breakdowns.types import BreakdownSummaryType, BreakdownType
from apps.core.business import validate_pageable
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response


def _breakdown_filters(filters) -> Q:
    criteria = Q()
    if not filters:
        return criteria
    for name, lookup in (
        ("rental_uid", "work_day__rental_item__rental__uid"),
        ("item_uid", "work_day__rental_item__uid"),
        ("equipment_uid", "equipment__uid"),
    ):
        value = getattr(filters, name, None)
        if value is not None:
            criteria &= Q(**{lookup: value})
    if filters.open is not None:
        criteria &= Q(resolved_at__isnull=filters.open)
    if filters.occurred_date:
        criteria &= Q(occurred_at__date=filters.occurred_date)
    if (filters.search or "").strip():
        term = filters.search.strip()
        criteria &= (
            Q(title__icontains=term)
            | Q(reference__icontains=term)
            | Q(description__icontains=term)
            | Q(equipment__code__icontains=term)
            | Q(equipment__name__icontains=term)
        )
    return criteria


class Query(graphene.ObjectType):
    get_breakdown = Response(BreakdownType, uid=graphene.UUID(required=True))
    get_breakdown_pageable = Page(
        BreakdownType, search_dto=SearchDataDto(required=True), filters=BreakdownFilterInput()
    )
    get_breakdown_summary = Response(BreakdownSummaryType, filters=BreakdownFilterInput())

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
    def resolve_get_breakdown_pageable(root, info, search_dto, filters=None):
        validate_pageable(
            search_dto,
            sortable={"id", "created_at", "occurred_at", "resolved_at", "reference"},
            searchable=set(),
        )
        rows = selectors.breakdowns_queryset(actor=current_user(info), filters=_breakdown_filters(filters))
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW])
    @log_errors_and_warnings
    def resolve_get_breakdown_summary(root, info, filters=None):
        rows = selectors.breakdowns_queryset(actor=current_user(info), filters=_breakdown_filters(filters))
        data = {
            "open": rows.filter(resolved_at__isnull=True).count(),
            "resolved": rows.filter(resolved_at__isnull=False).count(),
            "interrupting_work": rows.filter(resolved_at__isnull=True, work_day__isnull=False).count(),
        }
        return Response.build_response(code=9001, info=info, data=data)
