"""Equipment register GraphQL inputs."""

import graphene

from apps.equipments.enums import EquipmentAvailabilityStatusEnum


class EquipmentInput(graphene.InputObjectType):
    uid = graphene.UUID()
    code = graphene.String()
    name = graphene.String()
    model = graphene.String()
    description = graphene.String()
    daily_rate = graphene.Decimal()
    currency = graphene.String()
    active = graphene.Boolean()


class EquipmentFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    search = graphene.String()
    currency_code = graphene.String()
    missing_rate = graphene.Boolean()
    availability_status = EquipmentAvailabilityStatusEnum(
        description=(
            "Filter by operational status at the current time or over the requested availability interval."
        ),
    )
    include_inactive = graphene.Boolean(default_value=False)


class EquipmentUnavailabilityInput(graphene.InputObjectType):
    uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    started_at = graphene.DateTime()
    ended_at = graphene.DateTime()
    reason = graphene.String()
    notes = graphene.String()
