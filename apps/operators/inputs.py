import graphene


class OperatorInput(graphene.InputObjectType):
    uid = graphene.UUID()
    name = graphene.String()
    phone = graphene.String()
    active = graphene.Boolean()


class OperatorFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    search = graphene.String()
    include_inactive = graphene.Boolean(default_value=False)
