"""Explicit rental output fields and standard-envelope payloads."""

from importlib import import_module

import graphene
from django.db.models import Count, Q
from django.utils import timezone
from graphene_django import DjangoObjectType

from apps.core.graphql.context import current_user
from apps.core.hooks import resolve_permissions
from apps.rentals.enums import OperatorPaymentModeEnum, RentalPeriodEnum, RentalStatusEnum
from apps.rentals.models import EquipmentAssignment, Rental, RentalItem


class RentalItemType(DjangoObjectType):
    rental_uid = graphene.UUID()
    original_equipment_uid = graphene.UUID()
    equipment_code = graphene.String()
    equipment_name = graphene.String()
    currency_code = graphene.String()
    missing_price = graphene.Boolean()

    class Meta:
        model = RentalItem
        fields = ("uid", "agreed_daily_rate", "created_at", "updated_at")

    def resolve_rental_uid(self, info):
        return self.rental.uid

    def resolve_original_equipment_uid(self, info):
        return self.original_equipment.uid

    def resolve_equipment_code(self, info):
        return self.original_equipment.code

    def resolve_equipment_name(self, info):
        return self.original_equipment.name

    def resolve_currency_code(self, info):
        return self.currency_id

    def resolve_missing_price(self, info):
        return self.agreed_daily_rate is None


class RentalType(DjangoObjectType):
    missing_equipment_logs = graphene.Int()
    work_log_state = graphene.String()
    customer_uid = graphene.UUID()
    customer_name = graphene.String()
    period_type = RentalPeriodEnum()
    status = RentalStatusEnum()
    operator_payment_mode = OperatorPaymentModeEnum()
    items = graphene.List(graphene.NonNull(RentalItemType))
    created_by_name = graphene.String()
    updated_by_name = graphene.String()

    class Meta:
        model = Rental
        fields = (
            "uid",
            "reference",
            "site_name",
            "site_address",
            "period_type",
            "start_date",
            "planned_end_date",
            "status",
            "operator_payment_mode",
            "notes",
            "completed_on",
            "completed_at",
            "cancelled_at",
            "cancellation_reason",
            "created_at",
            "updated_at",
        )

    def resolve_missing_equipment_logs(self, info):
        actor = current_user(info)
        if "can_view_workdays" not in resolve_permissions(actor):
            return None
        if not hasattr(self, "_daily_reporting"):
            selectors = import_module("apps.workdays.selectors")
            self._daily_reporting = selectors.expected_items_queryset(
                actor=actor,
                work_date=timezone.localdate(),
                missing_only=False,
                filters=Q(rental=self),
            ).aggregate(total=Count("pk"), missing=Count("pk", filter=Q(has_daily_entry=False)))
        return self._daily_reporting["missing"]

    def resolve_work_log_state(self, info):
        missing = RentalType.resolve_missing_equipment_logs(self, info)
        if missing is None:
            return None
        if self._daily_reporting["total"] == 0:
            return "NOT_DUE"
        if missing == 0:
            return "COMPLETE"
        return "MISSING" if missing == self._daily_reporting["total"] else "PARTIAL"

    def resolve_customer_uid(self, info):
        return self.customer.uid

    def resolve_customer_name(self, info):
        return self.customer.name

    def resolve_items(self, info):
        return self.items.select_related("rental", "original_equipment", "currency")

    def resolve_created_by_name(self, info):
        return self.created_by.get_full_name() if self.created_by_id else ""

    def resolve_updated_by_name(self, info):
        return self.updated_by.get_full_name() if self.updated_by_id else ""


class EquipmentAssignmentType(DjangoObjectType):
    rental_uid = graphene.UUID()
    item_uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    equipment_code = graphene.String()
    replaces_assignment_uid = graphene.UUID()
    breakdown_uid = graphene.UUID()
    original_equipment_uid = graphene.UUID()
    original_equipment_code = graphene.String()
    equipment_name = graphene.String()

    def resolve_breakdown_uid(self, info):
        return self.breakdown.uid if self.breakdown_id else None

    def resolve_original_equipment_uid(self, info):
        return self.rental_item.original_equipment.uid

    def resolve_original_equipment_code(self, info):
        return self.rental_item.original_equipment.code

    def resolve_equipment_name(self, info):
        return self.equipment.name

    class Meta:
        model = EquipmentAssignment
        fields = (
            "uid",
            "effective_from",
            "effective_until",
            "equipment_released_at",
            "reason",
            "end_notes",
            "created_at",
            "updated_at",
        )

    def resolve_rental_uid(self, info):
        return self.rental_item.rental.uid

    def resolve_item_uid(self, info):
        return self.rental_item.uid

    def resolve_equipment_uid(self, info):
        return self.equipment.uid

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_replaces_assignment_uid(self, info):
        return self.replaces_assignment.uid if self.replaces_assignment_id else None


class RentalSummaryType(graphene.ObjectType):
    active_items = graphene.Int()
    ending_soon = graphene.Int()
    missing_logs = graphene.Int()
    total = graphene.Int(required=True)
    active = graphene.Int(required=True)
    completed = graphene.Int(required=True)
    cancelled = graphene.Int(required=True)
    rentals_with_missing_prices = graphene.Int(required=True)
    items_with_missing_prices = graphene.Int(required=True)


class RentalCompletionBlockerType(graphene.ObjectType):
    code = graphene.String(required=True)
    message = graphene.String(required=True)


class RentalCompletionReviewType(graphene.ObjectType):
    rental_uid = graphene.UUID(required=True)
    completed_on = graphene.Date(required=True)
    can_complete = graphene.Boolean(required=True)
    blockers = graphene.List(graphene.NonNull(RentalCompletionBlockerType), required=True)
    missing_price_item_uids = graphene.List(graphene.NonNull(graphene.UUID), required=True)
