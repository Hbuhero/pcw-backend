"""Single sign-on write services — the authorize/consent flow and client-system registry.

The project's frontend hosts the authorize/consent *screen*; these services do the
protocol work against django-oauth-toolkit's ``OAuthLibCore`` (the same engine
behind DOT's own session-based ``AuthorizationView``, minus the session): the
SPA forwards the RP's original authorize query string verbatim, we validate it,
and on approval we mint the authorization code and hand back the fully-formed
redirect URI for the browser to follow.

Contract (API → services → models): raises
:class:`~apps.core.exceptions.ApplicationError` subclasses; the views map them
onto the standard envelope. :class:`AuthorizeProtocolError` additionally
carries a *safe* ``redirect_uri`` when the OAuth2 spec says the error should be
returned to the RP (never for a bad client_id/redirect_uri — those must die
on our screen, or an attacker could bounce users anywhere).
"""

import logging
from urllib.parse import urlparse

from django.conf import settings
from django.contrib.auth.models import update_last_login
from django.db import transaction
from django.utils import timezone
from oauth2_provider.exceptions import FatalClientError, OAuthToolkitError
from oauth2_provider.generators import generate_client_secret
from oauth2_provider.models import (
    get_access_token_model,
    get_application_model,
    get_grant_model,
    get_id_token_model,
    get_refresh_token_model,
)
from oauth2_provider.oauth2_backends import get_oauthlib_core
from oauth2_provider.scopes import get_scopes_backend
from oauth2_provider.settings import oauth2_settings

from apps.authentication.enums import AuthEventChoices
from apps.authentication.events import record_authentication_event
from apps.authentication.gates import blocked_reason
from apps.core.exceptions import (
    ApplicationError,
    DuplicateError,
    NotFoundError,
    PermissionDeniedError,
    ValidationError,
)
from apps.core.utils import get_client_ip
from apps.notifications.services import queue_for
from apps.sso.enums import ClientSystemStatusChoices
from apps.sso.models import ClientSystemProfile, UserAppConnection
from apps.sso.notifications import MY_CONNECTED_SYSTEMS, SSO_SYSTEM_CONNECTED

logger = logging.getLogger(__name__)

# The credentials DOT's own form_valid rebuilds before minting the code —
# never echo oauthlib's returned dict wholesale (it carries internals).
_CREDENTIAL_KEYS = ("client_id", "redirect_uri", "response_type", "state")
_OPTIONAL_CREDENTIAL_KEYS = ("code_challenge", "code_challenge_method", "nonce", "claims")


class AuthorizeProtocolError(ApplicationError):
    """An authorize request the protocol rejected.

    ``redirect_uri``, when set, is the spec-mandated error bounce-back to the
    RP (already carrying ``error=…&state=…``); when ``None`` the request was
    fatally wrong (unknown client / unregistered redirect) and the SPA must
    show the error instead of redirecting.
    """

    default_code = 8020

    def __init__(self, message: str | None = None, code: int | None = None, redirect_uri=None):
        super().__init__(message, code)
        self.redirect_uri = redirect_uri


# ── OAuthLib plumbing ──────────────────────────────────────────────────────
_oauthlib_core = None


def _core():
    """Process-wide ``OAuthLibCore`` (mirrors DOT's per-view-class cache)."""
    global _oauthlib_core
    if _oauthlib_core is None:
        _oauthlib_core = get_oauthlib_core()
    return _oauthlib_core


def _request_meta(request) -> tuple[str | None, str]:
    return get_client_ip(request), request.META.get("HTTP_USER_AGENT", "")


def _authorize_error(exc: OAuthToolkitError) -> AuthorizeProtocolError:
    """Map a DOT/oauthlib authorize failure onto our status codes."""
    err = exc.oauthlib_error
    name = (getattr(err, "error", "") or "").lower()
    description = getattr(err, "description", "") or ""

    redirect_uri = None
    if not isinstance(exc, FatalClientError):
        target = getattr(err, "redirect_uri", None)
        if target:
            separator = "&" if "?" in target else "?"
            redirect_uri = f"{target}{separator}{err.urlencoded}"

    lowered = description.lower()
    if "redirect" in lowered:
        code = 8022
    elif "client" in name or "client" in lowered:
        code = 8021
    else:
        code = 8020
    return AuthorizeProtocolError(description or None, code=code, redirect_uri=redirect_uri)


