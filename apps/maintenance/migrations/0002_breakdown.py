"""Link maintenance to the new equipment-level breakdown."""

import django.db.models.deletion
from django.db import migrations, models


def clear_incident_links(apps, schema_editor):
    # Old incident ids mean nothing to the new table, and no incidents existed.
    apps.get_model("maintenance", "MaintenanceTask").objects.update(breakdown=None)


class Migration(migrations.Migration):
    dependencies = [
        ("breakdowns", "0003_breakdown"),
        ("maintenance", "0001_initial"),
    ]

    operations = [
        migrations.RunPython(clear_incident_links, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="maintenancetask",
            name="breakdown",
            field=models.ForeignKey(
                blank=True,
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="maintenance_tasks",
                to="breakdowns.breakdown",
            ),
        ),
    ]
