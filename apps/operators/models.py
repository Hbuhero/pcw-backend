from django.db import models
from django.db.models import Q

from apps.core.models import BaseModel

LICENCE_MAX_LENGTH = 60


class Operator(BaseModel):
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True)
    date_of_birth = models.DateField(null=True, blank=True)
    # NULL, not "", for operators registered before licences were recorded: NULLs never collide.
    licence_number = models.CharField(max_length=LICENCE_MAX_LENGTH, null=True, blank=True)
    next_of_kin_name = models.CharField(max_length=200, blank=True)
    next_of_kin_phone = models.CharField(max_length=40, blank=True)

    class Meta:
        db_table = "operators_operator"
        ordering = ["name", "uid"]
        indexes = [models.Index(fields=["name"], name="operator_name_idx")]
        constraints = [
            # A deleted operator frees the licence; a deactivated one still holds it.
            models.UniqueConstraint(
                fields=["licence_number"], condition=Q(deleted=False), name="uniq_operator_licence_number"
            ),
        ]

    def __str__(self):
        return self.name


class OperatorEquipment(BaseModel):
    """One machine an operator is qualified to run.

    A row per link (not a ManyToManyField) so each grant is audited, stamped with
    who made it, and soft-deleted on removal; re-adding a machine creates a new row.
    """

    operator = models.ForeignKey(Operator, on_delete=models.PROTECT, related_name="equipment_links")
    equipment = models.ForeignKey(
        "equipments.Equipment", on_delete=models.PROTECT, related_name="operator_links"
    )

    class Meta:
        db_table = "operators_operator_equipment"
        ordering = ["operator", "equipment"]
        constraints = [
            models.UniqueConstraint(
                fields=["operator", "equipment"], condition=Q(deleted=False), name="uniq_operator_equipment"
            ),
        ]

    def __str__(self):
        return f"{self.operator} → {self.equipment}"
