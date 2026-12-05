"""Customer identity and contact details."""

from django.db import models

from apps.core.models import BaseModel


class Customer(BaseModel):
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=False, default="")
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)
    tin = models.CharField(
        max_length=11, blank=True, default="", help_text="Taxpayer identification number, e.g. 123-456-789."
    )
    vrn = models.CharField(
        max_length=11, blank=True, default="", help_text="TRA VAT registration number, e.g. 40-012345-A."
    )
    # Blank only for customers registered before representatives were recorded; the API requires both.
    representative_name = models.CharField(max_length=200, blank=True, default="")
    representative_phone = models.CharField(max_length=40, blank=True, default="")

    class Meta:
        db_table = "customers_customer"
        ordering = ["name", "uid"]
        indexes = [models.Index(fields=["name"], name="customers_name_idx")]
        constraints = [
            models.UniqueConstraint("phone", name="uniq_customer_phone"),
            models.UniqueConstraint("tin", condition=~models.Q(tin=""), name="uniq_customer_tin"),
            models.UniqueConstraint("vrn", condition=~models.Q(vrn=""), name="uniq_customer_vrn"),
        ]

    def __str__(self) -> str:
        return self.name
