"""Customer register queries."""

import graphene
from django.db.models import Q

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.graphql.search import GenericSpecificationSearch
from apps.customers import selectors
from apps.customers.inputs import CustomerFilterInput
from apps.customers.models import Customer
from apps.customers.permissions import VIEW_CUSTOMERS
from apps.customers.types import CustomerType


class Query(graphene.ObjectType):
    get_customer = Response(CustomerType, uid=graphene.UUID(required=True))
    get_customer_pageable = Page(
        CustomerType,
        search_dto=SearchDataDto(required=True),
        filters=CustomerFilterInput(),
    )

    @staticmethod
    @has_permission(permissions=[VIEW_CUSTOMERS])
    @log_errors_and_warnings
    def resolve_get_customer(root, info, uid):
        customer = selectors.get_customer(uid)
        return Response.build_response(code=9001, info=info, data=customer)

    @staticmethod
    @has_permission(permissions=[VIEW_CUSTOMERS])
    @log_errors_and_warnings
    def resolve_get_customer_pageable(root, info, search_dto, filters=None):
        criteria = GenericSpecificationSearch.build_search_filters(
            search_dto,
            model=Customer,
        )
        if filters:
            if filters.uid:
                criteria &= Q(uid=filters.uid)
            if (filters.search or "").strip():
                term = filters.search.strip()
                criteria &= (
                    Q(name__icontains=term)
                    | Q(phone__icontains=term)
                    | Q(email__icontains=term)
                    | Q(address__icontains=term)
                    | Q(tin__icontains=term)
                    | Q(vrn__icontains=term)
                    | Q(representative_name__icontains=term)
                    | Q(representative_phone__icontains=term)
                )

        customers = selectors.customers_queryset(
            criteria,
            include_inactive=bool(filters and filters.include_inactive),
        )
        return Page.build_response(
            code=9001,
            info=info,
            pageable=search_dto.pageable_param,
            data=customers,
        )
