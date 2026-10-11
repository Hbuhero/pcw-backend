from django.apps import AppConfig


class SsoConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.sso"
    label = "sso"
    verbose_name = "Single sign-on"

    def ready(self):
        # Importing registers the security system checks (settings + registry).
        from apps.sso import checks  # noqa: F401
