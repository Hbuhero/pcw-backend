"""SSO protocol endpoints (mounted under ``/oauth2/`` + ``/.well-known/``).

Three audiences share this surface:

* **The project's frontend** (Bearer-authenticated, first-party scopes) drives the
  hosted consent screen: ``GET  /oauth2/authorize/validate`` and
  ``POST /oauth2/authorize/approve|deny`` — each carrying the RP's *original
  authorize query string* verbatim. Responses use the standard envelope.
* **External systems (RPs)** speak plain RFC shapes: ``POST /oauth2/token``
  (code + PKCE exchange, refresh), ``GET /oauth2/userinfo``,
  ``POST /oauth2/introspect``, ``POST /oauth2/revoke`` and the discovery
  documents. No envelope here — RP libraries parse the spec wire format.
* **Browsers sent to the backend authorize URL** are bounced to the SPA screen
  (``GET /oauth2/authorize``).
"""

import json
import logging
from json import JSONDecodeError

from django.conf import settings
from django.http import HttpResponseRedirect, JsonResponse
from django.views import View
from oauth2_provider.contrib.rest_framework import TokenHasReadWriteScope
from oauth2_provider.models import AbstractGrant, get_access_token_model, get_refresh_token_model
from oauth2_provider.settings import oauth2_settings
from oauth2_provider.views import TokenView
from oauth2_provider.views.mixins import OIDCOnlyMixin
from rest_framework.permissions import IsAuthenticated
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.authentication.enums import AuthEventChoices
from apps.authentication.events import record_authentication_event
from apps.authentication.gates import blocked_reason
from apps.core.exceptions import ApplicationError
from apps.core.graphql.status import get_status, resolve_message
from apps.core.ratelimit import throttle
from apps.sso import services
from apps.sso.constants import OIDC_SCOPES

logger = logging.getLogger(__name__)

# Generous ceiling per user: one sign-in needs 2-3 calls, a runaway loop needs
# hundreds. Cache-backed fixed window (apps.core.ratelimit).
_AUTHORIZE_RATELIMIT = (30, 300)


# ── Envelope helpers (SPA-facing views only) ───────────────────────────────
class _Info:
    """The slice of a resolver's ``info`` the message resolver reads."""

    def __init__(self, request):
        self.context = request


def _resolve_message(code: int, request, custom: str | None = None) -> str:
    return resolve_message(code, _Info(request), custom)


def _envelope(code: int, *, request, data=None, message: str | None = None, http_status: int = 200):
    body = {
        "success": bool(get_status(code).get("status")),
        "code": code,
        "message": _resolve_message(code, request, message),
    }
    if data is not None:
        body["data"] = data
    return Response(body, status=http_status)


def _camel_key(key: str) -> str:
    head, *rest = key.split("_")
    return head + "".join(part.title() for part in rest)


