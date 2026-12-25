"""Equipment identity, catalogue prices and manual operational blocks."""

from datetime import datetime
from decimal import Decimal
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.core.context import acting_as
from apps.core.exceptions import DuplicateError, NotFoundError, PermissionDeniedError, ValidationError
from apps.core.hooks import resolve_permissions
from apps.equipments.availability import sync_availability_status
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.equipments.permissions import MANAGE_EQUIPMENTS
from apps.equipments.pricing import validate_catalogue_rate


def _authorize(actor: AbstractBaseUser) -> None:
    if MANAGE_EQUIPMENTS not in resolve_permissions(actor):
        raise PermissionDeniedError("You cannot manage equipments.")


def _equipment(uid: str | UUID, *, lock: bool = False) -> Equipment:
    rows = Equipment.objects.select_for_update() if lock else Equipment.objects
    row = rows.filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Equipment not found", code=10100)
    return row


def _apply_catalogue_rate(
    *,
    equipment: Equipment,
    daily_rate: Decimal | None,
    currency_code: str | None,
    supplied_fields: frozenset[str],
    active: bool,
) -> None:
    if not supplied_fields.intersection({"daily_rate", "currency"}):
        return
    if not active:
        raise ValidationError("Inactive equipments cannot receive catalogue price changes.")

    requested_rate = daily_rate if "daily_rate" in supplied_fields else equipment.daily_rate
    requested_currency = currency_code if "currency" in supplied_fields else equipment.currency
    if requested_rate is None and requested_currency is None:
        equipment.daily_rate = None
        equipment.currency = None
        return
    if requested_rate is None or not requested_currency:
        raise ValidationError("Supply both a daily rate and currency, or clear both.")

    amount, currency = validate_catalogue_rate(
        daily_rate=requested_rate,
        currency_code=requested_currency,
    )
    equipment.daily_rate = amount
    equipment.currency = currency.code


def _aware(value: datetime | None, label: str) -> datetime:
    if not isinstance(value, datetime) or timezone.is_naive(value):
        raise ValidationError(f"{label} must be a timezone-aware datetime.")
    return value


def _unique_equipment_code(code, exclude_pk: int | None = None):
    if code is None:
        raise ValidationError("Equipment code must be nonblank.")

    if len(code.strip()) > 60:
        raise ValidationError("Equipment code must be 1 to 60 characters.")

    equipments = Equipment.objects.filter(code=code)
    if exclude_pk is not None:
        equipments.exclude(pk=exclude_pk)
    if equipments.exists():
        raise DuplicateError("Equipment code exists")


def create_equipment(
    *,
    actor: AbstractBaseUser,
    code: str,
    name: str,
    model: str,
    description: str | None = "",
    daily_rate: Decimal | None = None,
    currency: str | None = None,
) -> Equipment:
    """Create active equipments with an optional current catalogue price."""
    _authorize(actor)

    if not name:
        raise ValidationError("Name must be nonblank.")

    if len(name) > 200:
        raise ValidationError("Equipment name must be 1 to 200 characters.")

    if not model or not model.strip():
        raise ValidationError("Model must be nonblank.")

    if len(model.strip()) > 120:
        raise ValidationError("Equipment model must be 1 to 120 characters.")

    _unique_equipment_code(code)

    row = Equipment(
        code=(code or "").strip(),
        name=(name or "").strip(),
        model=(model or "").strip(),
        description=(description or "").strip(),
        created_by=actor,
    )

    _apply_catalogue_rate(
        equipment=row,
        daily_rate=daily_rate,
        currency_code=currency,
        supplied_fields=frozenset({"daily_rate", "currency"}),
        active=True,
    )

    with transaction.atomic():
        row.save()

    return row


