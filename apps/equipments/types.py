"""GraphQL views of equipments, rates and availability."""

import graphene
from graphene_django import DjangoObjectType

from apps.equipments.enums import EquipmentAvailabilityStatusEnum
from apps.equipments.models import Equipment, EquipmentUnavailability


class EquipmentType(DjangoObjectType):
    availability_status = EquipmentAvailabilityStatusEnum()
    created_by_name = graphene.String()
    updated_by_name = graphene.String()

    class Meta:
        model = Equipment
        fields = (
            "uid",
            "code",
            "name",
            "model",
            "description",
            "availability_status",
            "daily_rate",
            "currency",
            "active",
            "created_at",
            "updated_at",
        )

    def resolve_availability_status(self, info):
        return getattr(self, "evaluated_availability_status", self.availability_status)

    def resolve_created_by_name(self, info):
        return self.created_by.get_full_name() if self.created_by_id else ""

    def resolve_updated_by_name(self, info):
        return self.updated_by.get_full_name() if self.updated_by_id else ""


class EquipmentUnavailabilityType(DjangoObjectType):
    equipment_uid = graphene.UUID()
    equipment_code = graphene.String()
    incident_uid = graphene.UUID()
    is_current = graphene.Boolean()

    class Meta:
        model = EquipmentUnavailability
        fields = (
            "uid",
            "started_at",
            "ended_at",
            "reason",
            "notes",
            "end_reason",
            "created_at",
            "updated_at",
        )

    def resolve_equipment_uid(self, info):
        return self.equipment.uid

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_incident_uid(self, info):
        breakdown = getattr(self, "breakdown", None)
        return breakdown.uid if breakdown else None

    def resolve_is_current(self, info):
        return self.is_current


class EquipmentAvailabilityType(graphene.ObjectType):
    equipment_uid = graphene.UUID()
    code = graphene.String()
    name = graphene.String()
    evaluated_at = graphene.DateTime()
    availability_status = EquipmentAvailabilityStatusEnum()
    operationally_ready = graphene.Boolean()
    hired = graphene.Boolean(description="Another hire period overlaps the requested dates.")
    on_hire = graphene.Boolean(description="A hire period covers the first requested date.")
    hire_rental_number = graphene.String()
    available_for_assignment = graphene.Boolean()
    current_unavailability_reason = graphene.String()
    current_rental_number = graphene.String()
    current_rental_item_uid = graphene.UUID()
    current_hire_period_uid = graphene.UUID()
    has_rate = graphene.Boolean()
    rate_selectable = graphene.Boolean()
    active = graphene.Boolean()

    def resolve_equipment_uid(self, info):
        return self.uid

    def resolve_availability_status(self, info):
        return self.evaluated_availability_status
