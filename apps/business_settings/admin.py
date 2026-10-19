from django.contrib import admin

from apps.business_settings.models import Currency, WorkCategory
from apps.business_settings.permissions import (
    MANAGE_CURRENCIES,
    MANAGE_WORK_CATEGORIES,
    VIEW_CURRENCIES,
    VIEW_WORK_CATEGORIES,
)
from apps.rbac.selectors import user_has_permission


@admin.register(Currency)
class CurrencyAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "symbol", "decimal_places", "active", "updated_at")
    list_filter = ("active", "decimal_places")
    search_fields = ("code", "name", "symbol")
    readonly_fields = ("uid", "created_at", "updated_at", "created_by", "updated_by")

    def get_readonly_fields(self, request, obj=None):
        fields = super().get_readonly_fields(request, obj)
        return (*fields, "code", "decimal_places", "active") if obj else fields

    def has_view_permission(self, request, obj=None):
        return user_has_permission(request.user, VIEW_CURRENCIES)

    def has_add_permission(self, request):
        return user_has_permission(request.user, MANAGE_CURRENCIES)

    def has_change_permission(self, request, obj=None):
        return user_has_permission(request.user, MANAGE_CURRENCIES)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(WorkCategory)
class WorkCategoryAdmin(admin.ModelAdmin):
    list_display = ("name", "minimum_base_minutes", "maximum_base_minutes", "active")
    list_filter = ("active",)
    search_fields = ("name",)
    readonly_fields = ("uid", "created_at", "updated_at", "created_by", "updated_by")

    def has_view_permission(self, request, obj=None):
        return user_has_permission(request.user, VIEW_WORK_CATEGORIES)

    def has_add_permission(self, request):
        return user_has_permission(request.user, MANAGE_WORK_CATEGORIES)

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
