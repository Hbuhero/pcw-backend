from django.db import models

from apps.core.models import BaseModel


class Operator(BaseModel):
    name = models.CharField(max_length=200)
    phone = models.CharField(max_length=40, blank=True)

    class Meta:
        db_table = "operators_operator"
        ordering = ["name", "uid"]
        indexes = [models.Index(fields=["name"])]

    def __str__(self):
        return self.name
