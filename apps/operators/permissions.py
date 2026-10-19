from apps.core.catalogue import Group, Perm, RoleSpec

VIEW_OPERATORS = "can_view_operators"
MANAGE_OPERATORS = "can_manage_operators"

GROUPS = [
    Group(
        name="Operators",
        description="Access to the independent operators register.",
        permissions=[
            Perm(VIEW_OPERATORS, "View operators", "See operators records and details. Read-only."),
            Perm(
                MANAGE_OPERATORS,
                "Manage operators",
                "Create and update operators contacts and active state.",
            ),
        ],
    )
]

ROLES = [
    RoleSpec(
        name="DATA_ENTRY",
        description="Maintains Portico Construction Works business records.",
        permissions=[VIEW_OPERATORS, MANAGE_OPERATORS],
    ),
    RoleSpec(
        name="SUPER_ADMIN",
        description="Has all system and business permissions.",
        permissions=[VIEW_OPERATORS, MANAGE_OPERATORS],
        locked=True,
    ),
]
