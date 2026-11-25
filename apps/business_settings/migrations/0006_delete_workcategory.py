"""Day units are hard-coded for v1, so work categories go."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [
        ("breakdowns", "0004_remove_incidents"),
        ("business_settings", "0005_alter_workcategory_options_and_more"),
        ("workdays", "0002_work_days"),
    ]

    operations = [
        migrations.DeleteModel(name="WorkCategory"),
    ]
