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
    EndRentalInput,
    ExtendRentalInput,
    ReleaseHirePeriodInput,
    RentalInput,
    ReturnRentalItemInput,
)
from apps.rentals.permissions import MANAGE_RENTALS
from apps.rentals.types import HirePeriodType, RentalType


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


class EndRental(graphene.Mutation):
    class Arguments:
        input = EndRentalInput(required=True)

    Output = Response.get_response_type(RentalType)

    @classmethod
    @has_permission(permissions=[MANAGE_RENTALS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["uid", "ended_on"]):
            return Response.build_response(code=9005, info=info)
        rental = services.end_rental(
            actor=current_user(info), uid=input.uid, ended_on=input.ended_on, reason=input.reason or ""
        )
        return Response.build_response(code=9001, info=info, data=rental)


class ReleaseHirePeriod(graphene.Mutation):
    class Arguments:
        input = ReleaseHirePeriodInput(required=True)

    Output = Response.get_response_type(HirePeriodType)

    @classmethod
    @has_permission(permissions=[MANAGE_RENTALS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["uid", "last_day"]):
            return Response.build_response(code=9005, info=info)
        period = services.release_hire_period(
            actor=current_user(info), uid=input.uid, last_day=input.last_day, notes=input.notes or ""
        )
        return Response.build_response(code=9001, info=info, data=period)


class ReturnRentalItem(graphene.Mutation):
    class Arguments:
        input = ReturnRentalItemInput(required=True)

    Output = Response.get_response_type(HirePeriodType)

    @classmethod
    @has_permission(permissions=[MANAGE_RENTALS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["item_uid", "from_date"]):
            return Response.build_response(code=9005, info=info)
        period = services.return_rental_item(
            actor=current_user(info),
            item_uid=input.item_uid,
            from_date=input.from_date,
            equipment_uid=input.equipment_uid,
            notes=input.notes or "",
        )
        return Response.build_response(code=9001, info=info, data=period)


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
            planned_end_date=input.get("planned_end_date"),
            reason=input.reason,
        )
        return Response.build_response(code=9001, info=info, data=rental)


class Mutation(graphene.ObjectType):
    create_update_rental = CreateUpdateRental.Field(
        description="Create or update a rental. permissions=['can_manage_rentals']"
    )
    extend_rental = ExtendRental.Field(
        description="Set or clear an active rental's planned end date; work logs continue past it. permissions=['can_manage_rentals']"
    )
    end_rental = EndRental.Field(description="Record a rental's last day. permissions=['can_manage_rentals']")
    cancel_rental = CancelRental.Field(description="Cancel before work. permissions=['can_manage_rentals']")
    release_hire_period = ReleaseHirePeriod.Field(
        description="End a machine's hire early. permissions=['can_manage_rentals']"
    )
    return_rental_item = ReturnRentalItem.Field(
        description="Put an item's machine or a substitute back on hire. permissions=['can_manage_rentals']"
    )
