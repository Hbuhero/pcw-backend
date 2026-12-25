"""Equipment commands exposed through GraphQL."""

import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils
from apps.equipments import services
from apps.equipments.inputs import EquipmentInput, EquipmentUnavailabilityInput
from apps.equipments.permissions import MANAGE_EQUIPMENTS
from apps.equipments.types import EquipmentType, EquipmentUnavailabilityType


class CreateUpdateEquipment(graphene.Mutation):
    class Arguments:
        input = EquipmentInput(required=True)

    Output = Response.get_response_type(EquipmentType)

    @classmethod
    @has_permission(permissions=[MANAGE_EQUIPMENTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        actor = current_user(info)
        if "uid" in input and not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)
        if input.uid is None:
            if not Utils.empty_and_null_checker(input, ["code", "name", "model"]):
                return Response.build_response(code=9005, info=info)
            if not input.code.strip() or not input.name.strip() or not input.model.strip():
                return Response.build_response(code=9005, info=info)

            row = services.create_equipment(
                actor=actor,
                code=input.code,
                name=input.name,
                model=input.model,
                description=input.description,
                daily_rate=input.daily_rate,
                currency=input.currency,
            )
        else:
            row = services.update_equipment(
                actor=actor,
                uid=input.uid,
                code=input.code,
                name=input.name,
                model=input.model,
                description=input.description,
                active=input.active,
                daily_rate=input.daily_rate,
                currency=input.currency,
                supplied_fields=frozenset(input),
            )

        return Response.build_response(code=9001, info=info, data=row)


class CreateUpdateEquipmentUnavailability(graphene.Mutation):
    class Arguments:
        input = EquipmentUnavailabilityInput(required=True)

    Output = Response.get_response_type(EquipmentUnavailabilityType)

    @classmethod
    @has_permission(permissions=[MANAGE_EQUIPMENTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if "uid" in input and not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)
        if not Utils.empty_and_null_checker(input, ["equipment_uid", "started_at", "reason"]):
            return Response.build_response(code=9005, info=info)

        if input.uid is None:
            row = services.create_equipment_unavailability(
                actor=current_user(info),
                equipment_uid=input.equipment_uid,
                started_at=input.started_at,
                ended_at=input.ended_at,
                reason=input.reason,
                notes=input.notes,
            )
        else:
            row = services.update_equipment_unavailability(
                actor=current_user(info),
                uid=input.uid,
                equipment_uid=input.equipment_uid,
                started_at=input.started_at,
                ended_at=input.ended_at,
                reason=input.reason,
                notes=input.notes,
                supplied_fields=frozenset(input),
            )

        return Response.build_response(code=9001, info=info, data=row)


class EndEquipmentUnavailability(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)
        ended_at = graphene.DateTime(required=True)
        reason = graphene.String(required=True)

    Output = Response.get_response_type(EquipmentUnavailabilityType)

    @classmethod
    @has_permission(permissions=[MANAGE_EQUIPMENTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid, ended_at, reason):
        row = services.end_equipment_unavailability(
            actor=current_user(info),
            uid=uid,
            ended_at=ended_at,
            reason=reason,
        )
        return Response.build_response(code=9001, info=info, data=row)


class DeleteEquipment(graphene.Mutation):
    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(EquipmentType)

    @classmethod
    @has_permission(permissions=[MANAGE_EQUIPMENTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        actor = current_user(info)
        return Response.build_response(
            code=9001, info=info, data=services.delete_equipment(actor=actor, uid=uid)
        )


class Mutation(graphene.ObjectType):
    create_update_equipment = CreateUpdateEquipment.Field(
        description="Create or update equipments. permissions=['can_manage_equipments']"
    )
    create_update_equipment_unavailability = CreateUpdateEquipmentUnavailability.Field(
        description="Create or correct a manual block. permissions=['can_manage_equipments']"
    )
    end_equipment_unavailability = EndEquipmentUnavailability.Field(
        description="End a manual block. permissions=['can_manage_equipments']"
    )
    delete_equipment = DeleteEquipment.Field(
        description="Delete equipments. permissions=['can_manage_equipments']"
    )
