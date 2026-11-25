"""Bounded work registers with the standard Page and Response envelopes."""

import graphene
from django.db.models import Q

from apps.core.business import validate_pageable
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.validators import validate_date_range
from apps.workdays import selectors
from apps.workdays.inputs import WorkFilterInput
from apps.workdays.permissions import EXPORT_WORKDAYS, VIEW_WORKDAYS
from apps.workdays.types import (
    DailyWorkSummaryType,
    MissingWorkLogType,
    WorkDayType,
    WorkEntryType,
    WorkTotalsType,
)

ENTRY_SORTABLE = frozenset(
    {
        "id",
        "created_at",
        "work_date",
        "day_minutes",
        "night_minutes",
        "extension_minutes",
        "total_minutes",
        "equipment__code",
        "work_day__rental_item__rental__reference",
        "operator__name",
        "kind",
    }
)


def _entry_filters(filters) -> Q:
    if filters is None:
        return Q(voided_at__isnull=True)
    criteria = Q() if filters.include_voided else Q(voided_at__isnull=True)
    for name, lookup in (
        ("uid", "uid"),
        ("work_date", "work_date"),
        ("rental_uid", "work_day__rental_item__rental__uid"),
        ("item_uid", "work_day__rental_item__uid"),
        ("work_day_uid", "work_day__uid"),
        ("operator_uid", "operator__uid"),
        ("equipment_uid", "equipment__uid"),
        ("kind", "kind"),
    ):
        value = getattr(filters, name, None)
        if value is not None:
            criteria &= Q(**{lookup: value})
    validate_date_range(filters.date_from, filters.date_to)
    if filters.date_from:
        criteria &= Q(work_date__gte=filters.date_from)
    if filters.date_to:
        criteria &= Q(work_date__lte=filters.date_to)
    if (filters.search or "").strip():
        term = filters.search.strip()
        criteria &= (
            Q(equipment__code__icontains=term)
            | Q(operator__name__icontains=term)
            | Q(work_day__rental_item__rental__reference__icontains=term)
            | Q(work_day__rental_item__rental__customer__name__icontains=term)
        )
    return criteria


def _day_filters(filters) -> Q:
    criteria = Q()
    if filters is None:
        return criteria
    for name, lookup in (
        ("uid", "uid"),
        ("work_date", "work_date"),
        ("rental_uid", "rental_item__rental__uid"),
        ("item_uid", "rental_item__uid"),
        ("equipment_uid", "entries__equipment__uid"),
    ):
        value = getattr(filters, name, None)
        if value is not None:
            criteria &= Q(**{lookup: value})
    validate_date_range(filters.date_from, filters.date_to)
    if filters.date_from:
        criteria &= Q(work_date__gte=filters.date_from)
    if filters.date_to:
        criteria &= Q(work_date__lte=filters.date_to)
    return criteria


def _item_filters(filters) -> Q:
    criteria = Q()
    if filters is None:
        return criteria
    if filters.rental_uid:
        criteria &= Q(rental__uid=filters.rental_uid)
    if filters.item_uid:
        criteria &= Q(uid=filters.item_uid)
    if filters.equipment_uid:
        criteria &= Q(equipment__uid=filters.equipment_uid) | Q(
            hire_periods__equipment__uid=filters.equipment_uid
        )
    if (filters.search or "").strip():
        term = filters.search.strip()
        criteria &= (
            Q(rental__reference__icontains=term)
            | Q(rental__customer__name__icontains=term)
            | Q(equipment__code__icontains=term)
            | Q(hire_periods__equipment__code__icontains=term)
        )
    return criteria


class Query(graphene.ObjectType):
    get_work_entry = Response(WorkEntryType, uid=graphene.UUID(required=True))
    get_work_entry_pageable = Page(
        WorkEntryType, search_dto=SearchDataDto(required=True), filters=WorkFilterInput()
    )
    get_work_entry_export_pageable = Page(
        WorkEntryType, search_dto=SearchDataDto(required=True), filters=WorkFilterInput()
    )
    get_work_day = Response(WorkDayType, uid=graphene.UUID(required=True))
    get_work_day_pageable = Page(
        WorkDayType, search_dto=SearchDataDto(required=True), filters=WorkFilterInput()
    )
    get_interrupted_work_day_pageable = Page(
        WorkDayType, item_uid=graphene.UUID(required=True), search_dto=SearchDataDto(required=True)
    )
    get_missing_work_log_pageable = Page(
        MissingWorkLogType,
        work_date=graphene.Date(required=True),
        search_dto=SearchDataDto(required=True),
        filters=WorkFilterInput(),
        include_logged=graphene.Boolean(default_value=False),
    )
    get_daily_work_summary = Response(
        DailyWorkSummaryType,
        work_date=graphene.Date(required=True),
        rental_uid=graphene.UUID(),
        filters=WorkFilterInput(),
    )
    get_work_totals = Response(
        WorkTotalsType,
        rental_uid=graphene.UUID(),
        item_uid=graphene.UUID(),
        date_from=graphene.Date(),
        date_to=graphene.Date(),
    )

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_work_entry(root, info, uid):
        return Response.build_response(
            code=9001, info=info, data=selectors.get_work_entry(actor=current_user(info), uid=uid)
        )

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_work_entry_pageable(root, info, search_dto, filters=None):
        validate_pageable(search_dto, sortable=ENTRY_SORTABLE, searchable=set())
        rows = selectors.work_entries_queryset(actor=current_user(info), filters=_entry_filters(filters))
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[EXPORT_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_work_entry_export_pageable(root, info, search_dto, filters=None):
        validate_pageable(search_dto, sortable={"id", "created_at", "work_date"}, searchable=set())
        rows = selectors.work_entries_queryset(actor=current_user(info), filters=_entry_filters(filters))
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_work_day(root, info, uid):
        return Response.build_response(
            code=9001, info=info, data=selectors.get_work_day(actor=current_user(info), uid=uid)
        )

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_work_day_pageable(root, info, search_dto, filters=None):
        validate_pageable(search_dto, sortable={"id", "created_at", "work_date"}, searchable=set())
        rows = selectors.work_days_queryset(actor=current_user(info), filters=_day_filters(filters))
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_interrupted_work_day_pageable(root, info, item_uid, search_dto):
        validate_pageable(search_dto, sortable={"id", "created_at", "work_date"}, searchable=set())
        rows = selectors.interrupted_days_queryset(actor=current_user(info), item_uid=item_uid)
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_missing_work_log_pageable(
        root, info, work_date, search_dto, filters=None, include_logged=False
    ):
        validate_pageable(search_dto, sortable={"id", "created_at"}, searchable=set())
        rows = selectors.missing_logs_queryset(
            actor=current_user(info),
            work_date=work_date,
            missing_only=not include_logged,
            filters=_item_filters(filters),
        )
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_daily_work_summary(root, info, work_date, rental_uid=None, filters=None):
        data = selectors.daily_summary(
            actor=current_user(info),
            work_date=work_date,
            rental_uid=rental_uid,
            entry_filters=_entry_filters(filters),
            item_filters=_item_filters(filters),
        )
        return Response.build_response(code=9001, info=info, data=data)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_work_totals(root, info, rental_uid=None, item_uid=None, date_from=None, date_to=None):
        validate_date_range(date_from, date_to)
        data = selectors.work_totals(
            actor=current_user(info),
            rental_uid=rental_uid,
            item_uid=item_uid,
            date_from=date_from,
            date_to=date_to,
        )
        return Response.build_response(code=9001, info=info, data=data)
