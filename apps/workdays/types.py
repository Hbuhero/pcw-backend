import graphene
from django.db.models import Sum
from graphene_django import DjangoObjectType

from apps.workdays import rules
from apps.workdays.models import WorkDay, WorkEntry


class WorkEntryType(DjangoObjectType):
    work_day_uid = graphene.UUID()
    day_date = graphene.Date(
        description="The day these hours count toward; later than workDate for a resume."
    )
    rental_uid = graphene.UUID()
    rental_reference = graphene.String()
    rental_title = graphene.String()
    customer_name = graphene.String()
    item_uid = graphene.UUID()
    item_equipment_code = graphene.String()
    item_equipment_name = graphene.String()
    item_equipment_uid = graphene.UUID()
    expected_day_minutes = graphene.Int()
    expected_night_minutes = graphene.Int()
    expected_extension_minutes = graphene.Int()
    breakdown_uid = graphene.UUID(description="The breakdown that interrupted this entry's day, if any.")
    day_complete = graphene.Boolean(description="The day's expected normal hours are all logged.")
    equipment_uid = graphene.UUID()
    equipment_code = graphene.String()
    equipment_name = graphene.String()
    substitute = graphene.Boolean()
    operator_uid = graphene.UUID()
    operator_name = graphene.String()
    total_minutes = graphene.Int()
    correction_actor = graphene.String()

    class Meta:
        model = WorkEntry
        fields = (
            "uid",
            "kind",
            "work_date",
            "day_minutes",
            "night_minutes",
            "extension_minutes",
            "notes",
            "voided_at",
            "void_reason",
            "correction_reason",
            "created_at",
            "updated_at",
        )

    def resolve_work_day_uid(self, info):
        return self.work_day.uid

    def resolve_day_date(self, info):
        return self.work_day.work_date

    def resolve_rental_uid(self, info):
        return self.work_day.rental_item.rental.uid

    def resolve_rental_reference(self, info):
        return self.work_day.rental_item.rental.reference

    def resolve_rental_title(self, info):
        return self.work_day.rental_item.rental.title

    def resolve_customer_name(self, info):
        return self.work_day.rental_item.rental.customer.name

    def resolve_item_uid(self, info):
        return self.work_day.rental_item.uid

    def resolve_item_equipment_code(self, info):
        return self.work_day.rental_item.equipment.code

    def resolve_item_equipment_name(self, info):
        return self.work_day.rental_item.equipment.name

    def resolve_item_equipment_uid(self, info):
        return self.work_day.rental_item.equipment.uid

    def resolve_expected_day_minutes(self, info):
        return self.work_day.expected_day_minutes

    def resolve_expected_night_minutes(self, info):
        return self.work_day.expected_night_minutes

    def resolve_expected_extension_minutes(self, info):
        return self.work_day.expected_extension_minutes

    def resolve_breakdown_uid(self, info):
        breakdowns = getattr(self.work_day, "breakdowns", None)
        first = breakdowns.order_by("occurred_at").first() if breakdowns is not None else None
        return first.uid if first else None

    def resolve_day_complete(self, info):
        logged = self.work_day.entries.filter(voided_at__isnull=True).aggregate(
            day=Sum("day_minutes"), night=Sum("night_minutes")
        )
        return (logged["day"] or 0) >= self.work_day.expected_day_minutes and (
            logged["night"] or 0
        ) >= self.work_day.expected_night_minutes

    def resolve_equipment_uid(self, info):
        return self.equipment.uid

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_equipment_name(self, info):
        return self.equipment.name

    def resolve_substitute(self, info):
        return self.equipment_id != self.work_day.rental_item.equipment_id

    def resolve_operator_uid(self, info):
        return self.operator.uid

    def resolve_operator_name(self, info):
        return self.operator.name

    def resolve_total_minutes(self, info):
        return self.day_minutes + self.night_minutes + self.extension_minutes

    def resolve_correction_actor(self, info):
        return self.updated_by.get_full_name() if self.updated_by_id and self.correction_reason else None


