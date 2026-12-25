"""The monthly work sheet: what each machine on a rental line did, day by day.

A rental line is a ``rentals.RentalItem`` (one agreed daily rate); the machines that
worked it come from its hire periods. These tables hold only what the sheet adds:
day marks, extra hours and their prices, remarks, site moves, off-hire spans and
lowbed trips. Cell values are hard-deleted when cleared — they are values, not
records anyone refers to — while the audit trail keeps every change.
"""

from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q

from apps.core.models import BaseModel
from apps.worksheets.enums import DayMarkChoices


class Worksheet(BaseModel):
    """One per rental: the revision every write bumps, so stale editors are told to reload."""

    rental = models.OneToOneField("rentals.Rental", on_delete=models.PROTECT, related_name="worksheet")
    revision = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "worksheets_worksheet"


class LineTerms(BaseModel):
    """Worksheet-only terms of a rental line; today, a custom price per extra hour."""

    rental_item = models.OneToOneField(
        "rentals.RentalItem", on_delete=models.PROTECT, related_name="sheet_terms"
    )
    extra_hour_rate = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)]
    )

    class Meta:
        db_table = "worksheets_lineterms"


class DayMark(BaseModel):
    """A machine's mark for a day on a line. One billable mark per line and day."""

    rental_item = models.ForeignKey("rentals.RentalItem", on_delete=models.PROTECT, related_name="day_marks")
    equipment = models.ForeignKey("equipments.Equipment", on_delete=models.PROTECT, related_name="day_marks")
    work_date = models.DateField(db_index=True)
    mark = models.CharField(max_length=9, choices=DayMarkChoices.choices())

    class Meta:
        db_table = "worksheets_daymark"
        ordering = ["work_date", "uid"]
        constraints = [
            models.UniqueConstraint(
                fields=["rental_item", "equipment", "work_date"],
                condition=Q(deleted=False),
                name="daymark_unit_date_unique",
            ),
            models.CheckConstraint(condition=Q(mark__in=DayMarkChoices.values()), name="daymark_mark_valid"),
        ]


class ExtraHours(BaseModel):
    """A line's hours billed by the hour on a day: on top of a day mark, or the day's only work.

    Priced at the line's hourly price unless the day has its own ``hour_price``. ``day_price`` is a
    flat charge kept on older days so they still bill what was recorded; nothing sets it any more.
    """

    rental_item = models.ForeignKey(
        "rentals.RentalItem", on_delete=models.PROTECT, related_name="extra_hours"
    )
    work_date = models.DateField(db_index=True)
    hours = models.DecimalField(max_digits=3, decimal_places=1)
    day_price = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Flat charge for the day's hours, whatever their number.",
    )
    hour_price = models.DecimalField(
        max_digits=18,
        decimal_places=2,
        null=True,
        blank=True,
        help_text="Price per hour for this day only, instead of the line's hourly price.",
    )

    class Meta:
        db_table = "worksheets_extrahours"
        ordering = ["work_date", "uid"]
        constraints = [
            models.UniqueConstraint(
                fields=["rental_item", "work_date"],
                condition=Q(deleted=False),
                name="extrahours_line_date_unique",
            ),
            models.CheckConstraint(condition=Q(hours__gt=0) & Q(hours__lte=16), name="extrahours_range"),
            models.CheckConstraint(
                condition=Q(day_price__isnull=True) | Q(day_price__gte=0), name="extrahours_price_nonnegative"
            ),
            models.CheckConstraint(
                condition=Q(hour_price__isnull=True) | Q(hour_price__gte=0),
                name="extrahours_hour_price_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(day_price__isnull=True) | Q(hour_price__isnull=True),
                name="extrahours_one_price",
            ),
        ]


