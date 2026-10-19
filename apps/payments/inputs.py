import graphene

from apps.payments.enums import CashAccountTypeEnum


class CashAccountInput(graphene.InputObjectType):
    name = graphene.String()
    account_type = CashAccountTypeEnum()
    currency = graphene.String()


class CashAccountFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    search = graphene.String()
    account_type = CashAccountTypeEnum()
    currency = graphene.String()
    include_inactive = graphene.Boolean(default_value=False)
