import graphene
from graphene_django import DjangoObjectType

from apps.operators.models import Operator


class OperatorType(DjangoObjectType):
    created_by_name = graphene.String()
    updated_by_name = graphene.String()

    class Meta:
        model = Operator
        fields = (
            "uid",
            "name",
            "phone",
            "active",
            "deactivated_at",
            "created_at",
            "updated_at",
        )

    def resolve_created_by_name(self, info):
        return self.created_by.get_full_name() if self.created_by_id else ""

    def resolve_updated_by_name(self, info):
        return self.updated_by.get_full_name() if self.updated_by_id else ""


class OperatorUtilisationType(graphene.ObjectType):
    operator_uid = graphene.UUID(required=True)
    date_from = graphene.Date()
    date_to = graphene.Date()
    actual_minutes = graphene.Int(required=True)
