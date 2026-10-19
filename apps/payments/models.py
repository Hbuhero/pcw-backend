from django.core.validators import RegexValidator
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import BaseModel
from apps.payments.enums import CashAccountTypeChoices


class CashAccount(BaseModel):
    name = models.CharField(max_length=160)
    account_type = models.CharField(max_length=20, choices=CashAccountTypeChoices.choices())
    currency = models.CharField(
        max_length=3,
        validators=[RegexValidator(r"^[A-Z]{3}$", "Use a three-letter uppercase currency code.")],
    )
    is_active = models.BooleanField(default=True, db_index=True)

    class Meta:
        db_table = "payments_cash_account"
        ordering = ["name", "uid"]
        constraints = [
            models.UniqueConstraint(
                Lower("name"),
                "currency",
                condition=models.Q(deleted=False),
                name="uniq_cash_account_name_currency",
            )
        ]

    def __str__(self):
        return f"{self.name} ({self.currency})"
