"""Periodic equipments tasks; keep imports independent of models and services."""

from celery.schedules import crontab

BEAT_SCHEDULE = {
    "equipments-refresh-availability-statuses": {
        "task": "equipments.refresh_availability_statuses",
        "schedule": crontab(minute="*"),
    },
}
