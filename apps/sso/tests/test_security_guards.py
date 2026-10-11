"""Guard tests of the single sign-on module's own invariants (the project-wide
API guards live in tests/test_security_guards.py).

Each test mirrors a structural protection: if a future change removes a
permission class, re-adds the stock auth backend, widens a token endpoint's
grants, or hand-creates an unmanaged OAuth2 Application, one of these fails
with a message saying exactly what to restore.
"""

import json

import pytest
from django.conf import settings
from django.contrib import admin
from django.test import Client
from oauth2_provider.models import get_access_token_model, get_application_model

from apps.core.enums import AccountStatusChoices
from apps.sso import scopes as sso_scopes
from apps.sso.tests.conftest import sso_sign_in
from apps.users import services as user_services

pytestmark = pytest.mark.django_db


def test_sso_validator_and_scope_backend_are_pinned():
    """The project-wide DRF/OAuth defaults are guarded in tests/test_security_guards.py;
    these are the two hooks the SSO module itself must own while it is installed."""
    assert settings.OAUTH2_PROVIDER["OAUTH2_VALIDATOR_CLASS"] == "apps.sso.oauth_validator.SsoOAuth2Validator"
    assert settings.OAUTH2_PROVIDER["SCOPES_BACKEND_CLASS"] == "apps.sso.scopes.ApplicationAwareScopes"


# ── Two-way token-endpoint separation ──────────────────────────────────────
def test_rp_code_exchange_refused_at_first_party_endpoint(client_system, bearer):
    from apps.sso.tests.conftest import approve, authorize_query, code_from, pkce_pair

    client = Client()
    verifier, challenge = pkce_pair()
    envelope = approve(client, bearer, authorize_query(client_system.application, challenge))
    params = code_from(envelope["data"]["redirectUri"])

    response = client.post(
        "/oauth2/access_token",
        data={
            "grant_type": "authorization_code",
            "code": params["code"],
            "redirect_uri": client_system.application.redirect_uris.split()[0],
            "client_id": client_system.application.client_id,
            "client_secret": client_system.plaintext_secret,
            "code_verifier": verifier,
        },
    )
    assert response.status_code == 400
    assert json.loads(response.content)["error"] == "unsupported_grant_type"


def test_rp_refresh_refused_and_revoked_at_first_party_endpoint(client_system, bearer, user):
    client = Client()
    payload = sso_sign_in(client, bearer, client_system)

    response = client.post(
        "/oauth2/access_token",
        data={
            "grant_type": "refresh_token",
            "refresh_token": payload["refresh_token"],
            "client_id": client_system.application.client_id,
            "client_secret": client_system.plaintext_secret,
        },
    )
    body = json.loads(response.content)
    assert response.status_code == 400
    assert body.get("success") is False and body.get("code") == 8004, (
        "A client system's refresh at /oauth2/access_token must be refused — the "
        "enveloped response leaks build_user_payload (roles) to a third party."
    )
    # And nothing usable was left behind by the refused exchange.
    fresh = body.get("access_token")
    assert fresh is None
    assert (
        not get_access_token_model()
        .objects.filter(user=user, application=client_system.application, token__isnull=False)
        .exclude(token=payload["access_token"])
        .exists()
    )


# ── Real-time account gates ────────────────────────────────────────────────
def test_suspension_kills_live_tokens_immediately(client_system, bearer, user):
    client = Client()
    rp_payload = sso_sign_in(client, bearer, client_system)

    me_query = json.dumps({"query": "query { meQuery { status code } }"})
    before = Client().post("/graphql", data=me_query, content_type="application/json", **bearer)
    assert json.loads(before.content)["data"]["meQuery"]["code"] == 9001

    user_services.set_account_status(uid=user.uid, status=AccountStatusChoices.SUSPENDED.value, actor=None)

    # First-party session: dead on the very next request (no waiting for expiry).
    after = Client().post("/graphql", data=me_query, content_type="application/json", **bearer)
    assert json.loads(after.content)["data"]["meQuery"]["code"] == 9000

    # RP access token: dead at userinfo too.
    userinfo = Client().get("/oauth2/userinfo", HTTP_AUTHORIZATION=f"Bearer {rp_payload['access_token']}")
    assert userinfo.status_code == 401

    # Belt-and-braces: the purge actually removed every credential.
    assert not get_access_token_model().objects.filter(user=user).exists()


def test_reinstated_user_needs_a_fresh_login(client_system, bearer, user):
    user_services.set_account_status(uid=user.uid, status=AccountStatusChoices.SUSPENDED.value, actor=None)
    user_services.set_account_status(uid=user.uid, status=AccountStatusChoices.ACTIVE.value, actor=None)
    response = Client().post(
        "/graphql",
        data=json.dumps({"query": "query { meQuery { code } }"}),
        content_type="application/json",
        **bearer,
    )
    # The old token stays dead (purged); reinstatement restores login, not sessions.
    assert json.loads(response.content)["data"]["meQuery"]["code"] == 9000


# ── Orphan applications: default-deny ──────────────────────────────────────
def test_orphan_application_gets_no_scopes(bearer):
    from apps.sso.tests.conftest import authorize_query, pkce_pair

    Application = get_application_model()
    orphan = Application.objects.create(
        name="Hand-made app",
        client_id="hand-made-app",
        client_type=Application.CLIENT_PUBLIC,
        authorization_grant_type=Application.GRANT_AUTHORIZATION_CODE,
        redirect_uris="https://handmade.example/cb",
    )
    assert sso_scopes.classify_application(orphan) == sso_scopes.ORPHAN
    assert sso_scopes.ApplicationAwareScopes().get_available_scopes(application=orphan) == []
    assert sso_scopes.ApplicationAwareScopes().get_default_scopes(application=orphan) == []

    _verifier, challenge = pkce_pair()
    response = Client().get(f"/oauth2/authorize/validate?{authorize_query(orphan, challenge)}", **bearer)
    payload = json.loads(response.content)
    assert response.status_code == 400
    assert "error=invalid_scope" in (payload.get("data") or {}).get("redirectUri", "")


def test_application_admin_cannot_create(rf, user):
    Application = get_application_model()
    application_admin = admin.site._registry[Application]
    request = rf.get("/admin/")
    request.user = user
    assert application_admin.has_add_permission(request) is False, (
        "Applications must be created via createClientSystem (validated redirect "
        "URIs, RS256, hashed secret) — never hand-made in the admin."
    )


# ── System checks mirror ───────────────────────────────────────────────────
def test_system_checks_pass_and_flag_orphans(client_system):
    from apps.sso.checks import check_application_registry, check_sso_settings

    assert check_sso_settings(None) == []
    assert check_application_registry(None, databases=["default"]) == []

    Application = get_application_model()
    Application.objects.create(
        name="Drifted app",
        client_id="drifted-app",
        client_type=Application.CLIENT_CONFIDENTIAL,
        authorization_grant_type=Application.GRANT_CLIENT_CREDENTIALS,
    )
    findings = check_application_registry(None, databases=["default"])
    assert any(f.id == "sso.W010" for f in findings)
