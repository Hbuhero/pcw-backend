"""GraphQL output types for customers."""

import graphene
from graphene_django import DjangoObjectType

from apps.customers.models import Customer


class CustomerType(DjangoObjectType):
    created_by_name = graphene.String()
    updated_by_name = graphene.String()

    class Meta:
        model = Customer
        fields = (
            "uid",
            "name",
            "phone",
            "email",
            "address",
            "tin",
            "vrn",
            "representative_name",
            "representative_phone",
            "active",
            "deleted",
            "created_at",
            "updated_at",
        )

    def resolve_created_by_name(self, info) -> str:
        return self.created_by.get_full_name() if self.created_by_id else ""

    def resolve_updated_by_name(self, info) -> str:
        return self.updated_by.get_full_name() if self.updated_by_id else ""
