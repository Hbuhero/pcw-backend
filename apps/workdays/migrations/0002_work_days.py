"""Planned days become work days without categories; entries name machine and shift hours."""

import django.db.models.deletion
import django.db.models.functions.math
import django.db.models.lookups
from django.db import migrations, models


def copy_assignment_equipment(apps, schema_editor):
    """Entries name the machine directly; zero-hour breakdown markers carry no hours to keep."""
    WorkEntry = apps.get_model("workdays", "WorkEntry")
    for entry in WorkEntry.objects.select_related("assignment"):
        if entry.mode == "BREAKDOWN" and entry.actual_base_minutes + entry.actual_extension_minutes == 0:
            entry.delete()
            continue
        entry.equipment_id = entry.assignment.equipment_id
        entry.kind = "RESUME" if entry.mode == "RESUME" else "NORMAL"
        # Hours beyond one shift were never split before; keep them as extension.
        overflow = max(entry.actual_base_minutes - 480, 0)
        entry.actual_base_minutes -= overflow
        entry.actual_extension_minutes += overflow
        entry.save()


def _quarter_hours(*fields):
    condition = models.Q()
    for field in fields:
        condition &= django.db.models.lookups.Exact(django.db.models.functions.math.Mod(models.F(field), 15), 0)
    return condition


class Migration(migrations.Migration):
    dependencies = [
        ("equipments", "0001_initial"),
        ("rentals", "0002_hire_periods"),
        ("workdays", "0001_initial"),
    ]

    operations = [
        # Work days: categories and explicit completion are gone; expected hours stay.
        migrations.RemoveConstraint(model_name="plannedworkday", name="plan_extension_quarter_hours"),
        migrations.RemoveConstraint(model_name="plannedworkday", name="workday_item_date_unique"),
        migrations.RemoveConstraint(model_name="plannedworkday", name="workday_completion_paired"),
        migrations.RemoveIndex(model_name="workentry", name="entry_plan_date_idx"),
        migrations.RenameModel(old_name="PlannedWorkDay", new_name="WorkDay"),
        migrations.RenameField(model_name="workday", old_name="planned_date", new_name="work_date"),
        migrations.RemoveField(model_name="workday", name="category"),
        migrations.RemoveField(model_name="workday", name="completed_at"),
        migrations.RemoveField(model_name="workday", name="completed_by"),
        migrations.RemoveField(model_name="workday", name="correction_reason"),
        migrations.AddField(
            model_name="workday", name="expected_day_minutes", field=models.PositiveIntegerField(default=480)
        ),
        migrations.AddField(
            model_name="workday", name="expected_night_minutes", field=models.PositiveIntegerField(default=0)
        ),
        migrations.AddField(model_name="workday", name="notes", field=models.TextField(blank=True)),
        migrations.AlterField(
            model_name="workday",
            name="rental_item",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="work_days", to="rentals.rentalitem"
            ),
        ),
        migrations.AlterModelTable(name="workday", table="workdays_workday"),
        migrations.AlterModelOptions(name="workday", options={"ordering": ["-work_date", "uid"]}),
        # Work entries: machine instead of assignment, kind instead of mode, shift hours.
        migrations.RemoveConstraint(model_name="workentry", name="entry_quarter_hours"),
        migrations.RemoveConstraint(model_name="workentry", name="entry_mode_valid"),
        migrations.RemoveConstraint(model_name="workentry", name="entry_total_within_day"),
        migrations.RemoveConstraint(model_name="workentry", name="entry_positive_normal_resume"),
        migrations.RemoveConstraint(model_name="workentry", name="entry_resume_link_valid"),
        migrations.RenameField(model_name="workentry", old_name="planned_work_day", new_name="work_day"),
        migrations.AddField(
            model_name="workentry",
            name="equipment",
            field=models.ForeignKey(
                null=True,
                on_delete=django.db.models.deletion.PROTECT,
                related_name="work_entries",
                to="equipments.equipment",
            ),
        ),
        migrations.AddField(
            model_name="workentry",
            name="kind",
            field=models.CharField(
                choices=[("NORMAL", "Normal"), ("RESUME", "Resume")], default="NORMAL", max_length=6
            ),
        ),
        migrations.RunPython(copy_assignment_equipment, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="workentry",
            name="equipment",
            field=models.ForeignKey(
                on_delete=django.db.models.deletion.PROTECT, related_name="work_entries", to="equipments.equipment"
            ),
        ),
        migrations.RemoveField(model_name="workentry", name="assignment"),
        migrations.RemoveField(model_name="workentry", name="mode"),
        migrations.RemoveField(model_name="workentry", name="resumes_breakdown"),
        migrations.RemoveField(model_name="workentry", name="attribution_reviewed_at"),
        migrations.RenameField(model_name="workentry", old_name="actual_base_minutes", new_name="day_minutes"),
        migrations.AlterField(model_name="workentry", name="day_minutes", field=models.PositiveIntegerField(default=0)),
        migrations.RenameField(
            model_name="workentry", old_name="actual_extension_minutes", new_name="extension_minutes"
        ),
        migrations.AddField(
            model_name="workentry", name="night_minutes", field=models.PositiveIntegerField(default=0)
        ),
        migrations.AlterModelTable(name="workentry", table="workdays_workentry"),
        migrations.AddIndex(
            model_name="workentry",
            index=models.Index(fields=["equipment", "work_date"], name="entry_equipment_date_idx"),
        ),
        migrations.AddConstraint(
            model_name="workday",
            constraint=models.UniqueConstraint(fields=("rental_item", "work_date"), name="workday_item_date_unique"),
        ),
        migrations.AddConstraint(
            model_name="workday",
            constraint=models.CheckConstraint(
                condition=_quarter_hours(
                    "expected_day_minutes", "expected_night_minutes", "expected_extension_minutes"
                ),
                name="workday_expected_quarter_hours",
            ),
        ),
        migrations.AddConstraint(
            model_name="workday",
            constraint=models.CheckConstraint(
                condition=models.Q(("expected_day_minutes__lte", 480), ("expected_night_minutes__lte", 480)),
                name="workday_expected_shifts_within_cap",
            ),
        ),
        migrations.AddConstraint(
            model_name="workentry",
            constraint=models.CheckConstraint(
                condition=models.Q(("kind__in", ["NORMAL", "RESUME"])), name="entry_kind_valid"
            ),
        ),
        migrations.AddConstraint(
            model_name="workentry",
            constraint=models.CheckConstraint(
                condition=_quarter_hours("day_minutes", "night_minutes", "extension_minutes"),
                name="entry_quarter_hours",
            ),
        ),
        migrations.AddConstraint(
            model_name="workentry",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("day_minutes__lte", 480),
                    ("night_minutes__lte", 480),
                    (
                        "extension_minutes__lte",
                        models.Value(1440) - models.F("day_minutes") - models.F("night_minutes"),
                    ),
                ),
                name="entry_within_day",
            ),
        ),
        migrations.AddConstraint(
            model_name="workentry",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("day_minutes__gt", 0), ("night_minutes__gt", 0), ("extension_minutes__gt", 0), _connector="OR"
                ),
                name="entry_positive",
            ),
        ),
    ]
