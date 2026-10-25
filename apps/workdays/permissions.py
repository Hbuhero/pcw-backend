from apps.core.catalogue import Group, Perm

VIEW_WORKDAYS = "can_view_workdays"
MANAGE_WORKDAYS = "can_write_workdays"
EXPORT_WORKDAYS = "can_export_workdays"

GROUPS = [
    Group(
        name="Work Log",
        description="Planned work, actual contributions and reporting obligations.",
        permissions=[
            Perm(
                VIEW_WORKDAYS,
                "View work logs",
                "Read planned days, actual contributions and daily missing-log summaries. Read-only.",
            ),
            Perm(
                MANAGE_WORKDAYS,
                "Record and correct work",
                "Record work, correct measured contributions and complete or reopen planned days.",
            ),
            Perm(
                EXPORT_WORKDAYS,
                "Export work logs",
                "Download the permitted work register using its selected date and filters. Read-only.",
            ),
        ],
    ),
]
