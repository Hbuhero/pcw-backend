from django.apps import AppConfig


class OperatorConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.operators"
    label = "operators"
    verbose_name = "Operators"
    status_code_range = (10200, 10299)
