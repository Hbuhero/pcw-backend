import graphene
from django.db.models import Q

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.graphql.search import GenericSpecificationSearch
from apps.payments import selectors
from apps.payments.inputs import CashAccountFilterInput
from apps.payments.models import CashAccount
from apps.payments.permissions import VIEW_CASH_ACCOUNTS
from apps.payments.types import CashAccountType


def _filters(search_dto, filtering) -> Q:
    filters = GenericSpecificationSearch.build_search_filters(search_dto, model=CashAccount)
    if filtering is not None:
        if filtering.uid:
            filters &= Q(uid=filtering.uid)
        if filtering.account_type:
            filters &= Q(account_type=getattr(filtering.account_type, "value", filtering.account_type))
        if filtering.currency:
            filters &= Q(currency__iexact=filtering.currency.strip())
        search = (filtering.search or "").strip()
        if search:
            filters &= Q(name__icontains=search)
    return filters


class Query(graphene.ObjectType):
    cash_account = Response(
        CashAccountType,
        uid=graphene.UUID(required=True),
        description="One cash account. permissions=['can_view_cash_accounts']",
    )
    cash_accounts_pageable = Page(
        CashAccountType,
        search_dto=SearchDataDto(required=True),
        filtering=CashAccountFilterInput(),
        description="Paginated cash-account register. permissions=['can_view_cash_accounts']",
    )

    @staticmethod
    @has_permission(permissions=[VIEW_CASH_ACCOUNTS])
    @log_errors_and_warnings
    def resolve_cash_account(root, info, uid):
        return Response.build_response(code=9001, info=info, data=selectors.get_cash_account(uid))

    @staticmethod
    @has_permission(permissions=[VIEW_CASH_ACCOUNTS])
    @log_errors_and_warnings
    def resolve_cash_accounts_pageable(root, info, search_dto, filtering=None):
        include_inactive = bool(filtering and filtering.include_inactive)
        rows = selectors.cash_accounts_queryset(
            _filters(search_dto, filtering), include_inactive=include_inactive
        )
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)
