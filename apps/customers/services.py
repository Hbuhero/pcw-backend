"""Customer register commands."""

import re
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db import IntegrityError, transaction

from apps.core.context import acting_as
from apps.core.exceptions import DuplicateError, NotFoundError, PermissionDeniedError, ValidationError
from apps.core.hooks import resolve_permissions
from apps.core.validators import normalize_phone, validate_email_address, validate_person_name
from apps.customers.models import Customer
from apps.customers.permissions import MANAGE_CUSTOMERS

# Duplicate messages and codes, keyed by the database constraint that also enforces them.
_DUPLICATES = {
    "uniq_customer_phone": ("A customer with this phone number already exists.", 10001),
    "uniq_customer_tin": ("Another customer already has this TIN.", 10002),
    "uniq_customer_vrn": ("Another customer already has this VRN.", 10003),
}
_TIN_RE = re.compile(r"\d{3}-\d{3}-\d{3}")  # same rule as the frontend's tinNumberValidator
_VRN_RE = re.compile(r"\d{2}-\d{6}-[A-Z]")  # TRA format: 40-012345-A
_NAME_MAX_LENGTH = 200


def _authorize(actor: AbstractBaseUser) -> None:
    if MANAGE_CUSTOMERS not in resolve_permissions(actor):
        raise PermissionDeniedError("You cannot manage customers.")


def _unique_customer_phone(phone: str, exclude_pk: int | None = None) -> None:
    """``phone`` is already normalised. Deleted customers still hold their phone."""
    customers = Customer.all_objects.filter(phone=phone)
    if exclude_pk is not None:
        customers = customers.exclude(pk=exclude_pk)
    if customers.exists():
        raise DuplicateError(*_DUPLICATES["uniq_customer_phone"])


def _unique_customer_tin(tin: str, exclude_pk: int | None = None) -> None:
    """A blank TIN never collides; deleted customers still hold theirs."""
    if not tin:
        return
    customers = Customer.all_objects.filter(tin=tin)
    if exclude_pk is not None:
        customers = customers.exclude(pk=exclude_pk)
    if customers.exists():
        raise DuplicateError(*_DUPLICATES["uniq_customer_tin"])


def _unique_customer_vrn(vrn: str, exclude_pk: int | None = None) -> None:
    """A blank VRN never collides; deleted customers still hold theirs."""
    if not vrn:
        return
    customers = Customer.all_objects.filter(vrn=vrn)
    if exclude_pk is not None:
        customers = customers.exclude(pk=exclude_pk)
    if customers.exists():
        raise DuplicateError(*_DUPLICATES["uniq_customer_vrn"])


def _validate_vrn(value: str | None) -> str:
    """Return the trimmed VRN, or ``""`` when none is given; the value is checked, never reshaped.

    Rejects a missing hyphen (40012345A), a lower-case check letter (40-012345-a), short or
    long digit groups (4-012345-A, 40-0123456-A) and trailing characters (40-012345-AB).
    """
    value = (value or "").strip()
    if value and not _VRN_RE.fullmatch(value):
        raise ValidationError("Enter the VRN as 40-012345-A.")
    return value


def create_customer(
    *,
    actor: AbstractBaseUser,
    name: str,
    phone: str,
    representative_name: str,
    representative_phone: str,
    email: str | None = "",
    address: str | None = "",
    tin: str | None = "",
    vrn: str | None = "",
) -> Customer:
    """Create an active customer with a representative and optional tax and contact details."""
    _authorize(actor)

    name = (name or "").strip()
    if not name:
        raise ValidationError("Customer name is required.", code=9005)
    if len(name) > _NAME_MAX_LENGTH:
        raise ValidationError(f"Customer name cannot exceed {_NAME_MAX_LENGTH} characters.")
    phone = normalize_phone(phone)
    email = validate_email_address(email) if email else ""
    tin = (tin or "").strip()
    if tin and not _TIN_RE.fullmatch(tin):
        raise ValidationError("Enter the TIN as 123-456-789.")
    vrn = _validate_vrn(vrn)

    customer = Customer(
        name=name,
        phone=phone,
        email=email,
        address=(address or "").strip(),
        tin=tin,
        vrn=vrn,
        representative_name=validate_person_name(representative_name, label="Representative name"),
        representative_phone=normalize_phone(representative_phone),
        created_by=actor,
    )

    _unique_customer_phone(customer.phone)
    _unique_customer_tin(customer.tin)
    _unique_customer_vrn(customer.vrn)
    try:
        with transaction.atomic():
            customer.save()
    except IntegrityError as exc:  # lost a race to the same phone, TIN or VRN
        for constraint, duplicate in _DUPLICATES.items():
            if constraint in str(exc):
                raise DuplicateError(*duplicate) from exc
        raise
    return customer


def update_customer(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    name: str,
    phone: str,
    representative_name: str,
    representative_phone: str,
    email: str | None = None,
    address: str | None = None,
    active: bool | None = None,
    tin: str | None = None,
    vrn: str | None = None,
) -> Customer:
    """Update a customer; optional details left as ``None`` are kept, empty text clears them."""
    _authorize(actor)

    with transaction.atomic():
        customer = Customer.objects.select_for_update().filter(uid=uid).first()
        if customer is None:
            raise NotFoundError("Customer not found", code=10000)

        name = (name or "").strip()
        if not name:
            raise ValidationError("Customer name is required.", code=9005)
        if len(name) > _NAME_MAX_LENGTH:
            raise ValidationError(f"Customer name cannot exceed {_NAME_MAX_LENGTH} characters.")
        customer.name = name

        customer.phone = normalize_phone(phone)
        _unique_customer_phone(customer.phone, exclude_pk=customer.pk)

        customer.representative_name = validate_person_name(representative_name, label="Representative name")
        customer.representative_phone = normalize_phone(representative_phone)

        if email is not None:
            customer.email = validate_email_address(email) if email else ""
        if address is not None:
            customer.address = address.strip()

        if tin is not None:
            tin = tin.strip()
            if tin and not _TIN_RE.fullmatch(tin):
                raise ValidationError("Enter the TIN as 123-456-789.")
            _unique_customer_tin(tin, exclude_pk=customer.pk)
            customer.tin = tin

        if vrn is not None:
            customer.vrn = _validate_vrn(vrn)
            _unique_customer_vrn(customer.vrn, exclude_pk=customer.pk)

        customer.updated_by = actor
        try:
            with transaction.atomic():
                if active is None:
                    customer.save()
                else:
                    with acting_as(actor):
                        if active:
                            customer.activate()
                        else:
                            customer.deactivate()
        except IntegrityError as exc:  # lost a race to the same phone, TIN or VRN
            for constraint, duplicate in _DUPLICATES.items():
                if constraint in str(exc):
                    raise DuplicateError(*duplicate) from exc
            raise
    return customer


def delete_customer(*, actor: AbstractBaseUser, uid: UUID) -> Customer:
    """Soft delete a customers while retaining historical references."""
    _authorize(actor)

    with transaction.atomic():
        customer = Customer.objects.select_for_update().filter(uid=uid).first()
        if customer is None:
            raise NotFoundError("Customer not found", code=10000)
        with acting_as(actor):
            customer.delete()

    return customer
