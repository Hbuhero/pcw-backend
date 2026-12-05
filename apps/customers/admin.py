"""Read-only Django admin view of the customers register."""

from django.contrib import admin

from apps.customers.models import Customer
from apps.customers.permissions import VIEW_CUSTOMERS
from apps.rbac.selectors import user_has_permission


@admin.register(Customer)
class CustomerAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "tin", "vrn", "representative_name", "active", "updated_at")
    list_filter = ("active",)
    search_fields = ("name", "phone", "email", "tin", "vrn", "representative_name")
    readonly_fields = (
        "uid",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
    )

    def has_view_permission(self, request, obj=None):
        return user_has_permission(request.user, VIEW_CUSTOMERS)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
