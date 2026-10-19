import graphene

from apps.core.enums import BaseEnum


class CashAccountTypeChoices(BaseEnum):
    BANK = "BANK"
    CASH = "CASH"
    MOBILE_MONEY = "MOBILE_MONEY"


CashAccountTypeEnum = graphene.Enum.from_enum(CashAccountTypeChoices)
