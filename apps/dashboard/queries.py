"""Permission-scoped dashboard projections reuse the owning domain selectors."""

from datetime import datetime, time, timedelta

import graphene
from django.db.models import Count, Q
from django.utils import timezone

from apps.breakdowns import selectors as breakdown_selectors
from apps.core.business import require_permission, validate_pageable
from apps.core.decorators import authenticated, log_errors_and_warnings
from apps.core.exceptions import ValidationError
from apps.core.graphql.context import current_user
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.hooks import resolve_permissions
from apps.equipments.selectors import availability_queryset
from apps.maintenance import selectors as maintenance_selectors
from apps.rentals import selectors as rental_selectors
from apps.rentals.types import RentalType
from apps.worksheets import selectors as sheet_selectors
from apps.worksheets.types import DayWorkType, UnmarkedLineType


def _business_day(work_date):
    start = timezone.make_aware(datetime.combine(work_date, time.min), timezone.get_default_timezone())
    return start, start + timedelta(days=1)


class DashboardSummaryType(graphene.ObjectType):
    active_rentals = graphene.Int()
    working_equipment = graphene.Int(description="Machines with a billable mark on the day.")
    missing_logs = graphene.Int(description="Lines on hire with no mark yet for the day.")
    available_equipment = graphene.Int()
    held_equipment = graphene.Int()
    unavailable_equipment = graphene.Int()
    open_breakdowns = graphene.Int()
    overdue_maintenance = graphene.Int()


class DashboardAttentionType(graphene.ObjectType):
    uid = graphene.UUID()
    label = graphene.String()
    date = graphene.String()
    destination = graphene.String()

    def resolve_label(self, info):
        return getattr(self, "description", None) or getattr(self, "title", None) or self.equipment.code

    def resolve_date(self, info):
        return str(getattr(self, "occurred_at", None) or getattr(self, "due_date", ""))

    def resolve_destination(self, info):
        label = self._meta.app_label
        return (
            f"/breakdowns/{self.uid}"
            if label == "breakdowns"
            else f"/maintenance/{self.uid}"
            if label == "maintenance"
            else f"/work-logs?rental={self.rental.uid}"
        )


class Query(graphene.ObjectType):
    get_dashboard_summary = Response(DashboardSummaryType, work_date=graphene.Date(required=True))
    get_dashboard_active_rental_pageable = Page(RentalType, search_dto=SearchDataDto(required=True))
    get_dashboard_recent_work_pageable = Page(
        DayWorkType, work_date=graphene.Date(required=True), search_dto=SearchDataDto(required=True)
    )
    get_dashboard_unmarked_line_pageable = Page(
        UnmarkedLineType, work_date=graphene.Date(required=True), search_dto=SearchDataDto(required=True)
    )
    get_dashboard_attention_pageable = Page(
        DashboardAttentionType,
        kind=graphene.String(required=True),
        work_date=graphene.Date(required=True),
        search_dto=SearchDataDto(required=True),
    )

    @staticmethod
    @authenticated()
    @log_errors_and_warnings
    def resolve_get_dashboard_summary(root, info, work_date):
        actor = current_user(info)
        permissions = resolve_permissions(actor)
        data = {}
        if "can_view_rentals" in permissions:
            data["active_rentals"] = rental_selectors.rentals_queryset(
                actor=actor, filters=Q(status="ACTIVE")
            ).count()
        if "can_view_workdays" in permissions:
            data.update(
                working_equipment=sheet_selectors.working_equipment_count(actor=actor, day=work_date),
                missing_logs=sheet_selectors.unmarked_lines_queryset(actor=actor, day=work_date).count(),
            )
        if "can_view_equipments" in permissions:
            require_permission(actor=actor, permission="can_view_equipments")
            data.update(
                # Evaluate the work date as a whole business day.
                availability_queryset(*_business_day(work_date)).aggregate(
                    available_equipment=Count("pk", filter=Q(available_for_assignment=True)),
                    held_equipment=Count("pk", filter=Q(on_hire=True)),
                    unavailable_equipment=Count("pk", filter=Q(operationally_ready=False)),
                )
            )
        if "can_view_breakdowns" in permissions:
            data["open_breakdowns"] = breakdown_selectors.breakdowns_queryset(
                actor=actor, filters=Q(resolved_at__isnull=True)
            ).count()
        if "can_view_maintenance" in permissions:
            data["overdue_maintenance"] = maintenance_selectors.maintenance_summary(actor=actor)["overdue"]
        return Response.build_response(code=9001, info=info, data=data)

    @staticmethod
    @authenticated()
    @log_errors_and_warnings
    def resolve_get_dashboard_active_rental_pageable(root, info, search_dto):
        validate_pageable(search_dto, sortable={"id", "created_at", "start_date"}, searchable=set())
        rows = rental_selectors.rentals_queryset(actor=current_user(info), filters=Q(status="ACTIVE"))
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @authenticated()
    @log_errors_and_warnings
    def resolve_get_dashboard_recent_work_pageable(root, info, work_date, search_dto):
        validate_pageable(search_dto, sortable={"id", "created_at", "updated_at"}, searchable=set())
        rows = sheet_selectors.day_marks_queryset(actor=current_user(info), day=work_date)
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @authenticated()
    @log_errors_and_warnings
    def resolve_get_dashboard_unmarked_line_pageable(root, info, work_date, search_dto):
        validate_pageable(search_dto, sortable={"id", "created_at"}, searchable=set())
        rows = sheet_selectors.unmarked_lines_queryset(actor=current_user(info), day=work_date)
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)

    @staticmethod
    @authenticated()
    @log_errors_and_warnings
    def resolve_get_dashboard_attention_pageable(root, info, kind, work_date, search_dto):
        validate_pageable(search_dto, sortable={"id", "created_at"}, searchable=set())
        actor = current_user(info)
        if kind == "BREAKDOWN":
            rows = breakdown_selectors.breakdowns_queryset(actor=actor, filters=Q(resolved_at__isnull=True))
        elif kind == "MAINTENANCE":
            rows = maintenance_selectors.maintenance_queryset(
                actor=actor, filters=Q(status__in=["SCHEDULED", "IN_PROGRESS"], due_date__lt=work_date)
            )
        elif kind == "MISSING":
            rows = sheet_selectors.unmarked_lines_queryset(actor=actor, day=work_date)
        else:
            raise ValidationError("Choose BREAKDOWN, MAINTENANCE or MISSING attention records.")
        return Page.build_response(code=9001, info=info, data=rows, pageable=search_dto.pageable_param)