def _validated(django_request) -> tuple[list, dict]:
    try:
        return _core().validate_authorization_request(django_request)
    except OAuthToolkitError as exc:  # FatalClientError subclasses this
        raise _authorize_error(exc) from exc


def _rebuild_credentials(credentials: dict) -> dict:
    rebuilt = {key: credentials.get(key) for key in _CREDENTIAL_KEYS}
    rebuilt.update({key: credentials[key] for key in _OPTIONAL_CREDENTIAL_KEYS if credentials.get(key)})
    return rebuilt


def _load_application(client_id: str):
    Application = get_application_model()
    return Application.objects.select_related("sso_profile").filter(client_id=client_id).first()


# ── Authorize / consent (driven by the SPA screen) ─────────────────────────
def validate_authorize_request(django_request, *, user) -> dict:
    """Validate an RP's authorize query and describe it for the consent screen.

    ``django_request`` must carry the RP's original authorize query string
    verbatim (the SPA forwards ``location.search`` unchanged).
    """
    scopes, credentials = _validated(django_request)
    application = _load_application(credentials["client_id"])
    if application is None:  # pragma: no cover — validator already refused it
        raise AuthorizeProtocolError(code=8021)

    try:
        profile = application.sso_profile
    except ClientSystemProfile.DoesNotExist:
        profile = None

    connection = UserAppConnection.objects.filter(user=user, application=application).first()
    skip_consent = bool(
        application.skip_authorization or (connection is not None and connection.covers(scopes))
    )

    all_scopes = get_scopes_backend().get_all_scopes()
    return {
        "client": {
            "name": application.name,
            "client_id": application.client_id,
            "description": profile.description if profile else "",
            "description_sw": profile.description_sw if profile else "",
            "logo_url": profile.logo_url if profile else "",
            "homepage_url": profile.homepage_url if profile else "",
        },
        "scopes": [{"name": scope, "description": all_scopes.get(scope, scope)} for scope in scopes],
        "skip_consent": skip_consent,
        "already_connected": connection is not None and not connection.revoked,
        "params": {key: credentials.get(key) for key in (*_CREDENTIAL_KEYS, *_OPTIONAL_CREDENTIAL_KEYS)},
    }


def approve_authorize_request(django_request, *, user) -> str:
    """Mint the authorization code; return the RP redirect URI (`?code=…&state=…`).

    Re-validates everything server-side — the SPA's earlier `validate` call is
    presentation, not authority.
    """
    ip_address, user_agent = _request_meta(django_request)

    gate = blocked_reason(user)
    if gate is not None:
        code, message = gate
        record_authentication_event(
            event_type=AuthEventChoices.FailedLogin.value,
            status="failure",
            user=user,
            ip_address=ip_address,
            user_agent=user_agent,
            error_message=f"SSO authorize blocked (code {code})",
        )
        raise PermissionDeniedError(message, code=code)

    scopes, credentials = _validated(django_request)
    application = _load_application(credentials["client_id"])

    # create_authorization_response reads the grant owner from request.user;
    # set it explicitly so the service is deterministic regardless of which
    # authentication layer populated the request.
    django_request.user = user
    try:
        # NB: scopes must be the *list* — oauthlib's create path stores the value
        # verbatim, and a joined string would be scope-checked character-by-character.
        uri, _headers, _body, _status = _core().create_authorization_response(
            request=django_request,
            scopes=scopes,
            credentials=_rebuild_credentials(credentials),
            allow=True,
        )
    except OAuthToolkitError as exc:
        raise _authorize_error(exc) from exc

    _upsert_connection(user=user, application=application, scopes=scopes)
    update_last_login(None, user)  # type: ignore[arg-type]  # the consent moment is an authentication moment
    record_authentication_event(
        event_type=AuthEventChoices.ConsentGranted.value,
        status="success",
        user=user,
        ip_address=ip_address,
        user_agent=user_agent,
        metadata={"client": application.name, "scopes": " ".join(scopes)},
    )
    return uri


