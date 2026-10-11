"""GraphQL surface: client-system registry (staff) + connected-systems self-service."""

import pytest
from django.test import Client, RequestFactory

from apps.rbac import services as rbac_services
from apps.rbac.models import Permission, PermissionGroup, UserRole
from apps.sso.models import UserAppConnection
from apps.sso.tests.conftest import sso_sign_in
from apps.users.models import User
from config.schema import schema

pytestmark = pytest.mark.django_db


def _context(user):
    request = RequestFactory().post("/graphql")
    request.user = user
    return request


@pytest.fixture
def sso_admin(db):
    admin = User.objects.create_user(email="admin@example.org", password="Str0ng!Pass", is_verified=True)
    group = PermissionGroup.objects.create(name="SSO / Connected Systems")
    role = rbac_services.create_role(name="SSO Admin")
    permissions = [
        Permission.objects.create(code=code, name=code, group=group)
        for code in ("can_view_sso_clients", "can_manage_sso_clients")
    ]
    rbac_services.assign_permissions_to_role(
        role_uid=role.uid, permission_uids=[permission.uid for permission in permissions]
    )
    UserRole.objects.create(user=admin, role=role)
    return admin


CREATE_MUTATION = """
mutation Create($input: ClientSystemInput!) {
  createClientSystem(input: $input) {
    status code message
    data {
      clientId
      clientSecret
      clientSystem { uid name redirectUris confidential skipConsent status connectionCount }
    }
  }
}
"""

LIST_QUERY = """
query List($searchDto: SearchDataDto!) {
  getClientSystemsPageable(searchDto: $searchDto) {
    status code
    content { uid name clientId connectionCount status }
    page { totalElements }
  }
}
"""

MY_SYSTEMS_QUERY = """
query {
  getMyConnectedSystems {
    status code
    dataList { uid name scopes revoked lastUsed }
  }
}
"""

REVOKE_MUTATION = """
mutation Revoke($uid: UUID!) {
  revokeMyConnectedSystem(uid: $uid) { status code message data { uid revoked } }
}
"""

_SEARCH_DTO = {"pageableParam": {"pageNumber": 1, "itemsPerPage": 10}}


def test_create_client_system_returns_secret_once(sso_admin):
    result = schema.execute(
        CREATE_MUTATION,
        variables={
            "input": {
                "name": "System B",
                "redirectUris": ["https://system-b.example/auth/callback"],
                "description": "Reporting portal",
            }
        },
        context_value=_context(sso_admin),
    )
    assert result.errors is None
    payload = result.data["createClientSystem"]
    assert payload["status"] is True
    assert payload["code"] == 9025
    assert payload["data"]["clientSecret"], "the plaintext secret must be surfaced exactly once"
    system = payload["data"]["clientSystem"]
    assert system["name"] == "System B"
    assert system["confidential"] is True
    assert system["redirectUris"] == ["https://system-b.example/auth/callback"]
    assert system["connectionCount"] == 0


def test_client_system_crud_requires_permission(user):
    result = schema.execute(
        CREATE_MUTATION,
        variables={"input": {"name": "Rogue", "redirectUris": ["https://rogue.example/cb"]}},
        context_value=_context(user),
    )
    assert result.errors is None
    assert result.data["createClientSystem"]["code"] == 9000

    listed = schema.execute(LIST_QUERY, variables={"searchDto": _SEARCH_DTO}, context_value=_context(user))
    assert listed.data["getClientSystemsPageable"]["code"] == 9000


def test_pageable_list_counts_connections(sso_admin, client_system, bearer, user):
    sso_sign_in(Client(), bearer, client_system)

    result = schema.execute(
        LIST_QUERY, variables={"searchDto": _SEARCH_DTO}, context_value=_context(sso_admin)
    )
    assert result.errors is None
    payload = result.data["getClientSystemsPageable"]
    assert payload["status"] is True
    assert payload["page"]["totalElements"] == 1
    row = payload["content"][0]
    assert row["name"] == "System A"
    assert row["connectionCount"] == 1


def test_my_connected_systems_and_self_revoke(client_system, bearer, user):
    sso_sign_in(Client(), bearer, client_system)

    listed = schema.execute(MY_SYSTEMS_QUERY, context_value=_context(user))
    assert listed.errors is None
    rows = listed.data["getMyConnectedSystems"]["dataList"]
    assert len(rows) == 1
    assert rows[0]["name"] == "System A"
    assert set(rows[0]["scopes"]) == {"openid", "profile", "email"}

    revoked = schema.execute(REVOKE_MUTATION, variables={"uid": rows[0]["uid"]}, context_value=_context(user))
    assert revoked.errors is None
    assert revoked.data["revokeMyConnectedSystem"]["code"] == 9027
    assert revoked.data["revokeMyConnectedSystem"]["data"]["revoked"] is True

    # The list only shows live connections afterwards.
    relisted = schema.execute(MY_SYSTEMS_QUERY, context_value=_context(user))
    assert relisted.data["getMyConnectedSystems"]["dataList"] == []
    assert UserAppConnection.objects.get(user=user).revoked is True


def test_cannot_revoke_someone_elses_connection(client_system, bearer, user):
    sso_sign_in(Client(), bearer, client_system)
    connection = UserAppConnection.objects.get(user=user)
    stranger = User.objects.create_user(
        email="stranger@example.org", password="Str0ng!Pass", is_verified=True
    )
    result = schema.execute(
        REVOKE_MUTATION, variables={"uid": str(connection.uid)}, context_value=_context(stranger)
    )
    assert result.data["revokeMyConnectedSystem"]["code"] == 9026
    connection.refresh_from_db()
    assert connection.revoked is False
