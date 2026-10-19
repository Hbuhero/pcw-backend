import graphene
from graphene_django import DjangoObjectType

from apps.business_settings.models import Currency, WorkCategory


class CurrencyType(DjangoObjectType):
    created_by_name = graphene.String()
    updated_by_name = graphene.String()

    class Meta:
        model = Currency
        fields = (
            "uid",
            "code",
            "name",
            "symbol",
            "decimal_places",
            "active",
            "created_at",
            "updated_at",
        )

    def resolve_created_by_name(self, info):
        return self.created_by.get_full_name() if self.created_by_id else ""

    def resolve_updated_by_name(self, info):
        return self.updated_by.get_full_name() if self.updated_by_id else ""


class WorkCategoryType(DjangoObjectType):
    class Meta:
        model = WorkCategory
        fields = (
            "uid",
            "name",
            "minimum_base_minutes",
            "maximum_base_minutes",
            "active",
            "created_at",
            "updated_at",
        )
