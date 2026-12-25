"""An equipment failure, its downtime and its repair."""

from django.db import models
from django.db.models import F, Q

from apps.core.models import BaseModel


class Breakdown(BaseModel):
    reference = models.CharField(max_length=48, unique=True, editable=False)
    title = models.CharField(
        max_length=160, help_text="A short name people recognise, e.g. 'EX-01 hydraulic leak'."
    )
    equipment = models.ForeignKey("equipments.Equipment", on_delete=models.PROTECT, related_name="breakdowns")
    # Written by the retired work log only; it still tells older breakdowns their rental.
    # The availability redesign replaces it with the rental line.
    work_day = models.ForeignKey(
        "workdays.WorkDay", on_delete=models.PROTECT, null=True, blank=True, related_name="breakdowns"
    )
    occurred_at = models.DateTimeField(db_index=True)
    resolved_at = models.DateTimeField(null=True, blank=True)
    description = models.TextField()
    repair_notes = models.TextField(blank=True)
    repair_cost = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    currency = models.ForeignKey(
        "business_settings.Currency", to_field="code", on_delete=models.PROTECT, null=True, blank=True
    )
    unavailability = models.OneToOneField(
        "equipments.EquipmentUnavailability", on_delete=models.PROTECT, related_name="breakdown"
    )
    replacement_period = models.OneToOneField(
        "rentals.HirePeriod",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="replaced_breakdown",
        help_text="The hire of the machine that took over this machine's rental item.",
    )

    class Meta:
        db_table = "breakdowns_breakdown"
        ordering = ["-occurred_at", "uid"]
        constraints = [
            models.CheckConstraint(
                condition=Q(resolved_at__isnull=True) | Q(resolved_at__gt=F("occurred_at")),
                name="breakdown_resolved_after_occurrence",
            ),
            models.CheckConstraint(
                condition=Q(repair_cost__isnull=True) | Q(repair_cost__gte=0, currency__isnull=False),
                name="breakdown_cost_has_currency",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"BRK-{self.uid.hex.upper()}"
        super().save(*args, **kwargs)

    def __str__(self) -> str:
        return self.title or self.reference
