"""Output shapes of the work sheet. Plain object types: the sheet is a view, not one table."""

import graphene

from apps.worksheets.enums import DayMarkEnum


class WorksheetUnitType(graphene.ObjectType):
    equipment_uid = graphene.UUID(required=True)
    code = graphene.String(required=True)
    name = graphene.String(required=True)
    start_date = graphene.Date(required=True, description="First day this machine worked the line.")
    end_date = graphene.Date(description="Last hired day; null runs until the rental ends.")
    own = graphene.Boolean(required=True, description="The line's own machine (not a replacement).")
    active = graphene.Boolean(required=True, description="The machine working the line today.")
    returned_on = graphene.Date()


class WorksheetLineType(graphene.ObjectType):
    item_uid = graphene.UUID(required=True)
    equipment_uid = graphene.UUID(required=True)
    code = graphene.String(required=True)
    name = graphene.String(required=True)
    daily_rate = graphene.Decimal()
    currency = graphene.String(required=True)
    extra_hour_rate = graphene.Decimal(description="The line's price per hour; null means daily rate ÷ 8.")
    units = graphene.List(graphene.NonNull(WorksheetUnitType), required=True)


class WorksheetMarkType(graphene.ObjectType):
    item_uid = graphene.UUID(required=True)
    equipment_uid = graphene.UUID(required=True)
    work_date = graphene.Date(required=True)
    mark = DayMarkEnum(required=True)

    def resolve_item_uid(self, info):
        return self.rental_item.uid

    def resolve_equipment_uid(self, info):
        return self.equipment.uid


class WorksheetExtraHoursType(graphene.ObjectType):
    item_uid = graphene.UUID(required=True)
    work_date = graphene.Date(required=True)
    hours = graphene.Decimal(required=True)
    day_price = graphene.Decimal(
        description="Flat charge on a day recorded before hours were priced per hour only; bills instead of any hourly price."
    )
    hour_price = graphene.Decimal(description="This day's own price per hour.")

    def resolve_item_uid(self, info):
        return self.rental_item.uid


class WorksheetRemarkType(graphene.ObjectType):
    item_uid = graphene.UUID(description="Null for the lowbed (transport) column.")
    work_date = graphene.Date(required=True)
    text = graphene.String(required=True)

    def resolve_item_uid(self, info):
        return self.rental_item.uid if self.rental_item_id else None


class WorksheetSiteMoveType(graphene.ObjectType):
    item_uid = graphene.UUID(required=True)
    equipment_uid = graphene.UUID(required=True)
    moved_on = graphene.Date(required=True)
    site_name = graphene.String(required=True)

    def resolve_item_uid(self, info):
        return self.rental_item.uid

    def resolve_equipment_uid(self, info):
        return self.equipment.uid


class WorksheetOffHireType(graphene.ObjectType):
    uid = graphene.UUID(required=True)
    item_uid = graphene.UUID(required=True)
    start_date = graphene.Date(required=True, description="First off-hire day.")
    end_date = graphene.Date(description="Last off-hire day; null while the machine is still away.")

    def resolve_item_uid(self, info):
        return self.rental_item.uid


class WorksheetTripType(graphene.ObjectType):
    uid = graphene.UUID(required=True)
    trip_date = graphene.Date(required=True)
    equipment_uid = graphene.UUID(required=True)
    equipment_code = graphene.String(required=True)
    equipment_name = graphene.String(required=True)
    trip_count = graphene.Int(required=True)
    price_per_trip = graphene.Decimal(required=True)
    total = graphene.Decimal(required=True)
    origin = graphene.String(required=True)
    destination = graphene.String(required=True)

    def resolve_equipment_uid(self, info):
        return self.equipment.uid

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_equipment_name(self, info):
        return self.equipment.name


