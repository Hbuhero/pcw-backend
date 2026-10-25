import graphene


class WorkFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    work_date = graphene.Date()
    rental_uid = graphene.UUID()
    item_uid = graphene.UUID()
    planned_work_day_uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    operator_uid = graphene.UUID()
    category_uid = graphene.UUID()
    mode = graphene.String()
    search = graphene.String()
    include_voided = graphene.Boolean(default_value=False)


class WorkEntryInput(graphene.InputObjectType):
    uid = graphene.UUID()
    item_uid = graphene.UUID()
    assignment_uid = graphene.UUID()
    operator_uid = graphene.UUID()
    work_date = graphene.Date()
    mode = graphene.String()
    actual_base_minutes = graphene.Int()
    actual_extension_minutes = graphene.Int()
    category_uid = graphene.UUID()
    expected_extension_minutes = graphene.Int()
    breakdown_uid = graphene.UUID()
    occurred_at = graphene.DateTime()
    notes = graphene.String()
    complete_plan = graphene.Boolean()
    correction_reason = graphene.String()
    review_attribution = graphene.Boolean()


class PlannedWorkDayInput(graphene.InputObjectType):
    uid = graphene.UUID()
    item_uid = graphene.UUID()
    planned_date = graphene.Date()
    category_uid = graphene.UUID()
    expected_extension_minutes = graphene.Int()
    reason = graphene.String()


class PlanCompletionInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    reason = graphene.String()


class VoidWorkEntryInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    reason = graphene.String(required=True)
