"""Notification categories and deep links of single sign-on."""

from apps.notifications.catalogue import Category

SSO_SYSTEM_CONNECTED = "SSO_SYSTEM_CONNECTED"

MY_CONNECTED_SYSTEMS = "/admin/profile/connected-systems"
"""External systems I have signed in to, with the option to revoke each."""

CATEGORIES = [
    Category(
        code=SSO_SYSTEM_CONNECTED,
        name="New system connected",
        description="Tells you when an external system is first signed in to with your account.",
        channels=("INAPP", "EMAIL"),
        mandatory=True,
    ),
]
