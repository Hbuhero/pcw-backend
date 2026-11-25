"""GraphQL inputs for the customers register."""

import graphene


class CustomerInput(graphene.InputObjectType):
    uid = graphene.UUID()
    name = graphene.String()
    phone = graphene.String()
    email = graphene.String()
    address = graphene.String()
    identification_reference = graphene.String()
    tin = graphene.String(description="Taxpayer identification number: nine digits, e.g. 123-456-789.")
    active = graphene.Boolean()


class CustomerFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    search = graphene.String()
    include_inactive = graphene.Boolean(default_value=False)
