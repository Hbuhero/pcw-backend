from django.apps import AppConfig


class PaymentsConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.payments"
    label = "payments"
    verbose_name = "Payments"
    # This app's status codes live in this band (checked by `manage.py check`).
    status_code_range = (10300, 10399)

    def ready(self):
        # Connect signal receivers here when the app has some:
        #     from apps.payments import receivers
        #     receivers.connect()
        pass
