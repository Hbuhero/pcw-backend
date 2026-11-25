from django.apps import AppConfig


class WorksheetsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.worksheets"
    label = "worksheets"
    verbose_name = "Monthly work sheets"
    status_code_range = (10600, 10699)
