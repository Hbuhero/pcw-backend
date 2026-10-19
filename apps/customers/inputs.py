"""GraphQL inputs for the customers register."""

import graphene


class CustomerInput(graphene.InputObjectType):
    uid = graphene.UUID()
    name = graphene.String()
    phone = graphene.String()
    email = graphene.String()
    address = graphene.String()
    identification_reference = graphene.String()
    active = graphene.Boolean()


class CustomerFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    search = graphene.String()
    include_inactive = graphene.Boolean(default_value=False)
