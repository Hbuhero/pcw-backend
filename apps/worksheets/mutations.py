"""Work sheet commands. Each answers the sheet's new revision; the editor then reloads.

The dialog commands share one shape — validate, call the service, answer the revision —
so they are declared as a table and built by ``_command`` rather than written out
fifteen times. Decorator order is the house rule: classmethod → permission → logging.
"""

from collections.abc import Callable

import graphene

from apps.core.decorators import has_permission, log_errors_and_warnings
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.worksheets import services
from apps.worksheets.inputs import (
    AddWorksheetMachineInput,
    ClearWorksheetMonthInput,
    ClearWorksheetOffHireRangeInput,
    LogWorksheetTripInput,
    MoveWorksheetSiteInput,
    RecordWorksheetBackOnHireInput,
    RecordWorksheetOffHireInput,
    ReplaceWorksheetMachineInput,
    SaveWorksheetCellsInput,
    SetWorksheetExtraHourRateInput,
    SetWorksheetExtraHoursDayInput,
    SetWorksheetRemarkInput,
    WorksheetMachineInput,
    WorksheetRecordInput,
)
from apps.worksheets.permissions import MANAGE_WORKDAYS
from apps.worksheets.types import WorksheetRevisionType

PERMISSION_NOTE = " permissions=['can_write_workdays']"
RATE_NOTE = " permissions=['can_write_workdays', 'can_manage_rentals']"


