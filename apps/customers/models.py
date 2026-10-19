"""Customer identity and contact details."""

from django.db import models

from apps.core.models import BaseModel


class Customer(BaseModel):
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=False, default="")
    email = models.EmailField(blank=True)
    address = models.TextField(blank=True)

    class Meta:
        db_table = "customers_customer"
        ordering = ["name", "uid"]
        indexes = [models.Index(fields=["name"])]
        constraints = [models.UniqueConstraint("phone", name="uniq_customer_phone")]

    def __str__(self) -> str:
        return self.name
