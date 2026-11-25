"""Currency rules shared by API and internal callers."""

from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction

from apps.business_settings.models import Currency
from apps.business_settings.permissions import MANAGE_CURRENCIES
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
