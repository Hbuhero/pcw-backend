"""Rental permissions discovered by the existing RBAC catalogue."""

from apps.core.catalogue import Group, Perm

VIEW_RENTALS = "can_view_rentals"
MANAGE_RENTALS = "can_manage_rentals"
REPLACE_RENTAL_EQUIPMENT = "can_replace_rental_equipment"


GROUPS = [
    Group(
        name="Rentals",
        description="Rental agreements, prices and physical equipment assignments.",
        permissions=[
            Perm(
                VIEW_RENTALS,
                "View rentals",
                "Read rental agreements, items and assignment history. Read-only.",
            ),
            Perm(
                MANAGE_RENTALS,
                "Manage rentals",
                "Create agreements, edit prices and manage rental lifecycle.",
            ),
            Perm(
                REPLACE_RENTAL_EQUIPMENT,
                "Replace rental equipment",
                "Replace performers and return to original equipment after incident integration.",
            ),
        ],
    ),
]
