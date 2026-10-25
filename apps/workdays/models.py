"""Planned obligations and the actual contributions that fulfil them."""

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Mod
from django.db.models.lookups import Exact

from apps.core.models import BaseModel


class PlannedWorkDay(BaseModel):
    rental_item = models.ForeignKey(
        "rentals.RentalItem", on_delete=models.PROTECT, related_name="planned_days"
    )
    planned_date = models.DateField(db_index=True)
    category = models.ForeignKey("business_settings.WorkCategory", on_delete=models.PROTECT)
    expected_extension_minutes = models.PositiveIntegerField(default=0)
    completed_at = models.DateTimeField(null=True, blank=True)
    correction_reason = models.TextField(blank=True)
    completed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, blank=True
    )

    class Meta:
        ordering = ["-planned_date", "uid"]
        constraints = [
            models.CheckConstraint(
                condition=Exact(Mod(F("expected_extension_minutes"), 15), 0),
                name="plan_extension_quarter_hours",
            ),
            models.UniqueConstraint(fields=["rental_item", "planned_date"], name="workday_item_date_unique"),
            models.CheckConstraint(
                condition=Q(completed_at__isnull=True, completed_by__isnull=True)
                | Q(completed_at__isnull=False, completed_by__isnull=False),
                name="workday_completion_paired",
            ),
        ]


class WorkEntry(BaseModel):
    planned_work_day = models.ForeignKey(PlannedWorkDay, on_delete=models.PROTECT, related_name="entries")
    assignment = models.ForeignKey(
        "rentals.EquipmentAssignment", on_delete=models.PROTECT, related_name="work_entries"
    )
    operator = models.ForeignKey("operators.Operator", on_delete=models.PROTECT, related_name="work_entries")
    work_date = models.DateField(db_index=True)
    mode = models.CharField(
        max_length=9, choices=[(value, value) for value in ("NORMAL", "BREAKDOWN", "RESUME")]
    )
    actual_base_minutes = models.PositiveIntegerField()
    actual_extension_minutes = models.PositiveIntegerField(default=0)
    resumes_breakdown = models.ForeignKey(
        "breakdowns.BreakdownIncident",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="resumed_entries",
    )
    notes = models.TextField(blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.TextField(blank=True)
    correction_reason = models.TextField(blank=True)
    attribution_reviewed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ["-work_date", "-created_at", "uid"]
        indexes = [models.Index(fields=["planned_work_day", "work_date"], name="entry_plan_date_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Exact(Mod(F("actual_base_minutes"), 15), 0)
                & Exact(Mod(F("actual_extension_minutes"), 15), 0),
                name="entry_quarter_hours",
            ),
            models.CheckConstraint(
                condition=Q(mode__in=["NORMAL", "BREAKDOWN", "RESUME"]), name="entry_mode_valid"
            ),
            models.CheckConstraint(
                condition=Q(actual_base_minutes__lte=1440 - F("actual_extension_minutes")),
                name="entry_total_within_day",
            ),
            models.CheckConstraint(
                condition=Q(mode="BREAKDOWN")
                | Q(actual_base_minutes__gt=0)
                | Q(actual_extension_minutes__gt=0),
                name="entry_positive_normal_resume",
            ),
            models.CheckConstraint(
                condition=Q(mode="RESUME", resumes_breakdown__isnull=False)
                | Q(mode__in=["NORMAL", "BREAKDOWN"], resumes_breakdown__isnull=True),
                name="entry_resume_link_valid",
            ),
            models.CheckConstraint(
                condition=Q(voided_at__isnull=True, void_reason="")
                | (Q(voided_at__isnull=False) & ~Q(void_reason="")),
                name="entry_void_reason_valid",
            ),
        ]
