"""The register of work sheets, and one rental's sheet for any date range."""

import graphene

from apps.core.business import validate_pageable
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.enums import to_values
from apps.core.graphql.context import current_user
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.worksheets import selectors
from apps.worksheets.inputs import WorksheetFilterInput
from apps.worksheets.permissions import VIEW_WORKDAYS
from apps.worksheets.types import WorksheetSummaryType, WorksheetType

SORTABLE = frozenset({"id", "reference", "status", "start_date", "last_work_on"})


class Query(graphene.ObjectType):
    get_worksheet = Response(
        WorksheetType,
        rental_uid=graphene.UUID(required=True),
        date_from=graphene.Date(required=True),
        date_to=graphene.Date(required=True),
        description="A rental's work sheet between two dates (at most three years). permissions=['can_view_workdays']",
    )
    get_worksheet_pageable = Page(
        WorksheetSummaryType,
        filters=WorksheetFilterInput(),
        search_dto=SearchDataDto(required=True),
        description="Rentals with a work sheet, one row each. permissions=['can_view_workdays']",
    )

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_worksheet_pageable(root, info, search_dto, filters=None):
        validate_pageable(search_dto, sortable=SORTABLE, searchable=set())
        rows = selectors.worksheets_queryset(
            actor=current_user(info),
            search=filters.search if filters else None,
            status=to_values(filters.status) if filters and filters.status else None,
        )
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_worksheet(root, info, rental_uid, date_from, date_to):
        view = selectors.worksheet_view(
            actor=current_user(info), rental_uid=rental_uid, date_from=date_from, date_to=date_to
        )
        return Response.build_response(code=9001, info=info, data=view)