class WorkDayType(DjangoObjectType):
    rental_uid = graphene.UUID()
    rental_reference = graphene.String()
    rental_title = graphene.String()
    item_uid = graphene.UUID()
    equipment_code = graphene.String()
    equipment_name = graphene.String()
    logged_day_minutes = graphene.Int()
    logged_night_minutes = graphene.Int()
    logged_extension_minutes = graphene.Int()
    remaining_day_minutes = graphene.Int(description="Expected day-shift minutes not yet logged.")
    remaining_night_minutes = graphene.Int(description="Expected night-shift minutes not yet logged.")
    day_units = graphene.Decimal(description="0.5 per shift under 5h, 1 per shift of 5h–8h.")
    interrupted = graphene.Boolean(
        description="A breakdown interrupted this day; resume entries can finish it."
    )

    class Meta:
        model = WorkDay
        fields = (
            "uid",
            "work_date",
            "expected_day_minutes",
            "expected_night_minutes",
            "expected_extension_minutes",
            "notes",
            "created_at",
            "updated_at",
        )

    def resolve_rental_uid(self, info):
        return self.rental_item.rental.uid

    def resolve_rental_reference(self, info):
        return self.rental_item.rental.reference

    def resolve_rental_title(self, info):
        return self.rental_item.rental.title

    def resolve_item_uid(self, info):
        return self.rental_item.uid

    def resolve_equipment_code(self, info):
        return self.rental_item.equipment.code

    def resolve_equipment_name(self, info):
        return self.rental_item.equipment.name

    def resolve_remaining_day_minutes(self, info):
        return max(self.expected_day_minutes - self.logged_day_minutes, 0)

    def resolve_remaining_night_minutes(self, info):
        return max(self.expected_night_minutes - self.logged_night_minutes, 0)

    def resolve_day_units(self, info):
        return rules.day_units(day_minutes=self.logged_day_minutes, night_minutes=self.logged_night_minutes)

    def resolve_interrupted(self, info):
        breakdowns = getattr(self, "breakdowns", None)
        return breakdowns is not None and breakdowns.exists()


class MissingWorkLogType(graphene.ObjectType):
    item_uid = graphene.UUID()
    log_state = graphene.String(description="LOGGED, DOWN (every machine down all day) or MISSING.")
    rental_uid = graphene.UUID()
    rental_reference = graphene.String()
    rental_title = graphene.String()
    customer_name = graphene.String()
    item_equipment_code = graphene.String()
    item_equipment_name = graphene.String()
    actual_equipment_uid = graphene.UUID()
    actual_equipment_code = graphene.String()
    actual_equipment_name = graphene.String()
    hire_period_uid = graphene.UUID()

    def resolve_item_uid(self, info):
        return self.uid

    def resolve_rental_uid(self, info):
        return self.rental.uid

    def resolve_rental_reference(self, info):
        return self.rental.reference

    def resolve_rental_title(self, info):
        return self.rental.title

    def resolve_customer_name(self, info):
        return self.rental.customer.name

    def resolve_item_equipment_code(self, info):
        return self.equipment.code

    def resolve_item_equipment_name(self, info):
        return self.equipment.name


class DailyWorkSummaryType(graphene.ObjectType):
    total = graphene.Int()
    missing = graphene.Int()
    down = graphene.Int()
    logged = graphene.Int()
    day_minutes = graphene.Int()
    night_minutes = graphene.Int()
    extension_minutes = graphene.Int()
    operators = graphene.Int()
    working_equipment = graphene.Int()


class WorkTotalsType(graphene.ObjectType):
    days = graphene.Int()
    day_units = graphene.Decimal()
    extension_minutes = graphene.Int()
    extension_days = graphene.Decimal(
        description="Pooled extension: each 8h is a day, the remainder half or full."
    )
    total_units = graphene.Decimal()
