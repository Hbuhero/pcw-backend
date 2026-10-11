"""Consent lifecycle: skip on repeat sign-ins, revoke kills tokens + re-prompts."""

import json

import pytest
from django.test import Client
from oauth2_provider.models import get_access_token_model, get_refresh_token_model

from apps.sso import services
from apps.sso.models import UserAppConnection
from apps.sso.tests.conftest import authorize_query, pkce_pair, sso_sign_in

pytestmark = pytest.mark.django_db


def _validate_data(client, bearer, application):
    _verifier, challenge = pkce_pair()
    response = client.get(f"/oauth2/authorize/validate?{authorize_query(application, challenge)}", **bearer)
    return json.loads(response.content)["data"]


def test_second_authorize_skips_consent(client_system, bearer):
    client = Client()
    assert _validate_data(client, bearer, client_system.application)["skipConsent"] is False
    sso_sign_in(client, bearer, client_system)

    data = _validate_data(client, bearer, client_system.application)
    assert data["skipConsent"] is True
    assert data["alreadyConnected"] is True


def test_narrower_repeat_request_is_covered_by_prior_consent(client_system, bearer):
    client = Client()
    sso_sign_in(client, bearer, client_system)  # granted openid profile email

    _verifier, challenge = pkce_pair()
    response = client.get(
        f"/oauth2/authorize/validate?{authorize_query(client_system.application, challenge, scope='openid')}",
        **bearer,
    )
    assert json.loads(response.content)["data"]["skipConsent"] is True


def test_revoke_connection_kills_tokens_and_forces_reconsent(client_system, bearer, user):
    client = Client()
    payload = sso_sign_in(client, bearer, client_system)
    application = client_system.application
    assert get_access_token_model().objects.filter(user=user, application=application).exists()

    connection = UserAppConnection.objects.get(user=user, application=application)
    services.revoke_connection(user=user, uid=connection.uid)

    connection.refresh_from_db()
    assert connection.revoked is True
    assert not get_access_token_model().objects.filter(user=user, application=application).exists()
    assert not get_refresh_token_model().objects.filter(user=user, application=application).exists()

    # The RP's access token is dead at userinfo…
    response = Client().get("/oauth2/userinfo", HTTP_AUTHORIZATION=f"Bearer {payload['access_token']}")
    assert response.status_code == 401

    # …and the next sign-in prompts for consent again (revoked ≠ covered).
    assert _validate_data(client, bearer, application)["skipConsent"] is False


def test_reconnect_after_revoke_reuses_the_connection_row(client_system, bearer, user):
    client = Client()
    sso_sign_in(client, bearer, client_system)
    connection = UserAppConnection.objects.get(user=user, application=client_system.application)
    services.revoke_connection(user=user, uid=connection.uid)

    sso_sign_in(client, bearer, client_system)
    assert UserAppConnection.objects.filter(user=user, application=client_system.application).count() == 1
    connection.refresh_from_db()
    assert connection.revoked is False


def test_skip_authorization_client_skips_first_consent(bearer):
    profile, _secret = services.create_client_system(
        name="Trusted In-House",
        redirect_uris=["https://inhouse.example/cb"],
        skip_consent=True,
    )
    data = _validate_data(Client(), bearer, profile.application)
    assert data["skipConsent"] is True
