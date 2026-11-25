"""A demo back-office login; only when SEED_DEMO_DATA is on (never in production)."""

from django.conf import settings
from django.contrib.auth import get_user_model

from apps.dashboard.permissions import BACKOFFICE
from apps.rbac.models import Role
from apps.rbac.services import grant_role

ORDER = 230  # after rbac (10) has synced the role


def run(command) -> None:
    if not settings.SEED_DEMO_DATA:
        command.stdout.write("  • demo back-office login skipped (SEED_DEMO_DATA is off)")
        return
    email = settings.DEMO_BACKOFFICE_EMAIL
    User = get_user_model()
    user = User.objects.filter(email__iexact=email).first()
    if user is None:
        user = User.objects.create_user(
            email=email,
            password=settings.DEMO_BACKOFFICE_PASSWORD,
            first_name="Back",
            last_name="Office",
            is_verified=True,
        )
        state = "created"
    else:
        state = "exists"
    grant_role(user, Role.objects.get(name=BACKOFFICE))
    command.stdout.write(f"  • demo back-office login {state}: {email}")
