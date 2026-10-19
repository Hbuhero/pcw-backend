import graphene

from apps.billing.services import billing_preview
from apps.billing.types import BillingSummaryType
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.response import Response
from apps.workdays.permissions import VIEW_WORKDAYS


class Query(graphene.ObjectType):
    billing_preview = Response(
        BillingSummaryType,
        rental_uid=graphene.UUID(required=True),
        description="Current provisional rental charge calculation. permissions=['can_view_workdays']",
    )
    completion_review = Response(
        BillingSummaryType,
        rental_uid=graphene.UUID(required=True),
        description="Billing and completion readiness review. permissions=['can_view_workdays']",
    )

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_billing_preview(root, info, rental_uid):
        return Response.build_response(code=9001, info=info, data=billing_preview(rental_uid))

    resolve_completion_review = resolve_billing_preview
