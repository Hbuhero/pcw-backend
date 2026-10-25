import graphene
from graphene_django import DjangoObjectType

from apps.maintenance.models import MaintenanceTask


class MaintenanceTaskType(DjangoObjectType):
    equipment_uid = graphene.UUID()
    equipment_code = graphene.String()
    equipment_name = graphene.String()
    assignee_uid = graphene.UUID()
    assignee_name = graphene.String()
    breakdown_uid = graphene.UUID()
    currency_code = graphene.String()

    class Meta:
        model = MaintenanceTask
        fields = (
            "uid",
            "reference",
            "task_type",
            "title",
            "due_date",
            "notes",
            "status",
            "started_at",
            "completed_at",
            "cancelled_at",
            "cancellation_reason",
            "performed_work",
            "cost_amount",
            "created_at",
            "updated_at",
        )

    def resolve_equipment_uid(self, info):
        return self.equipment.uid

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_equipment_name(self, info):
        return self.equipment.name

    def resolve_assignee_uid(self, info):
        return self.assignee_user.uid if self.assignee_user_id else None

    def resolve_assignee_name(self, info):
        return self.assignee_user.get_full_name() if self.assignee_user_id else None

    def resolve_breakdown_uid(self, info):
        return self.breakdown.uid if self.breakdown_id else None

    def resolve_currency_code(self, info):
        return self.currency_id


class MaintenanceSummaryType(graphene.ObjectType):
    overdue = graphene.Int()
    due_soon = graphene.Int()
    in_progress = graphene.Int()


class MaintenanceAssigneeType(graphene.ObjectType):
    uid = graphene.UUID()
    name = graphene.String()

    def resolve_name(self, info):
        return self.get_full_name() or self.email
