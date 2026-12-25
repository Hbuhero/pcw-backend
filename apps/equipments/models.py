from django.core.validators import MinValueValidator, RegexValidator
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Lower
from django.utils import timezone

from apps.core.models import BaseModel
from apps.equipments.enums import EquipmentAvailabilityStatusChoices


class Equipment(BaseModel):
    code = models.CharField(max_length=60)
    name = models.CharField(max_length=200)
    model = models.CharField(max_length=120, blank=True, default="")
    description = models.TextField(blank=True)

    availability_status = models.CharField(
        max_length=12,
        choices=EquipmentAvailabilityStatusChoices.choices(),
        default=EquipmentAvailabilityStatusChoices.AVAILABLE.value,
        db_index=True,
        help_text="Current operational downtime status, maintained from unavailability periods.",
    )

    # Store the current catalogue price; rental items retain their agreed prices.
    daily_rate = models.DecimalField(
        max_digits=18, decimal_places=2, null=True, blank=True, validators=[MinValueValidator(0)]
    )
    currency = models.CharField(
        max_length=3,
        null=True,
        blank=True,
        validators=[RegexValidator(r"^[A-Z]{3}$", "Use a three-letter uppercase currency code.")],
    )

    class Meta:
        db_table = "equipment_equipment"
        ordering = ["code", "uid"]
        indexes = [models.Index(fields=["active", "code"], name="equipment_active_code_idx")]
        constraints = [
            models.UniqueConstraint(Lower("code"), name="unique_equipment_code"),
            models.CheckConstraint(
                condition=Q(availability_status__in=EquipmentAvailabilityStatusChoices.values()),
                name="equipment_availability_status_valid",
            ),
        ]

    def __str__(self):
        return f"{self.code} — {self.name}"


class EquipmentUnavailability(BaseModel):
    equipment = models.ForeignKey(Equipment, on_delete=models.PROTECT, related_name="unavailability_periods")
    started_at = models.DateTimeField(db_index=True)
    ended_at = models.DateTimeField(null=True, blank=True, db_index=True)
    reason = models.CharField(max_length=240)
    notes = models.TextField(blank=True)
    end_reason = models.TextField(blank=True)

    class Meta:
        db_table = "equipment_unavailability"
        ordering = ["-started_at"]
        indexes = [
            models.Index(fields=["equipment", "started_at", "ended_at"], name="equipment_block_period_idx")
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(ended_at__isnull=True) | Q(ended_at__gt=F("started_at")),
                name="equipment_unavailability_end_after_start",
            )
        ]

    def __str__(self):
        return f"{self.equipment.code}: {self.reason}"

    @property
    def is_current(self) -> bool:
        now = timezone.now()
        return self.started_at <= now and (self.ended_at is None or self.ended_at > now)
