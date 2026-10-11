"""Authorize-request rejections: fatal errors die on our screen, spec errors redirect."""

import json

import pytest
from django.test import Client

from apps.sso.tests.conftest import authorize_query, pkce_pair

pytestmark = pytest.mark.django_db


def _validate(client, bearer, query):
    response = client.get(f"/oauth2/authorize/validate?{query}", **bearer)
    return response.status_code, json.loads(response.content)


def test_unknown_client_is_fatal_no_redirect(client_system, bearer):
    _verifier, challenge = pkce_pair()
    query = authorize_query(client_system.application, challenge, client_id="no-such-client")
    status, payload = _validate(Client(), bearer, query)
    assert status == 400
    assert payload["success"] is False
    assert payload["code"] == 8021
    assert "redirectUri" not in (payload.get("data") or {})


def test_unregistered_redirect_uri_is_fatal_no_redirect(client_system, bearer):
    _verifier, challenge = pkce_pair()
    query = authorize_query(client_system.application, challenge, redirect_uri="https://evil.example/steal")
    status, payload = _validate(Client(), bearer, query)
    assert status == 400
    assert payload["code"] == 8022
    assert "redirectUri" not in (payload.get("data") or {})


def test_missing_pkce_challenge_redirects_back_with_error(client_system, bearer):
    query = authorize_query(client_system.application, None, code_challenge=None, code_challenge_method=None)
    status, payload = _validate(Client(), bearer, query)
    assert status == 400
    redirect = payload["data"]["redirectUri"]
    assert redirect.startswith("https://system-a.example/callback?")
    assert "error=invalid_request" in redirect
    assert "state=state-xyz" in redirect


def test_first_party_scopes_are_unobtainable_by_client_systems(client_system, bearer):
    """A client system asking for `read` is refused — the scope ceiling holds."""
    _verifier, challenge = pkce_pair()
    query = authorize_query(client_system.application, challenge, scope="openid read")
    status, payload = _validate(Client(), bearer, query)
    assert status == 400
    redirect = payload["data"]["redirectUri"]
    assert "error=invalid_scope" in redirect


def test_deny_returns_access_denied_redirect(client_system, bearer):
    _verifier, challenge = pkce_pair()
    query = authorize_query(client_system.application, challenge)
    response = Client().post(f"/oauth2/authorize/deny?{query}", **bearer)
    payload = json.loads(response.content)
    assert payload["success"] is True
    assert payload["code"] == 8023
    redirect = payload["data"]["redirectUri"]
    assert redirect.startswith("https://system-a.example/callback?")
    assert "error=access_denied" in redirect
    assert "state=state-xyz" in redirect


def test_authorize_endpoints_require_authentication(client_system):
    _verifier, challenge = pkce_pair()
    query = authorize_query(client_system.application, challenge)
    assert Client().get(f"/oauth2/authorize/validate?{query}").status_code == 401
    assert Client().post(f"/oauth2/authorize/approve?{query}").status_code == 401


def test_backend_authorize_url_redirects_to_the_spa(client_system, settings):
    _verifier, challenge = pkce_pair()
    query = authorize_query(client_system.application, challenge)
    response = Client().get(f"/oauth2/authorize?{query}")
    assert response.status_code == 302
    assert response["Location"] == f"{settings.FRONTEND_DOMAIN}/oauth/authorize?{query}"


def test_password_grant_is_refused_at_the_sso_token_endpoint(client_system, user):
    response = Client().post(
        "/oauth2/token",
        data={
            "grant_type": "password",
            "username": user.email,
            "password": "Str0ng!Pass",
            "client_id": client_system.application.client_id,
            "client_secret": client_system.plaintext_secret,
        },
    )
    assert response.status_code == 400
    assert json.loads(response.content)["error"] == "unsupported_grant_type"
