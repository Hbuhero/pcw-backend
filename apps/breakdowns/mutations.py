import graphene

from apps.breakdowns import services
from apps.breakdowns.inputs import BreakdownLifecycleInput, CorrectBreakdownInput, RepairUpdateInput
from apps.breakdowns.permissions import MANAGE
from apps.breakdowns.types import BreakdownType
from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils


class RecordRepairUpdate(graphene.Mutation):
    class Arguments:
        input = RepairUpdateInput(required=True)

    Output = Response.get_response_type(BreakdownType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["description", "resulting_status", "currency_code"]):
            return Response.build_response(code=9005, info=info)
        row = services.record_repair_update(
            actor=current_user(info),
            breakdown_uid=input.breakdown_uid,
            performed_at=input.performed_at,
            description=input.description,
            resulting_status=input.resulting_status,
            currency_code=input.currency_code,
            cost_amount=input.cost_amount,
        )
        return Response.build_response(code=9001, info=info, data=row)


class MarkRepairCompleted(graphene.Mutation):
    class Arguments:
        input = RepairUpdateInput(required=True)

    Output = Response.get_response_type(BreakdownType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["description", "currency_code"]):
            return Response.build_response(code=9005, info=info)
        row = services.record_repair_update(
            actor=current_user(info),
            breakdown_uid=input.breakdown_uid,
            performed_at=input.performed_at,
            description=input.description,
            resulting_status="REPAIRED",
            currency_code=input.currency_code,
            cost_amount=input.cost_amount,
        )
        return Response.build_response(code=9001, info=info, data=row)


class MarkEquipmentReady(graphene.Mutation):
    class Arguments:
        input = BreakdownLifecycleInput(required=True)

    Output = Response.get_response_type(BreakdownType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["reason"]):
            return Response.build_response(code=9005, info=info)
        row = services.mark_equipment_ready(
            actor=current_user(info),
            breakdown_uid=input.breakdown_uid,
            ready_at=input.performed_at,
            reason=input.reason,
        )
        return Response.build_response(code=9001, info=info, data=row)


class ReopenBreakdown(graphene.Mutation):
    class Arguments:
        input = BreakdownLifecycleInput(required=True)

    Output = Response.get_response_type(BreakdownType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["reason"]):
            return Response.build_response(code=9005, info=info)
        row = services.reopen_breakdown(
            actor=current_user(info),
            breakdown_uid=input.breakdown_uid,
            reopened_at=input.performed_at,
            reason=input.reason,
        )
        return Response.build_response(code=9001, info=info, data=row)


class CorrectBreakdown(graphene.Mutation):
    class Arguments:
        input = CorrectBreakdownInput(required=True)

    Output = Response.get_response_type(BreakdownType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["description", "reason"]):
            return Response.build_response(code=9005, info=info)
        row = services.correct_breakdown(
            actor=current_user(info), uid=input.uid, description=input.description, reason=input.reason
        )
        return Response.build_response(code=9001, info=info, data=row)


class Mutation(graphene.ObjectType):
    record_repair_update = RecordRepairUpdate.Field()
    mark_repair_completed = MarkRepairCompleted.Field()
    mark_equipment_ready = MarkEquipmentReady.Field()
    reopen_breakdown = ReopenBreakdown.Field()
    correct_breakdown = CorrectBreakdown.Field()
