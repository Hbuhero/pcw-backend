from django.apps import AppConfig


class BusinessSettingsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.business_settings"
    label = "business_settings"
    verbose_name = "Business Settings"
    status_code_range = (10400, 10499)
