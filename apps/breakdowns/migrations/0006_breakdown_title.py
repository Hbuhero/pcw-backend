from django.db import migrations, models


def name_existing(apps, schema_editor):
    """Existing breakdowns (deleted ones too: historical managers are unfiltered) get machine code + first line."""
    Breakdown = apps.get_model("breakdowns", "Breakdown")
    for row in Breakdown.objects.select_related("equipment").filter(title=""):
        first_line = (row.description or "").strip().splitlines()[0] if (row.description or "").strip() else "Breakdown"
        row.title = f"{row.equipment.code} {first_line}"[:160]
        row.save(update_fields=["title"])


class Migration(migrations.Migration):
    dependencies = [
        ("breakdowns", "0005_breakdown_replacement_period"),
    ]

    operations = [
        migrations.AddField(
            model_name="breakdown",
            name="title",
            field=models.CharField(
                default="", help_text="A short name people recognise, e.g. 'EX-01 hydraulic leak'.", max_length=160
            ),
            preserve_default=False,
        ),
        migrations.RunPython(name_existing, migrations.RunPython.noop),
    ]
