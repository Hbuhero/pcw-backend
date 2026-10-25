"""Rental GraphQL reads using the customer register's Page/Response conventions."""

from datetime import datetime, time, timedelta

import graphene
from django.db.models import Q
from django.utils import timezone

from apps.core.business import validate_pageable
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.enums import to_values
from apps.core.graphql.context import current_user
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.graphql.search import GenericSpecificationSearch
from apps.core.validators import validate_date_range
from apps.rentals import selectors
from apps.rentals.inputs import RentalFilterInput
from apps.rentals.models import EquipmentAssignment, Rental, RentalItem
from apps.rentals.permissions import VIEW_RENTALS
from apps.rentals.types import (
    EquipmentAssignmentType,
    RentalCompletionReviewType,
    RentalItemType,
    RentalSummaryType,
    RentalType,
)

RENTAL_FIELDS = frozenset(
    {
        "id",
        "uid",
        "reference",
        "site_name",
        "start_date",
        "planned_end_date",
        "status",
        "period_type",
        "created_at",
    }
)
ITEM_FIELDS = frozenset({"id", "uid", "agreed_daily_rate", "currency", "created_at"})
ASSIGNMENT_FIELDS = frozenset(
    {"id", "uid", "effective_from", "effective_until", "equipment_released_at", "created_at"}
)


def _rental_filters(filters: RentalFilterInput | None) -> Q:
    criteria = Q()
    if filters is None:
        return criteria
    for field, lookup in (("uid", "uid"), ("customer_uid", "customer__uid")):
        value = getattr(filters, field, None)
        if value is not None:
            criteria &= Q(**{lookup: value})
    if filters.equipment_uid:
        criteria &= Q(items__original_equipment__uid=filters.equipment_uid) | Q(
            items__equipment_assignments__equipment__uid=filters.equipment_uid
        )
    if filters.status is not None:
        criteria &= Q(status=to_values(filters.status))
    if filters.period_type is not None:
        criteria &= Q(period_type=to_values(filters.period_type))
    if filters.missing_price is not None:
        criteria &= Q(has_missing_price=filters.missing_price)
    if (filters.search or "").strip():
        term = filters.search.strip()
        criteria &= (
            Q(reference__icontains=term)
            | Q(customer__name__icontains=term)
            | Q(site_name__icontains=term)
            | Q(site_address__icontains=term)
            | Q(items__original_equipment__code__icontains=term)
            | Q(items__original_equipment__name__icontains=term)
            | Q(items__equipment_assignments__equipment__code__icontains=term)
            | Q(items__equipment_assignments__equipment__name__icontains=term)
        )

    validate_date_range(filters.date_from, filters.date_to, allow_future=True)
    if filters.date_from:
        criteria &= Q(planned_end_date__isnull=True) | Q(planned_end_date__gte=filters.date_from)
    if filters.date_to:
        criteria &= Q(start_date__lte=filters.date_to)
    return criteria


class Query(graphene.ObjectType):
    get_rental = Response(RentalType, uid=graphene.UUID(required=True))
    get_rental_pageable = Page(
        RentalType, filters=RentalFilterInput(), search_dto=SearchDataDto(required=True)
    )
    get_rental_item = Response(RentalItemType, uid=graphene.UUID(required=True))
    get_rental_item_pageable = Page(
        RentalItemType, rental_uid=graphene.UUID(required=True), search_dto=SearchDataDto(required=True)
    )
    get_equipment_assignment = Response(EquipmentAssignmentType, uid=graphene.UUID(required=True))
    get_equipment_assignment_pageable = Page(
        EquipmentAssignmentType,
        item_uid=graphene.UUID(required=True),
        search_dto=SearchDataDto(required=True),
        work_date=graphene.Date(),
    )
    get_rental_summary = Response(RentalSummaryType, filters=RentalFilterInput())
    get_rental_completion_review = Response(
        RentalCompletionReviewType,
        uid=graphene.UUID(required=True),
        completed_on=graphene.Date(required=True),
    )

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_rental(root, info, uid):
        row = selectors.get_rental(actor=current_user(info), uid=uid)
        return Response.build_response(code=9001, info=info, data=row)

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_rental_pageable(root, info, search_dto, filters=None):
        validate_pageable(search_dto, sortable=RENTAL_FIELDS, searchable=RENTAL_FIELDS)
        criteria = _rental_filters(filters) & GenericSpecificationSearch.build_search_filters(
            search_dto, model=Rental
        )
        rows = selectors.rentals_queryset(actor=current_user(info), filters=criteria)
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_rental_item(root, info, uid):
        row = selectors.get_rental_item(actor=current_user(info), uid=uid)
        return Response.build_response(code=9001, info=info, data=row)

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_rental_item_pageable(root, info, rental_uid, search_dto):
        validate_pageable(search_dto, sortable=ITEM_FIELDS, searchable=ITEM_FIELDS)
        rows = selectors.rental_items_queryset(
            actor=current_user(info),
            rental_uid=rental_uid,
            filters=GenericSpecificationSearch.build_search_filters(search_dto, model=RentalItem),
        )
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_equipment_assignment(root, info, uid):
        row = selectors.get_assignment(actor=current_user(info), uid=uid)
        return Response.build_response(code=9001, info=info, data=row)

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_equipment_assignment_pageable(root, info, item_uid, search_dto, work_date=None):
        validate_pageable(search_dto, sortable=ASSIGNMENT_FIELDS, searchable=ASSIGNMENT_FIELDS)
        rows = selectors.assignments_queryset(
            actor=current_user(info),
            item_uid=item_uid,
            filters=GenericSpecificationSearch.build_search_filters(search_dto, model=EquipmentAssignment),
        )
        if work_date is not None:
            start = timezone.make_aware(datetime.combine(work_date, time.min))
            rows = rows.filter(effective_from__lt=start + timedelta(days=1)).filter(
                Q(effective_until__isnull=True) | Q(effective_until__gt=start)
            )
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_rental_summary(root, info, filters=None):
        summary = selectors.rental_summary(actor=current_user(info), filters=_rental_filters(filters))
        return Response.build_response(code=9001, info=info, data=summary)

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_rental_completion_review(root, info, uid, completed_on):
        review = selectors.completion_review(actor=current_user(info), uid=uid, completed_on=completed_on)
        return Response.build_response(code=9001, info=info, data=review)
