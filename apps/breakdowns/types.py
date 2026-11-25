import graphene
from graphene_django import DjangoObjectType

from apps.breakdowns.models import Breakdown


class BreakdownType(DjangoObjectType):
    equipment_uid = graphene.UUID()
    equipment_code = graphene.String()
    equipment_name = graphene.String()
    work_day_uid = graphene.UUID()
    work_date = graphene.Date()
    rental_uid = graphene.UUID()
    rental_reference = graphene.String()
    rental_title = graphene.String()
    item_uid = graphene.UUID()
    currency_code = graphene.String()
    open = graphene.Boolean()
    replacement_equipment_uid = graphene.UUID()
    replacement_equipment_code = graphene.String()
    replacement_equipment_name = graphene.String()
    replacement_from = graphene.Date()

    class Meta:
        model = Breakdown
        fields = (
            "uid",
            "reference",
            "title",
            "occurred_at",
            "resolved_at",
            "description",
            "repair_notes",
            "repair_cost",
            "created_at",
            "updated_at",
        )

    def resolve_equipment_uid(self, info):
        return self.equipment.uid

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_equipment_name(self, info):
        return self.equipment.name

    def resolve_work_day_uid(self, info):
        return self.work_day.uid if self.work_day_id else None

    def resolve_work_date(self, info):
        return self.work_day.work_date if self.work_day_id else None

    def resolve_rental_uid(self, info):
        return self.work_day.rental_item.rental.uid if self.work_day_id else None

    def resolve_rental_reference(self, info):
        return self.work_day.rental_item.rental.reference if self.work_day_id else None

    def resolve_rental_title(self, info):
        return self.work_day.rental_item.rental.title if self.work_day_id else None

    def resolve_item_uid(self, info):
        return self.work_day.rental_item.uid if self.work_day_id else None

    def resolve_currency_code(self, info):
        return self.currency_id

    def resolve_open(self, info):
        return self.resolved_at is None

    def resolve_replacement_equipment_uid(self, info):
        return self.replacement_period.equipment.uid if self.replacement_period_id else None

    def resolve_replacement_equipment_code(self, info):
        return self.replacement_period.equipment.code if self.replacement_period_id else None

    def resolve_replacement_equipment_name(self, info):
        return self.replacement_period.equipment.name if self.replacement_period_id else None

    def resolve_replacement_from(self, info):
        return self.replacement_period.start_date if self.replacement_period_id else None


class BreakdownSummaryType(graphene.ObjectType):
    open = graphene.Int()
    resolved = graphene.Int()
    interrupting_work = graphene.Int(description="Open breakdowns that interrupted a work day.")
