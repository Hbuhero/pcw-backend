"""Bounded work registers with the standard Page and Response envelopes."""

import graphene
from django.db.models import Q

from apps.core.business import validate_pageable
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.exceptions import NotFoundError
from apps.core.graphql.context import current_user
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.workdays import selectors
from apps.workdays.inputs import WorkFilterInput
from apps.workdays.permissions import EXPORT_WORKDAYS, VIEW_WORKDAYS
from apps.workdays.types import DailyWorkSummaryType, MissingWorkLogType, PlannedWorkDayType, WorkEntryType


def _entry_filters(filters) -> Q:
    criteria = Q()
    if filters is None:
        return criteria & Q(voided_at__isnull=True)
    if not filters.include_voided:
        criteria &= Q(voided_at__isnull=True)
    for name, lookup in (
        ("uid", "uid"),
        ("work_date", "work_date"),
        ("rental_uid", "planned_work_day__rental_item__rental__uid"),
        ("item_uid", "planned_work_day__rental_item__uid"),
        ("operator_uid", "operator__uid"),
        ("planned_work_day_uid", "planned_work_day__uid"),
        ("category_uid", "planned_work_day__category__uid"),
        ("equipment_uid", "assignment__equipment__uid"),
        ("mode", "mode"),
    ):
        value = getattr(filters, name, None)
        if value is not None:
            criteria &= Q(**{lookup: value})
    if (filters.search or "").strip():
        term = filters.search.strip()
        criteria &= (
            Q(assignment__equipment__code__icontains=term)
            | Q(operator__name__icontains=term)
            | Q(planned_work_day__rental_item__rental__reference__icontains=term)
            | Q(planned_work_day__rental_item__rental__customer__name__icontains=term)
        )
    return criteria


def _item_filters(filters, work_date) -> Q:
    criteria = Q()
    if filters is None:
        return criteria
    if filters.rental_uid:
        criteria &= Q(rental__uid=filters.rental_uid)
    if filters.item_uid:
        criteria &= Q(uid=filters.item_uid)
    if filters.equipment_uid:
        criteria &= Q(original_equipment__uid=filters.equipment_uid) | Q(
            actual_equipment_uid=filters.equipment_uid
        )
    if filters.category_uid:
        criteria &= Q(planned_days__category__uid=filters.category_uid) & (
            Q(planned_days__planned_date=work_date) | Q(planned_days__entries__work_date=work_date)
        )
    if (filters.search or "").strip():
        term = filters.search.strip()
        criteria &= (
            Q(rental__reference__icontains=term)
            | Q(rental__customer__name__icontains=term)
            | Q(original_equipment__code__icontains=term)
            | Q(actual_equipment_code__icontains=term)
            | Q(
                planned_days__entries__work_date=work_date,
                planned_days__entries__operator__name__icontains=term,
            )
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
    get_planned_work_day = Response(PlannedWorkDayType, uid=graphene.UUID(required=True))
    get_planned_work_day_pageable = Page(
        PlannedWorkDayType, search_dto=SearchDataDto(required=True), rental_uid=graphene.UUID()
    )
    get_missing_work_log_pageable = Page(
        MissingWorkLogType,
        work_date=graphene.Date(required=True),
        search_dto=SearchDataDto(required=True),
        filters=WorkFilterInput(),
    )
    get_daily_work_summary = Response(
        DailyWorkSummaryType,
        work_date=graphene.Date(required=True),
        rental_uid=graphene.UUID(),
        filters=WorkFilterInput(),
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
        validate_pageable(
            search_dto,
            sortable={
                "id",
                "created_at",
                "work_date",
                "actual_base_minutes",
                "actual_total_minutes",
                "assignment__equipment__code",
                "planned_work_day__rental_item__rental__reference",
                "operator__name",
                "planned_work_day__category__name",
                "mode",
            },
            searchable=set(),
        )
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
    def resolve_get_planned_work_day(root, info, uid):
        row = selectors.planned_days_queryset(actor=current_user(info), filters=Q(uid=uid)).first()
        if row is None:
            raise NotFoundError("Planned day not found.")
        return Response.build_response(code=9001, info=info, data=row)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_planned_work_day_pageable(root, info, search_dto, rental_uid=None):
        validate_pageable(search_dto, sortable={"id", "created_at", "planned_date"}, searchable=set())
        criteria = Q(rental_item__rental__uid=rental_uid) if rental_uid else Q()
        rows = selectors.planned_days_queryset(actor=current_user(info), filters=criteria)
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @has_permission(permissions=[VIEW_WORKDAYS])
    @log_errors_and_warnings
    def resolve_get_missing_work_log_pageable(root, info, work_date, search_dto, filters=None):
        validate_pageable(search_dto, sortable={"id", "created_at"}, searchable=set())
        criteria = _item_filters(filters, work_date)
        rows = selectors.expected_items_queryset(
            actor=current_user(info), work_date=work_date, filters=criteria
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
            item_filters=_item_filters(filters, work_date),
        )
        return Response.build_response(code=9001, info=info, data=data)
