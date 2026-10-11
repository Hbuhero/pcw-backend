from django.contrib import admin
from django.contrib.admin.exceptions import NotRegistered
from oauth2_provider.models import get_application_model

from apps.sso.models import ClientSystemProfile, UserAppConnection

Application = get_application_model()

# DOT registers a fully-editable Application admin. A hand-created Application
# would bypass create_client_system (validated redirect URIs, RS256, hashed
# secret shown once) and land in the "orphan" scope class — so creation via the
# admin is disabled outright and the credential fields are read-only. Registry
# management lives in the GraphQL surface (createClientSystem & friends).
try:
    admin.site.unregister(Application)
except NotRegistered:  # pragma: no cover - registration order safety
    pass


@admin.register(Application)
class GuardedApplicationAdmin(admin.ModelAdmin):
    list_display = ("name", "client_id", "client_type", "authorization_grant_type", "skip_authorization")
    search_fields = ("name", "client_id")
    readonly_fields = ("client_id", "client_secret", "client_type", "authorization_grant_type", "algorithm")

    def has_add_permission(self, request):
        return False  # register client systems via the createClientSystem mutation


@admin.register(ClientSystemProfile)
class ClientSystemProfileAdmin(admin.ModelAdmin):
    list_display = ("application", "status", "homepage_url", "created_at")
    list_filter = ("status",)
    search_fields = ("application__name", "application__client_id")
    readonly_fields = ("uid", "created_at", "updated_at")


@admin.register(UserAppConnection)
class UserAppConnectionAdmin(admin.ModelAdmin):
    list_display = ("user", "application", "scopes", "revoked", "last_used", "created_at")
    list_filter = ("revoked",)
    search_fields = ("user__email", "application__name")
    readonly_fields = ("uid", "created_at", "updated_at")

    # Connections are consent records — created only by the authorize flow.
    def has_add_permission(self, request):
        return False
