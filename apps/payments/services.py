"""Cash-account register commands (financial transactions arrive in Phase 6)."""

from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction

from apps.core.exceptions import DuplicateError, NotFoundError, ValidationError
from apps.payments.enums import CashAccountTypeChoices
from apps.payments.models import CashAccount


def _get(uid) -> CashAccount:
    row = CashAccount.objects.filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Cash account not found", code=10300)
    return row


def _validate(row: CashAccount) -> None:
    try:
        row.full_clean()
    except DjangoValidationError as exc:
        raise ValidationError("Check the cash account details and try again.") from exc


def create_cash_account(*, actor, name, account_type, currency) -> CashAccount:
    account_type = getattr(account_type, "value", account_type)
    currency = (currency or "").strip().upper()
    name = (name or "").strip()
    if account_type not in CashAccountTypeChoices.values():
        raise ValidationError("Choose BANK, CASH or MOBILE_MONEY as the cash account type.")
    if not name or not currency:
        raise ValidationError("A name and currency are required.")
    if CashAccount.objects.filter(name__iexact=name, currency=currency).exists():
        raise DuplicateError("A cash account with that name and currency already exists.")
    row = CashAccount(name=name, account_type=account_type, currency=currency, created_by=actor)
    _validate(row)
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError as exc:
        raise DuplicateError("A cash account with that name and currency already exists.") from exc
    return row


def update_cash_account(*, actor, uid, name=None, account_type=None, currency=None) -> CashAccount:
    row = _get(uid)
    if not row.is_active:
        raise ValidationError("Inactive cash accounts cannot be changed.")
    if currency is not None and currency.strip().upper() != row.currency:
        raise ValidationError("Cash account currency cannot be changed after creation.")
    if name is not None:
        row.name = name.strip()
    if account_type is not None:
        account_type = getattr(account_type, "value", account_type)
        if account_type not in CashAccountTypeChoices.values():
            raise ValidationError("Choose BANK, CASH or MOBILE_MONEY as the cash account type.")
        row.account_type = account_type
    row.updated_by = actor
    _validate(row)
    if CashAccount.objects.filter(name__iexact=row.name, currency=row.currency).exclude(pk=row.pk).exists():
        raise DuplicateError("A cash account with that name and currency already exists.")
    try:
        with transaction.atomic():
            row.save()
    except IntegrityError as exc:
        raise DuplicateError("A cash account with that name and currency already exists.") from exc
    return row


def deactivate_cash_account(*, actor, uid) -> CashAccount:
    row = _get(uid)
    if row.is_active:
        row.is_active = False
        row.updated_by = actor
        row.save(update_fields=["is_active", "updated_by", "updated_at"])
    return row
