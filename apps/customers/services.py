"""Customer register commands."""

from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from apps.core.context import acting_as
from apps.core.exceptions import DuplicateError, NotFoundError, PermissionDeniedError
from apps.core.hooks import resolve_permissions
from apps.core.validators import normalize_phone, validate_email_address, validate_person_name
from apps.customers.models import Customer
from apps.customers.permissions import MANAGE_CUSTOMERS


def _authorize(actor: AbstractBaseUser) -> None:
    if MANAGE_CUSTOMERS not in resolve_permissions(actor):
        raise PermissionDeniedError("You cannot manage customers.")


def _get_customer(uid: UUID) -> Customer:
    customer = Customer.objects.select_for_update().filter(uid=uid).first()
    if customer is None:
        raise NotFoundError("Customer not found", code=10000)
    return customer


def _unique_customer_phone(phone: str, exclude_pk: int | None = None):
    phone = normalize_phone(phone)
    customers = Customer.objects.filter(phone=phone)
    if exclude_pk is not None:
        customers.exclude(pk=exclude_pk)
    if customers.exists():
        raise DuplicateError("Customer phone exists")


def create_customer(
    *,
    actor: AbstractBaseUser,
    name: str,
    phone: str,
    email: str | None = "",
    address: str | None = "",
) -> Customer:
    """Create an active customers with optional contact details."""
    _authorize(actor)

    name = validate_person_name(name, label="Customer name")
    email = validate_email_address(email) if email is not None else ""
    _unique_customer_phone(phone)

    customer = Customer(
        name=name,
        phone=normalize_phone(phone),
        email=email,
        address=(address or "").strip(),
        created_by=actor,
    )
    customer.save()
    return customer


def update_customer(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    name: str,
    phone: str,
    email: str | None = None,
    address: str | None = None,
    active: bool | None = None,
) -> Customer:
    """Update supplied fields; use empty text to clear optional contact details."""
    _authorize(actor)

    with transaction.atomic():
        customer = _get_customer(uid)

        customer.name = validate_person_name(name, label="Customer name")
        _unique_customer_phone(phone)

        if email is not None:
            customer.email = validate_email_address(email)

        customer.address = address

        customer.updated_by = actor
        if active is not None:
            with acting_as(actor):
                if active:
                    customer.activate()
                else:
                    customer.deactivate()
        else:
            customer.save()
    return customer


def delete_customer(*, actor: AbstractBaseUser, uid: UUID) -> Customer:
    """Soft delete a customers while retaining historical references."""
    _authorize(actor)

    with transaction.atomic():
        customer = _get_customer(uid)
        with acting_as(actor):
            customer.delete()

    return customer
