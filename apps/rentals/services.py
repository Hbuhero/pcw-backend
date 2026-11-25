"""Authorize, lock and change rental agreements and their hire periods."""

from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from typing import NotRequired, TypedDict
from uuid import UUID

from django.apps import apps
from django.contrib.auth.models import AbstractBaseUser
from django.db import IntegrityError, transaction
from django.db.models import Q
from django.utils import timezone

from apps.business_settings.models import Currency
from apps.core.business import require_permission
from apps.core.context import acting_as
from apps.core.exceptions import NotFoundError, ValidationError
from apps.core.validators import validate_rate_amount
from apps.customers.models import Customer
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.rentals.enums import OperatorPaymentModeChoices, RentalPeriodChoices, RentalStatusChoices
from apps.rentals.models import HirePeriod, Rental, RentalItem
from apps.rentals.permissions import MANAGE_RENTALS

AGREEMENT_FIELDS = frozenset(
    {
        "customer_uid",
        "site_name",
        "site_address",
        "period_type",
        "start_date",
        "planned_end_date",
        "operator_payment_mode",
        "notes",
    }
)
OVERLAP_CONSTRAINT = "hire_period_equipment_no_overlap"


class NewRentalItem(TypedDict):
    equipment_uid: UUID
    agreed_daily_rate: NotRequired[Decimal | None]
    currency_code: NotRequired[str | None]
    reviewed_daily_rate: NotRequired[Decimal | None]
    reviewed_currency_code: NotRequired[str | None]


class RentalItemChange(TypedDict):
    uid: UUID
    agreed_daily_rate: NotRequired[Decimal]
    currency_code: NotRequired[str]


def _get_rental(*, uid: UUID, lock: bool = False) -> Rental:
    rows = Rental.objects.select_for_update() if lock else Rental.objects
    rental = rows.filter(uid=uid).first()
    if rental is None:
        raise NotFoundError("Rental not found.", code=10500)
    return rental


def _require_active(rental: Rental) -> None:
    if rental.status != RentalStatusChoices.ACTIVE.value:
        raise ValidationError("Only an active rental can be changed this way.")


def _get_customer(*, uid: UUID) -> Customer:
    customer = Customer.objects.select_for_update().filter(uid=uid, active=True).first()
    if customer is None:
        raise NotFoundError("Select an active customer.", code=10000)
    return customer


def _validate_site_name(value: str) -> str:
    normalized = value.strip() if isinstance(value, str) else ""
    if not normalized or len(normalized) > 200:
        raise ValidationError("Site name must contain 1 to 200 characters.")
    return normalized


def _validate_terms(
    *,
    period_type: str,
    start_date: date,
    planned_end_date: date | None,
    operator_payment_mode: str,
) -> None:
    if period_type != RentalPeriodChoices.OPEN_ENDED.value:
        raise ValidationError("Every rental is open-ended; set an optional planned end date instead.")
    if operator_payment_mode not in OperatorPaymentModeChoices.values():
        raise ValidationError("Select a supported operator payment mode.")
    if type(start_date) is not date:
        raise ValidationError("Supply a rental start date.")
    # The planned end is informational: hires stay open until the rental is explicitly ended.
    if planned_end_date is not None and (type(planned_end_date) is not date or planned_end_date < start_date):
        raise ValidationError("The planned end date must be on or after the start date.")


def _lock_equipment(*, pks: Sequence[int] = (), uids: Sequence[UUID] = ()) -> list[Equipment]:
    """Lock machines in primary-key order, the lock order every hire and work writer uses."""
    rows = list(Equipment.objects.select_for_update().filter(Q(pk__in=pks) | Q(uid__in=uids)).order_by("pk"))
    if not set(pks) <= {row.pk for row in rows} or not set(uids) <= {row.uid for row in rows}:
        raise NotFoundError("One or more equipment records were not found.", code=10100)
    return rows


def _lock_rental_equipment(rental: Rental) -> None:
    pks = set(rental.items.values_list("equipment_id", flat=True))
    pks |= set(
        HirePeriod.all_objects.filter(rental_item__rental=rental).values_list("equipment_id", flat=True)
    )
    _lock_equipment(pks=sorted(pks))


def _get_currency(*, code: str | None) -> Currency:
    currency = Currency.objects.filter(code=(code or "").strip().upper(), active=True).first()
    if currency is None:
        raise ValidationError("Select an active currency for the agreed price.")
    return currency


