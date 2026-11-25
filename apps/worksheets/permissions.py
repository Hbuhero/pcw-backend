"""The work sheet replaces the daily work log, so it is governed by the Work Log permissions.

Reading needs ``can_view_workdays``; marking days, remarks, trips and off-hire need
``can_write_workdays``. Changing prices or the machines on a rental also needs
``can_manage_rentals``, which the rental services check themselves.
"""

from apps.workdays.permissions import MANAGE_WORKDAYS, VIEW_WORKDAYS

__all__ = ["MANAGE_WORKDAYS", "VIEW_WORKDAYS"]
GROUPS: list = []
