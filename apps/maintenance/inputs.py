import graphene


class MaintenanceFilterInput(graphene.InputObjectType):
    equipment_uid = graphene.UUID()
    assignee_uid = graphene.UUID()
    task_type = graphene.String()
    status = graphene.String()
    due_date = graphene.Date()
    search = graphene.String()
    overdue = graphene.Boolean()


class MaintenanceTaskInput(graphene.InputObjectType):
    uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    task_type = graphene.String()
    title = graphene.String()
    due_date = graphene.Date()
    currency_code = graphene.String()
    assignee_uid = graphene.UUID()
    breakdown_uid = graphene.UUID()
    notes = graphene.String()


class MaintenanceTransitionInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    performed_at = graphene.DateTime(required=True)
    reason = graphene.String()
    performed_work = graphene.String()
    cost_amount = graphene.Decimal()
