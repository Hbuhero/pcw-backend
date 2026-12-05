import graphene


class OperatorInput(graphene.InputObjectType):
    uid = graphene.UUID()
    name = graphene.String()
    phone = graphene.String()
    date_of_birth = graphene.Date()
    licence_number = graphene.String()
    next_of_kin_name = graphene.String()
    next_of_kin_phone = graphene.String()
    equipment_uids = graphene.List(
        graphene.NonNull(graphene.UUID),
        description="The full set of equipment the operator can operate; omit to keep it unchanged.",
    )
    active = graphene.Boolean()


class OperatorFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    search = graphene.String()
    equipment_uid = graphene.UUID(description="Only operators qualified to operate this equipment.")
    include_inactive = graphene.Boolean(default_value=False)
