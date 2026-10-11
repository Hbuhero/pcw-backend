import logging

import graphene

from apps.core.decorators import authenticated, has_permission, log_errors_and_warnings
from apps.core.enums import to_values
from apps.core.graphql.context import current_user
from apps.core.graphql.response import Response
from apps.sso import services
from apps.sso.inputs import ClientSystemInput, ClientSystemStatusInput, ClientSystemUpdateInput
from apps.sso.permissions import MANAGE_SSO_CLIENTS
from apps.sso.types import ClientSystemCredentialsType, ClientSystemType, ConnectedSystemType

logger = logging.getLogger(__name__)

_SECRET_NOTE = "Copy the client secret now — it is stored hashed and can never be shown again."  # noqa: S105 — a message, not a secret


class CreateClientSystem(graphene.Mutation):
    """Register an external system that signs people in with their account here."""

    class Arguments:
        input = ClientSystemInput(required=True)

    Output = Response.get_response_type(ClientSystemCredentialsType)

    @classmethod
    @has_permission(permissions=[MANAGE_SSO_CLIENTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        profile, secret = services.create_client_system(
            name=input.name,
            redirect_uris=list(input.redirect_uris),
            description=input.description or "",
            description_sw=input.description_sw or "",
            logo_url=input.logo_url or "",
            homepage_url=input.homepage_url or "",
            notes=input.notes or "",
            confidential=input.confidential,
            skip_consent=input.skip_consent,
        )
        payload = ClientSystemCredentialsType(
            client_system=profile, client_id=profile.application.client_id, client_secret=secret
        )
        message = f"Client system registered. {_SECRET_NOTE}" if secret else "Client system registered."
        return Response.build_response(code=9025, info=info, data=payload, custom_message=message)


class UpdateClientSystem(graphene.Mutation):
    class Arguments:
        input = ClientSystemUpdateInput(required=True)

    Output = Response.get_response_type(ClientSystemType)

    @classmethod
    @has_permission(permissions=[MANAGE_SSO_CLIENTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        profile = services.update_client_system(
            uid=input.uid,
            name=input.name,
            redirect_uris=list(input.redirect_uris) if input.redirect_uris is not None else None,
            description=input.description,
            description_sw=input.description_sw,
            logo_url=input.logo_url,
            homepage_url=input.homepage_url,
            notes=input.notes,
            skip_consent=input.skip_consent,
        )
        return Response.build_response(code=9025, info=info, data=profile)


class SetClientSystemStatus(graphene.Mutation):
    """ACTIVE ⇄ DISABLED. Disabling also revokes every outstanding token."""

    class Arguments:
        input = ClientSystemStatusInput(required=True)

    Output = Response.get_response_type(ClientSystemType)

    @classmethod
    @has_permission(permissions=[MANAGE_SSO_CLIENTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, input):
        profile = services.set_client_system_status(uid=input.uid, status=to_values(input.status))
        return Response.build_response(code=9025, info=info, data=profile)


class RotateClientSystemSecret(graphene.Mutation):
    """Mint a new client secret; the old one stops working immediately."""

    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(ClientSystemCredentialsType)

    @classmethod
    @has_permission(permissions=[MANAGE_SSO_CLIENTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        profile, secret = services.rotate_client_secret(uid=uid)
        payload = ClientSystemCredentialsType(
            client_system=profile, client_id=profile.application.client_id, client_secret=secret
        )
        return Response.build_response(
            code=9025, info=info, data=payload, custom_message=f"Secret rotated. {_SECRET_NOTE}"
        )


class DeleteClientSystem(graphene.Mutation):
    """Retire a client system: revoke every token and soft-delete the registration."""

    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(ClientSystemType)

    @classmethod
    @has_permission(permissions=[MANAGE_SSO_CLIENTS])
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        profile = services.delete_client_system(uid=uid)
        return Response.build_response(
            code=9001, info=info, data=profile, custom_message="Client system deleted."
        )


class RevokeMyConnectedSystem(graphene.Mutation):
    """Self-service disconnect: sign me out of that system and forget my consent."""

    class Arguments:
        uid = graphene.UUID(required=True)

    Output = Response.get_response_type(ConnectedSystemType)

    @classmethod
    @authenticated()
    @log_errors_and_warnings
    def mutate(cls, root, info, uid):
        connection = services.revoke_connection(user=current_user(info), uid=uid)
        return Response.build_response(code=9027, info=info, data=connection)


class Mutation(graphene.ObjectType):
    create_client_system = CreateClientSystem.Field(description="permissions=['can_manage_sso_clients']")
    update_client_system = UpdateClientSystem.Field(description="permissions=['can_manage_sso_clients']")
    set_client_system_status = SetClientSystemStatus.Field(
        description="permissions=['can_manage_sso_clients']"
    )
    rotate_client_system_secret = RotateClientSystemSecret.Field(
        description="permissions=['can_manage_sso_clients']"
    )
    delete_client_system = DeleteClientSystem.Field(description="permissions=['can_manage_sso_clients']")
    revoke_my_connected_system = RevokeMyConnectedSystem.Field(
        description="Disconnect one of my connected systems. Any authenticated user."
    )
