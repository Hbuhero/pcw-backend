import graphene

from apps.core.enums import BaseEnum


class RentalPeriodChoices(BaseEnum):
    OPEN_ENDED = "OPEN_ENDED"
    FIXED = "FIXED"


class RentalStatusChoices(BaseEnum):
    ACTIVE = "ACTIVE"
    COMPLETED = "COMPLETED"
    CANCELLED = "CANCELLED"


class OperatorPaymentModeChoices(BaseEnum):
    THROUGH_COMPANY = "THROUGH_COMPANY"
    PAID_ON_SITE = "PAID_ON_SITE"


RentalPeriodEnum = graphene.Enum.from_enum(RentalPeriodChoices)
RentalStatusEnum = graphene.Enum.from_enum(RentalStatusChoices)
OperatorPaymentModeEnum = graphene.Enum.from_enum(OperatorPaymentModeChoices)
