"""Discovery + JWKS documents and the client-registry services."""

import json

import pytest
from django.test import Client

from apps.core.exceptions import ApplicationError
from apps.sso import services

pytestmark = pytest.mark.django_db


def test_openid_configuration_shape(settings):
    payload = json.loads(Client().get("/.well-known/openid-configuration").content)
    assert payload["issuer"] == "http://testserver"
    assert payload["authorization_endpoint"] == f"{settings.FRONTEND_DOMAIN}/oauth/authorize"
    assert payload["token_endpoint"] == "http://testserver/oauth2/token"
    assert payload["userinfo_endpoint"] == "http://testserver/oauth2/userinfo"
    assert payload["jwks_uri"] == "http://testserver/.well-known/jwks.json"
    assert payload["scopes_supported"] == ["openid", "profile", "email"]
    assert payload["response_types_supported"] == ["code"]
    assert payload["grant_types_supported"] == ["authorization_code", "refresh_token"]
    assert payload["id_token_signing_alg_values_supported"] == ["RS256"]
    assert "S256" in payload["code_challenge_methods_supported"]
    assert "email" in payload["claims_supported"]
    assert "sub" in payload["claims_supported"]


def test_jwks_serves_the_signing_key():
    payload = json.loads(Client().get("/.well-known/jwks.json").content)
    assert payload["keys"], "JWKS must expose the RS256 signing key"
    key = payload["keys"][0]
    assert key["alg"] == "RS256"
    assert key["use"] == "sig"
    assert key["kty"] == "RSA"


def test_create_client_system_returns_secret_exactly_once(client_system):
    application = client_system.application
    assert client_system.plaintext_secret
    # The stored secret is hashed — the plaintext is unrecoverable after create.
    assert application.client_secret != client_system.plaintext_secret
    assert application.client_secret.startswith(("pbkdf2_", "argon2", "bcrypt", "md5"))
    assert application.authorization_grant_type == "authorization-code"
    assert application.algorithm == "RS256"


def test_rotate_client_secret_invalidates_the_old_one(client_system, bearer, user):
    from apps.sso.tests.conftest import approve, authorize_query, code_from, exchange, pkce_pair

    old_secret = client_system.plaintext_secret
    _profile, new_secret = services.rotate_client_secret(uid=client_system.uid)
    assert new_secret and new_secret != old_secret

    client = Client()
    verifier, challenge = pkce_pair()
    envelope = approve(client, bearer, authorize_query(client_system.application, challenge))
    params = code_from(envelope["data"]["redirectUri"])

    rejected = exchange(
        client, client_system.application, code=params["code"], verifier=verifier, secret=old_secret
    )
    assert rejected.status_code == 401  # invalid_client


def test_redirect_uri_validation_rejects_bad_entries():
    with pytest.raises(ApplicationError):
        services.create_client_system(name="Bad 1", redirect_uris=[])
    with pytest.raises(ApplicationError):
        services.create_client_system(name="Bad 2", redirect_uris=["not-a-uri"])
    with pytest.raises(ApplicationError):
        services.create_client_system(name="Bad 3", redirect_uris=["ftp://x.example/cb"])
    with pytest.raises(ApplicationError):
        services.create_client_system(name="Bad 4", redirect_uris=["https://x.example/cb#frag"])


def test_duplicate_client_system_name_is_refused(client_system):
    with pytest.raises(ApplicationError):
        services.create_client_system(name="System A", redirect_uris=["https://elsewhere.example/cb"])
