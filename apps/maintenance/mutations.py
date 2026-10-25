import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils
from apps.maintenance import selectors, services
from apps.maintenance.inputs import MaintenanceTaskInput, MaintenanceTransitionInput
from apps.maintenance.permissions import MANAGE
from apps.maintenance.types import MaintenanceTaskType


class CreateUpdateMaintenanceTask(graphene.Mutation):
    class Arguments:
        input = MaintenanceTaskInput(required=True)

    Output = Response.get_response_type(MaintenanceTaskType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        actor = current_user(info)
        if "uid" in input and not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)
        previous = selectors.get_maintenance_task(actor=actor, uid=input.uid) if input.uid else None
        required = [
            name
            for name in ("equipment_uid", "task_type", "title", "due_date", "currency_code")
            if previous is None or name in input
        ]
        if not Utils.empty_and_null_checker(input, required):
            return Response.build_response(code=9005, info=info)
        row = services.save_maintenance_task(
            actor=actor,
            uid=input.uid,
            supplied_fields=frozenset(input),
            equipment_uid=input.get("equipment_uid", previous.equipment.uid if previous else None),
            task_type=input.get("task_type", previous.task_type if previous else None),
            title=input.get("title", previous.title if previous else None),
            due_date=input.get("due_date", previous.due_date if previous else None),
            currency_code=input.get("currency_code", previous.currency_id if previous else None),
            assignee_uid=input.get(
                "assignee_uid", previous.assignee_user.uid if previous and previous.assignee_user_id else None
            ),
            breakdown_uid=input.get(
                "breakdown_uid", previous.breakdown.uid if previous and previous.breakdown_id else None
            ),
            notes=input.get("notes", previous.notes if previous else "") or "",
        )
        return Response.build_response(code=9001, info=info, data=row)


class StartMaintenance(graphene.Mutation):
    class Arguments:
        input = MaintenanceTransitionInput(required=True)

    Output = Response.get_response_type(MaintenanceTaskType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["uid", "performed_at"]):
            return Response.build_response(code=9005, info=info)
        row = services.transition_maintenance(
            actor=current_user(info),
            uid=input.uid,
            action="START",
            performed_at=input.performed_at,
            reason=input.reason or "",
            performed_work=input.performed_work or "",
            cost_amount=input.cost_amount,
        )
        return Response.build_response(code=9001, info=info, data=row)


class CompleteMaintenance(graphene.Mutation):
    class Arguments:
        input = MaintenanceTransitionInput(required=True)

    Output = Response.get_response_type(MaintenanceTaskType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["uid", "performed_at", "performed_work"]):
            return Response.build_response(code=9005, info=info)
        row = services.transition_maintenance(
            actor=current_user(info),
            uid=input.uid,
            action="COMPLETE",
            performed_at=input.performed_at,
            reason=input.reason or "",
            performed_work=input.performed_work or "",
            cost_amount=input.cost_amount,
        )
        return Response.build_response(code=9001, info=info, data=row)


class CancelMaintenance(graphene.Mutation):
    class Arguments:
        input = MaintenanceTransitionInput(required=True)

    Output = Response.get_response_type(MaintenanceTaskType)

    @classmethod
    @has_permission(permissions=[MANAGE])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["uid", "performed_at", "reason"]):
            return Response.build_response(code=9005, info=info)
        row = services.transition_maintenance(
            actor=current_user(info),
            uid=input.uid,
            action="CANCEL",
            performed_at=input.performed_at,
            reason=input.reason or "",
            performed_work=input.performed_work or "",
            cost_amount=input.cost_amount,
        )
        return Response.build_response(code=9001, info=info, data=row)


class Mutation(graphene.ObjectType):
    create_update_maintenance_task = CreateUpdateMaintenanceTask.Field()
    start_maintenance = StartMaintenance.Field()
    complete_maintenance = CompleteMaintenance.Field()
    cancel_maintenance = CancelMaintenance.Field()
