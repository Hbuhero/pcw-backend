import graphene

from apps.sso.enums import ClientSystemStatusEnum


class ClientSystemInput(graphene.InputObjectType):
    name = graphene.String(required=True)
    redirect_uris = graphene.List(graphene.NonNull(graphene.String), required=True)
    description = graphene.String()
    description_sw = graphene.String()
    logo_url = graphene.String()
    homepage_url = graphene.String()
    notes = graphene.String()
    confidential = graphene.Boolean(
        default_value=True,
        description="Confidential (server-side) client with a secret; false = public SPA/mobile client (PKCE only).",
    )
    skip_consent = graphene.Boolean(
        default_value=False,
        description="Trusted in-house system — skip the consent screen on first sign-in.",
    )


class ClientSystemUpdateInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    name = graphene.String()
    redirect_uris = graphene.List(graphene.NonNull(graphene.String))
    description = graphene.String()
    description_sw = graphene.String()
    logo_url = graphene.String()
    homepage_url = graphene.String()
    notes = graphene.String()
    skip_consent = graphene.Boolean()


class ClientSystemStatusInput(graphene.InputObjectType):
    uid = graphene.UUID(required=True)
    status = graphene.Field(ClientSystemStatusEnum, required=True)
