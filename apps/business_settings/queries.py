"""Currency and work-category queries."""

import graphene
from django.db.models import Q

from apps.business_settings import selectors
from apps.business_settings.inputs import CurrencyFilterInput, WorkCategoryFilterInput
from apps.business_settings.models import Currency, WorkCategory
from apps.business_settings.permissions import VIEW_CURRENCIES, VIEW_WORK_CATEGORIES
from apps.business_settings.types import CurrencyType, WorkCategoryType
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.graphql.search import GenericSpecificationSearch


class Query(graphene.ObjectType):
    get_currency = Response(CurrencyType, uid=graphene.UUID(required=True))

    get_currency_pageable = Page(
        CurrencyType, search_dto=SearchDataDto(required=True), filters=CurrencyFilterInput()
    )

    get_work_category = Response(WorkCategoryType, uid=graphene.UUID(required=True))

    get_work_category_pageable = Page(
        WorkCategoryType, search_dto=SearchDataDto(required=True), filters=WorkCategoryFilterInput()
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

    @staticmethod
    @has_permission(permissions=[VIEW_WORK_CATEGORIES])
    @log_errors_and_warnings
    def resolve_get_work_category(root, info, uid):
        return Response.build_response(code=9001, info=info, data=selectors.get_work_category(uid))

    @staticmethod
    @has_permission(permissions=[VIEW_WORK_CATEGORIES])
    @log_errors_and_warnings
    def resolve_get_work_category_pageable(root, info, search_dto, filters=None):
        criteria = GenericSpecificationSearch.build_search_filters(search_dto, model=WorkCategory)
        if filters:
            if filters.uid:
                criteria &= Q(uid=filters.uid)
            if (filters.search or "").strip():
                term = filters.search.strip()
                criteria &= Q(name__icontains=term)
        rows = selectors.work_categories_queryset(
            criteria, include_inactive=bool(filters and filters.include_inactive)
        )
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)