def deny_authorize_request(django_request) -> str:
    """Refuse the RP's request; return its `error=access_denied&state=…` redirect."""
    scopes, credentials = _validated(django_request)
    try:
        _core().create_authorization_response(
            request=django_request,
            scopes=scopes,
            credentials=_rebuild_credentials(credentials),
            allow=False,
        )
    except FatalClientError as exc:
        raise _authorize_error(exc) from exc
    except OAuthToolkitError as exc:
        err = exc.oauthlib_error
        target = getattr(err, "redirect_uri", "") or credentials.get("redirect_uri", "")
        separator = "&" if "?" in target else "?"
        return f"{target}{separator}{err.urlencoded}"
    raise ApplicationError("The deny request did not produce a redirect", code=8020)


def _upsert_connection(*, user, application, scopes) -> UserAppConnection:
    granted = " ".join(scopes)
    connection = UserAppConnection.objects.filter(user=user, application=application).first()
    first_connect = connection is None or connection.revoked

    if connection is None:
        connection = UserAppConnection.objects.create(
            user=user, application=application, scopes=granted, last_used=timezone.now()
        )
    else:
        connection.scopes = " ".join(sorted(set(connection.scopes.split()) | set(scopes)))
        connection.revoked = False
        connection.last_used = timezone.now()
        connection.save(update_fields=["scopes", "revoked", "last_used", "updated_at"])

    if first_connect:
        project = settings.PROJECT_NAME
        queue_for(
            [user],
            SSO_SYSTEM_CONNECTED,
            title=f"New system connected to your {project} account",
            message=(
                f"You signed in to {application.name} using your {project} account. "
                "If this wasn't you, open your profile and revoke its access."
            ),
            url=MY_CONNECTED_SYSTEMS,
        )
    return connection


# ── Connected-systems self-service ─────────────────────────────────────────
def touch_connection(*, user, application) -> None:
    """Stamp `last_used` on a successful sign-in through `application`."""
    UserAppConnection.objects.filter(user=user, application=application).update(last_used=timezone.now())


def revoke_connection(*, user, uid) -> UserAppConnection:
    """Disconnect one system: kill its tokens and require fresh consent next time."""
    connection = UserAppConnection.objects.filter(user=user, uid=uid).select_related("application").first()
    if connection is None:
        raise NotFoundError("Connected system not found", code=9026)

    with transaction.atomic():
        _purge_tokens(application=connection.application, user=user)
        if not connection.revoked:
            connection.revoked = True
            connection.save(update_fields=["revoked", "updated_at"])

    record_authentication_event(
        event_type=AuthEventChoices.TokenRevoked.value,
        status="success",
        user=user,
        metadata={"client": connection.application.name, "reason": "connection_revoked"},
    )
    return connection


def _purge_tokens(*, application, user=None) -> None:
    """Hard-delete the OAuth artifacts binding `user` (or everyone) to `application`."""
    lookup = {"application": application}
    if user is not None:
        lookup["user"] = user
    get_refresh_token_model().objects.filter(**lookup).delete()
    get_access_token_model().objects.filter(**lookup).delete()
    get_grant_model().objects.filter(**lookup).delete()
    get_id_token_model().objects.filter(**lookup).delete()


# ── Client-system registry (staff) ─────────────────────────────────────────
def _validate_redirect_uris(redirect_uris) -> list[str]:
    uris = [uri.strip() for uri in (redirect_uris or []) if uri and uri.strip()]
    if not uris:
        raise ValidationError("At least one redirect URI is required", code=9005)
    allowed = [scheme.lower() for scheme in oauth2_settings.ALLOWED_REDIRECT_URI_SCHEMES]
    for uri in uris:
        parsed = urlparse(uri)
        if not parsed.scheme or not parsed.netloc:
            raise ValidationError(f"Redirect URI must be absolute: {uri}")
        if parsed.scheme.lower() not in allowed:
            raise ValidationError(
                f"Redirect URI scheme '{parsed.scheme}' is not allowed (allowed: {', '.join(allowed)})"
            )
        if parsed.fragment:
            raise ValidationError(f"Redirect URI must not contain a fragment: {uri}")
    return uris


