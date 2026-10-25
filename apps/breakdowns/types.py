import graphene
from graphene_django import DjangoObjectType

from apps.breakdowns.models import BreakdownIncident, RepairUpdate


class BreakdownType(DjangoObjectType):
    actual_minutes = graphene.Int()

    def resolve_actual_minutes(self, info):
        from django.db.models import Sum

        totals = self.source_work_entry.planned_work_day.entries.filter(voided_at__isnull=True).aggregate(
            base=Sum("actual_base_minutes"), extension=Sum("actual_extension_minutes")
        )
        return (totals["base"] or 0) + (totals["extension"] or 0)

    equipment_uid = graphene.UUID()
    equipment_code = graphene.String()
    equipment_name = graphene.String()
    rental_uid = graphene.UUID()
    item_uid = graphene.UUID()
    root_uid = graphene.UUID()
    planned_work_day_uid = graphene.UUID()
    expected_category_uid = graphene.UUID()
    expected_category_name = graphene.String()
    expected_extension_minutes = graphene.Int()
    expected_complete = graphene.Boolean()

    class Meta:
        model = BreakdownIncident
        fields = (
            "uid",
            "reference",
            "occurred_at",
            "description",
            "repair_status",
            "repair_completed_at",
            "ready_for_work_at",
            "correction_reason",
        )

    def resolve_equipment_uid(self, info):
        return self.equipment.uid

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_equipment_name(self, info):
        return self.equipment.name

    def resolve_rental_uid(self, info):
        return self.source_work_entry.planned_work_day.rental_item.rental.uid

    def resolve_item_uid(self, info):
        return self.source_work_entry.planned_work_day.rental_item.uid

    def resolve_root_uid(self, info):
        return self.source_work_entry.uid

    def resolve_planned_work_day_uid(self, info):
        return self.source_work_entry.planned_work_day.uid

    def resolve_expected_category_uid(self, info):
        return self.expected_category.uid

    def resolve_expected_category_name(self, info):
        return self.expected_category.name

    def resolve_expected_extension_minutes(self, info):
        return self.expected_extension_minutes_snapshot

    def resolve_expected_complete(self, info):
        return self.source_work_entry.planned_work_day.completed_at is not None


class RepairUpdateType(DjangoObjectType):
    breakdown_uid = graphene.UUID()
    currency_code = graphene.String()
    author = graphene.String()

    class Meta:
        model = RepairUpdate
        fields = (
            "uid",
            "performed_at",
            "resulting_status",
            "description",
            "cost_amount",
        )

    def resolve_breakdown_uid(self, info):
        return self.breakdown.uid

    def resolve_currency_code(self, info):
        return self.currency_id

    def resolve_author(self, info):
        return self.created_by.get_full_name() if self.created_by_id else ""


class BreakdownSummaryType(graphene.ObjectType):
    open = graphene.Int()
    awaiting = graphene.Int()
    replacements = graphene.Int()
    interrupted = graphene.Int()
