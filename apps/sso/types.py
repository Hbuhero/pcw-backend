import graphene
from graphene_django import DjangoObjectType

from apps.sso.enums import ClientSystemStatusEnum
from apps.sso.models import ClientSystemProfile, UserAppConnection


class ClientSystemType(DjangoObjectType):
    """A registered external system (profile row + its OAuth2 Application)."""

    status = ClientSystemStatusEnum()
    name = graphene.String()
    client_id = graphene.String()
    redirect_uris = graphene.List(graphene.String)
    confidential = graphene.Boolean()
    skip_consent = graphene.Boolean()
    connection_count = graphene.Int(description="Users currently connected (non-revoked).")

    class Meta:
        model = ClientSystemProfile
        fields = (
            "uid",
            "description",
            "description_sw",
            "logo_url",
            "homepage_url",
            "status",
            "notes",
            "created_at",
            "updated_at",
        )

    def resolve_name(self, info):
        return self.application.name

    def resolve_client_id(self, info):
        return self.application.client_id

    def resolve_redirect_uris(self, info):
        return self.application.redirect_uris.split()

    def resolve_confidential(self, info):
        return self.application.client_type == self.application.CLIENT_CONFIDENTIAL

    def resolve_skip_consent(self, info):
        return self.application.skip_authorization

    def resolve_connection_count(self, info):
        annotated = getattr(self, "connection_count", None)
        if annotated is not None:
            return annotated
        return self.application.user_connections.filter(revoked=False).count()


class ClientSystemCredentialsType(graphene.ObjectType):
    """Create/rotate payload — the ONLY time the plaintext secret is readable."""

    client_system = graphene.Field(ClientSystemType)
    client_id = graphene.String()
    client_secret = graphene.String(
        description="Shown once — stored hashed and unrecoverable afterwards. Empty for public clients."
    )


class ConnectedSystemType(DjangoObjectType):
    """One external system the current user has signed in to with their account here."""

    name = graphene.String()
    description = graphene.String()
    description_sw = graphene.String()
    logo_url = graphene.String()
    homepage_url = graphene.String()
    scopes = graphene.List(graphene.String)

    class Meta:
        model = UserAppConnection
        fields = ("uid", "last_used", "revoked", "created_at")

    def resolve_name(self, info):
        return self.application.name

    def _profile(self):
        try:
            return self.application.sso_profile
        except ClientSystemProfile.DoesNotExist:
            return None

    def resolve_description(self, info):
        profile = self._profile()
        return profile.description if profile else ""

    def resolve_description_sw(self, info):
        profile = self._profile()
        return profile.description_sw if profile else ""

    def resolve_logo_url(self, info):
        profile = self._profile()
        return profile.logo_url if profile else ""

    def resolve_homepage_url(self, info):
        profile = self._profile()
        return profile.homepage_url if profile else ""

    def resolve_scopes(self, info):
        return self.scopes.split()