def create_client_system(
    *,
    name: str,
    redirect_uris: list[str],
    description: str = "",
    description_sw: str = "",
    logo_url: str = "",
    homepage_url: str = "",
    notes: str = "",
    confidential: bool = True,
    skip_consent: bool = False,
) -> tuple[ClientSystemProfile, str]:
    """Register an external system; returns (profile, plaintext_secret).

    The secret is hashed at rest (DOT's ``ClientSecretField``), so the returned
    plaintext is the **only** time it can ever be read — surface it once.
    """
    name = (name or "").strip()
    if not name:
        raise ValidationError("A client system name is required", code=9005)
    Application = get_application_model()
    if Application.objects.filter(name__iexact=name).exists():
        raise DuplicateError("A client system with this name already exists")

    uris = _validate_redirect_uris(redirect_uris)
    application = Application(
        name=name,
        redirect_uris=" ".join(uris),
        client_type=(Application.CLIENT_CONFIDENTIAL if confidential else Application.CLIENT_PUBLIC),
        authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        # RS256 is mandatory here: secrets are hashed at rest, so HS256 (which
        # signs with the plaintext secret) can never work for these clients.
        algorithm=Application.RS256_ALGORITHM,
        skip_authorization=skip_consent,
    )
    # Captured before save() — pre_save hashes it irreversibly.
    plaintext_secret = application.client_secret if confidential else ""

    with transaction.atomic():
        application.save()
        profile = ClientSystemProfile.objects.create(
            application=application,
            description=description,
            description_sw=description_sw,
            logo_url=logo_url,
            homepage_url=homepage_url,
            notes=notes,
        )
    logger.info("[create_client_system] registered %s (%s)", name, application.client_id)
    return profile, plaintext_secret


def get_client_system(uid) -> ClientSystemProfile:
    profile = ClientSystemProfile.objects.select_related("application").filter(uid=uid).first()
    if profile is None:
        raise NotFoundError("Client system not found", code=9026)
    return profile


def update_client_system(
    *,
    uid,
    name: str | None = None,
    redirect_uris: list[str] | None = None,
    description: str | None = None,
    description_sw: str | None = None,
    logo_url: str | None = None,
    homepage_url: str | None = None,
    notes: str | None = None,
    skip_consent: bool | None = None,
) -> ClientSystemProfile:
    profile = get_client_system(uid)
    application = profile.application

    if name is not None and name.strip() and name.strip() != application.name:
        Application = get_application_model()
        if Application.objects.filter(name__iexact=name.strip()).exclude(pk=application.pk).exists():
            raise DuplicateError("A client system with this name already exists")
        application.name = name.strip()
    if redirect_uris is not None:
        application.redirect_uris = " ".join(_validate_redirect_uris(redirect_uris))
    if skip_consent is not None:
        application.skip_authorization = skip_consent
    application.save()

    for field, value in (
        ("description", description),
        ("description_sw", description_sw),
        ("logo_url", logo_url),
        ("homepage_url", homepage_url),
        ("notes", notes),
    ):
        if value is not None:
            setattr(profile, field, value)
    profile.save()
    return profile


def rotate_client_secret(*, uid) -> tuple[ClientSystemProfile, str]:
    """Mint a new secret (old one dies immediately); returns its one-time plaintext."""
    profile = get_client_system(uid)
    application = profile.application
    if application.client_type != application.CLIENT_CONFIDENTIAL:
        raise ValidationError("Public clients authenticate with PKCE and have no secret to rotate")

    plaintext_secret = generate_client_secret()
    application.client_secret = plaintext_secret
    application.save(update_fields=["client_secret", "updated"])
    logger.info("[rotate_client_secret] rotated secret for %s", application.name)
    return profile, plaintext_secret


def set_client_system_status(*, uid, status: str) -> ClientSystemProfile:
    """Flip the kill-switch; DISABLED also revokes every outstanding token."""
    if status not in ClientSystemStatusChoices.values():
        raise ValidationError(f"Unknown client system status '{status}'")
    profile = get_client_system(uid)
    profile.status = status
    with transaction.atomic():
        profile.save(update_fields=["status", "updated_at"])
        if status == ClientSystemStatusChoices.DISABLED.value:
            # The validator refuses new authorizes/exchanges; this ends the
            # sessions already in flight so "disabled" means *now*.
            _purge_tokens(application=profile.application)
    return profile


def delete_client_system(*, uid) -> ClientSystemProfile:
    """Soft-delete the registration and end every live session with it."""
    profile = get_client_system(uid)
    with transaction.atomic():
        _purge_tokens(application=profile.application)
        profile.delete()  # BaseModel soft delete — history and connections remain
    return profile
