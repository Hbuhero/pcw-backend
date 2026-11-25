"""Rental permissions discovered by the existing RBAC catalogue."""

from apps.core.catalogue import Group, Perm

VIEW_RENTALS = "can_view_rentals"
MANAGE_RENTALS = "can_manage_rentals"


GROUPS = [
    Group(
        name="Rentals",
        description="Rental agreements, prices and equipment hire periods.",
        permissions=[
            Perm(
                VIEW_RENTALS,
                "View rentals",
                "Read rental agreements, items and hire periods. Read-only.",
            ),
            Perm(
                MANAGE_RENTALS,
                "Manage rentals",
                "Create agreements, edit prices, release or return equipment and end rentals.",
            ),
        ],
    ),
]
