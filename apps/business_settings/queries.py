"""Currency queries."""

import graphene
from django.db.models import Q

from apps.business_settings import selectors
from apps.business_settings.inputs import CurrencyFilterInput
from apps.business_settings.models import Currency
from apps.business_settings.permissions import VIEW_CURRENCIES
from apps.business_settings.types import CurrencyType
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.graphql.search import GenericSpecificationSearch


class Query(graphene.ObjectType):
    get_currency = Response(CurrencyType, uid=graphene.UUID(required=True))

    get_currency_pageable = Page(
        CurrencyType, search_dto=SearchDataDto(required=True), filters=CurrencyFilterInput()
    )

    @staticmethod
    @has_permission(permissions=[VIEW_CURRENCIES])
    @log_errors_and_warnings
    def resolve_get_currency(root, info, uid):
        return Response.build_response(code=9001, info=info, data=selectors.get_currency(uid))

    @staticmethod
    @has_permission(permissions=[VIEW_CURRENCIES])
    @log_errors_and_warnings
    def resolve_get_currency_pageable(root, info, search_dto, filters=None):
        criteria = GenericSpecificationSearch.build_search_filters(search_dto, model=Currency)
        if filters:
            if filters.uid:
                criteria &= Q(uid=filters.uid)
            if (filters.search or "").strip():
                term = filters.search.strip()
                criteria &= Q(code__icontains=term) | Q(name__icontains=term) | Q(symbol__icontains=term)
        rows = selectors.currencies_queryset(
            criteria, include_inactive=bool(filters and filters.include_inactive)
        )
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)
