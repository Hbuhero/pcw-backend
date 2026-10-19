import graphene
from graphene_django import DjangoObjectType

from apps.payments.enums import CashAccountTypeEnum
from apps.payments.models import CashAccount


class CashAccountType(DjangoObjectType):
    account_type = CashAccountTypeEnum()
    created_by_name = graphene.String()
    updated_by_name = graphene.String()

    class Meta:
        model = CashAccount
        fields = ("uid", "name", "currency", "is_active", "created_at", "updated_at")

    def resolve_created_by_name(self, info):
        return self.created_by.get_full_name() if self.created_by_id else ""

    def resolve_updated_by_name(self, info):
        return self.updated_by.get_full_name() if self.updated_by_id else ""
