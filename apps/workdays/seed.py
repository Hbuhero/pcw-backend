"""Seed the UI categories without deriving pricing or completion thresholds."""

from apps.business_settings.models import WorkCategory

ORDER = 210


def run(command):
    for name in ("Half day", "Full day", "Day + night"):
        WorkCategory.objects.get_or_create(name=name)