def save_hire_period(period: HirePeriod) -> HirePeriod:
    """Check overlap for a friendly message; the exclusion constraint guards the race."""
    clashes = HirePeriod.objects.filter(equipment_id=period.equipment_id).exclude(pk=period.pk)
    clashes = clashes.filter(Q(end_date__isnull=True) | Q(end_date__gte=period.start_date))
    if period.end_date is not None:
        clashes = clashes.filter(start_date__lte=period.end_date)
    clash = clashes.select_related("rental_item__rental", "equipment").order_by("start_date").first()
    if clash is not None:
        until = clash.end_date or "the end of that rental"
        raise ValidationError(
            f"Equipment {clash.equipment.code} is on hire to {clash.rental_item.rental.reference} "
            f"from {clash.start_date} to {until}.",
            code=10503,
        )
    try:
        with transaction.atomic():
            period.save()
    except IntegrityError as error:
        if OVERLAP_CONSTRAINT in str(error):
            raise ValidationError("This equipment is already on hire for those dates.", code=10503) from error
        raise
    return period


def _work_model(name: str):
    # The work log sits above rentals; resolve it lazily to keep dependencies one way.
    return apps.get_model("workdays", name)


def _has_work(rental: Rental) -> bool:
    return _work_model("WorkDay").objects.filter(rental_item__rental=rental).exists()


