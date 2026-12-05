"""Operator contact and actual-work queries."""

import graphene
from django.db.models import Q

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.graphql.search import GenericSpecificationSearch
from apps.operators import selectors
from apps.operators.inputs import OperatorFilterInput
from apps.operators.models import Operator
from apps.operators.permissions import VIEW_OPERATORS
from apps.operators.types import OperatorType


class Query(graphene.ObjectType):
    get_operator = Response(OperatorType, uid=graphene.UUID(required=True))
    get_operator_pageable = Page(
        OperatorType, search_dto=SearchDataDto(required=True), filters=OperatorFilterInput()
    )

    @staticmethod
    @has_permission(permissions=[VIEW_OPERATORS])
    @log_errors_and_warnings
    def resolve_get_operator(root, info, uid):
        return Response.build_response(code=9001, info=info, data=selectors.get_operator(uid))

    @staticmethod
    @has_permission(permissions=[VIEW_OPERATORS])
    @log_errors_and_warnings
    def resolve_get_operator_pageable(root, info, search_dto, filters=None):
        criteria = GenericSpecificationSearch.build_search_filters(search_dto, model=Operator)
        if filters:
            if filters.uid:
                criteria &= Q(uid=filters.uid)
            if filters.equipment_uid:
                # One filter() call so the join only sees live links: no duplicate rows.
                criteria &= Q(
                    equipment_links__equipment__uid=filters.equipment_uid, equipment_links__deleted=False
                )
            if (filters.search or "").strip():
                term = filters.search.strip()
                criteria &= (
                    Q(name__icontains=term) | Q(phone__icontains=term) | Q(licence_number__icontains=term)
                )
        rows = selectors.operators_queryset(
            criteria, include_inactive=bool(filters and filters.include_inactive)
        )
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)
