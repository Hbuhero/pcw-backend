from django.apps import AppConfig


class EquipmentConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.equipments"
    label = "equipments"
    verbose_name = "Equipment"
    status_code_range = (10100, 10199)