class SaveWorksheetCells(graphene.Mutation):
    class Arguments:
        input = SaveWorksheetCellsInput(required=True)

    Output = Response.get_response_type(WorksheetRevisionType)

    @classmethod
    @has_permission(permissions=[MANAGE_WORKDAYS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        sheet = services.save_cells(
            actor=current_user(info),
            rental_uid=input.rental_uid,
            expected_revision=input.expected_revision,
            marks=[
                {
                    "item_uid": row.item_uid,
                    "equipment_uid": row.equipment_uid,
                    "work_date": row.work_date,
                    "mark": row.mark.value if hasattr(row.mark, "value") else row.mark,
                }
                for row in input.marks or []
            ],
            extra_hours=[
                {"item_uid": row.item_uid, "work_date": row.work_date, "hours": row.hours}
                for row in input.extra_hours or []
            ],
            rates=[{"item_uid": row.item_uid, "daily_rate": row.daily_rate} for row in input.rates or []],
        )
        return Response.build_response(code=9001, info=info, data=sheet)


def _command(name: str, input_type, call: Callable) -> type[graphene.Mutation]:
    """A mutation that passes its input to ``call(actor, input)`` and answers the revision."""

    def mutate(cls, root, info, input):
        sheet = call(
            current_user(info),
            input,
            {"rental_uid": input.rental_uid, "expected_revision": input.get("expected_revision")},
        )
        return Response.build_response(code=9001, info=info, data=sheet)

    mutate = classmethod(has_permission(permissions=[MANAGE_WORKDAYS])(log_errors_and_warnings(mutate)))
    arguments = type("Arguments", (), {"input": input_type(required=True)})
    return type(
        name,
        (graphene.Mutation,),
        {
            "Arguments": arguments,
            "Output": Response.get_response_type(WorksheetRevisionType),
            "mutate": mutate,
        },
    )


SetWorksheetRemark = _command(
    "SetWorksheetRemark",
    SetWorksheetRemarkInput,
    lambda actor, i, sheet: services.set_remark(
        actor=actor, **sheet, item_uid=i.get("item_uid"), work_date=i.work_date, text=i.text
    ),
)
SetWorksheetExtraHoursDay = _command(
    "SetWorksheetExtraHoursDay",
    SetWorksheetExtraHoursDayInput,
    lambda actor, i, sheet: services.set_extra_hours_day(
        actor=actor,
        **sheet,
        item_uid=i.item_uid,
        work_date=i.work_date,
        hours=i.hours,
        day_price=i.get("day_price"),
        hour_price=i.get("hour_price"),
    ),
)
SetWorksheetExtraHourRate = _command(
    "SetWorksheetExtraHourRate",
    SetWorksheetExtraHourRateInput,
    lambda actor, i, sheet: services.set_extra_hour_rate(
        actor=actor, **sheet, item_uid=i.item_uid, rate=i.get("rate")
    ),
)
AddWorksheetMachine = _command(
    "AddWorksheetMachine",
    AddWorksheetMachineInput,
    lambda actor, i, sheet: services.add_machine(
        actor=actor,
        **sheet,
        equipment_uid=i.equipment_uid,
        daily_rate=i.get("daily_rate"),
        start_date=i.start_date,
    ),
)
ReplaceWorksheetMachine = _command(
    "ReplaceWorksheetMachine",
    ReplaceWorksheetMachineInput,
    lambda actor, i, sheet: services.replace_machine(
        actor=actor, **sheet, item_uid=i.item_uid, equipment_uid=i.equipment_uid, start_date=i.start_date
    ),
)
ActivateWorksheetMachine = _command(
    "ActivateWorksheetMachine",
    WorksheetMachineInput,
    lambda actor, i, sheet: services.activate_machine(
        actor=actor, **sheet, item_uid=i.item_uid, equipment_uid=i.equipment_uid
    ),
)
MarkWorksheetMachineReturned = _command(
    "MarkWorksheetMachineReturned",
    WorksheetMachineInput,
    lambda actor, i, sheet: services.mark_machine_returned(
        actor=actor, **sheet, item_uid=i.item_uid, equipment_uid=i.equipment_uid
    ),
)
RemoveWorksheetMachine = _command(
    "RemoveWorksheetMachine",
    WorksheetMachineInput,
    lambda actor, i, sheet: services.remove_machine(
        actor=actor, **sheet, item_uid=i.item_uid, equipment_uid=i.equipment_uid
    ),
)
RecordWorksheetOffHire = _command(
    "RecordWorksheetOffHire",
    RecordWorksheetOffHireInput,
    lambda actor, i, sheet: services.record_off_hire(
        actor=actor,
        **sheet,
        item_uid=i.item_uid,
        last_day_on_site=i.last_day_on_site,
        back_on_site=i.get("back_on_site"),
    ),
)
RecordWorksheetBackOnHire = _command(
    "RecordWorksheetBackOnHire",
    RecordWorksheetBackOnHireInput,
    lambda actor, i, sheet: services.record_back_on_hire(
        actor=actor, **sheet, item_uid=i.item_uid, back_on_site=i.back_on_site
    ),
)
DeleteWorksheetOffHire = _command(
    "DeleteWorksheetOffHire",
    WorksheetRecordInput,
    lambda actor, i, sheet: services.delete_off_hire(actor=actor, **sheet, off_hire_uid=i.uid),
)
ClearWorksheetOffHireRange = _command(
    "ClearWorksheetOffHireRange",
    ClearWorksheetOffHireRangeInput,
    lambda actor, i, sheet: services.clear_off_hire_range(
        actor=actor, **sheet, item_uid=i.item_uid, date_from=i.date_from, date_to=i.date_to
    ),
)
MoveWorksheetSite = _command(
    "MoveWorksheetSite",
    MoveWorksheetSiteInput,
    lambda actor, i, sheet: services.move_site(
        actor=actor,
        **sheet,
        item_uid=i.item_uid,
        equipment_uid=i.equipment_uid,
        moved_on=i.moved_on,
        site_name=i.site_name,
    ),
)
LogWorksheetTrip = _command(
    "LogWorksheetTrip",
    LogWorksheetTripInput,
    lambda actor, i, sheet: services.log_trip(
        actor=actor,
        **sheet,
        trip_date=i.trip_date,
        equipment_uid=i.equipment_uid,
        trip_count=i.trip_count,
        price_per_trip=i.price_per_trip,
        origin=i.origin,
        destination=i.destination,
    ),
)
DeleteWorksheetTrip = _command(
    "DeleteWorksheetTrip",
    WorksheetRecordInput,
    lambda actor, i, sheet: services.delete_trip(actor=actor, **sheet, trip_uid=i.uid),
)
ClearWorksheetMonth = _command(
    "ClearWorksheetMonth",
    ClearWorksheetMonthInput,
    lambda actor, i, sheet: services.clear_month(actor=actor, **sheet, year=i.year, month=i.month),
)


class Mutation(graphene.ObjectType):
    save_worksheet_cells = SaveWorksheetCells.Field(
        description="Save the grid's day marks, extra hours and daily rates together."
        " Rates also need can_manage_rentals." + PERMISSION_NOTE
    )
    set_worksheet_remark = SetWorksheetRemark.Field(
        description="Write or clear a day remark." + PERMISSION_NOTE
    )
    set_worksheet_extra_hours_day = SetWorksheetExtraHoursDay.Field(
        description="Set a day's hours and, optionally, its own price per hour or flat charge."
        + PERMISSION_NOTE
    )
    set_worksheet_extra_hour_rate = SetWorksheetExtraHourRate.Field(
        description="Set a line's price per hour." + RATE_NOTE
    )
    add_worksheet_machine = AddWorksheetMachine.Field(
        description="Hire another machine on the rental with its own line." + RATE_NOTE
    )
    replace_worksheet_machine = ReplaceWorksheetMachine.Field(
        description="A replacement machine continues a line from a date." + RATE_NOTE
    )
    activate_worksheet_machine = ActivateWorksheetMachine.Field(
        description="An earlier machine works the line again from today." + RATE_NOTE
    )
    mark_worksheet_machine_returned = MarkWorksheetMachineReturned.Field(
        description="Note that an idle machine went back to the yard." + PERMISSION_NOTE
    )
    remove_worksheet_machine = RemoveWorksheetMachine.Field(
        description="Remove a replacement from a line with its marks." + RATE_NOTE
    )
    record_worksheet_off_hire = RecordWorksheetOffHire.Field(
        description="Record a line's machine returned by the customer." + PERMISSION_NOTE
    )
    record_worksheet_back_on_hire = RecordWorksheetBackOnHire.Field(
        description="Close a line's open off-hire." + PERMISSION_NOTE
    )
    delete_worksheet_off_hire = DeleteWorksheetOffHire.Field(
        description="Delete an off-hire record." + PERMISSION_NOTE
    )
    clear_worksheet_off_hire_range = ClearWorksheetOffHireRange.Field(
        description="Return a date span to on-hire by shortening or splitting off-hire records."
        + PERMISSION_NOTE
    )
    move_worksheet_site = MoveWorksheetSite.Field(
        description="Record a machine moving site." + PERMISSION_NOTE
    )
    log_worksheet_trip = LogWorksheetTrip.Field(description="Log a lowbed trip." + PERMISSION_NOTE)
    delete_worksheet_trip = DeleteWorksheetTrip.Field(description="Delete a lowbed trip." + PERMISSION_NOTE)
    clear_worksheet_month = ClearWorksheetMonth.Field(
        description="Clear a month's marks, extra hours, remarks, site moves and trips." + PERMISSION_NOTE
    )
