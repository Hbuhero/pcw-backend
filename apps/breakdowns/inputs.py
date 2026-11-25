import graphene

from apps.workdays.inputs import ExpectedHoursInput


class BreakdownFilterInput(graphene.InputObjectType):
    rental_uid = graphene.UUID()
    item_uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    open = graphene.Boolean()
    occurred_date = graphene.Date()
    search = graphene.String()


class ReportBreakdownInput(graphene.InputObjectType):
    equipment_uid = graphene.UUID(required=True)
    occurred_at = graphene.DateTime(required=True)
    title = graphene.String(
        required=True, description="A short name people recognise, e.g. 'EX-01 hydraulic leak'."
    )
    description = graphene.String(required=True)
    work_day_uid = graphene.UUID(description="The work day this breakdown interrupted.")
    item_uid = graphene.UUID(description="Record the interrupted day for this rental item in the same save.")
    operator_uid = graphene.UUID()
    day_minutes = graphene.Int(description="Normal day-shift minutes worked before the breakdown.")
    night_minutes = graphene.Int()
    extension_minutes = graphene.Int()
    expected = ExpectedHoursInput(description="The interrupted day's expected hours.")


class ResolveBreakdownInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    resolved_at = graphene.DateTime(required=True)
    repair_notes = graphene.String()
    repair_cost = graphene.Decimal()
    currency_code = graphene.String()


class UpdateBreakdownInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    title = graphene.String()
    description = graphene.String()
    repair_notes = graphene.String()
    repair_cost = graphene.Decimal()
    currency_code = graphene.String()


class ReplaceBrokenEquipmentInput(graphene.InputObjectType):
    breakdown_uid = graphene.UUID(required=True)
    replacement_equipment_uid = graphene.UUID(required=True)
    from_date = graphene.Date(
        required=True, description="First day the replacement works; may be the breakdown day."
    )
    reason = graphene.String(required=True)
