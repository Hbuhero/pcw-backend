from apps.core.catalogue import Group, Perm

VIEW_EQUIPMENTS = "can_view_equipments"
MANAGE_EQUIPMENTS = "can_manage_equipments"

GROUPS = [
    Group(
        name="Equipment",
        description="Access to the equipment register and readiness records.",
        permissions=[
            Perm(
                VIEW_EQUIPMENTS,
                "View equipment",
                "See equipment records and recorded availability. Read-only.",
            ),
            Perm(
                MANAGE_EQUIPMENTS,
                "Manage equipment",
                "Create and update equipment, rates, and availability periods.",
            ),
        ],
    )
]
