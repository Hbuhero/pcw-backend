import graphene


class BreakdownFilterInput(graphene.InputObjectType):
    rental_uid = graphene.UUID()
    item_uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    repair_status = graphene.String()
    search = graphene.String()
    needs_readiness = graphene.Boolean()
    occurred_date = graphene.Date()
    replacement = graphene.String()


class RepairUpdateInput(graphene.InputObjectType):
    breakdown_uid = graphene.UUID(required=True)
    performed_at = graphene.DateTime(required=True)
    description = graphene.String(required=True)
    currency_code = graphene.String(required=True)
    resulting_status = graphene.String()
    cost_amount = graphene.Decimal()


class BreakdownLifecycleInput(graphene.InputObjectType):
    breakdown_uid = graphene.UUID(required=True)
    performed_at = graphene.DateTime(required=True)
    reason = graphene.String(required=True)


class CorrectBreakdownInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    description = graphene.String(required=True)
    reason = graphene.String(required=True)
