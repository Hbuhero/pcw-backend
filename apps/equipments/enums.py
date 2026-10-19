import graphene

from apps.core.enums import BaseEnum


class EquipmentAvailabilityStatusChoices(BaseEnum):
    AVAILABLE = "AVAILABLE"
    UNAVAILABLE = "UNAVAILABLE"


EquipmentAvailabilityStatusEnum = graphene.Enum.from_enum(EquipmentAvailabilityStatusChoices)
