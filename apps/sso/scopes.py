"""Per-application scope classification (``OAUTH2_PROVIDER["SCOPES_BACKEND_CLASS"]``).

The global ``SCOPES`` setting mixes two audiences: the first-party SPA
(``read``/``write`` — full API access) and external client systems
(``openid``/``profile``/``email`` — identity only). DOT's stock
``SettingsScopes`` would let any client request any of them; this backend makes
the split structural — and **default-deny**. Every Application falls into
exactly one class:

* **client system** — has a :class:`~apps.sso.models.ClientSystemProfile`
  (created via ``services.create_client_system``): identity scopes only, so an
  external system's token can never call the domain API as the user;
* **first-party** — the password-grant SPA app seeded by ``manage.py seed``: the
  full settings scopes;
* **orphan** — anything else (an Application hand-created in a shell, admin,
  or drifted seed): **no scopes at all**, which makes every token request for
  it fail ``validate_scopes``. Unmanaged registrations are inert, not
  accidentally first-party.

``validate_scopes`` (oauth2_validators.py) consults
``get_available_scopes(application=...)`` on every authorize and token
request; the ``manage.py check`` database checks flag orphans loudly.
"""

from django.core.exceptions import ObjectDoesNotExist

from apps.authentication.scopes import FIRST_PARTY, ORPHAN, FirstPartyScopes, is_first_party
from apps.sso.constants import OIDC_SCOPES

CLIENT_SYSTEM = "client-system"


def is_client_system(application) -> bool:
    """Whether this Application is a registered external client system."""
    if application is None:
        return False
    try:
        return application.sso_profile is not None
    except ObjectDoesNotExist:
        return False


def classify_application(application) -> str:
    """One class per Application: client system, first-party, or orphan."""
    if is_client_system(application):
        return CLIENT_SYSTEM
    return FIRST_PARTY if is_first_party(application) else ORPHAN


class ApplicationAwareScopes(FirstPartyScopes):
    def get_available_scopes(self, application=None, request=None, *args, **kwargs):
        if application is None:  # informational listing (no client in play)
            return super().get_available_scopes(application, request, *args, **kwargs)
        kind = classify_application(application)
        if kind == CLIENT_SYSTEM:
            return list(OIDC_SCOPES)
        if kind == FIRST_PARTY:
            return super().get_available_scopes(application, request, *args, **kwargs)
        return []  # orphan: default-deny

    def get_default_scopes(self, application=None, request=None, *args, **kwargs):
        if application is None:
            return super().get_default_scopes(application, request, *args, **kwargs)
        kind = classify_application(application)
        if kind == CLIENT_SYSTEM:
            # An external authorize request that omits `scope` gets bare
            # sign-in (identity only) — never a silently widened grant.
            return ["openid"]
        if kind == FIRST_PARTY:
            return super().get_default_scopes(application, request, *args, **kwargs)
        return []
