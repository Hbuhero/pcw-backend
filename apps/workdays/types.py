import graphene
from graphene_django import DjangoObjectType

from apps.workdays.models import PlannedWorkDay, WorkEntry


class WorkEntryType(DjangoObjectType):
    planned_work_day_uid = graphene.UUID()
    planned_date = graphene.Date()
    rental_uid = graphene.UUID()
    rental_reference = graphene.String()
    customer_name = graphene.String()
    item_uid = graphene.UUID()
    original_equipment_uid = graphene.UUID()
    original_equipment_code = graphene.String()
    actual_equipment_uid = graphene.UUID()
    actual_equipment_code = graphene.String()
    assignment_uid = graphene.UUID()
    operator_uid = graphene.UUID()
    operator_name = graphene.String()
    category_uid = graphene.UUID()
    category_name = graphene.String()
    expected_extension_minutes = graphene.Int()
    expected_complete = graphene.Boolean()
    incident_uid = graphene.UUID()
    root_uid = graphene.UUID()
    correction_actor = graphene.String()

    class Meta:
        model = WorkEntry
        fields = (
            "uid",
            "work_date",
            "mode",
            "actual_base_minutes",
            "actual_extension_minutes",
            "notes",
            "voided_at",
            "void_reason",
            "correction_reason",
            "created_at",
            "updated_at",
        )

    def resolve_planned_work_day_uid(self, info):
        return self.planned_work_day.uid

    def resolve_planned_date(self, info):
        return self.planned_work_day.planned_date

    def resolve_rental_uid(self, info):
        return self.planned_work_day.rental_item.rental.uid

    def resolve_rental_reference(self, info):
        return self.planned_work_day.rental_item.rental.reference

    def resolve_customer_name(self, info):
        return self.planned_work_day.rental_item.rental.customer.name

    def resolve_item_uid(self, info):
        return self.planned_work_day.rental_item.uid

    def resolve_original_equipment_uid(self, info):
        return self.planned_work_day.rental_item.original_equipment.uid

    def resolve_original_equipment_code(self, info):
        return self.planned_work_day.rental_item.original_equipment.code

    def resolve_actual_equipment_uid(self, info):
        return self.assignment.equipment.uid

    def resolve_actual_equipment_code(self, info):
        return self.assignment.equipment.code

    def resolve_assignment_uid(self, info):
        return self.assignment.uid

    def resolve_operator_uid(self, info):
        return self.operator.uid

    def resolve_operator_name(self, info):
        return self.operator.name

    def resolve_category_uid(self, info):
        return self.planned_work_day.category.uid

    def resolve_category_name(self, info):
        return self.planned_work_day.category.name

    def resolve_expected_extension_minutes(self, info):
        return self.planned_work_day.expected_extension_minutes

    def resolve_expected_complete(self, info):
        return self.planned_work_day.completed_at is not None

    def resolve_incident_uid(self, info):
        return (
            self.incident.uid
            if hasattr(self, "incident")
            else (self.resumes_breakdown.uid if self.resumes_breakdown_id else None)
        )

    def resolve_root_uid(self, info):
        return self.resumes_breakdown.source_work_entry.uid if self.resumes_breakdown_id else None

    def resolve_correction_actor(self, info):
        return self.updated_by.get_full_name() if self.updated_by_id and self.correction_reason else None


class PlannedWorkDayType(DjangoObjectType):
    item_uid = graphene.UUID()
    category_uid = graphene.UUID()
    category_name = graphene.String()
    actual_base_minutes = graphene.Int()
    actual_extension_minutes = graphene.Int()

    class Meta:
        model = PlannedWorkDay
        fields = (
            "uid",
            "planned_date",
            "expected_extension_minutes",
            "completed_at",
        )

    def resolve_item_uid(self, info):
        return self.rental_item.uid

    def resolve_category_uid(self, info):
        return self.category.uid

    def resolve_category_name(self, info):
        return self.category.name

    def resolve_actual_base_minutes(self, info):
        return self.actual_base_minutes or 0

    def resolve_actual_extension_minutes(self, info):
        return self.actual_extension_minutes or 0


class MissingWorkLogType(graphene.ObjectType):
    unfinished_breakdown_uid = graphene.UUID()
    uid = graphene.UUID()
    rental_uid = graphene.UUID()
    rental_reference = graphene.String()
    customer_name = graphene.String()
    item_uid = graphene.UUID()
    original_equipment_uid = graphene.UUID()
    original_equipment_code = graphene.String()
    actual_equipment_uid = graphene.UUID()
    actual_equipment_code = graphene.String()
    assignment_uid = graphene.UUID()

    def resolve_rental_uid(self, info):
        return self.rental.uid

    def resolve_rental_reference(self, info):
        return self.rental.reference

    def resolve_customer_name(self, info):
        return self.rental.customer.name

    def resolve_item_uid(self, info):
        return self.uid

    def resolve_original_equipment_uid(self, info):
        return self.original_equipment.uid

    def resolve_original_equipment_code(self, info):
        return self.original_equipment.code

    def resolve_actual_equipment_uid(self, info):
        return self.actual_equipment_uid

    def resolve_actual_equipment_code(self, info):
        return self.actual_equipment_code

    def resolve_assignment_uid(self, info):
        return self.assignment_uid


class DailyWorkSummaryType(graphene.ObjectType):
    total = graphene.Int()
    missing = graphene.Int()
    logged = graphene.Int()
    base_minutes = graphene.Int()
    extension_minutes = graphene.Int()
    operators = graphene.Int()
    working_equipment = graphene.Int()