def create_rental(
    *,
    actor: AbstractBaseUser,
    customer_uid: UUID,
    site_name: str,
    start_date: date,
    operator_payment_mode: str,
    items: Sequence[NewRentalItem],
    period_type: str | None = None,
    planned_end_date: date | None = None,
    site_address: str | None = "",
    notes: str | None = "",
) -> Rental:
    """Create an agreement and hire each machine over its dates; past and future rentals alike."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    normalized_site = _validate_site_name(site_name)
    period_type = period_type or RentalPeriodChoices.OPEN_ENDED.value
    _validate_terms(
        period_type=period_type,
        start_date=start_date,
        planned_end_date=planned_end_date,
        operator_payment_mode=operator_payment_mode,
    )
    if any("uid" in item for item in items):
        raise ValidationError("New rental items cannot supply a UID.", code=9005)
    equipment_uids = [item["equipment_uid"] for item in items]
    if not equipment_uids or len(set(equipment_uids)) != len(equipment_uids):
        raise ValidationError("Supply at least one item and include each equipment only once.")

    with transaction.atomic(), acting_as(actor):
        equipment_by_uid = {row.uid: row for row in _lock_equipment(uids=equipment_uids)}
        customer = _get_customer(uid=customer_uid)

        # Validate every price before creating the agreement or any hire.
        prepared_items = []
        for item in items:
            equipment = equipment_by_uid[item["equipment_uid"]]
            if not equipment.active:
                raise ValidationError(f"Equipment {equipment.code} is inactive.", code=10503)
            if "reviewed_daily_rate" in item and (
                item["reviewed_daily_rate"] != equipment.daily_rate
                or (item.get("reviewed_currency_code") or None) != (equipment.currency or None)
            ):
                raise ValidationError("The catalogue rate changed. Refresh and review the equipment price.")

            # Copy the catalogue only when no agreed price was supplied; zero is valid.
            agreed_daily_rate = item.get("agreed_daily_rate")
            amount = equipment.daily_rate if agreed_daily_rate is None else agreed_daily_rate
            currency_code = item.get("currency_code")
            currency = _get_currency(code=equipment.currency if currency_code is None else currency_code)
            copied_price = agreed_daily_rate is None and amount is not None
            if copied_price and currency.code != (equipment.currency or "").strip().upper():
                raise ValidationError("A copied catalogue price must retain its catalogue currency.")
            if amount is not None:
                amount = validate_rate_amount(
                    amount, decimal_places=currency.decimal_places, label="Agreed daily rate"
                )
            prepared_items.append((equipment, amount, currency))

        rental = Rental.objects.create(
            customer=customer,
            site_name=normalized_site,
            site_address=(site_address or "").strip(),
            period_type=period_type,
            start_date=start_date,
            planned_end_date=planned_end_date,
            operator_payment_mode=operator_payment_mode,
            notes=(notes or "").strip(),
        )
        for equipment, amount, currency in prepared_items:
            item = RentalItem.objects.create(
                rental=rental, equipment=equipment, agreed_daily_rate=amount, currency=currency
            )
            save_hire_period(
                HirePeriod(rental_item=item, equipment=equipment, start_date=start_date, end_date=None)
            )
    return rental


def update_rental(
    *,
    actor: AbstractBaseUser,
    uid: UUID,
    supplied_fields: frozenset[str],
    customer_uid: UUID | None = None,
    site_name: str | None = None,
    site_address: str | None = None,
    period_type: str | None = None,
    start_date: date | None = None,
    planned_end_date: date | None = None,
    operator_payment_mode: str | None = None,
    notes: str | None = None,
    items: Sequence[RentalItemChange] = (),
) -> Rental:
    """Patch supplied metadata and item prices; agreement dates move only before any work."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    if supplied_fields - AGREEMENT_FIELDS:
        raise ValidationError("Unsupported rental update fields.")
    if len({item["uid"] for item in items}) != len(items):
        raise ValidationError("Each rental item may be updated only once.")
    existing = _get_rental(uid=uid)

    with transaction.atomic(), acting_as(actor):
        _lock_rental_equipment(existing)
        rental = _get_rental(uid=uid, lock=True)
        if rental.status == RentalStatusChoices.CANCELLED.value:
            raise ValidationError("A cancelled rental cannot be edited.")

        # Compare agreement terms before applying the supplied changes.
        customer = rental.customer
        if "customer_uid" in supplied_fields:
            customer = _get_customer(uid=customer_uid)
        # Only the start moves hires; the planned end is a note that never limits work.
        dates_changed = "start_date" in supplied_fields and start_date != rental.start_date
        terms_changed = (
            dates_changed
            or customer.pk != rental.customer_id
            or (
                "operator_payment_mode" in supplied_fields
                and operator_payment_mode != rental.operator_payment_mode
            )
        )
        if terms_changed:
            _require_active(rental)
            if _has_work(rental):
                raise ValidationError("This rental has recorded work; only an explicit extension is allowed.")

        # Validate a complete proposed agreement while preserving omitted fields.
        rental.customer = customer
        if "site_name" in supplied_fields:
            rental.site_name = _validate_site_name(site_name)
        if "site_address" in supplied_fields:
            rental.site_address = (site_address or "").strip()
        for field, value in (
            ("period_type", period_type),
            ("start_date", start_date),
            ("planned_end_date", planned_end_date),
            ("operator_payment_mode", operator_payment_mode),
        ):
            if field in supplied_fields:
                setattr(rental, field, value)
        if "notes" in supplied_fields:
            rental.notes = (notes or "").strip()
        _validate_terms(
            period_type=rental.period_type,
            start_date=rental.start_date,
            planned_end_date=rental.planned_end_date,
            operator_payment_mode=rental.operator_payment_mode,
        )

        if dates_changed:
            for item in rental.items.all():
                periods = list(item.hire_periods.all())
                if len(periods) != 1:
                    raise ValidationError("Dates cannot change after an item was released or returned.")
                period = periods[0]
                period.start_date = rental.start_date
                save_hire_period(period)

        item_rows = {item.uid: item for item in rental.items.select_related("currency")}
        for change in items:
            if change.keys() - {"uid", "agreed_daily_rate", "currency_code"}:
                raise ValidationError(
                    "Only the agreed price and currency can be changed on an existing item."
                )
            item = item_rows.get(change["uid"])
            if item is None:
                raise NotFoundError("Item does not belong to this rental.", code=10501)
            if "agreed_daily_rate" not in change and "currency_code" not in change:
                continue

            # Validate the proposed price; omitted fields retain the stored values.
            amount = change.get("agreed_daily_rate", item.agreed_daily_rate)
            if "agreed_daily_rate" in change and amount is None:
                raise ValidationError(
                    "An agreed price cannot be cleared; omit it to preserve the current price."
                )
            currency = _get_currency(code=change.get("currency_code", item.currency_id))
            if amount is not None:
                amount = validate_rate_amount(
                    amount, decimal_places=currency.decimal_places, label="Agreed daily rate"
                )
            if amount == item.agreed_daily_rate and currency.code == item.currency_id:
                continue

            # TODO(invoice): Reject price changes once a FINALISED invoice references
            # this item; implement the check with invoice finalisation under this lock.
            item.agreed_daily_rate = amount
            item.currency = currency
            item.save(update_fields=["agreed_daily_rate", "currency"])
        rental.save()
    return rental


