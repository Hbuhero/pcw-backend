from django.contrib import admin

from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.equipments.permissions import VIEW_EQUIPMENTS
from apps.rbac.selectors import user_has_permission


@admin.register(Equipment)
class EquipmentAdmin(admin.ModelAdmin):
    list_display = ("code", "name", "active", "availability_status", "daily_rate", "currency", "updated_at")
    list_filter = ("active", "availability_status")
    search_fields = ("code", "name", "description")
    readonly_fields = (
        "uid",
        "created_at",
        "updated_at",
        "created_by",
        "updated_by",
        "availability_status",
        "daily_rate",
        "currency",
    )

    def has_view_permission(self, request, obj=None):
        return user_has_permission(request.user, VIEW_EQUIPMENTS)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(EquipmentUnavailability)
class EquipmentUnavailabilityAdmin(admin.ModelAdmin):
    list_display = ("equipment", "reason", "started_at", "ended_at")
    list_filter = ("started_at", "ended_at")
    search_fields = ("equipment__code", "equipment__name", "reason")
    readonly_fields = ("uid", "created_at", "updated_at", "created_by", "updated_by")

    def has_view_permission(self, request, obj=None):
        return user_has_permission(request.user, VIEW_EQUIPMENTS)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False