class DayRemark(BaseModel):
    """A note for a line's day; without a line it belongs to the lowbed (transport) column."""

    rental = models.ForeignKey("rentals.Rental", on_delete=models.PROTECT, related_name="day_remarks")
    rental_item = models.ForeignKey(
        "rentals.RentalItem", null=True, blank=True, on_delete=models.PROTECT, related_name="day_remarks"
    )
    work_date = models.DateField(db_index=True)
    text = models.TextField()

    class Meta:
        db_table = "worksheets_dayremark"
        ordering = ["work_date", "uid"]
        constraints = [
            models.UniqueConstraint(
                fields=["rental_item", "work_date"],
                condition=Q(deleted=False, rental_item__isnull=False),
                name="remark_line_date_unique",
            ),
            models.UniqueConstraint(
                fields=["rental", "work_date"],
                condition=Q(deleted=False, rental_item__isnull=True),
                name="remark_transport_date_unique",
            ),
            models.CheckConstraint(condition=~Q(text=""), name="remark_text_present"),
        ]


class SiteMove(BaseModel):
    """The day a machine moved to another site; its work mark for that day is unchanged."""

    rental_item = models.ForeignKey("rentals.RentalItem", on_delete=models.PROTECT, related_name="site_moves")
    equipment = models.ForeignKey("equipments.Equipment", on_delete=models.PROTECT, related_name="site_moves")
    moved_on = models.DateField(db_index=True)
    site_name = models.CharField(max_length=200)

    class Meta:
        db_table = "worksheets_sitemove"
        ordering = ["moved_on", "uid"]
        constraints = [
            models.UniqueConstraint(
                fields=["rental_item", "equipment", "moved_on"],
                condition=Q(deleted=False),
                name="sitemove_unit_date_unique",
            ),
        ]


class OffHire(BaseModel):
    """Inclusive days a line's machine was back with us; never billed. A null end is still out."""

    rental_item = models.ForeignKey("rentals.RentalItem", on_delete=models.PROTECT, related_name="off_hires")
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)

    class Meta:
        db_table = "worksheets_offhire"
        ordering = ["start_date", "uid"]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__isnull=True) | Q(end_date__gte=F("start_date")),
                name="offhire_dates_valid",
            ),
            models.UniqueConstraint(
                fields=["rental_item"],
                condition=Q(deleted=False, end_date__isnull=True),
                name="offhire_one_open_per_line",
            ),
        ]


class UnitReturn(BaseModel):
    """A machine that stopped working a line and went back to the yard."""

    rental_item = models.ForeignKey(
        "rentals.RentalItem", on_delete=models.PROTECT, related_name="unit_returns"
    )
    equipment = models.ForeignKey(
        "equipments.Equipment", on_delete=models.PROTECT, related_name="unit_returns"
    )
    returned_on = models.DateField()

    class Meta:
        db_table = "worksheets_unitreturn"
        constraints = [
            models.UniqueConstraint(
                fields=["rental_item", "equipment"], condition=Q(deleted=False), name="unitreturn_unit_unique"
            ),
        ]


class LowbedTrip(BaseModel):
    """Transport of a rental machine; billed at trips × price per trip."""

    rental = models.ForeignKey("rentals.Rental", on_delete=models.PROTECT, related_name="lowbed_trips")
    trip_date = models.DateField(db_index=True)
    equipment = models.ForeignKey(
        "equipments.Equipment", on_delete=models.PROTECT, related_name="lowbed_trips"
    )
    trip_count = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    price_per_trip = models.DecimalField(max_digits=18, decimal_places=2, validators=[MinValueValidator(0)])
    origin = models.CharField(max_length=200)
    destination = models.CharField(max_length=200)

    class Meta:
        db_table = "worksheets_lowbedtrip"
        ordering = ["trip_date", "created_at", "uid"]
        constraints = [
            models.CheckConstraint(condition=Q(trip_count__gte=1), name="trip_count_positive"),
            models.CheckConstraint(condition=Q(price_per_trip__gte=0), name="trip_price_nonnegative"),
        ]

    @property
    def total(self):
        return self.price_per_trip * self.trip_count