def extend_rental(
    *, actor: AbstractBaseUser, uid: UUID, planned_end_date: date | None, reason: str
) -> Rental:
    """Set or clear an active rental's planned end; it is informational and never stops work logs."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    if not reason.strip():
        raise ValidationError("Explain the change to the planned end date.")
    with transaction.atomic(), acting_as(actor):
        rental = _get_rental(uid=uid, lock=True)
        _require_active(rental)
        _validate_terms(
            period_type=rental.period_type,
            start_date=rental.start_date,
            planned_end_date=planned_end_date,
            operator_payment_mode=rental.operator_payment_mode,
        )
        rental.planned_end_date = planned_end_date
        label = str(planned_end_date) if planned_end_date else "none"
        rental.notes = (rental.notes + f"\nPlanned end set to {label}: " + reason.strip()).strip()
        rental.save()
        return rental


def end_rental(*, actor: AbstractBaseUser, uid: UUID, ended_on: date, reason: str = "") -> Rental:
    """Record the last day on hire; every machine is free from the next day."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    previous = _get_rental(uid=uid)
    with transaction.atomic(), acting_as(actor):
        _lock_rental_equipment(previous)
        rental = _get_rental(uid=uid, lock=True)
        _require_active(rental)
        if type(ended_on) is not date or ended_on < rental.start_date or ended_on > timezone.localdate():
            raise ValidationError("The end date must fall between the rental start and today.")
        WorkEntry = _work_model("WorkEntry")
        later_work = WorkEntry.objects.filter(
            work_day__rental_item__rental=rental, voided_at__isnull=True
        ).filter(Q(work_date__gt=ended_on) | Q(work_day__work_date__gt=ended_on))
        if later_work.exists():
            raise ValidationError("Work is recorded after this end date. Void or correct it first.")

        for period in HirePeriod.objects.filter(rental_item__rental=rental):
            if period.start_date > ended_on:
                period.delete()
            elif period.end_date is None or period.end_date > ended_on:
                period.end_date = ended_on
                period.save(update_fields=["end_date"])
        rental.status = RentalStatusChoices.ENDED.value
        rental.ended_on = ended_on
        if reason.strip():
            rental.notes = (rental.notes + "\nEnded: " + reason.strip()).strip()
        rental.save()
        return rental


def cancel_rental(*, actor: AbstractBaseUser, uid: UUID, reason: str) -> Rental:
    """Cancel an agreement that never worked; its hires stop blocking the machines."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise ValidationError("Supply a cancellation reason.")
    existing = _get_rental(uid=uid)

    with transaction.atomic(), acting_as(actor):
        _lock_rental_equipment(existing)
        rental = _get_rental(uid=uid, lock=True)
        _require_active(rental)
        if _has_work(rental):
            raise ValidationError("This rental has recorded work; end it instead of cancelling it.")
        for period in HirePeriod.objects.filter(rental_item__rental=rental):
            period.delete()
        rental.status = RentalStatusChoices.CANCELLED.value
        rental.cancelled_at = timezone.now()
        rental.cancellation_reason = normalized_reason
        rental.save(update_fields=["status", "cancelled_at", "cancellation_reason"])
    return rental


def end_hire_period(*, period: HirePeriod, last_day: date) -> HirePeriod:
    """Make ``last_day`` a locked period's final day; callers hold the machine and rental locks."""
    later_work = _work_model("WorkEntry").objects.filter(
        work_day__rental_item_id=period.rental_item_id,
        equipment_id=period.equipment_id,
        voided_at__isnull=True,
        work_date__gt=last_day,
    )
    if period.end_date is not None:
        later_work = later_work.filter(work_date__lte=period.end_date)
    if later_work.exists():
        raise ValidationError("This machine has work recorded after that day. Void or correct it first.")
    period.end_date = last_day
    period.save(update_fields=["end_date", "notes"])
    return period


def _require_logged_through(*, period: HirePeriod, last_day: date) -> None:
    """Every hired day up to the release must be reported; no-work and whole-day-down days count."""
    zone = timezone.get_default_timezone()
    first, last = period.start_date, min(last_day, timezone.localdate())
    if last < first:
        return
    logged = set(
        _work_model("WorkDay")
        .objects.filter(rental_item_id=period.rental_item_id, work_date__range=(first, last))
        .values_list("work_date", flat=True)
    )
    blocks = list(
        EquipmentUnavailability.objects.filter(
            equipment_id=period.equipment_id,
            started_at__lt=timezone.make_aware(datetime.combine(last + timedelta(days=1), time.min), zone),
        )
        .filter(
            Q(ended_at__isnull=True)
            | Q(ended_at__gt=timezone.make_aware(datetime.combine(first, time.min), zone))
        )
        .values_list("started_at", "ended_at")
    )
    missing = []
    day = first
    while day <= last:
        start = timezone.make_aware(datetime.combine(day, time.min), zone)
        down = any(
            began <= start and (ended is None or ended >= start + timedelta(days=1))
            for began, ended in blocks
        )
        if day not in logged and not down:
            missing.append(day)
        day += timedelta(days=1)
    if missing:
        shown = ", ".join(str(value) for value in missing[:5]) + (" …" if len(missing) > 5 else "")
        raise ValidationError(f"Log these days before releasing the machine (no-work days count): {shown}")


