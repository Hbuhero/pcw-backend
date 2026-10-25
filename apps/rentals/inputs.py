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
    period_type = RentalPeriodEnum()
    start_date = graphene.Date()
    planned_end_date = graphene.Date()
    operator_payment_mode = OperatorPaymentModeEnum()
    notes = graphene.String()
    items = graphene.List(graphene.NonNull(RentalItemInput))


class RentalFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    customer_uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    search = graphene.String()
    status = RentalStatusEnum()
    period_type = RentalPeriodEnum()
    date_from = graphene.Date()
    date_to = graphene.Date()
    missing_price = graphene.Boolean()


class CancelRentalInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    reason = graphene.String(required=True)


class CompleteRentalInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    completed_on = graphene.Date(required=True)


class ReleaseRentalEquipmentInput(graphene.InputObjectType):
    assignment_uid = graphene.UUID(required=True)
    released_at = graphene.DateTime(required=True)


class ReplaceRentalEquipmentInput(graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    current_assignment_uid = graphene.UUID(required=True)
    breakdown_uid = graphene.UUID(required=True)
    replacement_equipment_uid = graphene.UUID(required=True)
    effective_at = graphene.DateTime(required=True)
    reason = graphene.String(required=True)


class EndRentalReplacementInput(graphene.InputObjectType):
    assignment_uid = graphene.UUID(required=True)
    effective_at = graphene.DateTime(required=True)
    return_to_original = graphene.Boolean(required=True)
    end_notes = graphene.String()


class ExtendRentalInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    planned_end_date = graphene.Date(required=True)
    reason = graphene.String(required=True)
