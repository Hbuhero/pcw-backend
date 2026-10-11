"""OAuth2/OIDC validator used when single sign-on is enabled
(``OAUTH2_PROVIDER["OAUTH2_VALIDATOR_CLASS"]``).

Builds on :class:`~apps.authentication.oauth_validator.FirstPartyOAuth2Validator`
(which gates every token *use*) and adds:

* **Identity claims** — ``sub`` is the public ``user.uid`` (UUIDv7), never the
  internal integer pk; the identity-only claim set (name/username/email) is
  gated by the standard ``profile``/``email`` scopes via DOT's
  ``oidc_claim_scope`` map.
* **Account gates** — a code exchange for a user who was suspended/blocked
  between consent and exchange fails (defense-in-depth; the views give the
  specific 8010–8013 messaging, this layer returns a standard
  ``invalid_grant``).
* **Client kill-switch** — a DISABLED client system fails client
  authentication and client-id validation everywhere DOT consults them
  (authorize, token, introspect, revoke).
"""

from django.contrib.auth.models import update_last_login

from apps.authentication.gates import blocked_reason
from apps.authentication.oauth_validator import FirstPartyOAuth2Validator
from apps.core.enums import AuthProviderChoices
from apps.sso.scopes import is_client_system

_DISCOVERY_CLAIMS = [
    "sub",
    "name",
    "given_name",
    "family_name",
    "preferred_username",
    "email",
    "email_verified",
]


def _client_system_blocked(application) -> bool:
    """True when the application is a client system whose profile is disabled."""
    return is_client_system(application) and not application.sso_profile.is_usable


class SsoOAuth2Validator(FirstPartyOAuth2Validator):
    # ── Identity claims ────────────────────────────────────────────────────
    def get_claim_dict(self, request):
        claims = super().get_claim_dict(request)
        claims["sub"] = str(request.user.uid)
        return claims

    def get_additional_claims(self, request):
        user = request.user
        return {
            "name": user.get_full_name(),
            "given_name": user.first_name,
            "family_name": user.last_name,
            "preferred_username": user.email,
            "email": user.email,
            # Local (DB) accounts prove their email via OTP; Google/LDAP
            # identities arrive provider-verified.
            "email_verified": bool(user.is_verified or user.auth_provider != AuthProviderChoices.DB.value),
        }

    def get_discovery_claims(self, request):
        # The stock implementation advertises only ["sub"] when
        # get_additional_claims takes the request; ours is static, so say so.
        return _DISCOVERY_CLAIMS

    def get_id_token_dictionary(self, token, token_handler, request):
        # `auth_time` reads user.last_login, which historically nothing outside
        # /admin ever set — backfill defensively so id_token creation never 500s.
        if request.user.last_login is None:
            update_last_login(None, request.user)
        return super().get_id_token_dictionary(token, token_handler, request)

    # ── Account gates ──────────────────────────────────────────────────────
    def validate_code(self, client_id, code, client, request, *args, **kwargs):
        if not super().validate_code(client_id, code, client, request, *args, **kwargs):
            return False
        return blocked_reason(request.user) is None

    # ── Client kill-switch ─────────────────────────────────────────────────
    def validate_client_id(self, client_id, request, *args, **kwargs):
        if not super().validate_client_id(client_id, request, *args, **kwargs):
            return False
        return not _client_system_blocked(request.client)

    def authenticate_client(self, request, *args, **kwargs):
        if not super().authenticate_client(request, *args, **kwargs):
            return False
        return not _client_system_blocked(request.client)

    def authenticate_client_id(self, client_id, request, *args, **kwargs):
        if not super().authenticate_client_id(client_id, request, *args, **kwargs):
            return False
        return not _client_system_blocked(request.client)
