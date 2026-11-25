"""Read a rental's work sheet for a month, a custom range or the whole rental."""

import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.worksheets import selectors
from apps.worksheets.permissions import VIEW_WORKDAYS
from apps.worksheets.types import WorksheetType


class Query(graphene.ObjectType):
    get_worksheet = Response(
        WorksheetType,
        rental_uid=graphene.UUID(required=True),
        date_from=graphene.Date(required=True),
        date_to=graphene.Date(required=True),
        description="A rental's work sheet between two dates (at most three years). permissions=['can_view_workdays']",
    )

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_worksheet(root, info, rental_uid, date_from, date_to):
        view = selectors.worksheet_view(
            actor=current_user(info), rental_uid=rental_uid, date_from=date_from, date_to=date_to
        )
        return Response.build_response(code=9001, info=info, data=view)
