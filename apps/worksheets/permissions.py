"""The work sheet's permissions, under the codes the first work log introduced so roles keep them.

Reading needs ``can_view_workdays``; marking days, remarks, trips and off-hire need
``can_write_workdays``. Changing prices or the machines on a rental also needs
``can_manage_rentals``, which the rental services check themselves.
"""

from apps.core.catalogue import Group, Perm

VIEW_WORKDAYS = "can_view_workdays"
MANAGE_WORKDAYS = "can_write_workdays"

GROUPS = [
    Group(
        name="Work Log",
        description="Monthly work sheets: day marks, extra hours, off-hire and lowbed trips.",
        permissions=[
            Perm(
                VIEW_WORKDAYS,
                "View work sheets",
                "Read rentals' work sheets and the dashboard's daily work figures. Read-only.",
            ),
            Perm(
                MANAGE_WORKDAYS,
                "Fill in work sheets",
                "Mark days and extra hours, and record remarks, site moves, off-hire and lowbed trips.",
            ),
        ],
    ),
]
