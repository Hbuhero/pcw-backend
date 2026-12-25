"""Retired. The work sheet (``apps.worksheets``) is the only work log.

What is left keeps the migration graph whole and the old rows in place until they
are archived; nothing reads or writes them. See docs/WORKDAYS_REMOVAL_PLAN.md.
"""

from django.apps import AppConfig


class WorkdaysConfig(AppConfig):
    default_auto_field = "django.db.models.BigAutoField"
    name = "apps.workdays"
    label = "workdays"
