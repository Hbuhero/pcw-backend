"""Operator register commands exposed through GraphQL."""

import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils
from apps.operators import services
from apps.operators.inputs import OperatorInput
from apps.operators.permissions import MANAGE_OPERATORS
from apps.operators.types import OperatorType


class CreateUpdateOperator(graphene.Mutation):
    class Arguments:
        input = OperatorInput(required=True)

    Output = Response.get_response_type(OperatorType)

    @classmethod
    @has_permission(permissions=[MANAGE_OPERATORS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        actor = current_user(info)
        if "uid" in input and not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)
        if not Utils.empty_and_null_checker(input, ["name"]) or not input.name.strip():
            return Response.build_response(code=9005, info=info)

        if input.uid is None:
            row = services.create_operator(
                actor=actor,
                name=input.name,
                phone=input.phone,
                date_of_birth=input.date_of_birth,
                licence_number=input.licence_number,
                next_of_kin_name=input.next_of_kin_name,
                next_of_kin_phone=input.next_of_kin_phone,
                equipment_uids=input.equipment_uids or (),
            )
        else:
            row = services.update_operator(
                actor=actor,
                uid=input.uid,
                name=input.name,
                phone=input.phone,
                active=input.active,
                date_of_birth=input.date_of_birth,
                licence_number=input.licence_number,
                next_of_kin_name=input.next_of_kin_name,
                next_of_kin_phone=input.next_of_kin_phone,
                equipment_uids=input.equipment_uids,
            )

        return Response.build_response(code=9001, info=info, data=row)


class DeleteOperator(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(OperatorType)

    @classmethod
    @has_permission(permissions=[MANAGE_OPERATORS])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        actor = current_user(info)
        return Response.build_response(
            code=9001, info=info, data=services.delete_operator(actor=actor, uid=uid)
        )


class Mutation(graphene.ObjectType):
    create_update_operator = CreateUpdateOperator.Field(
        description="Create or update an operators. permissions=['can_manage_operators']"
    )
    delete_operator = DeleteOperator.Field(
        description="Delete operators. permissions=['can_manage_operators']"
    )
