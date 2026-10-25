import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.exceptions import ValidationError
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils
from apps.workdays import selectors, services
from apps.workdays.inputs import PlanCompletionInput, PlannedWorkDayInput, VoidWorkEntryInput, WorkEntryInput
from apps.workdays.permissions import MANAGE_WORKDAYS
from apps.workdays.types import PlannedWorkDayType, WorkEntryType


class CreateUpdateWorkEntry(graphene.Mutation):
    class Arguments:
        input = WorkEntryInput(required=True)

    Output = Response.get_response_type(WorkEntryType)

    @classmethod
    @has_permission(permissions=[MANAGE_WORKDAYS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        actor = current_user(info)
        if "uid" in input and not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)
        if input.uid is None:
            required = [
                "item_uid",
                "assignment_uid",
                "operator_uid",
                "work_date",
                "mode",
                "actual_base_minutes",
            ]
            if input.mode == "BREAKDOWN":
                required += ["occurred_at", "notes"]
            if input.mode == "RESUME":
                required += ["breakdown_uid"]
            if not input.breakdown_uid:
                required += ["category_uid"]
            required += [
                name for name in ("actual_extension_minutes", "expected_extension_minutes") if name in input
            ]
            if not Utils.empty_and_null_checker(input, required):
                return Response.build_response(code=9005, info=info)
            row = services.create_work_entry(
                actor=actor,
                item_uid=input.item_uid,
                assignment_uid=input.assignment_uid,
                operator_uid=input.operator_uid,
                work_date=input.work_date,
                mode=input.mode,
                actual_base_minutes=input.actual_base_minutes,
                actual_extension_minutes=input.get("actual_extension_minutes", 0),
                category_uid=input.category_uid,
                expected_extension_minutes=input.get("expected_extension_minutes", 0),
                breakdown_uid=input.breakdown_uid,
                occurred_at=input.occurred_at,
                notes=input.get("notes", "") or "",
                complete_plan=input.get("complete_plan", False),
            )
        else:
            if not Utils.empty_and_null_checker(input, ["correction_reason"]):
                return Response.build_response(code=9005, info=info)
            if set(input) - {
                "uid",
                "actual_base_minutes",
                "actual_extension_minutes",
                "notes",
                "correction_reason",
                "assignment_uid",
                "work_date",
                "operator_uid",
                "review_attribution",
            }:
                raise ValidationError(
                    "Use planned-work corrections for expectations; an entry's mode and incident links cannot change."
                )
            required = [
                name
                for name in (
                    "actual_base_minutes",
                    "actual_extension_minutes",
                    "assignment_uid",
                    "operator_uid",
                    "work_date",
                )
                if name in input
            ]
            if not Utils.empty_and_null_checker(input, required):
                return Response.build_response(code=9005, info=info)
            row = services.update_work_entry(
                actor=actor,
                uid=input.uid,
                correction_reason=input.correction_reason,
                actual_base_minutes=input.actual_base_minutes,
                actual_extension_minutes=input.actual_extension_minutes,
                notes=(input.notes or "") if "notes" in input else None,
                assignment_uid=input.assignment_uid,
                work_date=input.work_date,
                operator_uid=input.operator_uid,
                review_attribution=input.review_attribution or False,
            )
        return Response.build_response(code=9001, info=info, data=row)


class CompletePlannedWorkDay(graphene.Mutation):
    class Arguments:
        input = PlanCompletionInput(required=True)

    Output = Response.get_response_type(PlannedWorkDayType)

    @classmethod
    @has_permission(permissions=[MANAGE_WORKDAYS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        row = services.set_plan_completion(actor=current_user(info), uid=input.uid, completed=True)
        row = selectors.planned_days_queryset(actor=current_user(info)).get(pk=row.pk)
        return Response.build_response(code=9001, info=info, data=row)


class ReopenPlannedWorkDay(graphene.Mutation):
    class Arguments:
        input = PlanCompletionInput(required=True)

    Output = Response.get_response_type(PlannedWorkDayType)

    @classmethod
    @has_permission(permissions=[MANAGE_WORKDAYS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["reason"]):
            return Response.build_response(code=9005, info=info)
        row = services.set_plan_completion(
            actor=current_user(info), uid=input.uid, completed=False, reason=input.reason
        )
        row = selectors.planned_days_queryset(actor=current_user(info)).get(pk=row.pk)
        return Response.build_response(code=9001, info=info, data=row)


class VoidWorkEntry(graphene.Mutation):
    class Arguments:
        input = VoidWorkEntryInput(required=True)

    Output = Response.get_response_type(WorkEntryType)

    @classmethod
    @has_permission(permissions=[MANAGE_WORKDAYS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        if not Utils.empty_and_null_checker(input, ["reason"]):
            return Response.build_response(code=9005, info=info)
        row = services.void_work_entry(actor=current_user(info), uid=input.uid, reason=input.reason)
        return Response.build_response(code=9001, info=info, data=row)


class CreateUpdatePlannedWorkDay(graphene.Mutation):
    class Arguments:
        input = PlannedWorkDayInput(required=True)

    Output = Response.get_response_type(PlannedWorkDayType)

    @classmethod
    @has_permission(permissions=[MANAGE_WORKDAYS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        actor = current_user(info)
        if "uid" in input and not Utils.empty_and_null_checker(input, ["uid"]):
            return Response.build_response(code=9005, info=info)
        previous = (
            selectors.planned_days_queryset(actor=actor).filter(uid=input.uid).first() if input.uid else None
        )
        if input.uid and previous is None:
            from apps.core.exceptions import NotFoundError

            raise NotFoundError("Planned day not found.")
        required = [
            name for name in ("item_uid", "planned_date", "category_uid") if previous is None or name in input
        ]
        if not Utils.empty_and_null_checker(input, required):
            return Response.build_response(code=9005, info=info)
        if "expected_extension_minutes" in input and not Utils.empty_and_null_checker(
            input, ["expected_extension_minutes"]
        ):
            return Response.build_response(code=9005, info=info)
        row = services.save_planned_work_day(
            actor=actor,
            uid=input.uid,
            supplied_fields=frozenset(input),
            item_uid=input.get("item_uid", previous.rental_item.uid if previous else None),
            planned_date=input.get("planned_date", previous.planned_date if previous else None),
            category_uid=input.get("category_uid", previous.category.uid if previous else None),
            expected_extension_minutes=input.get(
                "expected_extension_minutes", previous.expected_extension_minutes if previous else 0
            ),
            reason=input.reason or "",
        )
        row = selectors.planned_days_queryset(actor=actor).get(pk=row.pk)
        return Response.build_response(code=9001, info=info, data=row)


class Mutation(graphene.ObjectType):
    create_update_planned_work_day = CreateUpdatePlannedWorkDay.Field()
    create_update_work_entry = CreateUpdateWorkEntry.Field()
    complete_planned_work_day = CompletePlannedWorkDay.Field()
    reopen_planned_work_day = ReopenPlannedWorkDay.Field()
    void_work_entry = VoidWorkEntry.Field()
