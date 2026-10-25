"""Failures, immutable repair updates and independent readiness milestones."""

from django.db import models
from django.db.models import F, Q

from apps.core.models import BaseModel

REPAIR_STATES = [(value, value) for value in ("OPEN", "UNDER_REPAIR", "REPAIRED")]


class BreakdownIncident(BaseModel):
    reference = models.CharField(max_length=48, unique=True, editable=False)
    equipment = models.ForeignKey(
        "equipments.Equipment", on_delete=models.PROTECT, related_name="breakdown_incidents"
    )
    source_work_entry = models.OneToOneField(
        "workdays.WorkEntry", on_delete=models.PROTECT, related_name="incident"
    )
    occurred_at = models.DateTimeField(db_index=True)
    description = models.TextField()
    expected_category = models.ForeignKey("business_settings.WorkCategory", on_delete=models.PROTECT)
    expected_extension_minutes_snapshot = models.PositiveIntegerField(default=0)
    repair_status = models.CharField(max_length=12, choices=REPAIR_STATES, default="OPEN")
    repair_completed_at = models.DateTimeField(null=True, blank=True)
    ready_for_work_at = models.DateTimeField(null=True, blank=True)
    unavailability = models.ForeignKey(
        "equipments.EquipmentUnavailability", on_delete=models.PROTECT, related_name="breakdown_incidents"
    )
    correction_reason = models.TextField(blank=True)

    class Meta:
        ordering = ["-occurred_at", "uid"]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    repair_status__in=["OPEN", "UNDER_REPAIR"],
                    repair_completed_at__isnull=True,
                    ready_for_work_at__isnull=True,
                )
                | Q(repair_status="REPAIRED", repair_completed_at__isnull=False),
                name="incident_repair_state_valid",
            ),
            models.CheckConstraint(
                condition=Q(repair_completed_at__isnull=True) | Q(repair_completed_at__gte=F("occurred_at")),
                name="incident_repair_chronology",
            ),
            models.CheckConstraint(
                condition=Q(ready_for_work_at__isnull=True)
                | Q(repair_completed_at__isnull=False, ready_for_work_at__gte=F("repair_completed_at")),
                name="incident_ready_chronology",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"BRK-{self.uid.hex.upper()}"
        super().save(*args, **kwargs)


class RepairUpdate(BaseModel):
    breakdown = models.ForeignKey(BreakdownIncident, on_delete=models.PROTECT, related_name="repair_updates")
    performed_at = models.DateTimeField()
    resulting_status = models.CharField(max_length=12, choices=REPAIR_STATES)
    description = models.TextField()
    cost_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    currency = models.ForeignKey("business_settings.Currency", to_field="code", on_delete=models.PROTECT)
    unavailability = models.ForeignKey(
        "equipments.EquipmentUnavailability",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="repair_updates",
    )

    class Meta:
        ordering = ["-performed_at", "uid"]
        constraints = [
            models.CheckConstraint(
                condition=Q(cost_amount__isnull=True) | Q(cost_amount__gte=0), name="repair_cost_nonnegative"
            )
        ]
