"""SSO read services — queries only, never mutate."""

from django.db.models import Count, Q

from apps.sso.models import ClientSystemProfile, UserAppConnection


def client_systems_queryset(filters=None):
    """Registered client systems with live-connection counts (admin registry)."""
    queryset = ClientSystemProfile.objects.all()
    if filters is not None:
        queryset = queryset.filter(filters)
    return (
        queryset.select_related("application")
        .annotate(
            connection_count=Count(
                "application__user_connections",
                filter=Q(application__user_connections__revoked=False),
                distinct=True,
            )
        )
        .order_by("-created_at")
    )


def my_connections(user):
    """The signed-in user's active connections (their "Connected systems" page)."""
    return (
        UserAppConnection.objects.filter(user=user, revoked=False)
        .select_related("application", "application__sso_profile")
        .order_by("-last_used")
    )
