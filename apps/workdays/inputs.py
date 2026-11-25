import graphene


class WorkFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    work_date = graphene.Date()
    date_from = graphene.Date()
    date_to = graphene.Date()
    rental_uid = graphene.UUID()
    item_uid = graphene.UUID()
    work_day_uid = graphene.UUID()
    equipment_uid = graphene.UUID()
    operator_uid = graphene.UUID()
    kind = graphene.String()
    search = graphene.String()
    include_voided = graphene.Boolean(default_value=False)


class ExpectedHoursInput(graphene.InputObjectType):
    day_minutes = graphene.Int(required=True)
    night_minutes = graphene.Int(required=True)
    extension_minutes = graphene.Int(required=True)


class WorkEntryInput(graphene.InputObjectType):
    uid = graphene.UUID()
    item_uid = graphene.UUID()
    work_date = graphene.Date()
    equipment_uid = graphene.UUID()
    operator_uid = graphene.UUID()
    day_minutes = graphene.Int()
    night_minutes = graphene.Int()
    extension_minutes = graphene.Int()
    resumes_work_day_uid = graphene.UUID(description="The interrupted day this entry finishes.")
    expected = ExpectedHoursInput(description="Sets the day's expected hours; not for resumes.")
    notes = graphene.String()
    correction_reason = graphene.String()


class WorkDayInput(graphene.InputObjectType):
    item_uid = graphene.UUID(required=True)
    work_date = graphene.Date(required=True)
    expected = ExpectedHoursInput(required=True)
    notes = graphene.String()


class VoidWorkEntryInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    reason = graphene.String(required=True)
