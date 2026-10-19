"""Operator contact and active state commands."""

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from apps.core.context import acting_as
from apps.core.exceptions import NotFoundError, PermissionDeniedError
from apps.core.hooks import resolve_permissions
from apps.core.validators import normalize_phone, validate_person_name
from apps.operators.models import Operator
from apps.operators.permissions import MANAGE_OPERATORS


def _authorize(actor: AbstractBaseUser) -> None:
    if MANAGE_OPERATORS not in resolve_permissions(actor):
        raise PermissionDeniedError("You cannot manage operators.")


def create_operator(*, actor, name: str, phone: str) -> Operator:
    """Create an active operator contact."""
    _authorize(actor)

    row = Operator(
        name=validate_person_name(name, label="Operator name"),
        phone=normalize_phone(phone),
        created_by=actor,
    )
    row.save()
    return row


def update_operator(*, actor, uid: str, name: str, phone: str, active: bool | None = None) -> Operator:
    """Update supplied contact fields and optionally change active state."""
    _authorize(actor)

    with transaction.atomic():
        row = Operator.objects.select_for_update().filter(uid=uid).first()
        if row is None:
            raise NotFoundError("Operator not found", code=10200)

        if name is not None:
            row.name = validate_person_name(name, label="Operator name")
        if phone is not None:
            row.phone = normalize_phone(phone)

        row.updated_by = actor
        if active is not None:
            with acting_as(actor):
                if active:
                    row.activate()
                else:
                    row.deactivate()
        else:
            row.save()

    return row


def delete_operator(actor, uid: str):
    _authorize(actor)

    operator = Operator.objects.filter(uid=uid).first()
    if not operator.exists():
        raise NotFoundError("Operator not found", code=10200)

    with transaction.atomic, acting_as(actor):
        operator.delete()

    return operator
