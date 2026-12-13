"""Combined create/update inputs retain omitted-field information."""

import graphene

from apps.rentals.enums import OperatorPaymentModeEnum, RentalPeriodEnum, RentalStatusEnum


class RentalItemInput(graphene.InputObjectType):
    uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    agreed_daily_rate = graphene.Decimal()
    currency_code = graphene.String()
    reviewed_daily_rate = graphene.Decimal()
    reviewed_currency_code = graphene.String()


class RentalInput(graphene.InputObjectType):
    uid = graphene.UUID()
    customer_uid = graphene.UUID()
    site_name = graphene.String()
    site_address = graphene.String()
    period_type = RentalPeriodEnum(description="Deprecated: every rental is OPEN_ENDED; omit it.")
    start_date = graphene.Date()
    planned_end_date = graphene.Date(description="Optional and informational; work can be logged after it.")
    operator_payment_mode = OperatorPaymentModeEnum()
    notes = graphene.String()
    items = graphene.List(graphene.NonNull(RentalItemInput))


class RentalFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    customer_uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    search = graphene.String()
    status = RentalStatusEnum()
    statuses = graphene.List(graphene.NonNull(RentalStatusEnum))
    period_type = RentalPeriodEnum()
    date_from = graphene.Date()
    date_to = graphene.Date()
    missing_price = graphene.Boolean()


class CancelRentalInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    reason = graphene.String(required=True)


class EndRentalInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    ended_on = graphene.Date(required=True, description="The last day on hire.")
    reason = graphene.String()


class ReleaseHirePeriodInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    last_day = graphene.Date(required=True, description="The last day this machine works for the item.")
    notes = graphene.String()


class ReturnRentalItemInput(graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    from_date = graphene.Date(required=True)
    equipment_uid = graphene.UUID(
        description="A substitute continuing the item's work; omit for the item's own machine."
    )
    notes = graphene.String()


class ExtendRentalInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    planned_end_date = graphene.Date(description="The new planned end; null clears it.")
    reason = graphene.String(required=True)
