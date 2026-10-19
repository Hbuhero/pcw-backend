from apps.core.catalogue import Group, Perm, RoleSpec

VIEW_CASH_ACCOUNTS = "can_view_cash_accounts"
MANAGE_CASH_ACCOUNTS = "can_manage_cash_accounts"

GROUPS = [
    Group(
        name="Cash Accounts",
        description="Access to accounts used to identify company cash movements.",
        permissions=[
            Perm(VIEW_CASH_ACCOUNTS, "View cash accounts", "See cash account records. Read-only."),
            Perm(
                MANAGE_CASH_ACCOUNTS,
                "Manage cash accounts",
                "Create, update and deactivate cash account records.",
            ),
        ],
    )
]

ROLES = [
    RoleSpec(
        name="DATA_ENTRY",
        description="Maintains Portico Construction Works business records.",
        permissions=[VIEW_CASH_ACCOUNTS, MANAGE_CASH_ACCOUNTS],
    ),
    RoleSpec(
        name="SUPER_ADMIN",
        description="Has all system and business permissions.",
        permissions=[VIEW_CASH_ACCOUNTS, MANAGE_CASH_ACCOUNTS],
        locked=True,
    ),
]
