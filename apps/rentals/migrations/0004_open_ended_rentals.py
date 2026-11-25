"""Every rental is open-ended: the planned end becomes an optional note that never stops work.

Fixed rentals become open-ended and keep their planned end date. On active rentals, a
hire that ran exactly to the planned end (it followed the agreement rather than being
released) is reopened, unless the machine is already booked elsewhere after it — that
hire is left as it was, since reopening it would break the no-overlap rule.
"""

from django.db import migrations, models


def open_fixed_rentals(apps, schema_editor):
    Rental = apps.get_model("rentals", "Rental")
    HirePeriod = apps.get_model("rentals", "HirePeriod")
    for rental in Rental.objects.filter(period_type="FIXED"):
        if rental.status == "ACTIVE" and rental.planned_end_date:
            periods = HirePeriod.objects.filter(
                rental_item__rental=rental, end_date=rental.planned_end_date, deleted=False
            )
            for period in periods:
                later = HirePeriod.objects.filter(
                    equipment_id=period.equipment_id, start_date__gt=period.end_date, deleted=False
                ).exclude(pk=period.pk)
                same_line_later = HirePeriod.objects.filter(
                    rental_item_id=period.rental_item_id, start_date__gt=period.start_date, deleted=False
                ).exclude(pk=period.pk)
                if later.exists() or same_line_later.exists():
                    continue
                period.end_date = None
                period.save(update_fields=["end_date"])
        rental.period_type = "OPEN_ENDED"
        rental.save(update_fields=["period_type"])


class Migration(migrations.Migration):
    dependencies = [
        ("rentals", "0003_remove_equipmentassignment"),
    ]

    operations = [
        migrations.RemoveConstraint(model_name="rental", name="rental_period_dates_valid"),
        migrations.RunPython(open_fixed_rentals, migrations.RunPython.noop),
        migrations.AddConstraint(
            model_name="rental",
            constraint=models.CheckConstraint(
                condition=models.Q(
                    ("period_type", "OPEN_ENDED"),
                    models.Q(
                        ("planned_end_date__isnull", True),
                        ("planned_end_date__gte", models.F("start_date")),
                        _connector="OR",
                    ),
                ),
                name="rental_period_dates_valid",
            ),
        ),
    ]
