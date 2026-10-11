"""End-to-end OIDC happy path: validate → consent → code+PKCE exchange → claims."""

import json

import pytest
from django.test import Client
from jwcrypto import jwk
from jwcrypto import jwt as jose_jwt

from apps.sso.models import UserAppConnection
from apps.sso.tests.conftest import (
    approve,
    authorize_query,
    code_from,
    exchange,
    pkce_pair,
    sso_sign_in,
)

pytestmark = pytest.mark.django_db


def test_validate_describes_client_and_scopes(client_system, bearer):
    client = Client()
    _verifier, challenge = pkce_pair()
    response = client.get(
        f"/oauth2/authorize/validate?{authorize_query(client_system.application, challenge)}",
        **bearer,
    )
    assert response.status_code == 200
    payload = json.loads(response.content)
    assert payload["success"] is True
    data = payload["data"]
    assert data["client"]["name"] == "System A"
    assert data["client"]["description"] == "Partner portal for System A"
    assert data["skipConsent"] is False
    assert data["alreadyConnected"] is False
    assert [scope["name"] for scope in data["scopes"]] == ["openid", "profile", "email"]
    assert all(scope["description"] for scope in data["scopes"])
    assert data["params"]["state"] == "state-xyz"


def test_full_code_flow_returns_tokens_and_id_token(client_system, bearer, user):
    client = Client()
    payload = sso_sign_in(client, bearer, client_system)

    assert payload["token_type"] == "Bearer"
    assert set(payload["scope"].split()) == {"openid", "profile", "email"}
    assert payload["access_token"] and payload["refresh_token"]
    assert "id_token" in payload, "the OIDC id_token must survive the token endpoint"

    # Verify the id_token signature against the published JWKS and check claims.
    jwks = json.loads(Client().get("/.well-known/jwks.json").content)
    keyset = jwk.JWKSet.from_json(json.dumps(jwks))
    verified = jose_jwt.JWT(jwt=payload["id_token"], key=keyset)
    claims = json.loads(verified.claims)
    assert claims["sub"] == str(user.uid), "sub must be the public uid, never the pk"
    assert claims["aud"] == client_system.application.client_id
    assert claims["iss"] == "http://testserver"
    assert claims["nonce"] == "nonce-1"
    assert "auth_time" in claims


def test_state_round_trips_to_the_redirect(client_system, bearer):
    client = Client()
    _verifier, challenge = pkce_pair()
    query = authorize_query(client_system.application, challenge, state="csrf-token-42")
    envelope = approve(client, bearer, query)
    params = code_from(envelope["data"]["redirectUri"])
    assert params["state"] == "csrf-token-42"
    assert params["code"]


def test_userinfo_returns_identity_claims(client_system, bearer, user):
    client = Client()
    payload = sso_sign_in(client, bearer, client_system)
    response = Client().get("/oauth2/userinfo", HTTP_AUTHORIZATION=f"Bearer {payload['access_token']}")
    assert response.status_code == 200
    claims = json.loads(response.content)
    assert claims["sub"] == str(user.uid)
    assert claims["email"] == "asha@example.org"
    assert claims["email_verified"] is True
    assert claims["name"] == "Asha Mkumbo"
    assert claims["preferred_username"] == "asha@example.org"


def test_approve_records_connection_and_notification(client_system, bearer, user):
    from apps.notifications.models import Notification

    client = Client()
    sso_sign_in(client, bearer, client_system)

    connection = UserAppConnection.objects.get(user=user, application=client_system.application)
    assert connection.revoked is False
    assert set(connection.scopes.split()) == {"openid", "profile", "email"}
    assert connection.last_used is not None
    assert Notification.objects.filter(receiver=user, category="SSO_SYSTEM_CONNECTED").exists()


def test_wrong_pkce_verifier_is_rejected(client_system, bearer):
    client = Client()
    _verifier, challenge = pkce_pair()
    query = authorize_query(client_system.application, challenge)
    envelope = approve(client, bearer, query)
    params = code_from(envelope["data"]["redirectUri"])

    wrong_verifier, _ = pkce_pair()
    response = exchange(
        client,
        client_system.application,
        code=params["code"],
        verifier=wrong_verifier,
        secret=client_system.plaintext_secret,
    )
    assert response.status_code == 400
    assert json.loads(response.content)["error"] == "invalid_grant"


def test_rp_token_cannot_call_the_first_party_api(client_system, bearer):
    """An identity token must never work as a key to this backend's own API."""
    client = Client()
    payload = sso_sign_in(client, bearer, client_system)
    rp_bearer = f"Bearer {payload['access_token']}"

    # GraphQL: the scope-aware auth backend leaves the request anonymous → 9000.
    response = Client().post(
        "/graphql",
        data=json.dumps({"query": "query { meQuery { status code } }"}),
        content_type="application/json",
        HTTP_AUTHORIZATION=rp_bearer,
    )
    body = json.loads(response.content)
    assert body["data"]["meQuery"]["code"] == 9000

    # DRF (files): TokenHasReadWriteScope refuses the identity-only scopes.
    response = Client().post(
        "/files/download/",
        data={"file_path": "/media/x.png"},
        HTTP_AUTHORIZATION=rp_bearer,
    )
    assert response.status_code == 403

    # The SSO authorize endpoints are first-party surfaces too.
    _verifier, challenge = pkce_pair()
    response = Client().get(
        f"/oauth2/authorize/validate?{authorize_query(client_system.application, challenge)}",
        HTTP_AUTHORIZATION=rp_bearer,
    )
    assert response.status_code == 403
