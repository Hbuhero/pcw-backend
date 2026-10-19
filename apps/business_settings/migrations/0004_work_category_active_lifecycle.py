"""Carry legacy work-category deactivation into the shared active lifecycle."""

from django.db import migrations
from django.db.models.functions import Coalesce


def retain_inactive_categories(apps, schema_editor):
    category_model = apps.get_model("business_settings", "WorkCategory")
    category_model.objects.using(schema_editor.connection.alias).filter(
        archived_at__isnull=False,
    ).update(
        active=False,
        deactivated_at=Coalesce("deactivated_at", "archived_at"),
    )


class Migration(migrations.Migration):
    dependencies = [("business_settings", "0003_work_category")]

    operations = [
        migrations.RunPython(retain_inactive_categories, migrations.RunPython.noop),
        migrations.RemoveField(model_name="workcategory", name="archived_at"),
    ]
