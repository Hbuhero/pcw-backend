"""Read-only administration preserves the operation-level rental rules."""

from django.contrib import admin

from apps.rbac.selectors import user_has_permission
from apps.rentals.models import EquipmentAssignment, Rental, RentalItem
from apps.rentals.permissions import VIEW_RENTALS


class RentalReadOnlyAdmin(admin.ModelAdmin):
    def has_view_permission(self, request, obj=None):
        return user_has_permission(request.user, VIEW_RENTALS)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Rental)
class RentalAdmin(RentalReadOnlyAdmin):
    list_display = ("reference", "customer", "site_name", "status", "start_date", "planned_end_date")
    list_filter = ("status", "period_type", "operator_payment_mode")
    search_fields = ("reference", "customer__name", "site_name")
    list_select_related = ("customer",)


@admin.register(RentalItem)
class RentalItemAdmin(RentalReadOnlyAdmin):
    list_display = ("uid", "rental", "original_equipment", "agreed_daily_rate", "currency")
    search_fields = ("rental__reference", "original_equipment__code")
    list_select_related = ("rental", "original_equipment", "currency")


@admin.register(EquipmentAssignment)
class EquipmentAssignmentAdmin(RentalReadOnlyAdmin):
    list_display = (
        "uid",
        "rental_item",
        "equipment",
        "effective_from",
        "effective_until",
        "equipment_released_at",
    )
    search_fields = ("rental_item__rental__reference", "equipment__code")
    list_select_related = ("rental_item", "equipment")
