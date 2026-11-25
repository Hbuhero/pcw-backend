from django.core.exceptions import ValidationError
from django.core.validators import MaxValueValidator, MinValueValidator, RegexValidator
from django.db import models
from django.db.models.functions import Lower

from apps.core.models import BaseModel


class Currency(BaseModel):
    code = models.CharField(
        max_length=3,
        unique=True,
        validators=[RegexValidator(r"^[A-Z]{3}$", "Use a three-letter uppercase currency code.")],
    )
    name = models.CharField(max_length=100)
    symbol = models.CharField(max_length=8, blank=True)
    decimal_places = models.PositiveSmallIntegerField(
        default=2,
        validators=[MinValueValidator(0), MaxValueValidator(2)],
    )

    class Meta:
        db_table = "business_settings_currency"
        ordering = ["code", "uid"]
        constraints = [
            models.UniqueConstraint(Lower("code"), name="uniq_business_settings_currency_code"),
        ]

    def __str__(self):
        return f"{self.code} — {self.name}"

    def clean(self):
        if not (self.name or "").strip():
            raise ValidationError({"name": "Currency name must be nonblank."})