def update_equipment(
    *,
    actor: AbstractBaseUser,
    uid: str,
    code: str | None = None,
    name: str | None = None,
    model: str | None = None,
    description: str | None = None,
    active: bool | None = None,
    daily_rate: Decimal | None = None,
    currency: str | None = None,
    supplied_fields: frozenset[str] | None = None,
) -> Equipment:
    """Apply explicit fields; pass supplied_fields to distinguish null price values."""
    _authorize(actor)

    if supplied_fields is None:
        supplied_fields = frozenset(
            field
            for field, value in {"daily_rate": daily_rate, "currency": currency}.items()
            if value is not None
        )

    with transaction.atomic():
        row = _equipment(uid, lock=True)
        _unique_equipment_code(code, row.pk)
        row.code = code

        if name is not None:
            if len(name.strip()) > 200:
                raise ValidationError("Equipment name must be 1 to 200 characters.")
            row.name = name

        if model is not None:
            if not model.strip() or len(model.strip()) > 120:
                raise ValidationError("Equipment model must be 1 to 120 characters.")
            row.model = model.strip()

        if description is not None:
            row.description = description.strip()

        _apply_catalogue_rate(
            equipment=row,
            daily_rate=daily_rate,
            currency_code=currency,
            supplied_fields=supplied_fields,
            active=row.active if active is None else active,
        )

        row.updated_by = actor
        try:
            if active is not None and active != row.active:
                with acting_as(actor):
                    if active:
                        row.activate()
                    else:
                        row.deactivate()
            else:
                row.save()
        except IntegrityError as exc:
            if "unique_equipment_code" in str(exc):
                raise DuplicateError("That equipments code is already in use.") from exc
            raise

        sync_availability_status(equipment=row, actor=actor)
    return row


def delete_equipment(actor: AbstractBaseUser, uid: str | UUID) -> Equipment:
    """Soft delete equipments while retaining historical references."""
    _authorize(actor)

    with transaction.atomic():
        equipment = _equipment(uid, lock=True)
        with acting_as(actor):
            equipment.delete()

    return equipment


def _manual_block(uid: str | UUID, *, lock: bool = False) -> EquipmentUnavailability:
    rows = EquipmentUnavailability.objects.select_related("equipment")
    if lock:
        rows = rows.select_for_update()

    row = rows.filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Equipment unavailability record not found", code=10101)
    # Reverse one-to-one accessors exist only while the owning app is installed.
    if hasattr(row, "breakdown"):
        raise ValidationError("Breakdown-owned downtime must be changed through the breakdown.")
    if hasattr(row, "maintenance_task"):
        raise ValidationError("Task downtime must be changed through its owning operation.")
    return row


def _validate_unavailability_period(
    *,
    started_at: datetime | None,
    ended_at: datetime | None,
) -> None:
    """Validate an inclusive start and exclusive optional end in aware datetimes."""
    started_at = _aware(started_at, "Block start")
    if ended_at is not None:
        _aware(ended_at, "Block end")
        if ended_at <= started_at:
            raise ValidationError("The end time must be later than the start time.")


def _validate_unavailability_reason(reason: str | None) -> str:
    normalized_reason = (reason or "").strip()
    if not normalized_reason or len(normalized_reason) > 240:
        raise ValidationError("Unavailability reason must be 1 to 240 characters.")
    return normalized_reason


def create_equipment_unavailability(
    *,
    actor: AbstractBaseUser,
    equipment_uid: str | UUID,
    started_at: datetime,
    reason: str,
    ended_at: datetime | None = None,
    notes: str | None = None,
) -> EquipmentUnavailability:
    """Create a manual block for active equipments with a required start and reason."""
    _authorize(actor)

    _validate_unavailability_period(started_at=started_at, ended_at=ended_at)
    normalized_reason = _validate_unavailability_reason(reason)

    with transaction.atomic():
        equipment = _equipment(equipment_uid, lock=True)
        if not equipment.active:
            raise ValidationError("Inactive equipments cannot receive a new manual block.")

        row = EquipmentUnavailability(
            equipment=equipment,
            started_at=started_at,
            ended_at=ended_at,
            reason=normalized_reason,
            notes=(notes or "").strip(),
            created_by=actor,
            updated_by=actor,
        )
        row.save()
        sync_availability_status(equipment=equipment, actor=actor)

    return row


