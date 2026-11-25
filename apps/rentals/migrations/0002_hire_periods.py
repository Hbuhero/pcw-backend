"""Replace performer assignments with date-based hire periods that cannot overlap per machine."""

import django.contrib.postgres.constraints
import django.contrib.postgres.fields.ranges
import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.contrib.postgres.operations import BtreeGistExtension
from django.db import migrations, models

import apps.core.utils
import apps.rentals.models


def copy_assignments_to_hire_periods(apps, schema_editor):
    """One period per item over the agreed dates; cancelled rentals keep a deleted record."""
    RentalItem = apps.get_model("rentals", "RentalItem")
    HirePeriod = apps.get_model("rentals", "HirePeriod")
    for item in RentalItem.objects.select_related("rental"):
        rental = item.rental
        HirePeriod.objects.create(
            rental_item=item,
            equipment_id=item.equipment_id,
            start_date=rental.start_date,
            end_date=rental.ended_on or rental.planned_end_date,
            deleted=rental.status == "CANCELLED" or item.deleted,
            created_by_id=item.created_by_id,
        )


def rename_completed_status(apps, schema_editor):
    Rental = apps.get_model("rentals", "Rental")
    Rental.objects.filter(status="COMPLETED").update(status="ENDED")


class Migration(migrations.Migration):
    dependencies = [
        ("equipments", "0001_initial"),
        ("rentals", "0001_initial"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        BtreeGistExtension(),
        # Rental lifecycle: COMPLETED/completed_* becomes ENDED/ended_on.
        migrations.RemoveConstraint(model_name="rental", name="rental_lifecycle_valid"),
        migrations.RenameField(model_name="rental", old_name="completed_on", new_name="ended_on"),
        migrations.RemoveField(model_name="rental", name="completed_at"),
        migrations.AlterField(
            model_name="rental",
            name="status",
            field=models.CharField(
                choices=[("ACTIVE", "ACTIVE"), ("ENDED", "ENDED"), ("CANCELLED", "CANCELLED")],
                default="ACTIVE",
                max_length=9,
            ),
        ),
        migrations.RunPython(rename_completed_status, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="rental",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    models.Q(
                        ("cancellation_reason", ""),
                        ("cancelled_at__isnull", True),
                        ("ended_on__isnull", True),
                        ("status", "ACTIVE"),
                    ),
                    models.Q(
                        ("cancellation_reason", ""),
                        ("cancelled_at__isnull", True),
                        ("ended_on__gte", models.F("start_date")),
                        ("ended_on__isnull", False),
                        ("status", "ENDED"),
                    ),
                    models.Q(
                        ("cancelled_at__isnull", False),
                        ("ended_on__isnull", True),
                        ("status", "CANCELLED"),
                        models.Q(("cancellation_reason", ""), _negated=True),
                    ),
                    _connector="OR",
                ),
                name="rental_lifecycle_valid",
            ),
        ),
        # An item names its machine; substitutes live on hire periods.
        migrations.RemoveConstraint(model_name="rentalitem", name="rental_original_equipment_unique"),
        migrations.RenameField(model_name="rentalitem", old_name="original_equipment", new_name="equipment"),
        migrations.AddConstraint(
            model_name="rentalitem",
            constraint=models.UniqueConstraint(fields=("rental", "equipment"), name="rental_equipment_unique"),
        ),
        migrations.CreateModel(
            name="HirePeriod",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                (
                    "uid",
                    models.UUIDField(
                        db_index=True,
                        default=apps.core.utils.generate_uuid7,
                        editable=False,
                        unique=True,
                        verbose_name="Public ID",
                    ),
                ),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(auto_now=True, null=True)),
                ("active", models.BooleanField(default=True)),
                ("deleted", models.BooleanField(default=False)),
                ("deactivated_at", models.DateTimeField(blank=True, null=True)),
                ("deleted_at", models.DateTimeField(blank=True, null=True)),
                ("start_date", models.DateField()),
                ("end_date", models.DateField(blank=True, null=True)),
                ("notes", models.TextField(blank=True)),
                (
                    "created_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_created",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "deactivated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_deactivated",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "deleted_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_deleted",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
                (
                    "equipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="hire_periods",
                        to="equipments.equipment",
                    ),
                ),
                (
                    "rental_item",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="hire_periods",
                        to="rentals.rentalitem",
                    ),
                ),
                (
                    "updated_by",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.SET_NULL,
                        related_name="%(class)s_updated",
                        to=settings.AUTH_USER_MODEL,
                    ),
                ),
            ],
            options={
                "db_table": "rentals_hireperiod",
                "ordering": ["start_date", "uid"],
                "indexes": [models.Index(fields=["equipment", "start_date"], name="hire_equipment_start_idx")],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(("end_date__isnull", True), ("end_date__gte", models.F("start_date")), _connector="OR"),
                        name="hire_period_end_not_before_start",
                    ),
                ],
            },
        ),
        migrations.RunPython(copy_assignments_to_hire_periods, migrations.RunPython.noop),
        # Added after the copy so existing data is checked once, as a whole.
        migrations.AddConstraint(
            model_name="hireperiod",
            constraint=django.contrib.postgres.constraints.ExclusionConstraint(
                condition=models.Q(("deleted", False)),
                expressions=[
                    ("equipment", "="),
                    (
                        apps.rentals.models.DateRange(
                            "start_date",
                            "end_date",
                            django.contrib.postgres.fields.ranges.RangeBoundary(inclusive_upper=True),
                        ),
                        "&&",
                    ),
                ],
                name="hire_period_equipment_no_overlap",
            ),
        ),
    ]
