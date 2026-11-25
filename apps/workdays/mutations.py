import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.exceptions import ValidationError
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.core.utils import Utils
from apps.workdays import selectors, services
from apps.workdays.inputs import VoidWorkEntryInput, WorkDayInput, WorkEntryInput
from apps.workdays.permissions import MANAGE_WORKDAYS
from apps.workdays.types import WorkDayType, WorkEntryType

CORRECTABLE_FIELDS = frozenset(
    {"day_minutes", "night_minutes", "extension_minutes", "equipment_uid", "operator_uid", "notes"}
)


def _expected(value) -> dict[str, int] | None:
    if value is None:
        return None
    return {"day": value.day_minutes, "night": value.night_minutes, "extension": value.extension_minutes}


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
        minutes = [name for name in ("day_minutes", "night_minutes", "extension_minutes") if name in input]
        if input.uid is None:
            required = ["item_uid", "work_date", "equipment_uid", "operator_uid", *minutes]
            if not Utils.empty_and_null_checker(input, required):
                return Response.build_response(code=9005, info=info)
            row = services.create_work_entry(
                actor=actor,
                item_uid=input.item_uid,
                work_date=input.work_date,
                equipment_uid=input.equipment_uid,
                operator_uid=input.operator_uid,
                day_minutes=input.get("day_minutes", 0),
                night_minutes=input.get("night_minutes", 0),
                extension_minutes=input.get("extension_minutes", 0),
                resumes_work_day_uid=input.resumes_work_day_uid,
                expected=_expected(input.expected),
                notes=input.notes or "",
            )
        else:
            supplied = frozenset(input) - {"uid", "correction_reason"}
            if supplied - CORRECTABLE_FIELDS:
                raise ValidationError(
                    "An entry's rental item, date and day cannot change; void it and record it again."
                )
            required = ["correction_reason", *[name for name in supplied if name != "notes"]]
            if not Utils.empty_and_null_checker(input, required):
                return Response.build_response(code=9005, info=info)
            row = services.update_work_entry(
                actor=actor,
                uid=input.uid,
                correction_reason=input.correction_reason,
                supplied_fields=supplied,
                day_minutes=input.day_minutes,
                night_minutes=input.night_minutes,
                extension_minutes=input.extension_minutes,
                equipment_uid=input.equipment_uid,
                operator_uid=input.operator_uid,
                notes=input.notes,
            )
        row = selectors.get_work_entry(actor=actor, uid=row.uid)
        return Response.build_response(code=9001, info=info, data=row)


class SaveWorkDay(graphene.Mutation):
    class Arguments:
        input = WorkDayInput(required=True)

    Output = Response.get_response_type(WorkDayType)

    @classmethod
    @has_permission(permissions=[MANAGE_WORKDAYS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        actor = current_user(info)
        expected = _expected(input.expected)
        row = services.save_work_day(
            actor=actor,
            item_uid=input.item_uid,
            work_date=input.work_date,
            expected_day_minutes=expected["day"],
            expected_night_minutes=expected["night"],
            expected_extension_minutes=expected["extension"],
            notes=input.notes or "",
        )
        row = selectors.get_work_day(actor=actor, uid=row.uid)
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


class Mutation(graphene.ObjectType):
    create_update_work_entry = CreateUpdateWorkEntry.Field(
        description="Record or correct hours. permissions=['can_write_workdays']"
    )
    save_work_day = SaveWorkDay.Field(
        description="Report a day's expected hours, with or without work. permissions=['can_write_workdays']"
    )
    void_work_entry = VoidWorkEntry.Field(description="Void an entry. permissions=['can_write_workdays']")
