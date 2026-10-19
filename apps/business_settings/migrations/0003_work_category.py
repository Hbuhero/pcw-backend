import re

import apps.core.utils
import django.core.validators
import django.db.models.deletion
import django.db.models.functions.text
import django.utils.timezone
from django.conf import settings
from django.db import migrations, models
from django.db.models import F, Q


def seed_categories(apps, schema_editor):
    category_model = apps.get_model("business_settings", "WorkCategory")
    for code, name in (
        ("HALF_DAY", "Half day"),
        ("FULL_DAY", "Full day"),
        ("DAY_NIGHT", "Day and night"),
    ):
        category_model.objects.get_or_create(code=code, defaults={"name": name})


def normalize_currency_codes(apps, schema_editor):
    currency_model = apps.get_model("business_settings", "Currency")
    for row in currency_model.objects.all().iterator():
        normalized = (row.code or "").strip().upper()
        if (re.fullmatch(r"[A-Z]{3}", normalized) and normalized != row.code
                and not currency_model.objects.filter(code=normalized).exclude(pk=row.pk).exists()):
            currency_model.objects.filter(pk=row.pk).update(code=normalized)


class Migration(migrations.Migration):
    dependencies = [
        ("business_settings", "0002_remove_currency_business_settings_currency_code_ci_uniq_and_more"),
        migrations.swappable_dependency(settings.AUTH_USER_MODEL),
    ]

    operations = [
        migrations.RunPython(normalize_currency_codes, migrations.RunPython.noop),
        migrations.AlterField(
            model_name="currency",
            name="code",
            field=models.CharField(
                max_length=3,
                unique=True,
                validators=[django.core.validators.RegexValidator(
                    "^[A-Z]{3}$", "Use a three-letter uppercase currency code."
                )],
            ),
        ),
        migrations.AlterField(
            model_name="currency",
            name="decimal_places",
            field=models.PositiveSmallIntegerField(
                default=2,
                validators=[django.core.validators.MinValueValidator(0), django.core.validators.MaxValueValidator(2)],
            ),
        ),
        migrations.CreateModel(
            name="WorkCategory",
            fields=[
                ("id", models.BigAutoField(auto_created=True, primary_key=True, serialize=False, verbose_name="ID")),
                ("uid", models.UUIDField(db_index=True, default=apps.core.utils.generate_uuid7,
                                         editable=False, unique=True, verbose_name="Public ID")),
                ("created_at", models.DateTimeField(default=django.utils.timezone.now, editable=False)),
                ("updated_at", models.DateTimeField(auto_now=True, null=True)),
                ("active", models.BooleanField(default=True)),
                ("deleted", models.BooleanField(default=False)),
                ("deactivated_at", models.DateTimeField(blank=True, null=True)),
                ("deleted_at", models.DateTimeField(blank=True, null=True)),
                ("code", models.CharField(max_length=60, unique=True)),
                ("name", models.CharField(max_length=120)),
                ("minimum_base_minutes", models.PositiveIntegerField(blank=True, null=True)),
                ("maximum_base_minutes", models.PositiveIntegerField(blank=True, null=True)),
                ("archived_at", models.DateTimeField(blank=True, db_index=True, null=True)),
                ("created_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                  related_name="%(class)s_created", to=settings.AUTH_USER_MODEL)),
                ("updated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                  related_name="%(class)s_updated", to=settings.AUTH_USER_MODEL)),
                ("deleted_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                  related_name="%(class)s_deleted", to=settings.AUTH_USER_MODEL)),
                ("deactivated_by", models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL,
                                                      related_name="%(class)s_deactivated", to=settings.AUTH_USER_MODEL)),
            ],
            options={"db_table": "business_settings_work_category", "ordering": ["code", "uid"]},
        ),
        migrations.AddConstraint(
            model_name="workcategory",
            constraint=models.UniqueConstraint(django.db.models.functions.text.Lower("code"),
                                               name="uniq_work_category_code_ci"),
        ),
        migrations.AddConstraint(
            model_name="workcategory",
            constraint=models.CheckConstraint(
                condition=Q(maximum_base_minutes__isnull=True) | Q(minimum_base_minutes__isnull=True)
                | Q(maximum_base_minutes__gt=F("minimum_base_minutes")),
                name="work_category_bounds_ordered",
            ),
        ),
        migrations.RunPython(seed_categories, migrations.RunPython.noop),
    ]
