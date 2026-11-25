"""An equipment-level breakdown that optionally names the work day it interrupted."""

import django.db.models.deletion
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models

import apps.core.utils


def _actor(name):
    return models.ForeignKey(
        blank=True,
        null=True,
        on_delete=django.db.models.deletion.SET_NULL,
        related_name=f"%(class)s_{name}",
        to=settings.AUTH_USER_MODEL,
    )


class Migration(migrations.Migration):
    dependencies = [
        ("breakdowns", "0002_initial"),
        ("business_settings", "0005_alter_workcategory_options_and_more"),
        ("equipments", "0001_initial"),
        ("workdays", "0002_work_days"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.CreateModel(
            name="Breakdown",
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
                ("reference", models.CharField(editable=False, max_length=48, unique=True)),
                ("occurred_at", models.DateTimeField(db_index=True)),
                ("resolved_at", models.DateTimeField(blank=True, null=True)),
                ("description", models.TextField()),
                ("repair_notes", models.TextField(blank=True)),
                ("repair_cost", models.DecimalField(blank=True, decimal_places=2, max_digits=18, null=True)),
                ("created_by", _actor("created")),
                (
                    "currency",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        to="business_settings.currency",
                        to_field="code",
                    ),
                ),
                ("deactivated_by", _actor("deactivated")),
                ("deleted_by", _actor("deleted")),
                (
                    "equipment",
                    models.ForeignKey(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="breakdowns",
                        to="equipments.equipment",
                    ),
                ),
                (
                    "unavailability",
                    models.OneToOneField(
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="breakdown",
                        to="equipments.equipmentunavailability",
                    ),
                ),
                ("updated_by", _actor("updated")),
                (
                    "work_day",
                    models.ForeignKey(
                        blank=True,
                        null=True,
                        on_delete=django.db.models.deletion.PROTECT,
                        related_name="breakdowns",
                        to="workdays.workday",
                    ),
                ),
            ],
            options={
                "db_table": "breakdowns_breakdown",
                "ordering": ["-occurred_at", "uid"],
                "constraints": [
                    models.CheckConstraint(
                        condition=models.Q(
                            ("resolved_at__isnull", True),
                            ("resolved_at__gt", models.F("occurred_at")),
                            _connector="OR",
                        ),
                        name="breakdown_resolved_after_occurrence",
                    ),
                    models.CheckConstraint(
                        condition=models.Q(
                            ("repair_cost__isnull", True),
                            models.Q(("currency__isnull", False), ("repair_cost__gte", 0)),
                            _connector="OR",
                        ),
                        name="breakdown_cost_has_currency",
                    ),
                ],
            },
        ),
    ]
