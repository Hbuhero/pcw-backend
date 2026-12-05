"""Customer register commands exposed through GraphQL."""

import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils
from apps.customers import services
from apps.customers.inputs import CustomerInput
from apps.customers.permissions import MANAGE_CUSTOMERS
from apps.customers.types import CustomerType


class CreateUpdateCustomer(graphene.Mutation):
    class Arguments:
        input = CustomerInput(required=True)

    Output = Response.get_response_type(CustomerType)

    @classmethod
    @has_permission(permissions=[MANAGE_CUSTOMERS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        actor = current_user(info)
        if "uid" in input and not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)
        required = ["name", "phone", "representative_name", "representative_phone"]
        if not Utils.empty_and_null_checker(input, required) or not input.name.strip():
            return Response.build_response(code=9005, info=info)

        if input.uid is None:
            customer = services.create_customer(
                actor=actor,
                name=input.name,
                phone=input.phone,
                email=input.email,
                address=input.address,
                tin=input.tin,
                vrn=input.vrn,
                representative_name=input.representative_name,
                representative_phone=input.representative_phone,
            )
        else:
            customer = services.update_customer(
                actor=actor,
                uid=input.uid,
                name=input.name,
                phone=input.phone,
                email=input.email,
                address=input.address,
                active=input.active,
                tin=input.tin,
                vrn=input.vrn,
                representative_name=input.representative_name,
                representative_phone=input.representative_phone,
            )

        return Response.build_response(code=9001, info=info, data=customer)


class DeleteCustomer(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(CustomerType)

    @classmethod
    @has_permission(permissions=[MANAGE_CUSTOMERS])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        customer = services.delete_customer(actor=current_user(info), uid=uid)
        return Response.build_response(code=9001, info=info, data=customer)


class Mutation(graphene.ObjectType):
    create_update_customer = CreateUpdateCustomer.Field(
        description="Create or update a customer. permissions=['can_manage_customers']"
    )
    delete_customer = DeleteCustomer.Field(
        description="Delete a customer. permissions=['can_manage_customers']"
    )
