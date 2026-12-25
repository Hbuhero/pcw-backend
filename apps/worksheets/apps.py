from django.apps import AppConfig


class WorksheetsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.worksheets"
    label = "worksheets"
    verbose_name = "Monthly work sheets"
    status_code_range = (10600, 10699)

    def ready(self):
        from apps.rentals.hooks import set_work_log
        from apps.worksheets.work_log import SheetWorkLog

        # Rentals (a lower layer) ask this app whether work was recorded.
        set_work_log(SheetWorkLog())
