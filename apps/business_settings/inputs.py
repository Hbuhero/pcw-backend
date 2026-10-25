import graphene


class CurrencyInput(graphene.InputObjectType):
    uid = graphene.UUID()
    code = graphene.String(required=True)
    name = graphene.String(required=True)
    symbol = graphene.String()
    decimal_places = graphene.Int(required=True)


class CurrencyFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    search = graphene.String()
    include_inactive = graphene.Boolean(default_value=False)


class WorkCategoryInput(graphene.InputObjectType):
    uid = graphene.UUID()
    name = graphene.String(required=True)
    minimum_base_minutes = graphene.Int()
    maximum_base_minutes = graphene.Int()


class WorkCategoryFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    search = graphene.String()
    include_inactive = graphene.Boolean(default_value=False)