def _camel(value):
    """snake_case → camelCase, recursively — the SPA's JSON dialect."""
    if isinstance(value, dict):
        return {_camel_key(key): _camel(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_camel(item) for item in value]
    return value


class _AuthorizeAPIView(APIView):
    """Shared plumbing for the SPA-driven authorize endpoints."""

    permission_classes = [IsAuthenticated, TokenHasReadWriteScope]

    def _guarded(self, request, action):
        """Run one authorize action with rate limiting + error mapping."""
        try:
            limit, window = _AUTHORIZE_RATELIMIT
            throttle("sso-authorize", str(request.user.pk), limit=limit, window=window)
            return action()
        except services.AuthorizeProtocolError as exc:
            data = {"redirectUri": exc.redirect_uri} if exc.redirect_uri else None
            return _envelope(exc.code, request=request, data=data, message=exc.message, http_status=400)
        except ApplicationError as exc:
            return _envelope(exc.code, request=request, message=exc.message, http_status=400)


class AuthorizeValidateAPIView(_AuthorizeAPIView):
    """``GET /oauth2/authorize/validate?<original authorize query>``.

    Describes the RP's request for the consent screen: who is asking, which
    scopes (with human descriptions), and whether consent can be skipped.
    """

    def get(self, request):
        def action():
            described = services.validate_authorize_request(request._request, user=request.user)
            return _envelope(9001, request=request, data=_camel(described))

        return self._guarded(request, action)


class AuthorizeApproveAPIView(_AuthorizeAPIView):
    """``POST /oauth2/authorize/approve?<original authorize query>`` → redirect URI."""

    def post(self, request):
        def action():
            uri = services.approve_authorize_request(request._request, user=request.user)
            return _envelope(8024, request=request, data={"redirectUri": uri})

        return self._guarded(request, action)


class AuthorizeDenyAPIView(_AuthorizeAPIView):
    """``POST /oauth2/authorize/deny?<original authorize query>`` → error redirect URI."""

    def post(self, request):
        def action():
            uri = services.deny_authorize_request(request._request)
            return _envelope(8023, request=request, data={"redirectUri": uri})

        return self._guarded(request, action)


# ── RP-facing endpoints (RFC wire shapes) ──────────────────────────────────
class AuthorizeRedirectView(View):
    """``GET /oauth2/authorize`` — bounce the browser to the SPA consent screen.

    RPs that build the authorize URL from `authorization_endpoint` go straight
    to the frontend; this keeps RPs that assume the issuer hosts it working too.
    """

    def get(self, request):
        target = settings.FRONTEND_DOMAIN.rstrip("/") + settings.SSO_FRONTEND_AUTHORIZE_PATH
        query = request.META.get("QUERY_STRING", "")
        return HttpResponseRedirect(f"{target}?{query}" if query else target)


class SSOTokenView(TokenView):
    """``POST /oauth2/token`` — the RP token endpoint (code exchange + refresh).

    Deliberately separate from the first-party ``/oauth2/access_token``
    (``CustomTokenView``), which envelopes the body, embeds the full user
    payload (roles — none of an RP's business) and drops the ``id_token``.
    Here the DOT body passes through verbatim; we add the account gates
    (revoking on rejection, exactly like the first-party view), auditing and
    connection bookkeeping. The password grant is refused outright — its MFA
    enforcement lives on the first-party endpoint only.
    """

    ALLOWED_GRANTS = frozenset({"authorization_code", "refresh_token"})

    def post(self, request, *args, **kwargs):
        ip_address, user_agent = services._request_meta(request)
        grant_type = request.POST.get("grant_type", "")
        if grant_type not in self.ALLOWED_GRANTS:
            return JsonResponse(
                {
                    "error": "unsupported_grant_type",
                    "error_description": "This endpoint serves authorization_code and refresh_token grants.",
                },
                status=400,
            )

        response = super().post(request, *args, **kwargs)
        try:
            payload = json.loads(response.content.decode())
        except (JSONDecodeError, UnicodeDecodeError):
            return response

        token = payload.get("access_token")
        if not token:
            record_authentication_event(
                event_type=AuthEventChoices.FailedLogin.value,
                status="failure",
                ip_address=ip_address,
                user_agent=user_agent,
                error_message=payload.get("error_description") or payload.get("error", ""),
                metadata={"grant_type": grant_type, "channel": "sso"},
            )
            return response

        access = (
            get_access_token_model().objects.filter(token=token).select_related("user", "application").first()
        )
        if access is None or access.user is None:
            return response

        user = access.user
        gate = blocked_reason(user)
        if gate is not None:
            code, message = gate
            self._revoke_exchange(access)
            record_authentication_event(
                event_type=AuthEventChoices.FailedLogin.value,
                status="failure",
                user=user,
                ip_address=ip_address,
                user_agent=user_agent,
                error_message=f"SSO token exchange blocked (code {code})",
                metadata={"grant_type": grant_type, "channel": "sso"},
            )
            return JsonResponse({"error": "invalid_grant", "error_description": message}, status=400)

        is_refresh = grant_type == "refresh_token"
        record_authentication_event(
            event_type=(
                AuthEventChoices.TokenRefreshed if is_refresh else AuthEventChoices.TokenGenerated
            ).value,
            status="success",
            user=user,
            ip_address=ip_address,
            user_agent=user_agent,
            metadata={
                "grant_type": grant_type,
                "channel": "sso",
                "client": access.application.name,
                "scope": payload.get("scope", ""),
            },
        )
        services.touch_connection(user=user, application=access.application)
        return response

    @staticmethod
    def _revoke_exchange(access):
        """Delete the token family a rejected exchange just minted."""
        try:
            id_token = access.id_token
            get_refresh_token_model().objects.filter(access_token=access).delete()
            access.delete()
            if id_token is not None:
                id_token.delete()
        except Exception:  # pragma: no cover - best-effort cleanup
            logger.warning("Failed to revoke tokens for a blocked SSO exchange", exc_info=True)


class OpenIDConfigurationView(OIDCOnlyMixin, View):
    """``GET /.well-known/openid-configuration``.

    Hand-rolled instead of DOT's ``ConnectDiscoveryInfoView`` for two reasons:
    the ``authorization_endpoint`` must advertise the SPA consent screen (DOT
    can only ``reverse()`` its own URL names), and this project's ``/backend/``
    double-mount forbids registering DOT's namespaced urlconf anyway.
    """

    def get(self, request, *args, **kwargs):
        issuer = oauth2_settings.OIDC_ISS_ENDPOINT.rstrip("/")
        validator = oauth2_settings.OAUTH2_VALIDATOR_CLASS()
        data = {
            "issuer": issuer,
            "authorization_endpoint": (
                settings.FRONTEND_DOMAIN.rstrip("/") + settings.SSO_FRONTEND_AUTHORIZE_PATH
            ),
            "token_endpoint": f"{issuer}/oauth2/token",
            "userinfo_endpoint": f"{issuer}/oauth2/userinfo",
            "jwks_uri": f"{issuer}/.well-known/jwks.json",
            "introspection_endpoint": f"{issuer}/oauth2/introspect",
            "revocation_endpoint": f"{issuer}/oauth2/revoke",
            "scopes_supported": list(OIDC_SCOPES),
            "response_types_supported": ["code"],
            "grant_types_supported": ["authorization_code", "refresh_token"],
            "subject_types_supported": oauth2_settings.OIDC_SUBJECT_TYPES_SUPPORTED,
            "id_token_signing_alg_values_supported": ["RS256"],
            "token_endpoint_auth_methods_supported": (
                oauth2_settings.OIDC_TOKEN_ENDPOINT_AUTH_METHODS_SUPPORTED
            ),
            "code_challenge_methods_supported": [
                method for method, _label in AbstractGrant.CODE_CHALLENGE_METHODS
            ],
            "claims_supported": validator.get_discovery_claims(request),
        }
        response = JsonResponse(data)
        response["Access-Control-Allow-Origin"] = "*"
        return response
