"""Currency and category rules shared by API and internal callers."""

from uuid import UUID

from django.apps import apps
from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from apps.business_settings.models import Currency, WorkCategory
from apps.business_settings.permissions import MANAGE_CURRENCIES, MANAGE_WORK_CATEGORIES
from apps.core.business import require_permission
from apps.core.context import acting_as
from apps.core.exceptions import DuplicateError, NotFoundError, ValidationError


def _validate_currency(*, code: str, name: str, decimal_places: int) -> None:
    if len(code) != 3 or not code.isascii() or not code.isalpha() or not code.isupper():
        raise ValidationError("Use a three-letter uppercase currency code.")
    if not name.strip() or len(name.strip()) > 100:
        raise ValidationError("Currency name must contain 1 to 100 characters.")
    if type(decimal_places) is not int or not 0 <= decimal_places <= 2:
        raise ValidationError("Currency precision must be between zero and two decimal places.")


def create_currency(
    *, actor: AbstractBaseUser, code: str, name: str, decimal_places: int, symbol: str | None = ""
) -> Currency:
    require_permission(actor=actor, permission=MANAGE_CURRENCIES)
    code = code.strip().upper()
    _validate_currency(code=code, name=name, decimal_places=decimal_places)
    if len(symbol or "") > 8:
        raise ValidationError("Currency symbol cannot exceed eight characters.")
    with transaction.atomic(), acting_as(actor):
        if Currency.all_objects.filter(code__iexact=code).exists():
            raise DuplicateError("A currency with that code already exists.")
        return Currency.objects.create(
            code=code, name=name.strip(), symbol=(symbol or "").strip(), decimal_places=decimal_places
        )


def update_currency(
    *, actor: AbstractBaseUser, uid: UUID, code: str, name: str, decimal_places: int, symbol: str | None = ""
) -> Currency:
    require_permission(actor=actor, permission=MANAGE_CURRENCIES)
    code = code.strip().upper()
    _validate_currency(code=code, name=name, decimal_places=decimal_places)
    if len(symbol or "") > 8:
        raise ValidationError("Currency symbol cannot exceed eight characters.")
    with transaction.atomic(), acting_as(actor):
        row = Currency.objects.select_for_update().filter(uid=uid).first()
        if row is None:
            raise NotFoundError("Currency not found.", code=10400)
        if code != row.code or decimal_places != row.decimal_places:
            referenced = (
                row.rental_items.exists() or row.repairupdate_set.exists() or row.maintenancetask_set.exists()
            )
            if referenced:
                raise ValidationError("Referenced currency code and precision cannot change.")
        if Currency.all_objects.filter(code__iexact=code).exclude(pk=row.pk).exists():
            raise DuplicateError("A currency with that code already exists.")
        row.code = code
        row.name = name.strip()
        row.symbol = (symbol or "").strip()
        row.decimal_places = decimal_places
        row.save()
        return row


def deactivate_currency(*, actor: AbstractBaseUser, uid: UUID) -> Currency:
    require_permission(actor=actor, permission=MANAGE_CURRENCIES)
    with transaction.atomic(), acting_as(actor):
        row = Currency.objects.select_for_update().filter(uid=uid).first()
        if row is None:
            raise NotFoundError("Currency not found.", code=10400)
        row.deactivate()
        return row


def _validate_category(
    *, name: str, minimum_base_minutes: int | None, maximum_base_minutes: int | None
) -> None:
    if not name.strip() or len(name.strip()) > 120:
        raise ValidationError("Category name must contain 1 to 120 characters.")
    for bound in (minimum_base_minutes, maximum_base_minutes):
        if bound is not None and (type(bound) is not int or bound < 0):
            raise ValidationError("Category reference bounds must be nonnegative integer minutes.")
    if (
        minimum_base_minutes is not None
        and maximum_base_minutes is not None
        and maximum_base_minutes <= minimum_base_minutes
    ):
        raise ValidationError("Maximum reference minutes must exceed the minimum.")


def create_work_category(
    *,
    actor: AbstractBaseUser,
    name: str,
    minimum_base_minutes: int | None = None,
    maximum_base_minutes: int | None = None,
) -> WorkCategory:
    require_permission(actor=actor, permission=MANAGE_WORK_CATEGORIES)
    _validate_category(
        name=name, minimum_base_minutes=minimum_base_minutes, maximum_base_minutes=maximum_base_minutes
    )
    with transaction.atomic(), acting_as(actor):
        return WorkCategory.objects.create(
            name=name.strip(),
            minimum_base_minutes=minimum_base_minutes,
            maximum_base_minutes=maximum_base_minutes,
        )


def update_work_category(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    name: str,
    minimum_base_minutes: int | None = None,
    maximum_base_minutes: int | None = None,
    supplied_fields: frozenset[str] | None = None,
) -> WorkCategory:
    require_permission(actor=actor, permission=MANAGE_WORK_CATEGORIES)
    with transaction.atomic(), acting_as(actor):
        row = WorkCategory.objects.select_for_update().filter(uid=uid).first()
        if row is None:
            raise NotFoundError("Work category not found.")
        if supplied_fields is not None:
            if "minimum_base_minutes" not in supplied_fields:
                minimum_base_minutes = row.minimum_base_minutes
            if "maximum_base_minutes" not in supplied_fields:
                maximum_base_minutes = row.maximum_base_minutes
        _validate_category(
            name=name, minimum_base_minutes=minimum_base_minutes, maximum_base_minutes=maximum_base_minutes
        )
        if apps.get_model("workdays", "PlannedWorkDay").objects.filter(category=row).exists():
            if (minimum_base_minutes, maximum_base_minutes) != (
                row.minimum_base_minutes,
                row.maximum_base_minutes,
            ):
                raise ValidationError("Referenced category definitions cannot change; create a new category.")
        row.name = name.strip()
        row.minimum_base_minutes = minimum_base_minutes
        row.maximum_base_minutes = maximum_base_minutes
        row.save()
        return row


def archive_work_category(*, actor: AbstractBaseUser, uid: UUID) -> WorkCategory:
    require_permission(actor=actor, permission=MANAGE_WORK_CATEGORIES)
    with transaction.atomic(), acting_as(actor):
        row = WorkCategory.objects.select_for_update().filter(uid=uid).first()
        if row is None:
            raise NotFoundError("Work category not found.")
        row.deactivate()
        return row
