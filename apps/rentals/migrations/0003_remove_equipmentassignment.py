"""Drop performer assignments once work entries name their machine directly."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("rentals", "0002_hire_periods"),
        ("workdays", "0002_work_days"),
    ]

    operations = [
        migrations.DeleteModel(name="EquipmentAssignment"),
    ]
