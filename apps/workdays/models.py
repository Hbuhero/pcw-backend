"""One reported day per rental item, and the contributions that make up its hours."""

from django.db import models
from django.db.models import F, Q
from django.db.models.functions import Mod
from django.db.models.lookups import Exact

from apps.core.models import BaseModel
from apps.workdays.rules import SHIFT_MINUTES


def _quarter_hours(*fields: str) -> Q:
    condition = Q()
    for field in fields:
        condition &= Exact(Mod(F(field), 15), 0)
    return condition


class WorkEntryKindChoices(models.TextChoices):
    NORMAL = "NORMAL"
    RESUME = "RESUME"


class WorkDay(BaseModel):
    """The billing unit: a day's expected hours, fulfilled by one or more entries."""

    rental_item = models.ForeignKey("rentals.RentalItem", on_delete=models.PROTECT, related_name="work_days")
    work_date = models.DateField(db_index=True)
    expected_day_minutes = models.PositiveIntegerField(default=SHIFT_MINUTES)
    expected_night_minutes = models.PositiveIntegerField(default=0)
    expected_extension_minutes = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)

    class Meta:
        db_table = "workdays_workday"
        ordering = ["-work_date", "uid"]
        constraints = [
            models.UniqueConstraint(fields=["rental_item", "work_date"], name="workday_item_date_unique"),
            models.CheckConstraint(
                condition=_quarter_hours(
                    "expected_day_minutes", "expected_night_minutes", "expected_extension_minutes"
                ),
                name="workday_expected_quarter_hours",
            ),
            models.CheckConstraint(
                condition=Q(
                    expected_day_minutes__lte=SHIFT_MINUTES, expected_night_minutes__lte=SHIFT_MINUTES
                ),
                name="workday_expected_shifts_within_cap",
            ),
        ]


class WorkEntry(BaseModel):
    """Hours one machine and operator worked; a resume entry finishes an interrupted day later."""

    work_day = models.ForeignKey(WorkDay, on_delete=models.PROTECT, related_name="entries")
    kind = models.CharField(
        max_length=6, choices=WorkEntryKindChoices.choices, default=WorkEntryKindChoices.NORMAL
    )
    work_date = models.DateField(db_index=True)
    equipment = models.ForeignKey(
        "equipments.Equipment", on_delete=models.PROTECT, related_name="work_entries"
    )
    operator = models.ForeignKey("operators.Operator", on_delete=models.PROTECT, related_name="work_entries")
    day_minutes = models.PositiveIntegerField(default=0)
    night_minutes = models.PositiveIntegerField(default=0)
    extension_minutes = models.PositiveIntegerField(default=0)
    notes = models.TextField(blank=True)
    correction_reason = models.TextField(blank=True)
    voided_at = models.DateTimeField(null=True, blank=True)
    void_reason = models.TextField(blank=True)

    class Meta:
        db_table = "workdays_workentry"
        ordering = ["-work_date", "-created_at", "uid"]
        indexes = [models.Index(fields=["equipment", "work_date"], name="entry_equipment_date_idx")]
        constraints = [
            models.CheckConstraint(
                condition=Q(kind__in=WorkEntryKindChoices.values), name="entry_kind_valid"
            ),
            models.CheckConstraint(
                condition=_quarter_hours("day_minutes", "night_minutes", "extension_minutes"),
                name="entry_quarter_hours",
            ),
            models.CheckConstraint(
                condition=Q(day_minutes__lte=SHIFT_MINUTES, night_minutes__lte=SHIFT_MINUTES)
                & Q(extension_minutes__lte=1440 - F("day_minutes") - F("night_minutes")),
                name="entry_within_day",
            ),
            models.CheckConstraint(
                condition=Q(day_minutes__gt=0) | Q(night_minutes__gt=0) | Q(extension_minutes__gt=0),
                name="entry_positive",
            ),
            models.CheckConstraint(
                condition=Q(voided_at__isnull=True, void_reason="")
                | (Q(voided_at__isnull=False) & ~Q(void_reason="")),
                name="entry_void_reason_valid",
            ),
        ]
