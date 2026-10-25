"""Calendar maintenance tasks and their owned downtime periods."""

from django.conf import settings
from django.db import models
from django.db.models import F, Q

from apps.core.models import BaseModel


class MaintenanceTask(BaseModel):
    reference = models.CharField(max_length=48, unique=True, editable=False)
    equipment = models.ForeignKey(
        "equipments.Equipment", on_delete=models.PROTECT, related_name="maintenance_tasks"
    )
    task_type = models.CharField(
        max_length=10, choices=[(value, value) for value in ("INSPECTION", "SERVICE", "REPAIR", "OTHER")]
    )
    title = models.CharField(max_length=200)
    due_date = models.DateField(db_index=True)
    assignee_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="maintenance_tasks",
    )
    notes = models.TextField(blank=True)
    breakdown = models.ForeignKey(
        "breakdowns.BreakdownIncident",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="maintenance_tasks",
    )
    status = models.CharField(
        max_length=11,
        choices=[(value, value) for value in ("SCHEDULED", "IN_PROGRESS", "COMPLETED", "CANCELLED")],
        default="SCHEDULED",
    )
    started_at = models.DateTimeField(null=True, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    cancelled_at = models.DateTimeField(null=True, blank=True)
    cancellation_reason = models.TextField(blank=True)
    performed_work = models.TextField(blank=True)
    cost_amount = models.DecimalField(max_digits=18, decimal_places=2, null=True, blank=True)
    currency = models.ForeignKey("business_settings.Currency", to_field="code", on_delete=models.PROTECT)
    unavailability = models.OneToOneField(
        "equipments.EquipmentUnavailability",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="maintenance_task",
    )

    class Meta:
        ordering = ["due_date", "uid"]
        indexes = [models.Index(fields=["status", "due_date"], name="maintenance_status_due_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status="SCHEDULED",
                    started_at__isnull=True,
                    completed_at__isnull=True,
                    cancelled_at__isnull=True,
                    unavailability__isnull=True,
                )
                | Q(
                    status="IN_PROGRESS",
                    started_at__isnull=False,
                    completed_at__isnull=True,
                    cancelled_at__isnull=True,
                    unavailability__isnull=False,
                )
                | Q(
                    status="COMPLETED",
                    started_at__isnull=False,
                    completed_at__isnull=False,
                    cancelled_at__isnull=True,
                    unavailability__isnull=False,
                )
                | Q(status="CANCELLED", completed_at__isnull=True, cancelled_at__isnull=False),
                name="maintenance_lifecycle_valid",
            ),
            models.CheckConstraint(
                condition=Q(cost_amount__isnull=True) | Q(cost_amount__gte=0),
                name="maintenance_cost_nonnegative",
            ),
            models.CheckConstraint(
                condition=Q(completed_at__isnull=True)
                | Q(started_at__isnull=False, completed_at__gt=F("started_at")),
                name="maintenance_completion_after_start",
            ),
            models.CheckConstraint(
                condition=Q(cancelled_at__isnull=True)
                | Q(started_at__isnull=True)
                | Q(cancelled_at__gt=F("started_at")),
                name="maintenance_cancellation_after_start",
            ),
        ]

    def save(self, *args, **kwargs):
        if not self.reference:
            self.reference = f"MT-{self.uid.hex.upper()}"
        super().save(*args, **kwargs)
