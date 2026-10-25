"""Agreements own prices; assignments retain physical-use and return history."""

from django.core.exceptions import ValidationError
from django.core.validators import MinValueValidator
from django.db import models
from django.db.models import F, Q

from apps.core.models import BaseModel
from apps.customers.models import Customer
from apps.rentals.enums import OperatorPaymentModeChoices, RentalPeriodChoices, RentalStatusChoices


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
    completed_on = models.DateField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.TextField(blank=True)

    class Meta:
        db_table = "rentals_rental"
        ordering = ["-start_date", "uid"]
        indexes = [models.Index(fields=["status", "start_date"], name="rental_status_start_idx")]
        constraints = [
            models.CheckConstraint(
                condition=(
                    Q(period_type="OPEN_ENDED", planned_end_date__isnull=True)
                    | Q(
                        period_type="FIXED",
                        planned_end_date__isnull=False,
                        planned_end_date__gte=F("start_date"),
                    )
                ),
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
                        completed_on__isnull=True,
                        completed_at__isnull=True,
                        cancelled_at__isnull=True,
                        cancellation_reason="",
                    )
                    | Q(
                        status="COMPLETED",
                        completed_on__isnull=False,
                        completed_on__gte=F("start_date"),
                        completed_at__isnull=False,
                        cancelled_at__isnull=True,
                        cancellation_reason="",
                    )
                    | (
                        Q(
                            status="CANCELLED",
                            completed_on__isnull=True,
                            completed_at__isnull=True,
                            cancelled_at__isnull=False,
                        )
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

    def __str__(self) -> str:
        return self.reference


class RentalItem(BaseModel):
    rental = models.ForeignKey(Rental, on_delete=models.PROTECT, related_name="items")
    original_equipment = models.ForeignKey(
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
            models.UniqueConstraint(
                fields=["rental", "original_equipment"], name="rental_original_equipment_unique"
            ),
            models.CheckConstraint(
                condition=Q(agreed_daily_rate__isnull=True) | Q(agreed_daily_rate__gte=0),
                name="rental_item_price_nonnegative",
            ),
        ]


class EquipmentAssignment(BaseModel):
    rental_item = models.ForeignKey(
        RentalItem, on_delete=models.PROTECT, related_name="equipment_assignments"
    )
    equipment = models.ForeignKey(
        "equipments.Equipment", on_delete=models.PROTECT, related_name="rental_assignments"
    )
    breakdown = models.ForeignKey(
        "breakdowns.BreakdownIncident",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="equipment_assignments",
    )
    replaces_assignment = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="successor"
    )
    effective_from = models.DateTimeField()
    effective_until = models.DateTimeField(null=True, blank=True)
    equipment_released_at = models.DateTimeField(null=True, blank=True)
    reason = models.TextField(blank=True)
    end_notes = models.TextField(blank=True)

    class Meta:
        db_table = "rentals_equipmentassignment"
        ordering = ["effective_from", "uid"]
        indexes = [
            models.Index(fields=["equipment", "effective_from"], name="assignment_equipment_start_idx"),
        ]
        constraints = [
            models.UniqueConstraint(
                fields=["rental_item"],
                condition=Q(effective_until__isnull=True),
                name="rental_item_one_open_assignment",
            ),
            models.CheckConstraint(
                condition=Q(effective_until__isnull=True) | Q(effective_until__gte=F("effective_from")),
                name="assignment_end_not_before_start",
            ),
            models.CheckConstraint(
                condition=(
                    Q(equipment_released_at__isnull=True)
                    | Q(effective_until__isnull=False, equipment_released_at__gte=F("effective_until"))
                ),
                name="assignment_release_after_end",
            ),
            models.CheckConstraint(
                condition=~Q(replaces_assignment=F("id")),
                name="assignment_cannot_replace_self",
            ),
        ]

    def clean(self) -> None:
        """Validate interval/link rules; writers must also hold equipment and rental locks."""
        super().clean()
        if not self.rental_item_id or self.effective_from is None:
            return
        if self.effective_until is not None and self.effective_until < self.effective_from:
            raise ValidationError("An assignment cannot end before it starts.")
        if self.equipment_released_at is not None:
            if self.effective_until is None or self.equipment_released_at < self.effective_until:
                raise ValidationError("Physical release requires an ended assignment.")

        predecessor = self.replaces_assignment
        visited = {self.pk} if self.pk is not None else set()
        while predecessor is not None:
            if predecessor.pk in visited or predecessor.rental_item_id != self.rental_item_id:
                raise ValidationError("Replacement links must be acyclic and remain within one item.")
            visited.add(predecessor.pk)
            predecessor = predecessor.replaces_assignment

        if self.replaces_assignment_id:
            previous = self.replaces_assignment
            if previous.effective_until != self.effective_from:
                raise ValidationError("A successor must start when its predecessor ends.")
        elif self.equipment_id != self.rental_item.original_equipment_id:
            raise ValidationError("The initial assignment must use the original equipment.")

        # Empty future intervals represent reservations cancelled before they began.
        if self.effective_until == self.effective_from:
            return
        overlapping = type(self).all_objects.filter(rental_item_id=self.rental_item_id).exclude(pk=self.pk)
        overlapping = overlapping.exclude(effective_until=F("effective_from")).filter(
            Q(effective_until__isnull=True) | Q(effective_until__gt=self.effective_from)
        )
        if self.effective_until is not None:
            overlapping = overlapping.filter(effective_from__lt=self.effective_until)
        if overlapping.exists():
            raise ValidationError("Performer intervals cannot overlap within a rental item.")
