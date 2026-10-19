import graphene

from apps.workdays.enums import ShiftTypeEnum
from apps.workdays.types import WorkShiftType


class BillingWorkGroupType(graphene.ObjectType):
    root_uid = graphene.UUID()
    type = ShiftTypeEnum()
    work_date = graphene.Date()
    actual_minutes = graphene.Int()
    expected_minutes = graphene.Int()
    billable_units = graphene.Decimal()
    contributions = graphene.List(graphene.NonNull(WorkShiftType))

    def resolve_root_uid(self, info):
        return self["root"].uid

    def resolve_type(self, info):
        return self["root"].type

    def resolve_work_date(self, info):
        return self["root"].work_day.work_date


class BillingItemType(graphene.ObjectType):
    rental_item_uid = graphene.UUID()
    currency = graphene.String()
    day_minutes = graphene.Int()
    day_units = graphene.Decimal()
    night_minutes = graphene.Int()
    night_units = graphene.Decimal()
    extension_minutes = graphene.Int()
    extension_units = graphene.Decimal()
    total_units = graphene.Decimal()
    daily_rate = graphene.Decimal()
    subtotal = graphene.Decimal()
    groups = graphene.List(graphene.NonNull(BillingWorkGroupType))

    def resolve_rental_item_uid(self, info):
        return self["rental_item"].uid

    def resolve_currency(self, info):
        return self["rental_item"].currency

    def resolve_groups(self, info):
        return self["groups"]


class BillingSummaryType(graphene.ObjectType):
    rental_uid = graphene.UUID()
    currency = graphene.String()
    billing_revision = graphene.Int()
    items = graphene.List(graphene.NonNull(BillingItemType))
    subtotal = graphene.Decimal()
    provisional = graphene.Boolean()
    warnings = graphene.List(graphene.String)
    unfinished_root_uids = graphene.List(graphene.UUID)
    ready_for_completion = graphene.Boolean()

    def resolve_rental_uid(self, info):
        return self["rental"].uid

    def resolve_currency(self, info):
        return self["rental"].currency
