from apps.core.catalogue import Group, Perm, RoleSpec

VIEW = "can_view_maintenance"
MANAGE = "can_manage_maintenance"

GROUPS = [
    Group(
        name="Maintenance",
        description="Calendar service tasks and equipment downtime.",
        permissions=[
            Perm(
                VIEW,
                "View maintenance",
                "Read task schedules, assignees, service history and overdue summaries. Read-only.",
            ),
            Perm(
                MANAGE,
                "Manage maintenance",
                "Schedule, start, complete and cancel tasks with their own downtime periods.",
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
