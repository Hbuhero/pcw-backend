"""Inputs for the work sheet. Every command carries the revision the editor loaded."""

import graphene

from apps.rentals.enums import RentalStatusEnum
from apps.worksheets.enums import DayMarkEnum


class WorksheetFilterInput(graphene.InputObjectType):
    search = graphene.String(description="Rental reference, customer, site or equipment.")
    status = RentalStatusEnum()


class DayMarkCellInput(graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    equipment_uid = graphene.UUID(required=True)
    work_date = graphene.Date(required=True)
    mark = DayMarkEnum(description="Omit or null to clear the cell.")


class ExtraHoursCellInput(graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    work_date = graphene.Date(required=True)
    hours = graphene.Decimal(
        description="Hours billed by the hour, 0.5–16; null or 0 clears the cell and its day price."
    )


class LineRateInput(graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    daily_rate = graphene.Decimal(required=True)


class SaveWorksheetCellsInput(graphene.InputObjectType):
    rental_uid = graphene.UUID(required=True)
    expected_revision = graphene.Int(required=True)
    marks = graphene.List(graphene.NonNull(DayMarkCellInput))
    extra_hours = graphene.List(graphene.NonNull(ExtraHoursCellInput))
    rates = graphene.List(graphene.NonNull(LineRateInput))


class _SheetCommand:
    """Fields every dialog command carries (collected by graphene from the MRO)."""

    rental_uid = graphene.UUID(required=True)
    expected_revision = graphene.Int(
        description="The revision the editor loaded; a mismatch is refused (10600)."
    )


class SetWorksheetRemarkInput(_SheetCommand, graphene.InputObjectType):
    item_uid = graphene.UUID(description="The rental line; omit for the lowbed (transport) column.")
    work_date = graphene.Date(required=True)
    text = graphene.String(required=True, description="Empty text deletes the remark.")


class SetWorksheetExtraHoursDayInput(_SheetCommand, graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    work_date = graphene.Date(required=True)
    hours = graphene.Decimal(required=True)
    day_price = graphene.Decimal(
        description="Flat charge for the day's hours. Send this or hour_price, not both."
    )
    hour_price = graphene.Decimal(
        description="Price per hour for this day only; omit both prices to use the line's hourly price."
    )


class SetWorksheetExtraHourRateInput(_SheetCommand, graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    rate = graphene.Decimal(description="Price per hour; omit to use the daily rate ÷ 8.")


class AddWorksheetMachineInput(_SheetCommand, graphene.InputObjectType):
    equipment_uid = graphene.UUID(required=True)
    daily_rate = graphene.Decimal(
        description="Agreed daily rate; omit to copy the equipment's catalogue rate."
    )
    start_date = graphene.Date(required=True)


class ReplaceWorksheetMachineInput(_SheetCommand, graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    equipment_uid = graphene.UUID(required=True)
    start_date = graphene.Date(required=True)


class WorksheetMachineInput(_SheetCommand, graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    equipment_uid = graphene.UUID(required=True)


class RecordWorksheetOffHireInput(_SheetCommand, graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    last_day_on_site = graphene.Date(required=True)
    back_on_site = graphene.Date(description="Omit while the machine is still away.")


class RecordWorksheetBackOnHireInput(_SheetCommand, graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    back_on_site = graphene.Date(required=True)


class WorksheetRecordInput(_SheetCommand, graphene.InputObjectType):
    uid = graphene.UUID(required=True)


class ClearWorksheetOffHireRangeInput(_SheetCommand, graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    date_from = graphene.Date(required=True)
    date_to = graphene.Date(required=True)


class MoveWorksheetSiteInput(_SheetCommand, graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    equipment_uid = graphene.UUID(required=True)
    moved_on = graphene.Date(required=True)
    site_name = graphene.String(required=True)


class LogWorksheetTripInput(_SheetCommand, graphene.InputObjectType):
    trip_date = graphene.Date(required=True)
    equipment_uid = graphene.UUID(required=True)
    trip_count = graphene.Int(required=True)
    price_per_trip = graphene.Decimal(required=True)
    origin = graphene.String(required=True)
    destination = graphene.String(required=True)


class ClearWorksheetMonthInput(_SheetCommand, graphene.InputObjectType):
    year = graphene.Int(required=True)
    month = graphene.Int(required=True)
