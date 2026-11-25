import graphene

from apps.breakdowns import services
from apps.breakdowns.inputs import (
    ReplaceBrokenEquipmentInput,
    ReportBreakdownInput,
    ResolveBreakdownInput,
    UpdateBreakdownInput,
)
from apps.breakdowns.permissions import MANAGE
from apps.breakdowns.types import BreakdownType
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils
from apps.rentals.permissions import MANAGE_RENTALS


def _day_work(input) -> dict | None:
    """The interrupted day's hours, when the work log screen records them with the breakdown."""
    if input.item_uid is None:
        return None
    expected = input.expected
    return {
        "item_uid": input.item_uid,
        "operator_uid": input.operator_uid,
        "day_minutes": input.day_minutes or 0,
        "night_minutes": input.night_minutes or 0,
        "extension_minutes": input.extension_minutes or 0,
        "expected": None
        if expected is None
        else {
            "day": expected.day_minutes,
            "night": expected.night_minutes,
            "extension": expected.extension_minutes,
        },
    }


class ReportBreakdown(graphene.Mutation):
    class Arguments:
        input = ReportBreakdownInput(required=True)

    Output = Response.get_response_type(BreakdownType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["title", "description"]):
            return Response.build_response(code=9005, info=info)
        row = services.report_breakdown(
            actor=current_user(info),
            equipment_uid=input.equipment_uid,
            occurred_at=input.occurred_at,
            title=input.title,
            description=input.description,
            work_day_uid=input.work_day_uid,
            work=_day_work(input),
        )
        return Response.build_response(code=9001, info=info, data=row)


class ResolveBreakdown(graphene.Mutation):
    class Arguments:
        input = ResolveBreakdownInput(required=True)

    Output = Response.get_response_type(BreakdownType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if input.repair_cost is not None and not Utils.empty_and_null_checker(input, ["currency_code"]):
            return Response.build_response(code=9005, info=info)
        row = services.resolve_breakdown(
            actor=current_user(info),
            uid=input.uid,
            resolved_at=input.resolved_at,
            repair_notes=input.repair_notes,
            repair_cost=input.repair_cost,
            currency_code=input.currency_code,
        )
        return Response.build_response(code=9001, info=info, data=row)


class UpdateBreakdown(graphene.Mutation):
    class Arguments:
        input = UpdateBreakdownInput(required=True)

    Output = Response.get_response_type(BreakdownType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        supplied = frozenset(input) - {"uid", "currency_code"}
        required = [field for field in ("title", "description") if field in supplied]
        if input.repair_cost is not None:
            required.append("currency_code")
        if not Utils.empty_and_null_checker(input, required):
            return Response.build_response(code=9005, info=info)
        row = services.update_breakdown(
            actor=current_user(info),
            uid=input.uid,
            supplied_fields=supplied,
            title=input.title,
            description=input.description,
            repair_notes=input.repair_notes,
            repair_cost=input.repair_cost,
            currency_code=input.currency_code,
        )
        return Response.build_response(code=9001, info=info, data=row)


class ReplaceBrokenEquipment(graphene.Mutation):
    class Arguments:
        input = ReplaceBrokenEquipmentInput(required=True)

    Output = Response.get_response_type(BreakdownType)

    @classmethod
    @has_permission(permissions=[MANAGE, MANAGE_RENTALS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["reason"]):
            return Response.build_response(code=9005, info=info)
        row = services.replace_broken_equipment(
            actor=current_user(info),
            breakdown_uid=input.breakdown_uid,
            replacement_equipment_uid=input.replacement_equipment_uid,
            from_date=input.from_date,
            reason=input.reason,
        )
        return Response.build_response(code=9001, info=info, data=row)


class Mutation(graphene.ObjectType):
    report_breakdown = ReportBreakdown.Field(
        description="Record a breakdown and start its downtime. permissions=['can_write_breakdowns']"
    )
    resolve_breakdown = ResolveBreakdown.Field(
        description="Mark the machine working again. permissions=['can_write_breakdowns']"
    )
    update_breakdown = UpdateBreakdown.Field(
        description="Correct a breakdown's description or repair record. permissions=['can_write_breakdowns']"
    )
    replace_broken_equipment = ReplaceBrokenEquipment.Field(
        description=(
            "A free machine takes over a broken one's rental item. "
            "permissions=['can_write_breakdowns', 'can_manage_rentals']"
        )
    )
