"""Answers what rentals ask about recorded work (``apps.rentals.hooks.WorkLog``).

Remarks, site moves and off-hire spans are not work: they never hold a rental open.
"""

from datetime import date

from django.db.models import Exists, Min, OuterRef

from apps.rentals.models import HirePeriod, Rental
from apps.worksheets.enums import BILLABLE_MARKS
from apps.worksheets.models import DayMark, ExtraHours, LowbedTrip


class SheetWorkLog:
    def has_work(self, *, rental: Rental) -> bool:
        return (
            DayMark.objects.filter(rental_item__rental=rental).exists()
            or ExtraHours.objects.filter(rental_item__rental=rental).exists()
            or LowbedTrip.objects.filter(rental=rental).exists()
        )

    def first_work_after(self, *, rental: Rental, day: date) -> date | None:
        firsts = (
            DayMark.objects.filter(rental_item__rental=rental, work_date__gt=day).aggregate(
                first=Min("work_date")
            )["first"],
            ExtraHours.objects.filter(rental_item__rental=rental, work_date__gt=day).aggregate(
                first=Min("work_date")
            )["first"],
            LowbedTrip.objects.filter(rental=rental, trip_date__gt=day).aggregate(first=Min("trip_date"))[
                "first"
            ],
        )
        return min((first for first in firsts if first is not None), default=None)

    def first_billable_day_after(self, *, period: HirePeriod, day: date) -> date | None:
        # A breakdown mark is allowed: a broken machine stays marked while its replacement works.
        marks = DayMark.objects.filter(
            rental_item_id=period.rental_item_id,
            equipment_id=period.equipment_id,
            work_date__gt=day,
            mark__in=BILLABLE_MARKS,
        )
        # Hours name no machine: they are this one's unless another has the day's billable mark.
        others = DayMark.objects.filter(
            rental_item_id=period.rental_item_id, work_date=OuterRef("work_date"), mark__in=BILLABLE_MARKS
        ).exclude(equipment_id=period.equipment_id)
        hours = ExtraHours.objects.filter(rental_item_id=period.rental_item_id, work_date__gt=day).exclude(
            Exists(others)
        )
        if period.end_date is not None:
            marks = marks.filter(work_date__lte=period.end_date)
            hours = hours.filter(work_date__lte=period.end_date)
        firsts = (rows.aggregate(first=Min("work_date"))["first"] for rows in (marks, hours))
        return min((first for first in firsts if first is not None), default=None)
