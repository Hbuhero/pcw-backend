"""GraphQL inputs for the customers register."""

import graphene


class CustomerInput(graphene.InputObjectType):
    uid = graphene.UUID()
    name = graphene.String()
    phone = graphene.String()
    email = graphene.String()
    address = graphene.String()
    tin = graphene.String(
        description="Optional taxpayer identification number, written as 123-456-789. Unique."
    )
    vrn = graphene.String(description="Optional TRA VAT registration number, written as 40-012345-A. Unique.")
    representative_name = graphene.String(description="Required: the person who speaks for the customer.")
    representative_phone = graphene.String(description="Required: the representative's phone number.")
    active = graphene.Boolean()


class CustomerFilterInput(graphene.InputObjectType):
    uid = graphene.UUID()
    search = graphene.String()
    include_inactive = graphene.Boolean(default_value=False)
