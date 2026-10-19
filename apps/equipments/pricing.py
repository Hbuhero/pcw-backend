"""Validate the catalogue price used when agreeing a rental item."""

from decimal import Decimal

from apps.business_settings.models import Currency
from apps.core.exceptions import ValidationError
from apps.core.validators import validate_rate_amount


def validate_catalogue_rate(
    *,
    daily_rate: Decimal | str | int,
    currency_code: str,
) -> tuple[Decimal, Currency]:
    """Resolve an active currency and validate its catalogue rate."""
    currency = Currency.objects.filter(
        code=(currency_code or "").strip().upper(),
        active=True,
    ).first()
    if currency is None:
        raise ValidationError("Select an active catalogue currency.")

    amount = validate_rate_amount(
        daily_rate,
        decimal_places=currency.decimal_places,
        label="Equipment daily rate",
    )
    return amount, currency