def release_hire_period(*, actor: AbstractBaseUser, uid: UUID, last_day: date, notes: str = "") -> HirePeriod:
    """End a machine's hire early, e.g. to lend it to another rental; it is free from the next day."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    previous = HirePeriod.objects.select_related("rental_item__rental").filter(uid=uid).first()
    if previous is None:
        raise NotFoundError("Hire period not found.", code=10502)
    with transaction.atomic(), acting_as(actor):
        _lock_equipment(pks=[previous.equipment_id])
        rental = _get_rental(uid=previous.rental_item.rental.uid, lock=True)
        _require_active(rental)
        period = HirePeriod.objects.select_for_update().get(pk=previous.pk)
        if type(last_day) is not date or last_day < period.start_date:
            raise ValidationError("The last day cannot precede the start of this hire.")
        if period.end_date is not None and last_day >= period.end_date:
            raise ValidationError("The last day must come before this hire's current end.")
        _require_logged_through(period=period, last_day=last_day)
        if notes.strip():
            period.notes = (period.notes + "\nReleased: " + notes.strip()).strip()
        return end_hire_period(period=period, last_day=last_day)


def return_rental_item(
    *,
    actor: AbstractBaseUser,
    item_uid: UUID,
    from_date: date,
    equipment_uid: UUID | None = None,
    notes: str = "",
) -> HirePeriod:
    """Put the item's machine, or a substitute continuing its work, back on hire until the rental ends."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    item = RentalItem.objects.select_related("rental", "equipment").filter(uid=item_uid).first()
    if item is None:
        raise NotFoundError("Rental item not found.", code=10501)
    with transaction.atomic(), acting_as(actor):
        uids = [equipment_uid] if equipment_uid else []
        locked = _lock_equipment(pks=[] if equipment_uid else [item.equipment_id], uids=uids)
        equipment = locked[0]
        rental = _get_rental(uid=item.rental.uid, lock=True)
        _require_active(rental)
        if not equipment.active:
            raise ValidationError(f"Equipment {equipment.code} is inactive.", code=10503)
        if type(from_date) is not date or from_date < rental.start_date:
            raise ValidationError("The return date cannot precede the rental start.")
        return save_hire_period(
            HirePeriod(
                rental_item=item,
                equipment=equipment,
                start_date=from_date,
                end_date=None,
                notes=notes.strip(),
            )
        )