def update_equipment_unavailability(
    *,
    actor: AbstractBaseUser,
    uid: str | UUID,
    equipment_uid: str | UUID | None = None,
    started_at: datetime | None = None,
    ended_at: datetime | None = None,
    reason: str | None = None,
    notes: str | None = None,
    supplied_fields: frozenset[str] | None = None,
) -> EquipmentUnavailability:
    """Correct a manual block while preserving its equipments and open/closed state.

    Omitted fields retain their values. Pass supplied_fields to distinguish
    explicit nulls: notes can be cleared, but required values and a recorded end
    cannot be cleared. Without it, only non-null arguments are applied.
    """
    _authorize(actor)

    if supplied_fields is None:
        supplied_fields = frozenset(
            field
            for field, value in {
                "equipment_uid": equipment_uid,
                "started_at": started_at,
                "ended_at": ended_at,
                "reason": reason,
                "notes": notes,
            }.items()
            if value is not None
        )

    with transaction.atomic():
        existing = _manual_block(uid)

        # Lock the equipments before its block, matching the other downtime commands.
        equipment = _equipment(existing.equipment.uid, lock=True)
        row = _manual_block(uid, lock=True)

        if "equipment_uid" in supplied_fields and str(equipment_uid) != str(equipment.uid):
            raise ValidationError("The equipments on a block cannot be changed.")

        if "ended_at" in supplied_fields:
            if row.ended_at is None and ended_at is not None:
                raise ValidationError("Use the end command to close an open block.")
            if row.ended_at is not None and ended_at is None:
                raise ValidationError("A closed unavailability period cannot be reopened.")

        # Validate the complete requested period before changing the stored values.
        requested_start = started_at if "started_at" in supplied_fields else row.started_at
        requested_end = ended_at if "ended_at" in supplied_fields else row.ended_at
        requested_reason = reason if "reason" in supplied_fields else row.reason
        _validate_unavailability_period(started_at=requested_start, ended_at=requested_end)
        normalized_reason = _validate_unavailability_reason(requested_reason)

        if "started_at" in supplied_fields:
            row.started_at = requested_start
        if "ended_at" in supplied_fields:
            row.ended_at = requested_end
        if "reason" in supplied_fields:
            row.reason = normalized_reason
        if "notes" in supplied_fields:
            row.notes = (notes or "").strip()

        row.updated_by = actor
        row.save()
        sync_availability_status(equipment=equipment, actor=actor)

    return row


def end_equipment_unavailability(
    *,
    actor: AbstractBaseUser,
    uid: str,
    ended_at: datetime,
    reason: str,
) -> EquipmentUnavailability:
    _authorize(actor)
    existing = _manual_block(uid)
    _aware(ended_at, "Block end")
    end_reason = (reason or "").strip()
    if not end_reason:
        raise ValidationError("An end reason is required.")
    with transaction.atomic():
        equipment = _equipment(existing.equipment.uid, lock=True)
        row = EquipmentUnavailability.objects.select_for_update().filter(pk=existing.pk).first()
        if row is None:
            raise NotFoundError("Equipment unavailability record not found", code=10101)
        incidents = getattr(row, "breakdown_incidents", None)
        if incidents is not None and incidents.exists():
            raise ValidationError(
                "Breakdown-owned downtime must be changed through the incident.", code=10102
            )
        if row.ended_at is not None:
            raise ValidationError("This unavailability period already has an end time.")

        if ended_at <= row.started_at:
            raise ValidationError("The end time must be later than the start time.")

        row.ended_at = ended_at
        row.end_reason = end_reason
        row.updated_by = actor
        row.save(update_fields=["ended_at", "end_reason", "updated_by", "updated_at"])
        sync_availability_status(equipment=equipment, actor=actor)
    return row
