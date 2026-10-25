"""Rental commands exposed through the standard GraphQL response envelope."""

import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.enums import to_values
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils
from apps.rentals import services
from apps.rentals.inputs import (
    CancelRentalInput,
    CompleteRentalInput,
    EndRentalReplacementInput,
    ExtendRentalInput,
    ReleaseRentalEquipmentInput,
    RentalInput,
    ReplaceRentalEquipmentInput,
)
from apps.rentals.permissions import MANAGE_RENTALS, REPLACE_RENTAL_EQUIPMENT
from apps.rentals.types import EquipmentAssignmentType, RentalType


class CreateUpdateRental(graphene.Mutation):
    class Arguments:
        input = RentalInput(required=True)

    Output = Response.get_response_type(RentalType)

    @classmethod
    @has_permission(permissions=[MANAGE_RENTALS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        actor = current_user(info)
        if "uid" in input and not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)

        if input.uid is None:
            required_fields = [
                "customer_uid",
                "site_name",
                "period_type",
                "start_date",
                "operator_payment_mode",
                "items",
            ]
            if not Utils.empty_and_null_checker(input, required_fields):
                return Response.build_response(code=9005, info=info)
            if not input.items:
                return Response.build_response(code=9005, info=info)
            for item in input.items:
                required_fields = ["equipment_uid"]
                if "currency_code" in item:
                    required_fields.append("currency_code")
                if not Utils.empty_and_null_checker(item, required_fields):
                    return Response.build_response(code=9005, info=info)

            rental = services.create_rental(
                actor=actor,
                customer_uid=input.customer_uid,
                site_name=input.site_name,
                period_type=to_values(input.period_type),
                start_date=input.start_date,
                planned_end_date=input.planned_end_date,
                operator_payment_mode=to_values(input.operator_payment_mode),
                site_address=input.site_address,
                notes=input.notes,
                items=input.items,
            )
        else:
            # Check only supplied fields; omitted fields retain their stored values.
            required_fields = [
                name
                for name in (
                    "customer_uid",
                    "site_name",
                    "period_type",
                    "start_date",
                    "operator_payment_mode",
                    "items",
                )
                if name in input
            ]
            if not Utils.empty_and_null_checker(input, required_fields):
                return Response.build_response(code=9005, info=info)
            for item in input.items or []:
                required_fields = ["uid"]
                if "agreed_daily_rate" in item:
                    required_fields.append("agreed_daily_rate")
                if "currency_code" in item:
                    required_fields.append("currency_code")
                if not Utils.empty_and_null_checker(item, required_fields):
                    return Response.build_response(code=9005, info=info)

            rental = services.update_rental(
                actor=actor,
                uid=input.uid,
                supplied_fields=frozenset(input) - {"uid", "items"},
                customer_uid=input.customer_uid,
                site_name=input.site_name,
                site_address=input.site_address,
                period_type=to_values(input.period_type),
                start_date=input.start_date,
                planned_end_date=input.planned_end_date,
                operator_payment_mode=to_values(input.operator_payment_mode),
                notes=input.notes,
                items=input.items or [],
            )
        return Response.build_response(code=9001, info=info, data=rental)


class CancelRental(graphene.Mutation):
    class Arguments:
        input = CancelRentalInput(required=True)

    Output = Response.get_response_type(RentalType)

    @classmethod
    @has_permission(permissions=[MANAGE_RENTALS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["uid", "reason"]):
            return Response.build_response(code=9005, info=info)
        rental = services.cancel_rental(actor=current_user(info), uid=input.uid, reason=input.reason)
        return Response.build_response(code=9001, info=info, data=rental)


class CompleteRental(graphene.Mutation):
    class Arguments:
        input = CompleteRentalInput(required=True)

    Output = Response.get_response_type(RentalType)

    @classmethod
    @has_permission(permissions=[MANAGE_RENTALS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["uid", "completed_on"]):
            return Response.build_response(code=9005, info=info)
        rental = services.complete_rental(
            actor=current_user(info),
            uid=input.uid,
            completed_on=input.completed_on,
        )
        return Response.build_response(code=9001, info=info, data=rental)


class ReleaseRentalEquipment(graphene.Mutation):
    class Arguments:
        input = ReleaseRentalEquipmentInput(required=True)

    Output = Response.get_response_type(EquipmentAssignmentType)

    @classmethod
    @has_permission(permissions=[MANAGE_RENTALS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["assignment_uid", "released_at"]):
            return Response.build_response(code=9005, info=info)
        assignment = services.release_rental_equipment(
            actor=current_user(info),
            assignment_uid=input.assignment_uid,
            released_at=input.released_at,
        )
        return Response.build_response(code=9001, info=info, data=assignment)


class ReplaceRentalEquipment(graphene.Mutation):
    class Arguments:
        input = ReplaceRentalEquipmentInput(required=True)

    Output = Response.get_response_type(EquipmentAssignmentType)

    @classmethod
    @has_permission(permissions=[REPLACE_RENTAL_EQUIPMENT])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        required_fields = [
            "item_uid",
            "current_assignment_uid",
            "breakdown_uid",
            "replacement_equipment_uid",
            "effective_at",
            "reason",
        ]
        if not Utils.empty_and_null_checker(input, required_fields):
            return Response.build_response(code=9005, info=info)
        assignment = services.replace_rental_equipment(
            actor=current_user(info),
            item_uid=input.item_uid,
            current_assignment_uid=input.current_assignment_uid,
            breakdown_uid=input.breakdown_uid,
            replacement_equipment_uid=input.replacement_equipment_uid,
            effective_at=input.effective_at,
            reason=input.reason,
        )
        return Response.build_response(code=9001, info=info, data=assignment)


class EndRentalReplacement(graphene.Mutation):
    class Arguments:
        input = EndRentalReplacementInput(required=True)

    Output = Response.get_response_type(EquipmentAssignmentType)

    @classmethod
    @has_permission(permissions=[REPLACE_RENTAL_EQUIPMENT])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["assignment_uid", "effective_at", "return_to_original"]):
            return Response.build_response(code=9005, info=info)
        assignment = services.end_rental_replacement(
            actor=current_user(info),
            assignment_uid=input.assignment_uid,
            effective_at=input.effective_at,
            return_to_original=input.return_to_original,
            end_notes=input.end_notes or "",
        )
        return Response.build_response(code=9001, info=info, data=assignment)


class ExtendRental(graphene.Mutation):
    class Arguments:
        input = ExtendRentalInput(required=True)

    Output = Response.get_response_type(RentalType)

    @classmethod
    @has_permission(permissions=[MANAGE_RENTALS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["reason"]):
            return Response.build_response(code=9005, info=info)
        rental = services.extend_rental(
            actor=current_user(info),
            uid=input.uid,
            planned_end_date=input.planned_end_date,
            reason=input.reason,
        )
        return Response.build_response(code=9001, info=info, data=rental)


class Mutation(graphene.ObjectType):
    extend_rental = ExtendRental.Field()
    create_update_rental = CreateUpdateRental.Field(
        description="Create or update a rental. permissions=['can_manage_rentals']"
    )
    cancel_rental = CancelRental.Field(description="Cancel before work. permissions=['can_manage_rentals']")
    complete_rental = CompleteRental.Field(
        description="Requires Phase 10 closure checks. permissions=['can_manage_rentals']"
    )
    release_rental_equipment = ReleaseRentalEquipment.Field(
        description="Record a physical return. permissions=['can_manage_rentals']"
    )
    replace_rental_equipment = ReplaceRentalEquipment.Field(
        description="Requires Phase 11 incident integration. permissions=['can_replace_rental_equipment']"
    )
    end_rental_replacement = EndRentalReplacement.Field(
        description="Requires Phase 11 readiness checks. permissions=['can_replace_rental_equipment']"
    )
