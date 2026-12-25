"""Operator register commands: contact, identity, next of kin, qualified equipment and active state."""

from collections.abc import Callable, Iterable
from datetime import date
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.context import acting_as
from apps.core.exceptions import DuplicateError, NotFoundError, PermissionDeniedError, ValidationError
from apps.core.hooks import resolve_permissions
from apps.core.utils import Utils
from apps.core.validators import normalize_phone, validate_person_name
from apps.equipments.models import Equipment
from apps.operators.models import LICENCE_MAX_LENGTH, Operator, OperatorEquipment
from apps.operators.permissions import MANAGE_OPERATORS


def _authorize(actor: AbstractBaseUser) -> None:
    if MANAGE_OPERATORS not in resolve_permissions(actor):
        raise PermissionDeniedError("You cannot manage operators.")


def _licence(raw: str | None) -> str:
    """Trimmed licence number; required and bounded by the column, otherwise free-form."""
    value = Utils.trim(raw) or ""
    if not value:
        raise ValidationError("Licence number is required.", code=9005)
    if len(value) > LICENCE_MAX_LENGTH:
        raise ValidationError(f"Licence number must be at most {LICENCE_MAX_LENGTH} characters.")
    return value


def _ensure_licence_free(value: str, *, exclude_pk: int | None = None) -> None:
    """Licences are unique among operators that are not deleted (deactivated ones still hold theirs)."""
    taken = Operator.objects.filter(licence_number=value)
    if exclude_pk is not None:
        taken = taken.exclude(pk=exclude_pk)
    if taken.exists():
        raise DuplicateError("An operator with this licence number already exists.", code=10201)


def _next_of_kin_name(raw: str | None) -> str:
    return validate_person_name(raw, label="Next of kin name") if raw and raw.strip() else ""


def _next_of_kin_phone(raw: str | None) -> str:
    return normalize_phone(raw) if raw and raw.strip() else ""


def _ensure_distinct_phones(row: Operator) -> None:
    if row.phone and row.next_of_kin_phone and row.phone == row.next_of_kin_phone:
        raise ValidationError("Next of kin phone must differ from the operator's phone.", code=10202)


def _write(save: Callable[[], None]) -> None:
    """Run a save, turning a lost race on the licence constraint into the friendly duplicate error."""
    try:
        with transaction.atomic():
            save()
    except IntegrityError as exc:
        if "uniq_operator_licence_number" in str(exc):
            raise DuplicateError("An operator with this licence number already exists.", code=10201) from exc
        raise


def _set_equipment(
    *, actor: AbstractBaseUser, operator: Operator, equipment_uids: Iterable[UUID] | None
) -> None:
    """Make the operator's qualified equipment exactly ``equipment_uids``; ``None`` leaves it unchanged.

    New links need existing, active equipment. A link to equipment deactivated since it was
    granted may stay, so editing an operator never fails because a machine was retired.
    """
    if equipment_uids is None:
        return
    wanted_uids = set(equipment_uids)
    equipment = {row.uid: row for row in Equipment.objects.filter(uid__in=wanted_uids)}
    if len(equipment) != len(wanted_uids):
        raise ValidationError("Select existing, active equipment.", code=10203)

    current = {link.equipment_id: link for link in OperatorEquipment.objects.filter(operator=operator)}
    wanted = {row.pk: row for row in equipment.values()}

    if any(not wanted[pk].active for pk in wanted.keys() - current.keys()):
        raise ValidationError("Select existing, active equipment.", code=10203)

    with acting_as(actor):
        for pk in wanted.keys() - current.keys():
            OperatorEquipment(operator=operator, equipment=wanted[pk]).save()  # acting_as stamps created_by
        for pk in current.keys() - wanted.keys():
            current[pk].delete()


def create_operator(
    *,
    actor: AbstractBaseUser,
    name: str,
    phone: str | None = "",
    date_of_birth: date | None = None,
    licence_number: str | None = None,
    next_of_kin_name: str | None = None,
    next_of_kin_phone: str | None = None,
    equipment_uids: Iterable[UUID] | None = (),
) -> Operator:
    """Register an active operator with identity, next of kin and the equipment they can operate."""
    _authorize(actor)

    if date_of_birth is None:
        raise ValidationError("Date of birth is required.", code=9005)
    if date_of_birth > timezone.localdate():
        raise ValidationError("Date of birth cannot be in the future.")
    licence = _licence(licence_number)

    row = Operator(
        name=validate_person_name(name, label="Operator name"),
        phone=normalize_phone(phone) if phone else "",
        date_of_birth=date_of_birth,
        licence_number=licence,
        next_of_kin_name=_next_of_kin_name(next_of_kin_name),
        next_of_kin_phone=_next_of_kin_phone(next_of_kin_phone),
        created_by=actor,
    )
    _ensure_distinct_phones(row)

    with transaction.atomic():
        _ensure_licence_free(licence)
        _write(row.save)
        _set_equipment(actor=actor, operator=row, equipment_uids=equipment_uids)
    return row


def update_operator(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    name: str,
    phone: str | None = None,
    active: bool | None = None,
    date_of_birth: date | None = None,
    licence_number: str | None = None,
    next_of_kin_name: str | None = None,
    next_of_kin_phone: str | None = None,
    equipment_uids: Iterable[UUID] | None = None,
) -> Operator:
    """Update supplied fields; ``None`` keeps a value. An empty next of kin clears it; a licence cannot be cleared."""
    _authorize(actor)

    with transaction.atomic():
        row = Operator.objects.select_for_update().filter(uid=uid).first()
        if row is None:
            raise NotFoundError("Operator not found", code=10200)

        if name is not None:
            row.name = validate_person_name(name, label="Operator name")
        if phone is not None:
            row.phone = normalize_phone(phone) if phone else ""
        if date_of_birth is not None:
            if date_of_birth > timezone.localdate():
                raise ValidationError("Date of birth cannot be in the future.")
            row.date_of_birth = date_of_birth
        if licence_number is not None:
            row.licence_number = _licence(licence_number)
            _ensure_licence_free(row.licence_number, exclude_pk=row.pk)
        if next_of_kin_name is not None:
            row.next_of_kin_name = _next_of_kin_name(next_of_kin_name)
        if next_of_kin_phone is not None:
            row.next_of_kin_phone = _next_of_kin_phone(next_of_kin_phone)
        _ensure_distinct_phones(row)

        row.updated_by = actor
        if active is not None:
            with acting_as(actor):
                _write(row.activate if active else row.deactivate)
        else:
            _write(row.save)

        _set_equipment(actor=actor, operator=row, equipment_uids=equipment_uids)

    return row


def delete_operator(*, actor: AbstractBaseUser, uid: UUID) -> Operator:
    """Retain operator history when removing a contact from the register."""
    _authorize(actor)
    with transaction.atomic(), acting_as(actor):
        operator = Operator.objects.select_for_update().filter(uid=uid).first()
        if operator is None:
            raise NotFoundError("Operator not found", code=10200)
        operator.delete()
        return operator
