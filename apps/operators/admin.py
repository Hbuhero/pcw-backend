from django.contrib import admin

from apps.operators.models import Operator
from apps.operators.permissions import VIEW_OPERATORS
from apps.rbac.selectors import user_has_permission


@admin.register(Operator)
class OperatorAdmin(admin.ModelAdmin):
    list_display = ("name", "phone", "active", "deactivated_at", "updated_at")
    list_filter = ("active",)
    search_fields = ("name", "phone")
    readonly_fields = ("uid", "created_at", "updated_at", "created_by", "updated_by")

    def has_view_permission(self, request, obj=None):
        return user_has_permission(request.user, VIEW_OPERATORS)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
