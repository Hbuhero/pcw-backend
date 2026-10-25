from apps.core.catalogue import Group, Perm, RoleSpec

VIEW = "can_view_breakdowns"
MANAGE = "can_write_breakdowns"

GROUPS = [
    Group(
        name="Breakdowns",
        description="Equipment failures, repair evidence and readiness decisions.",
        permissions=[
            Perm(
                VIEW, "View breakdowns", "Read incidents, repair history and linked work context. Read-only."
            ),
            Perm(
                MANAGE,
                "Manage breakdowns",
                "Record failures and repair updates, correct incidents and decide equipment readiness.",
            ),
        ],
    ),
]

ROLES = [
    RoleSpec(name="DATA_ENTRY", description="Maintains business operations.", permissions=[VIEW, MANAGE]),
    RoleSpec(
        name="SUPER_ADMIN",
        description="Manages business operations.",
        permissions=[VIEW, MANAGE],
        locked=True,
    ),
]
