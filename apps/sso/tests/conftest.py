"""Shared fixtures + protocol helpers for the SSO identity-provider tests."""

import base64
import hashlib
import json
import secrets as py_secrets
from datetime import timedelta
from urllib.parse import parse_qs, urlencode, urlparse

import pytest
from django.utils import timezone
from oauth2_provider.models import get_access_token_model, get_application_model

from apps.sso import services
from apps.users.models import User

PASSWORD = "Str0ng!Pass"


@pytest.fixture(autouse=True)
def _clear_ratelimit_cache():
    """LocMemCache outlives the per-test DB flush; keep throttle windows fresh."""
    from django.core.cache import cache

    cache.clear()


@pytest.fixture
def user(db):
    return User.objects.create_user(
        email="asha@example.org",
        password="Str0ng!Pass",
        first_name="Asha",
        last_name="Mkumbo",
        is_verified=True,
    )


@pytest.fixture
def first_party_app(db, settings):
    return get_application_model().objects.create(
        name=settings.OAUTH_APP_NAME,
        client_id="first-party-web",
        client_type="public",
        authorization_grant_type="password",
    )


@pytest.fixture
def bearer(user, first_party_app):
    """Authorization header carrying a first-party (read/write) SPA token."""
    token = get_access_token_model().objects.create(
        user=user,
        application=first_party_app,
        token="first-party-spa-token",
        expires=timezone.now() + timedelta(hours=1),
        scope="read write",
    )
    return {"HTTP_AUTHORIZATION": f"Bearer {token.token}"}


@pytest.fixture
def client_system(db):
    """A registered confidential client system; plaintext secret kept for tests."""
    profile, secret = services.create_client_system(
        name="System A",
        redirect_uris=["https://system-a.example/callback"],
        description="Partner portal for System A",
        homepage_url="https://system-a.example",
    )
    profile.plaintext_secret = secret
    return profile


# ── Protocol helpers ───────────────────────────────────────────────────────
def pkce_pair() -> tuple[str, str]:
    verifier = base64.urlsafe_b64encode(py_secrets.token_bytes(32)).rstrip(b"=").decode()
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=").decode()
    return verifier, challenge


def authorize_query(application, challenge, **overrides) -> str:
    """The query string an external system's sign-in button would build."""
    params = {
        "client_id": application.client_id,
        "redirect_uri": application.redirect_uris.split()[0],
        "response_type": "code",
        "scope": "openid profile email",
        "state": "state-xyz",
        "nonce": "nonce-1",
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    params.update(overrides)
    return urlencode({key: value for key, value in params.items() if value is not None})


def approve(client, bearer, query: str) -> dict:
    """POST the approve endpoint; return the parsed envelope."""
    response = client.post(f"/oauth2/authorize/approve?{query}", **bearer)
    return json.loads(response.content)


def code_from(redirect_uri: str) -> dict:
    """Parse the RP callback redirect into its single-valued query params."""
    return {key: values[0] for key, values in parse_qs(urlparse(redirect_uri).query).items()}


def exchange(client, application, *, code, verifier, secret="", redirect_uri=None):
    """Exchange an authorization code at the RP token endpoint."""
    data = {
        "grant_type": "authorization_code",
        "code": code,
        "redirect_uri": redirect_uri or application.redirect_uris.split()[0],
        "client_id": application.client_id,
        "code_verifier": verifier,
    }
    if secret:
        data["client_secret"] = secret
    return client.post("/oauth2/token", data=data)


def sso_sign_in(client, bearer, profile, *, scope="openid profile email"):
    """Full happy path: authorize → approve → code exchange. Returns token payload."""
    verifier, challenge = pkce_pair()
    query = authorize_query(profile.application, challenge, scope=scope)
    envelope = approve(client, bearer, query)
    assert envelope["success"] is True, envelope
    params = code_from(envelope["data"]["redirectUri"])
    response = exchange(
        client,
        profile.application,
        code=params["code"],
        verifier=verifier,
        secret=profile.plaintext_secret,
    )
    assert response.status_code == 200, response.content
    return json.loads(response.content)
