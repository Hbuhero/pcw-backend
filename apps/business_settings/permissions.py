from apps.core.catalogue import Group, Perm

VIEW_CURRENCIES = "can_view_currencies"
MANAGE_CURRENCIES = "can_manage_currencies"

GROUPS = [
    Group(
        name="Currencies",
        description="Access to the currency reference register.",
        permissions=[
            Perm(VIEW_CURRENCIES, "View currencies", "See currency codes and display details. Read-only."),
            Perm(
                MANAGE_CURRENCIES,
                "Manage currencies",
                "Create and update currencies or soft-delete entries while retaining historical identity.",
            ),
        ],
    ),
]
