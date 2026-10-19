"""Currency and work-category register commands."""

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from apps.business_settings.models import Currency, WorkCategory
from apps.core.context import acting_as
from apps.core.exceptions import DuplicateError, NotFoundError, ValidationError

CURRENCY_EDITABLE_FIELDS = ("code", "name", "symbol", "decimal_places")

WORK_CATEGORY_FIELDS = ("name", "maximum_base_minutes", "minimum_base_minutes")


def _get_currency(uid: str, *, lock: bool = False) -> Currency:
    rows = Currency.objects.select_for_update() if lock else Currency.objects
    row = rows.filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Currency not found", code=10400)
    return row


def _get_category(uid: str, *, lock: bool = False) -> WorkCategory:
    rows = WorkCategory.objects.select_for_update() if lock else WorkCategory.objects
    row = rows.filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Work category not found")
    return row


def _validate_precision(places: int) -> None:
    if type(places) is not int or not 0 <= places <= 2:
        raise ValidationError("Currency precision must be between zero and two decimal places.")


def _apply(updates, row):
    for field, value in updates.items():
        if value is not None:
            setattr(row, field, value.strip() if isinstance(value, str) else value)


def _ensure_unique_code(
    code: str,
    exclude_pk: int | None = None,
) -> None:
    rows = Currency.all_objects.filter(code__iexact=code)
    if exclude_pk is not None:
        rows = rows.exclude(pk=exclude_pk)
    if rows.exists():
        raise DuplicateError("A currency with that code already exists.")


def create_currency(
    *,
    actor: AbstractBaseUser,
    code: str,
    name: str,
    decimal_places: int,
    symbol: str = "",
) -> Currency:
    """Create a currency with an uppercase code and supported precision."""

    _ensure_unique_code(code)

    row = Currency(
        code=(code or "").strip().upper(),
        name=(name or "").strip(),
        symbol=(symbol or "").strip(),
        decimal_places=decimal_places,
        created_by=actor,
    )

    with transaction.atomic:
        row.save()

    return row


def update_currency(
    *,
    actor,
    uid: str,
    code: str,
    name: str,
    decimal_places: int,
    symbol: str = "",
) -> Currency:
    currency = _get_currency(uid, lock=True)

    _ensure_unique_code(code, currency.pk)

    updates = {"code": code, "name": name, "symbol": symbol, "decimal_places": decimal_places}

    for field, value in updates.items():
        if value is not None:
            setattr(currency, field, value.strip() if isinstance(value, str) else value)

    currency.save(*CURRENCY_EDITABLE_FIELDS)

    return currency


def deactivate_currency(*, actor: AbstractBaseUser, uid: str) -> Currency:
    """Remove a currency from new selections while retaining historical use."""
    with transaction.atomic():
        row = _get_currency(uid, lock=True)
        if row.active:
            with acting_as(actor):
                row.deactivate()
    return row


def create_work_category(
    *,
    actor,
    name: str,
    minimum_base_minutes: int,
    maximum_base_minutes: int,
) -> WorkCategory:
    """Create a category with optional inclusive minimum and exclusive maximum."""

    row = WorkCategory(
        name=(name or "").strip(),
        minimum_base_minutes=minimum_base_minutes,
        maximum_base_minutes=maximum_base_minutes,
        created_by=actor,
    )

    with transaction.atomic:
        row.save()

    return row


def update_work_category(
    *,
    actor,
    uid: str,
    name: str,
    minimum_base_minutes: int,
    maximum_base_minutes: int,
) -> WorkCategory:
    """Correct a category without changing definitions already in use."""

    work_category = _get_category(uid, lock=True)

    updates = {
        "name": name,
        "minimum_base_minutes": minimum_base_minutes,
        "maximum_base_minutes": maximum_base_minutes,
    }

    _apply(updates, work_category)

    with transaction.atomic:
        work_category.save(*WORK_CATEGORY_FIELDS)

    return work_category


def archive_work_category(*, actor, uid: str) -> WorkCategory:
    """Hide a category from new selections and retain existing references."""
    with transaction.atomic():
        row = _get_category(uid, lock=True)
        if row.active:
            with acting_as(actor):
                row.deactivate()
    return row
