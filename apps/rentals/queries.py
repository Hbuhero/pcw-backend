"""Rental GraphQL reads using the customer register's Page/Response conventions."""

import graphene
from django.db.models import Q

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
from apps.rentals.models import HirePeriod, Rental, RentalItem
from apps.rentals.permissions import VIEW_RENTALS
from apps.rentals.types import HirePeriodType, RentalItemType, RentalSummaryType, RentalType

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
HIRE_PERIOD_FIELDS = frozenset({"id", "uid", "start_date", "end_date", "created_at"})


def _rental_filters(filters: RentalFilterInput | None) -> Q:
    criteria = Q()
    if filters is None:
        return criteria
    for field, lookup in (("uid", "uid"), ("customer_uid", "customer__uid")):
        value = getattr(filters, field, None)
        if value is not None:
            criteria &= Q(**{lookup: value})
    if filters.equipment_uid:
        criteria &= Q(items__equipment__uid=filters.equipment_uid) | Q(
            items__hire_periods__equipment__uid=filters.equipment_uid
        )
    if filters.status is not None:
        criteria &= Q(status=to_values(filters.status))
    if filters.statuses:
        criteria &= Q(status__in=[to_values(value) for value in filters.statuses])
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
            | Q(items__equipment__code__icontains=term)
            | Q(items__equipment__name__icontains=term)
            | Q(items__hire_periods__equipment__code__icontains=term)
            | Q(items__hire_periods__equipment__name__icontains=term)
        )

    validate_date_range(filters.date_from, filters.date_to, allow_future=True)
    if filters.date_from:
        # A rental runs until it is ended; its planned end date is only a note.
        criteria &= Q(ended_on__isnull=True, status="ACTIVE") | Q(ended_on__gte=filters.date_from)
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
    get_hire_period = Response(HirePeriodType, uid=graphene.UUID(required=True))
    get_hire_period_pageable = Page(
        HirePeriodType,
        search_dto=SearchDataDto(required=True),
        item_uid=graphene.UUID(),
        rental_uid=graphene.UUID(),
        equipment_uid=graphene.UUID(),
        work_date=graphene.Date(description="Only periods covering this date."),
    )
    get_rental_summary = Response(RentalSummaryType, filters=RentalFilterInput())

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
    def resolve_get_hire_period(root, info, uid):
        row = selectors.get_hire_period(actor=current_user(info), uid=uid)
        return Response.build_response(code=9001, info=info, data=row)

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_hire_period_pageable(
        root, info, search_dto, item_uid=None, rental_uid=None, equipment_uid=None, work_date=None
    ):
        validate_pageable(search_dto, sortable=HIRE_PERIOD_FIELDS, searchable=HIRE_PERIOD_FIELDS)
        criteria = GenericSpecificationSearch.build_search_filters(search_dto, model=HirePeriod)
        for value, lookup in (
            (item_uid, "rental_item__uid"),
            (rental_uid, "rental_item__rental__uid"),
            (equipment_uid, "equipment__uid"),
        ):
            if value is not None:
                criteria &= Q(**{lookup: value})
        if work_date is not None:
            criteria &= Q(start_date__lte=work_date) & (Q(end_date__isnull=True) | Q(end_date__gte=work_date))
        rows = selectors.hire_periods_queryset(actor=current_user(info), filters=criteria)
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)

    @staticmethod
    @has_permission(permissions=[VIEW_RENTALS])
    @log_errors_and_warnings
    def resolve_get_rental_summary(root, info, filters=None):
        summary = selectors.rental_summary(actor=current_user(info), filters=_rental_filters(filters))
        return Response.build_response(code=9001, info=info, data=summary)
