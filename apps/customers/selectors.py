"""Read-side customer register selectors."""

from uuid import UUID

from django.db.models import Q, QuerySet

from apps.core.exceptions import NotFoundError
from apps.customers.models import Customer


def get_customer(uid: UUID) -> Customer:
    """Return a customer, including an inactive historical record."""
    customer = Customer.objects.select_related("created_by", "updated_by").filter(uid=uid).first()
    if customer is None:
        raise NotFoundError("Customer not found", code=10000)
    return customer


def customers_queryset(
    filters: Q | None = None,
    *,
    include_inactive: bool = False,
) -> QuerySet[Customer]:
    customers = Customer.objects.select_related("created_by", "updated_by")
    if not include_inactive:
        customers = customers.filter(active=True)
    return customers.filter(filters) if filters is not None else customers
