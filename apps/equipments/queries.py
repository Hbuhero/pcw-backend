"""Equipment register, catalogue prices and interval availability queries."""

import graphene
from django.db.models import Q

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.enums import to_values
from apps.core.graphql.pagination import Page, SearchDataDto
from apps.core.graphql.response import Response
from apps.core.graphql.search import GenericSpecificationSearch
from apps.equipments import selectors
from apps.equipments.inputs import EquipmentFilterInput
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.equipments.permissions import VIEW_EQUIPMENTS
from apps.equipments.types import (
    EquipmentAvailabilityType,
    EquipmentType,
    EquipmentUnavailabilityType,
)


def _equipment_filters(search_dto: SearchDataDto, filters: EquipmentFilterInput | None) -> Q:
    criteria = GenericSpecificationSearch.build_search_filters(search_dto, model=Equipment)
    if filters:
        if filters.uid:
            criteria &= Q(uid=filters.uid)
        if (filters.search or "").strip():
            term = filters.search.strip()
            criteria &= Q(code__icontains=term) | Q(name__icontains=term) | Q(description__icontains=term)
        if (filters.currency_code or "").strip():
            criteria &= Q(currency=filters.currency_code.strip().upper())
        if filters.missing_rate is not None:
            missing_rate = Q(daily_rate__isnull=True) | Q(currency__isnull=True) | Q(currency="")
            criteria &= missing_rate if filters.missing_rate else ~missing_rate
        if filters.availability_status is not None:
            criteria &= Q(evaluated_availability_status=to_values(filters.availability_status))
    return criteria


class Query(graphene.ObjectType):
    get_equipment = Response(EquipmentType, uid=graphene.UUID(required=True))
    get_equipment_pageable = Page(
        EquipmentType, search_dto=SearchDataDto(required=True), filters=EquipmentFilterInput()
    )

    get_equipment_unavailability = Response(EquipmentUnavailabilityType, uid=graphene.UUID(required=True))
    get_equipment_unavailability_pageable = Page(
        EquipmentUnavailabilityType,
        equipment_uid=graphene.UUID(required=True),
        date_from=graphene.DateTime(),
        date_to=graphene.DateTime(),
        search_dto=SearchDataDto(required=True),
    )

    get_equipment_availability = Response(
        EquipmentAvailabilityType,
        equipment_uid=graphene.UUID(required=True),
        from_time=graphene.DateTime(required=True, name="from"),
        until=graphene.DateTime(),
    )
    get_equipment_availability_pageable = Page(
        EquipmentAvailabilityType,
        from_time=graphene.DateTime(required=True, name="from"),
        until=graphene.DateTime(),
        filters=EquipmentFilterInput(),
        search_dto=SearchDataDto(required=True),
    )

    @staticmethod
    @has_permission(permissions=[VIEW_EQUIPMENTS])
    @log_errors_and_warnings
    def resolve_get_equipment(root, info, uid):
        return Response.build_response(code=9001, info=info, data=selectors.get_equipment(uid))

    @staticmethod
    @has_permission(permissions=[VIEW_EQUIPMENTS])
    @log_errors_and_warnings
    def resolve_get_equipment_pageable(root, info, search_dto, filters=None):
        rows = selectors.equipments_queryset(
            _equipment_filters(search_dto, filters),
            include_inactive=bool(filters and filters.include_inactive),
        )
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)

    @staticmethod
    @has_permission(permissions=[VIEW_EQUIPMENTS])
    @log_errors_and_warnings
    def resolve_get_equipment_unavailability(root, info, uid):
        return Response.build_response(code=9001, info=info, data=selectors.get_unavailability(uid))

    @staticmethod
    @has_permission(permissions=[VIEW_EQUIPMENTS])
    @log_errors_and_warnings
    def resolve_get_equipment_unavailability_pageable(
        root,
        info,
        equipment_uid,
        search_dto,
        date_from=None,
        date_to=None,
    ):
        rows = selectors.unavailability_queryset(equipment_uid, date_from, date_to).filter(
            GenericSpecificationSearch.build_search_filters(search_dto, model=EquipmentUnavailability)
        )
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)

    @staticmethod
    @has_permission(permissions=[VIEW_EQUIPMENTS])
    @log_errors_and_warnings
    def resolve_get_equipment_availability(root, info, equipment_uid, from_time, until=None):
        row = selectors.get_availability(equipment_uid, from_time, until)
        return Response.build_response(code=9001, info=info, data=row)

    @staticmethod
    @has_permission(permissions=[VIEW_EQUIPMENTS])
    @log_errors_and_warnings
    def resolve_get_equipment_availability_pageable(
        root,
        info,
        from_time,
        search_dto,
        until=None,
        filters=None,
    ):
        criteria = _equipment_filters(search_dto, filters)
        if not (filters and filters.include_inactive):
            criteria &= Q(active=True)
        rows = selectors.availability_queryset(from_time, until, filters=criteria)
        return Page.build_response(code=9001, info=info, pageable=search_dto.pageable_param, data=rows)
