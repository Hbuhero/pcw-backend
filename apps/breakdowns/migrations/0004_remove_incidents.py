"""Drop the work-entry-owned incident and its repair log; no rows existed to convert."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("breakdowns", "0003_breakdown"),
        ("maintenance", "0002_breakdown"),
        ("rentals", "0003_remove_equipmentassignment"),
        ("workdays", "0002_work_days"),
    ]

    operations = [
        migrations.DeleteModel(name="RepairUpdate"),
        migrations.DeleteModel(name="BreakdownIncident"),
    ]
