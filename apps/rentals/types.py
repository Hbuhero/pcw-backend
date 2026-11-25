"""Explicit rental output fields and standard-envelope payloads."""

from importlib import import_module

import graphene
from django.db.models import Count, Q
from django.utils import timezone
from graphene_django import DjangoObjectType

from apps.core.graphql.context import current_user
from apps.core.hooks import resolve_permissions
from apps.rentals.enums import OperatorPaymentModeEnum, RentalPeriodEnum, RentalStatusEnum
from apps.rentals.models import HirePeriod, Rental, RentalItem


class RentalItemType(DjangoObjectType):
    rental_uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    equipment_code = graphene.String()
    equipment_name = graphene.String()
    currency_code = graphene.String()
    missing_price = graphene.Boolean()
    hire_periods = graphene.List(graphene.NonNull(lambda: HirePeriodType))

    class Meta:
        model = RentalItem
        fields = ("uid", "agreed_daily_rate", "created_at", "updated_at")

    def resolve_rental_uid(self, info):
        return self.rental.uid

    def resolve_equipment_uid(self, info):
        return self.equipment.uid

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_equipment_name(self, info):
        return self.equipment.name

    def resolve_currency_code(self, info):
        return self.currency_id

    def resolve_missing_price(self, info):
        return self.agreed_daily_rate is None

    def resolve_hire_periods(self, info):
        return self.hire_periods.select_related("equipment", "rental_item__rental", "rental_item__equipment")


class RentalType(DjangoObjectType):
    title = graphene.String(description="Customer · site: how people refer to the rental.")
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
            "ended_on",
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
            self._daily_reporting = selectors.missing_logs_queryset(
                actor=actor,
                work_date=timezone.localdate(),
                missing_only=False,
                filters=Q(rental=self),
            ).aggregate(total=Count("pk"), missing=Count("pk", filter=Q(log_state="MISSING")))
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

    def resolve_title(self, info):
        return self.title

    def resolve_customer_uid(self, info):
        return self.customer.uid

    def resolve_customer_name(self, info):
        return self.customer.name

    def resolve_items(self, info):
        return self.items.select_related("rental", "equipment", "currency")

    def resolve_created_by_name(self, info):
        return self.created_by.get_full_name() if self.created_by_id else ""

    def resolve_updated_by_name(self, info):
        return self.updated_by.get_full_name() if self.updated_by_id else ""


class HirePeriodType(DjangoObjectType):
    rental_uid = graphene.UUID()
    rental_reference = graphene.String()
    rental_title = graphene.String()
    item_uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    equipment_code = graphene.String()
    equipment_name = graphene.String()
    substitute = graphene.Boolean(description="A different machine continuing the item's work.")
    item_equipment_uid = graphene.UUID(description="The rental item's own machine.")
    item_equipment_code = graphene.String()
    item_equipment_name = graphene.String()
    breakdown_uid = graphene.UUID(description="The breakdown this hire replaced a machine for.")
    breakdown_title = graphene.String()

    class Meta:
        model = HirePeriod
        fields = ("uid", "start_date", "end_date", "notes", "created_at", "updated_at")

    def resolve_rental_uid(self, info):
        return self.rental_item.rental.uid

    def resolve_rental_reference(self, info):
        return self.rental_item.rental.reference

    def resolve_rental_title(self, info):
        return self.rental_item.rental.title

    def resolve_item_uid(self, info):
        return self.rental_item.uid

    def resolve_equipment_uid(self, info):
        return self.equipment.uid

    def resolve_equipment_code(self, info):
        return self.equipment.code

    def resolve_equipment_name(self, info):
        return self.equipment.name

    def resolve_substitute(self, info):
        return self.equipment_id != self.rental_item.equipment_id

    def resolve_item_equipment_uid(self, info):
        return self.rental_item.equipment.uid

    def resolve_item_equipment_code(self, info):
        return self.rental_item.equipment.code

    def resolve_item_equipment_name(self, info):
        return self.rental_item.equipment.name

    def resolve_breakdown_uid(self, info):
        breakdown = getattr(self, "replaced_breakdown", None)
        return breakdown.uid if breakdown else None

    def resolve_breakdown_title(self, info):
        breakdown = getattr(self, "replaced_breakdown", None)
        return breakdown.title if breakdown else None


class RentalSummaryType(graphene.ObjectType):
    active_items = graphene.Int()
    ending_soon = graphene.Int()
    missing_logs = graphene.Int()
    total = graphene.Int(required=True)
    active = graphene.Int(required=True)
    ended = graphene.Int(required=True)
    cancelled = graphene.Int(required=True)
    rentals_with_missing_prices = graphene.Int(required=True)
    items_with_missing_prices = graphene.Int(required=True)
