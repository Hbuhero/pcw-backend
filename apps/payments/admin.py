from django.contrib import admin

from apps.payments.models import CashAccount
from apps.payments.permissions import MANAGE_CASH_ACCOUNTS, VIEW_CASH_ACCOUNTS
from apps.rbac.selectors import user_has_permission


@admin.register(CashAccount)
class CashAccountAdmin(admin.ModelAdmin):
    list_display = ("name", "account_type", "currency", "is_active", "updated_at")
    list_filter = ("account_type", "currency", "is_active")
    search_fields = ("name",)
    readonly_fields = ("uid", "created_at", "updated_at", "created_by", "updated_by")

    def has_view_permission(self, request, obj=None):
        return user_has_permission(request.user, VIEW_CASH_ACCOUNTS)

    def has_add_permission(self, request):
        return user_has_permission(request.user, MANAGE_CASH_ACCOUNTS)

    def has_change_permission(self, request, obj=None):
        return user_has_permission(request.user, MANAGE_CASH_ACCOUNTS)

    def has_delete_permission(self, request, obj=None):
        return False