def add_rental_item(
    *,
    actor: AbstractBaseUser,
    rental_uid: UUID,
    equipment_uid: UUID,
    start_date: date,
    agreed_daily_rate: Decimal | None = None,
) -> RentalItem:
    """Put another machine on an active rental from ``start_date``; it gets its own line and price."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    existing = _get_rental(uid=rental_uid)
    with transaction.atomic(), acting_as(actor):
        _lock_rental_equipment(existing)
        equipment = _lock_equipment(uids=[equipment_uid])[0]
        rental = _get_rental(uid=rental_uid, lock=True)
        _require_active(rental)
        if not equipment.active:
            raise ValidationError(f"Equipment {equipment.code} is inactive.", code=10503)
        if type(start_date) is not date or start_date < rental.start_date:
            raise ValidationError("The start date cannot precede the rental start.")
        if rental.items.filter(equipment=equipment).exists():
            raise ValidationError(f"Equipment {equipment.code} is already on this rental.")
        if HirePeriod.objects.filter(rental_item__rental=rental, equipment=equipment).exists():
            raise ValidationError(
                f"Equipment {equipment.code} already works on this rental as a replacement."
            )

        amount = equipment.daily_rate if agreed_daily_rate is None else agreed_daily_rate
        currency = _get_currency(
            code=rental.items.values_list("currency_id", flat=True).first() or equipment.currency
        )
        if amount is not None:
            amount = validate_rate_amount(
                amount, decimal_places=currency.decimal_places, label="Agreed daily rate"
            )
        item = RentalItem.objects.create(
            rental=rental, equipment=equipment, agreed_daily_rate=amount, currency=currency
        )
        save_hire_period(
            HirePeriod(rental_item=item, equipment=equipment, start_date=start_date, end_date=None)
        )
    return item


def _current_period(item: RentalItem, on: date) -> HirePeriod | None:
    """The hire working the item on ``on``: on a handover day the later start wins."""
    periods = list(
        HirePeriod.objects.select_for_update()
        .filter(rental_item=item, start_date__lte=on)
        .filter(Q(end_date__isnull=True) | Q(end_date__gte=on))
        .order_by("start_date", "uid")
    )
    return periods[-1] if periods else None


def hand_over_item(
    *,
    actor: AbstractBaseUser,
    item_uid: UUID,
    equipment_uid: UUID,
    from_date: date,
    notes: str = "",
) -> HirePeriod:
    """Let another machine (a replacement, or one that worked the item before) continue the item.

    The current machine's hire ends on ``from_date`` (the handover day both cover) and the
    new hire runs from that day until the rental ends, at the item's agreed price.
    """
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    item = RentalItem.objects.select_related("rental").filter(uid=item_uid).first()
    if item is None:
        raise NotFoundError("Rental item not found.", code=10501)
    with transaction.atomic(), acting_as(actor):
        _lock_rental_equipment(item.rental)
        equipment = _lock_equipment(uids=[equipment_uid])[0]
        rental = _get_rental(uid=item.rental.uid, lock=True)
        _require_active(rental)
        if not equipment.active:
            raise ValidationError(f"Equipment {equipment.code} is inactive.", code=10503)
        if type(from_date) is not date or from_date < rental.start_date:
            raise ValidationError("The handover date cannot precede the rental start.")
        if rental.items.exclude(pk=item.pk).filter(equipment=equipment).exists():
            raise ValidationError(f"Equipment {equipment.code} has its own line on this rental.")

        current = _current_period(item, from_date)
        if current is not None:
            if current.equipment_id == equipment.pk:
                raise ValidationError(f"Equipment {equipment.code} is already working this line.")
            if current.start_date > from_date:
                raise ValidationError("The handover date cannot precede the current machine's start.")
            end_hire_period(period=current, last_day=from_date)

        # A machine coming back to this line resumes after its own earlier hire.
        later = HirePeriod.objects.filter(rental_item=item, equipment=equipment, start_date__gte=from_date)
        if later.exists():
            raise ValidationError(f"Equipment {equipment.code} is already scheduled on this line.")
        own = (
            HirePeriod.objects.select_for_update()
            .filter(rental_item=item, equipment=equipment)
            .filter(Q(end_date__isnull=True) | Q(end_date__gte=from_date))
            .first()
        )
        if own is not None:
            # Its earlier hire still covers the day; end it before the new one starts.
            if own.start_date >= from_date:
                raise ValidationError(f"Equipment {equipment.code} is already working this line.")
            end_hire_period(period=own, last_day=from_date - timedelta(days=1))
        return save_hire_period(
            HirePeriod(
                rental_item=item,
                equipment=equipment,
                start_date=from_date,
                end_date=None,
                notes=notes.strip(),
            )
        )


def remove_item_equipment(*, actor: AbstractBaseUser, item_uid: UUID, equipment_uid: UUID) -> RentalItem:
    """Take a substitute off a line entirely; the machine it replaced continues the hire."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    item = RentalItem.objects.select_related("rental", "equipment").filter(uid=item_uid).first()
    if item is None:
        raise NotFoundError("Rental item not found.", code=10501)
    with transaction.atomic(), acting_as(actor):
        _lock_rental_equipment(item.rental)
        _get_rental(uid=item.rental.uid, lock=True)
        if item.equipment.uid == equipment_uid:
            raise ValidationError("The line's own machine cannot be removed.")
        periods = list(
            HirePeriod.objects.select_for_update()
            .filter(rental_item=item, equipment__uid=equipment_uid)
            .order_by("start_date")
        )
        if not periods:
            raise NotFoundError("Hire period not found.", code=10502)
        latest_end = periods[-1].end_date
        open_ended = any(period.end_date is None for period in periods)
        for period in periods:
            period.delete()
        # Give the removed machine's remaining days back to the previous machine.
        previous = (
            HirePeriod.objects.select_for_update()
            .filter(rental_item=item, start_date__lte=periods[0].start_date)
            .order_by("-start_date", "-uid")
            .first()
        )
        if previous is not None and previous.end_date is not None:
            previous.end_date = None if open_ended else max(previous.end_date, latest_end)
            save_hire_period(previous)
    return item
