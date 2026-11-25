from apps.core.catalogue import Group, Perm

VIEW_WORKDAYS = "can_view_workdays"
MANAGE_WORKDAYS = "can_write_workdays"
EXPORT_WORKDAYS = "can_export_workdays"

GROUPS = [
    Group(
        name="Work Log",
        description="Work days, recorded hours and daily reporting.",
        permissions=[
            Perm(
                VIEW_WORKDAYS,
                "View work logs",
                "Read work days, hours, unit totals and missing-log summaries. Read-only.",
            ),
            Perm(
                MANAGE_WORKDAYS,
                "Record and correct work",
                "Record work days and hours, resume interrupted days, and correct or void entries.",
            ),
            Perm(
                EXPORT_WORKDAYS,
                "Export work logs",
                "Download the permitted work register using its selected date and filters. Read-only.",
            ),
        ],
    ),
]
