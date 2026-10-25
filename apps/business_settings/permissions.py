from apps.core.catalogue import Group, Perm

VIEW_CURRENCIES = "can_view_currencies"
MANAGE_CURRENCIES = "can_manage_currencies"
VIEW_WORK_CATEGORIES = "can_view_work_categories"
MANAGE_WORK_CATEGORIES = "can_manage_work_categories"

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
    Group(
        name="Work categories",
        description="Access to work category definitions and reference ranges.",
        permissions=[
            Perm(
                VIEW_WORK_CATEGORIES,
                "View work categories",
                "See category definitions and history. Read-only.",
            ),
            Perm(MANAGE_WORK_CATEGORIES, "Manage work categories", "Create, edit and archive categories."),
        ],
    ),
]
