"""Agreements own prices; hire periods record which machine is on hire, and when."""

from django.contrib.postgres.constraints import ExclusionConstraint
from django.contrib.postgres.fields import DateRangeField, RangeBoundary, RangeOperators
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Func, Q

from apps.core.models import BaseModel
from apps.customers.models import Customer
from apps.rentals.enums import OperatorPaymentModeChoices, RentalPeriodChoices, RentalStatusChoices


class DateRange(Func):
    """PostgreSQL daterange(); a null upper bound is unbounded (an open-ended hire)."""

    function = "DATERANGE"
    output_field = DateRangeField()


class Rental(BaseModel):
    reference = models.CharField(max_length=36, unique=True, editable=False)
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="rentals")
    site_name = models.CharField(max_length=200)
    site_address = models.TextField(blank=True)
    period_type = models.CharField(max_length=10, choices=RentalPeriodChoices.choices())
    start_date = models.DateField()
    planned_end_date = models.DateField(null=True, blank=True)
    status = models.CharField(
        max_length=9,
        choices=RentalStatusChoices.choices(),
        default=RentalStatusChoices.ACTIVE.value,
    )
    operator_payment_mode = models.CharField(max_length=15, choices=OperatorPaymentModeChoices.choices())
    notes = models.TextField(blank=True)
    ended_on = models.DateField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.TextField(blank=True)

    class Meta:
        db_table = "rentals_rental"
        ordering = ["-start_date", "uid"]
        indexes = [models.Index(fields=["status", "start_date"], name="rental_status_start_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(period_type="OPEN_ENDED")
                & (Q(planned_end_date__isnull=True) | Q(planned_end_date__gte=F("start_date"))),
                name="rental_period_dates_valid",
            ),
            models.CheckConstraint(
                condition=Q(operator_payment_mode__in=OperatorPaymentModeChoices.values()),
                name="rental_payment_mode_valid",
            ),
            models.CheckConstraint(
                condition=(
                    Q(
                        status="ACTIVE",
                        ended_on__isnull=True,
                        cancelled_at__isnull=True,
                        cancellation_reason="",
                    )
                    | Q(
                        status="ENDED",
                        ended_on__isnull=False,
                        ended_on__gte=F("start_date"),
                        cancelled_at__isnull=True,
                        cancellation_reason="",
                    )
                    | (
                        Q(status="CANCELLED", ended_on__isnull=True, cancelled_at__isnull=False)
                        & ~Q(cancellation_reason="")
                    )
                ),
                name="rental_lifecycle_valid",
            ),
        ]

    def save(self, *args, **kwargs):
        if self._state.adding and not self.reference:
            self.reference = f"RNT-{self.uid.hex.upper()}"
        super().save(*args, **kwargs)

    @property
    def title(self) -> str:
        """What people call the rental: who hired the machines, and where they work."""
        return f"{self.customer.name} · {self.site_name}"

    def __str__(self) -> str:
        return self.title


class RentalItem(BaseModel):
    rental = models.ForeignKey(Rental, on_delete=models.PROTECT, related_name="items")
    equipment = models.ForeignKey(
        "equipments.Equipment", on_delete=models.PROTECT, related_name="rental_items"
    )
    agreed_daily_rate = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    currency = models.ForeignKey(
        "business_settings.Currency",
        to_field="code",
        on_delete=models.PROTECT,
        related_name="rental_items",
    )

    class Meta:
        db_table = "rentals_rentalitem"
        ordering = ["created_at", "uid"]
        constraints = [
            models.UniqueConstraint(fields=["rental", "equipment"], name="rental_equipment_unique"),
            models.CheckConstraint(
                condition=Q(agreed_daily_rate__isnull=True) | Q(agreed_daily_rate__gte=0),
                name="rental_item_price_nonnegative",
            ),
        ]


class HirePeriod(BaseModel):
    """Inclusive dates a machine works for an item; a null end runs until the rental ends.

    Usually the item's own machine; a different machine is a substitute that
    continues the item's work at the agreed price.
    """

    rental_item = models.ForeignKey(RentalItem, on_delete=models.PROTECT, related_name="hire_periods")
    equipment = models.ForeignKey(
        "equipments.Equipment", on_delete=models.PROTECT, related_name="hire_periods"
    )
    start_date = models.DateField()
    end_date = models.DateField(null=True, blank=True)
    notes = models.TextField(blank=True)

    class Meta:
        db_table = "rentals_hireperiod"
        ordering = ["start_date", "uid"]
        indexes = [models.Index(fields=["equipment", "start_date"], name="hire_equipment_start_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(end_date__isnull=True) | Q(end_date__gte=F("start_date")),
                name="hire_period_end_not_before_start",
            ),
            # One machine is on at most one hire per day, across every rental.
            ExclusionConstraint(
                name="hire_period_equipment_no_overlap",
                expressions=[
                    ("equipment", RangeOperators.EQUAL),
                    (
                        DateRange("start_date", "end_date", RangeBoundary(inclusive_upper=True)),
                        RangeOperators.OVERLAPS,
                    ),
                ],
                condition=Q(deleted=False),
            ),
        ]

    def __str__(self) -> str:
        return f"{self.equipment_id}: {self.start_date}–{self.end_date or 'open'}"
