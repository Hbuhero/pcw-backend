"""Deploy-time security invariants (Django system checks).

The SSO security model rests on a handful of configuration facts — the
scope-aware auth backend, the DRF scope guard, the pinned first-party default
scopes, mandatory PKCE — plus one data fact: every OAuth2 ``Application`` is
either the first-party SPA app or a managed client system. These checks make
any drift loud on every ``manage.py check`` / ``runserver`` / ``migrate`` and
in CI, instead of silently reopening a hole. They are mirrored as tests in
``apps/sso/tests/test_security_guards.py`` so a revert fails the suite too.

Registered from :meth:`apps.sso.apps.SsoConfig.ready`.
"""

from django.conf import settings
from django.core.checks import Error, Tags, Warning, register

_STOCK_BACKEND = "oauth2_provider.backends.OAuth2Backend"
_FIRST_PARTY_BACKEND = "apps.authentication.backends.FirstPartyOAuth2Backend"
_SCOPE_PERMISSION = "oauth2_provider.contrib.rest_framework.TokenHasReadWriteScope"


@register(Tags.security)
def check_sso_settings(app_configs, **kwargs):
    errors = []
    backends = list(getattr(settings, "AUTHENTICATION_BACKENDS", []))
    if _STOCK_BACKEND in backends:
        errors.append(
            Error(
                "The stock DOT OAuth2Backend authenticates identity-only SSO tokens against the whole API.",
                hint=f"Remove '{_STOCK_BACKEND}' from AUTHENTICATION_BACKENDS; "
                f"'{_FIRST_PARTY_BACKEND}' is the scope-aware replacement.",
                id="sso.E001",
            )
        )
    if _FIRST_PARTY_BACKEND not in backends:
        errors.append(
            Error(
                "The scope-aware OAuth2 auth backend is missing — external systems' "
                "identity tokens would authenticate GraphQL requests.",
                hint=f"Add '{_FIRST_PARTY_BACKEND}' to AUTHENTICATION_BACKENDS.",
                id="sso.E002",
            )
        )

    drf_permissions = tuple(getattr(settings, "REST_FRAMEWORK", {}).get("DEFAULT_PERMISSION_CLASSES", ()))
    if _SCOPE_PERMISSION not in drf_permissions:
        errors.append(
            Error(
                "DRF's default permissions no longer require a first-party scope — "
                "new REST endpoints would accept identity-only SSO tokens.",
                hint=f"Add '{_SCOPE_PERMISSION}' to REST_FRAMEWORK['DEFAULT_PERMISSION_CLASSES'].",
                id="sso.E003",
            )
        )

    oauth2 = getattr(settings, "OAUTH2_PROVIDER", {})
    if sorted(oauth2.get("DEFAULT_SCOPES", [])) != ["read", "write"]:
        errors.append(
            Error(
                "OAUTH2_PROVIDER['DEFAULT_SCOPES'] must stay pinned to ['read', 'write'] — "
                "otherwise first-party tokens silently widen to the OIDC scopes (or worse).",
                id="sso.E004",
            )
        )
    if not oauth2.get("PKCE_REQUIRED", False):
        errors.append(
            Error(
                "PKCE must remain mandatory for every authorization-code client (RFC 9700).",
                hint="Set OAUTH2_PROVIDER['PKCE_REQUIRED'] = True.",
                id="sso.E005",
            )
        )
    schemes = [s.lower() for s in oauth2.get("ALLOWED_REDIRECT_URI_SCHEMES", [])]
    if "http" in schemes and not settings.DEBUG:
        errors.append(
            Warning(
                "Plain-http redirect URIs are allowed outside DEBUG — authorization "
                "codes could transit unencrypted.",
                hint="Unset OAUTH_ALLOWED_REDIRECT_SCHEMES or restrict it to https.",
                id="sso.W006",
            )
        )
    return errors


@register(Tags.database)
def check_application_registry(app_configs, databases=None, **kwargs):
    """Every OAuth2 Application must be first-party or a managed client system.

    An "orphan" (hand-created in a shell/old seed) gets **no scopes** at runtime
    (default-deny in ``ApplicationAwareScopes``) — this check surfaces it so it
    gets registered properly or deleted, instead of failing mysteriously.
    """
    if not databases:
        return []
    from django.db.utils import DatabaseError
    from oauth2_provider.models import get_application_model

    Application = get_application_model()
    findings = []
    try:
        orphans = list(
            Application.objects.filter(sso_profile__isnull=True)
            .exclude(authorization_grant_type=Application.GRANT_PASSWORD)
            .values_list("name", "client_id")
        )
        password_apps = Application.objects.filter(
            authorization_grant_type=Application.GRANT_PASSWORD
        ).count()
    except DatabaseError:  # pragma: no cover - pre-migration state
        return []

    for name, client_id in orphans:
        findings.append(
            Warning(
                f"OAuth2 application '{name}' ({client_id}) is neither the first-party app "
                "nor a registered client system — it can obtain no scopes (default-deny).",
                hint="Register it via the createClientSystem mutation, or delete it.",
                id="sso.W010",
            )
        )
    if password_apps > 1:
        findings.append(
            Warning(
                f"{password_apps} password-grant applications exist; exactly one first-party "
                "app (the seeded one) is expected. Extra ones hold full read/write scopes.",
                hint="Delete the extras or convert them to registered client systems.",
                id="sso.W011",
            )
        )
    return findings