class WorksheetType(graphene.ObjectType):
    rental_uid = graphene.UUID(required=True)
    reference = graphene.String(required=True)
    title = graphene.String(required=True)
    status = graphene.String(required=True)
    customer_uid = graphene.UUID(required=True)
    customer_name = graphene.String(required=True)
    customer_tin = graphene.String(required=True)
    site_name = graphene.String(required=True)
    start_date = graphene.Date(required=True)
    planned_end_date = graphene.Date()
    ended_on = graphene.Date()
    revision = graphene.Int(required=True)
    vat_percent = graphene.Int(required=True)
    currency = graphene.String(required=True)
    date_from = graphene.Date(required=True)
    date_to = graphene.Date(required=True)
    lines = graphene.List(graphene.NonNull(WorksheetLineType), required=True)
    marks = graphene.List(graphene.NonNull(WorksheetMarkType), required=True)
    extra_hours = graphene.List(graphene.NonNull(WorksheetExtraHoursType), required=True)
    remarks = graphene.List(graphene.NonNull(WorksheetRemarkType), required=True)
    site_moves = graphene.List(
        graphene.NonNull(WorksheetSiteMoveType), required=True, description="Every move up to the range end."
    )
    off_hires = graphene.List(graphene.NonNull(WorksheetOffHireType), required=True)
    trips = graphene.List(graphene.NonNull(WorksheetTripType), required=True)
    sites = graphene.List(graphene.NonNull(graphene.String), required=True)

    def resolve_rental_uid(self, info):
        return self.rental.uid

    def resolve_reference(self, info):
        return self.rental.reference

    def resolve_title(self, info):
        return self.rental.title

    def resolve_status(self, info):
        return self.rental.status

    def resolve_customer_uid(self, info):
        return self.rental.customer.uid

    def resolve_customer_name(self, info):
        return self.rental.customer.name

    def resolve_customer_tin(self, info):
        return self.rental.customer.tin

    def resolve_site_name(self, info):
        return self.rental.site_name

    def resolve_start_date(self, info):
        return self.rental.start_date

    def resolve_planned_end_date(self, info):
        return self.rental.planned_end_date

    def resolve_ended_on(self, info):
        return self.rental.ended_on


class WorksheetSummaryType(graphene.ObjectType):
    """A rental in the work log register."""

    rental_uid = graphene.UUID(required=True)
    reference = graphene.String(required=True)
    customer_name = graphene.String(required=True)
    site_name = graphene.String(required=True)
    status = graphene.String(required=True)
    start_date = graphene.Date(required=True)
    ended_on = graphene.Date()
    equipment_codes = graphene.List(graphene.NonNull(graphene.String), required=True)
    last_work_on = graphene.Date(description="Latest day with a mark, hours or a trip; null when none.")

    def resolve_rental_uid(self, info):
        return self.uid

    def resolve_customer_name(self, info):
        return self.customer.name

    def resolve_equipment_codes(self, info):
        return [item.equipment.code for item in self.items.all()]


class WorksheetRevisionType(graphene.ObjectType):
    rental_uid = graphene.UUID(required=True)
    revision = graphene.Int(required=True)

    def resolve_rental_uid(self, info):
        return self.rental.uid


class DayWorkType(graphene.ObjectType):
    """One machine's mark on a day, with enough context to stand outside its sheet."""

    uid = graphene.UUID(required=True)
    rental_uid = graphene.UUID(required=True)
    rental_title = graphene.String(required=True)
    equipment_code = graphene.String(required=True)
    equipment_name = graphene.String(required=True)
    work_date = graphene.Date(required=True)
    mark = DayMarkEnum(required=True)
    extra_hours = graphene.Decimal(description="The line's hours billed by the hour that day.")

    def resolve_rental_uid(self, info):
        return self.rental_item.rental.uid

    def resolve_rental_title(self, info):
        return self.rental_item.rental.title

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_equipment_name(self, info):
        return self.equipment.name

    def resolve_extra_hours(self, info):
        return self.line_extra_hours


class UnmarkedLineType(graphene.ObjectType):
    """A rental line on hire with no mark for the day."""

    item_uid = graphene.UUID(required=True)
    rental_uid = graphene.UUID(required=True)
    rental_title = graphene.String(required=True)
    line_equipment_name = graphene.String(required=True, description="The line's own machine.")
    equipment_code = graphene.String(required=True, description="The machine working the line that day.")
    equipment_name = graphene.String(required=True)

    def resolve_item_uid(self, info):
        return self.uid

    def resolve_rental_uid(self, info):
        return self.rental.uid

    def resolve_rental_title(self, info):
        return self.rental.title

    def resolve_line_equipment_name(self, info):
        return self.equipment.name

    def resolve_equipment_code(self, info):
        return self.working_code

    def resolve_equipment_name(self, info):
        return self.working_name
