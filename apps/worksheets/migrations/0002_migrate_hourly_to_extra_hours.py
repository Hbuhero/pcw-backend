"""Turn HOURLY day marks into the line's hours, keeping what each day was billed."""

from decimal import Decimal

from django.db import migrations

NO_HOURS = "Hourly day; hours were not recorded."


def forwards(apps, schema_editor):
    DayMark = apps.get_model("worksheets", "DayMark")
    DayRemark = apps.get_model("worksheets", "DayRemark")
    ExtraHours = apps.get_model("worksheets", "ExtraHours")
    LineTerms = apps.get_model("worksheets", "LineTerms")

    # Historical models see soft-deleted rows; those must not come back as billed hours.
    DayMark.objects.filter(mark="HOURLY", deleted=True).delete()
    custom_priced = set(
        LineTerms.objects.filter(deleted=False, extra_hour_rate__isnull=False).values_list(
            "rental_item_id", flat=True
        )
    )
    for row in DayMark.objects.filter(mark="HOURLY").select_related("rental_item"):
        item = row.rental_item
        stamps = {"created_by_id": row.created_by_id, "updated_by_id": row.updated_by_id}
        if row.hours:
            # Hourly days were billed at the daily rate ÷ 8 even on a line with its own hourly price.
            price = None
            if item.pk in custom_priced:
                price = ((item.agreed_daily_rate or 0) * row.hours / 8).quantize(Decimal("0.01"))
            ExtraHours.objects.update_or_create(
                rental_item_id=item.pk,
                work_date=row.work_date,
                deleted=False,
                defaults={"hours": row.hours, "day_price": price, **stamps},
            )
        else:
            remark, created = DayRemark.objects.get_or_create(
                rental_item_id=item.pk,
                work_date=row.work_date,
                deleted=False,
                defaults={"rental_id": item.rental_id, "text": NO_HOURS, **stamps},
            )
            if not created:
                remark.text = f"{remark.text}\n{NO_HOURS}"
                remark.save(update_fields=["text"])
        row.delete()


class Migration(migrations.Migration):
    dependencies = [("worksheets", "0001_initial")]

    # Reversing keeps the hours where they are; which days were HOURLY is not recorded.
    operations = [migrations.RunPython(forwards, migrations.RunPython.noop)]
