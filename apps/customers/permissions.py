"""Customer register permissions."""

from apps.core.catalogue import Group, Perm

VIEW_CUSTOMERS = "can_view_customers"
MANAGE_CUSTOMERS = "can_manage_customers"


GROUPS = [
    Group(
        name="Customers",
        description="Access to the customers register.",
        permissions=[
            Perm(
                VIEW_CUSTOMERS,
                "View customers",
                "See customers records and details. Read-only.",
            ),
            Perm(
                MANAGE_CUSTOMERS,
                "Manage customers",
                "Create, update and change customers active state.",
            ),
        ],
    ),
]
