"""Account gates: suspended/blocked/unverified users cannot SSO — anywhere.

Two layers, both asserted here:
* the **real-time bearer gate** (`validate_bearer_token` override) refuses the
  gated user's token at authentication, so the authorize endpoints answer 401
  before any view code runs;
* the **service-level gate** (`blocked_reason` in `approve_authorize_request`)
  still refuses with the specific 8010–8013 code — defense in depth for any
  future caller that isn't behind bearer auth.
"""

import json

import pytest
from django.test import Client, RequestFactory
from oauth2_provider.models import get_access_token_model

from apps.core.enums import AccountStatusChoices
from apps.core.exceptions import ApplicationError
from apps.sso import services
from apps.sso.tests.conftest import approve, authorize_query, code_from, exchange, pkce_pair

pytestmark = pytest.mark.django_db


@pytest.mark.parametrize(
    "mutator",
    [
        lambda u: u.set_account_status(AccountStatusChoices.SUSPENDED.value),
        lambda u: u.set_account_status(AccountStatusChoices.BLOCKED.value),
        lambda u: setattr(u, "is_active", False) or u.save(update_fields=["is_active"]),
    ],
)
def test_gated_account_is_refused_at_the_authorize_endpoints(client_system, bearer, user, mutator):
    mutator(user)
    _verifier, challenge = pkce_pair()
    query = authorize_query(client_system.application, challenge)
    # The bearer itself dies in real time — 401 before the view runs.
    assert Client().post(f"/oauth2/authorize/approve?{query}", **bearer).status_code == 401
    assert Client().get(f"/oauth2/authorize/validate?{query}", **bearer).status_code == 401


@pytest.mark.parametrize(
    ("mutator", "expected_code"),
    [
        (lambda u: u.set_account_status(AccountStatusChoices.SUSPENDED.value), 8012),
        (lambda u: u.set_account_status(AccountStatusChoices.BLOCKED.value), 8013),
        (lambda u: setattr(u, "is_active", False) or u.save(update_fields=["is_active"]), 8010),
        (lambda u: setattr(u, "is_verified", False) or u.save(update_fields=["is_verified"]), 8011),
    ],
)
def test_gated_account_cannot_approve_at_the_service_layer(client_system, user, mutator, expected_code):
    mutator(user)
    _verifier, challenge = pkce_pair()
    request = RequestFactory().post(
        f"/oauth2/authorize/approve?{authorize_query(client_system.application, challenge)}"
    )
    with pytest.raises(ApplicationError) as excinfo:
        services.approve_authorize_request(request, user=user)
    assert excinfo.value.code == expected_code


def test_suspension_between_approve_and_exchange_blocks_the_exchange(client_system, bearer, user):
    client = Client()
    verifier, challenge = pkce_pair()
    envelope = approve(client, bearer, authorize_query(client_system.application, challenge))
    params = code_from(envelope["data"]["redirectUri"])

    user.set_account_status(AccountStatusChoices.SUSPENDED.value)

    response = exchange(
        client,
        client_system.application,
        code=params["code"],
        verifier=verifier,
        secret=client_system.plaintext_secret,
    )
    assert response.status_code == 400
    assert json.loads(response.content)["error"] == "invalid_grant"
    assert (
        not get_access_token_model().objects.filter(user=user, application=client_system.application).exists()
    )


def test_disabled_client_system_cannot_authorize_or_exchange(client_system, bearer, user):
    from apps.sso.enums import ClientSystemStatusChoices
    from apps.sso.tests.conftest import sso_sign_in

    client = Client()
    payload = sso_sign_in(client, bearer, client_system)

    services.set_client_system_status(uid=client_system.uid, status=ClientSystemStatusChoices.DISABLED.value)

    # Disabling revoked every outstanding token…
    response = Client().get("/oauth2/userinfo", HTTP_AUTHORIZATION=f"Bearer {payload['access_token']}")
    assert response.status_code == 401

    # …and new authorize requests are refused as an unknown/disabled client.
    _verifier, challenge = pkce_pair()
    validate = Client().get(
        f"/oauth2/authorize/validate?{authorize_query(client_system.application, challenge)}",
        **bearer,
    )
    body = json.loads(validate.content)
    assert validate.status_code == 400
    assert body["code"] in (8020, 8021)
