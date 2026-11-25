from apps.core.catalogue import Group, Perm, RoleSpec

VIEW = "can_view_breakdowns"
MANAGE = "can_write_breakdowns"

GROUPS = [
    Group(
        name="Breakdowns",
        description="Equipment breakdowns, their downtime and repair records.",
        permissions=[
            Perm(
                VIEW,
                "View breakdowns",
                "Read breakdowns, repair records and the work days they interrupted. Read-only.",
            ),
            Perm(
                MANAGE,
                "Manage breakdowns",
                "Report, resolve and correct breakdowns.",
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
