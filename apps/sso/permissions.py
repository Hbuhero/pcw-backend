"""Permissions that guard the registry of connected systems."""

from apps.core.catalogue import LEVEL_DECIDE, Group, Perm, RoleSpec

VIEW_SSO_CLIENTS = "can_view_sso_clients"
MANAGE_SSO_CLIENTS = "can_manage_sso_clients"

GROUPS = [
    Group(
        name="Single Sign-On",
        description="External systems that sign people in with their account here.",
        permissions=[
            Perm(
                VIEW_SSO_CLIENTS,
                "View connected systems",
                "See the external systems registered for single sign-on. Secrets are never shown. Read-only.",
            ),
            Perm(
                MANAGE_SSO_CLIENTS,
                "Manage connected systems",
                "Register, change, disable or remove an external system, and issue it a new secret. "
                "High impact: a registered system can sign people in.",
                level=LEVEL_DECIDE,
            ),
        ],
    ),
]

ROLES = [
    RoleSpec(name="Security Auditor", permissions=[VIEW_SSO_CLIENTS]),
]
