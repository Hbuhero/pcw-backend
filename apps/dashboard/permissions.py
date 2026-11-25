from apps.core.catalogue import RoleSpec

# Temporary: people with this role land on the sample back-office page instead of the
# operations dashboard. It grants no permissions; remove it when the back office is real.
BACKOFFICE = "BACKOFFICE"

ROLES = [
    RoleSpec(name=BACKOFFICE, description="Temporary: opens the sample back-office page after login."),
]
