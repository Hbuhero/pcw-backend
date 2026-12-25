"""Read-only views for operators; the work sheet screen is the product."""

from django.contrib import admin

from apps.rbac.selectors import user_has_permission
from apps.worksheets.models import DayMark, DayRemark, ExtraHours, LowbedTrip, OffHire, SiteMove
from apps.worksheets.permissions import VIEW_WORKDAYS


class ReadOnlyAdmin(admin.ModelAdmin):
    def has_view_permission(self, request, obj=None):
        return user_has_permission(request.user, VIEW_WORKDAYS)

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(DayMark)
class DayMarkAdmin(ReadOnlyAdmin):
    list_display = ("work_date", "rental_item", "equipment", "mark")
    list_filter = ("mark",)


@admin.register(ExtraHours)
class ExtraHoursAdmin(ReadOnlyAdmin):
    list_display = ("work_date", "rental_item", "hours", "hour_price", "day_price")


@admin.register(DayRemark)
class DayRemarkAdmin(ReadOnlyAdmin):
    list_display = ("work_date", "rental", "rental_item", "text")


@admin.register(SiteMove)
class SiteMoveAdmin(ReadOnlyAdmin):
    list_display = ("moved_on", "rental_item", "equipment", "site_name")


@admin.register(OffHire)
class OffHireAdmin(ReadOnlyAdmin):
    list_display = ("rental_item", "start_date", "end_date")


@admin.register(LowbedTrip)
class LowbedTripAdmin(ReadOnlyAdmin):
    list_display = ("trip_date", "rental", "equipment", "trip_count", "price_per_trip")
