"""Authorize, lock and change rental agreements through explicit operations."""

from collections.abc import Sequence
from datetime import date, datetime, time
from decimal import Decimal
from typing import NotRequired, TypedDict
from uuid import UUID

from django.apps import apps
from django.contrib.auth.models import AbstractBaseUser
from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.business_settings.models import Currency
from apps.core.business import require_permission
from apps.core.context import acting_as
from apps.core.exceptions import NotFoundError, ValidationError
from apps.core.validators import validate_rate_amount
from apps.customers.models import Customer
from apps.equipments.models import Equipment
from apps.equipments.selectors import availability_queryset
from apps.rentals.enums import OperatorPaymentModeChoices, RentalPeriodChoices, RentalStatusChoices
from apps.rentals.models import EquipmentAssignment, Rental, RentalItem
from apps.rentals.permissions import MANAGE_RENTALS, REPLACE_RENTAL_EQUIPMENT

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
    if period_type not in RentalPeriodChoices.values():
        raise ValidationError("Select a supported rental period.")
    if operator_payment_mode not in OperatorPaymentModeChoices.values():
        raise ValidationError("Select a supported operator payment mode.")
    if type(start_date) is not date:
        raise ValidationError("Supply a rental start date.")
    if period_type == RentalPeriodChoices.FIXED.value:
        if type(planned_end_date) is not date or planned_end_date < start_date:
            raise ValidationError("A fixed rental requires an end date on or after its start.")
    elif planned_end_date is not None:
        raise ValidationError("An open-ended rental cannot have a planned end date.")


def _rental_start_time(start_date: date) -> datetime:
    return timezone.make_aware(datetime.combine(start_date, time.min), timezone.get_default_timezone())


def _lock_equipment(*, uids: Sequence[UUID]) -> list[Equipment]:
    rows = list(Equipment.objects.select_for_update().filter(uid__in=uids).order_by("pk"))
    if len(rows) != len(set(uids)):
        raise NotFoundError("One or more equipment records were not found.", code=10100)
    return rows


def _validate_allocation(
    *,
    equipment: Equipment,
    start: datetime,
    exclude_rental_id: int | None = None,
) -> None:
    # Treat planned end as a forecast, never as evidence of physical return.
    eligible = availability_queryset(
        start=start,
        exclude_rental_id=exclude_rental_id,
        filters=Q(pk=equipment.pk, available_for_assignment=True),
    ).exists()
    if not eligible:
        raise ValidationError(f"Equipment {equipment.code} is unavailable for this rental.", code=10503)


def _get_currency(*, code: str | None) -> Currency:
    currency = Currency.objects.filter(code=(code or "").strip().upper(), active=True).first()
    if currency is None:
        raise ValidationError("Select an active currency for the agreed price.")
    return currency


def _validate_item_allocation(*, equipment: Equipment, item: RentalItem, start: datetime) -> None:
    """Exclude this item while retaining other commitments within its agreement."""
    _validate_allocation(equipment=equipment, start=start, exclude_rental_id=item.rental_id)
    other_items = RentalItem.all_objects.filter(
        rental_id=item.rental_id,
        original_equipment=equipment,
    ).exclude(pk=item.pk)
    if other_items.exists():
        raise ValidationError("This equipment is an original contracted item on the same rental.")
    other_holds = (
        EquipmentAssignment.all_objects.filter(
            equipment=equipment,
            rental_item__rental_id=item.rental_id,
        )
        .exclude(rental_item=item)
        .filter(Q(equipment_released_at__isnull=True) | Q(equipment_released_at__gt=start))
    )
    if other_holds.exists():
        raise ValidationError("Another item on this rental still holds or reserves this machine.")


def _validate_activity_integration(*, rental: Rental) -> None:
    """Reject changes that would rewrite existing operational evidence."""
    WorkEntry = apps.get_model("workdays", "WorkEntry")
    if WorkEntry.objects.filter(
        planned_work_day__rental_item__rental=rental, voided_at__isnull=True
    ).exists():
        raise ValidationError("This rental has recorded work; only an explicit period extension is allowed.")
    BreakdownIncident = apps.get_model("breakdowns", "BreakdownIncident")
    if BreakdownIncident.objects.filter(
        source_work_entry__planned_work_day__rental_item__rental=rental
    ).exists():
        raise ValidationError("This rental has incident history that must be retained.")


def create_rental(
    *,
    actor: AbstractBaseUser,
    customer_uid: UUID,
    site_name: str,
    period_type: str,
    start_date: date,
    operator_payment_mode: str,
    items: Sequence[NewRentalItem],
    planned_end_date: date | None = None,
    site_address: str | None = "",
    notes: str | None = "",
) -> Rental:
    """Create an agreement atomically; callers supply required fields and typed item dictionaries."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    normalized_site = _validate_site_name(site_name)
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
    start = _rental_start_time(start_date)

    with transaction.atomic(), acting_as(actor):
        equipment_rows = _lock_equipment(uids=equipment_uids)
        equipment_by_uid = {row.uid: row for row in equipment_rows}
        customer = _get_customer(uid=customer_uid)

        # Validate every item before creating the agreement or any reservation.
        prepared_items = []
        for item in items:
            equipment = equipment_by_uid[item["equipment_uid"]]
            _validate_allocation(equipment=equipment, start=start)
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
            if agreed_daily_rate is None and amount is not None:
                if currency.code != (equipment.currency or "").strip().upper():
                    raise ValidationError("A copied catalogue price must retain its catalogue currency.")
            if amount is not None:
                amount = validate_rate_amount(
                    amount,
                    decimal_places=currency.decimal_places,
                    label="Agreed daily rate",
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
                rental=rental,
                original_equipment=equipment,
                agreed_daily_rate=amount,
                currency=currency,
            )
            EquipmentAssignment.objects.create(
                rental_item=item,
                equipment=equipment,
                effective_from=start,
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
    """Patch supplied metadata and existing items; dictionary keys identify supplied price fields."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    if supplied_fields - AGREEMENT_FIELDS:
        raise ValidationError("Unsupported rental update fields.")
    if len({item["uid"] for item in items}) != len(items):
        raise ValidationError("Each rental item may be updated only once.")
    existing = _get_rental(uid=uid)

    with transaction.atomic(), acting_as(actor):
        equipment_uids = list(existing.items.values_list("original_equipment__uid", flat=True))
        equipment_rows = _lock_equipment(uids=equipment_uids)
        rental = _get_rental(uid=uid, lock=True)
        if rental.status == RentalStatusChoices.CANCELLED.value:
            raise ValidationError("A cancelled rental cannot be edited.")

        # Compare agreement terms before applying the supplied changes.
        customer = rental.customer
        if "customer_uid" in supplied_fields:
            customer = _get_customer(uid=customer_uid)
        start_changed = "start_date" in supplied_fields and start_date != rental.start_date
        terms_changed = (
            customer.pk != rental.customer_id
            or start_changed
            or ("period_type" in supplied_fields and period_type != rental.period_type)
            or ("planned_end_date" in supplied_fields and planned_end_date != rental.planned_end_date)
            or (
                "operator_payment_mode" in supplied_fields
                and operator_payment_mode != rental.operator_payment_mode
            )
        )
        if terms_changed:
            if rental.status != RentalStatusChoices.ACTIVE.value:
                raise ValidationError("Agreement terms cannot change after work or closure.")
            _validate_activity_integration(rental=rental)

        # Validate a complete proposed agreement while preserving omitted fields.
        rental.customer = customer
        if "site_name" in supplied_fields:
            rental.site_name = _validate_site_name(site_name)
        if "site_address" in supplied_fields:
            rental.site_address = (site_address or "").strip()
        if "period_type" in supplied_fields:
            rental.period_type = period_type
        if "start_date" in supplied_fields:
            rental.start_date = start_date
        if "planned_end_date" in supplied_fields:
            rental.planned_end_date = planned_end_date
        if "operator_payment_mode" in supplied_fields:
            rental.operator_payment_mode = operator_payment_mode
        if "notes" in supplied_fields:
            rental.notes = (notes or "").strip()
        _validate_terms(
            period_type=rental.period_type,
            start_date=rental.start_date,
            planned_end_date=rental.planned_end_date,
            operator_payment_mode=rental.operator_payment_mode,
        )

        if start_changed:
            assignments = EquipmentAssignment.all_objects.filter(rental_item__rental=rental)
            if assignments.filter(
                Q(replaces_assignment__isnull=False)
                | Q(effective_until__isnull=False)
                | Q(equipment_released_at__isnull=False)
            ).exists():
                raise ValidationError("The start date cannot change after an assignment transition.")
            start = _rental_start_time(rental.start_date)
            for equipment in equipment_rows:
                _validate_allocation(equipment=equipment, start=start, exclude_rental_id=rental.pk)
            for assignment in assignments:
                assignment.effective_from = start
                assignment.save(update_fields=["effective_from"])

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
                    amount,
                    decimal_places=currency.decimal_places,
                    label="Agreed daily rate",
                )
            if amount == item.agreed_daily_rate and currency.code == item.currency_id:
                continue

            # TODO(invoice): Reject changes to agreed_daily_rate or currency when a
            # FINALISED invoice references this rental item. Implement the check with
            # invoice finalisation under the same rental lock.
            item.agreed_daily_rate = amount
            item.currency = currency
            item.save(update_fields=["agreed_daily_rate", "currency"])
        rental.save()
    return rental


def cancel_rental(*, actor: AbstractBaseUser, uid: UUID, reason: str) -> Rental:
    """Cancel before work/documents and retain any physical hold already begun."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    normalized_reason = reason.strip()
    if not normalized_reason:
        raise ValidationError("Supply a cancellation reason.")
    existing = _get_rental(uid=uid)

    with transaction.atomic(), acting_as(actor):
        equipment_uids = list(
            EquipmentAssignment.all_objects.filter(rental_item__rental=existing)
            .values_list("equipment__uid", flat=True)
            .distinct()
        )
        _lock_equipment(uids=equipment_uids)
        rental = _get_rental(uid=uid, lock=True)
        if rental.status != RentalStatusChoices.ACTIVE.value:
            raise ValidationError("Only an active rental can be cancelled.")
        _validate_activity_integration(rental=rental)

        now = timezone.now()
        for assignment in EquipmentAssignment.all_objects.filter(
            rental_item__rental=rental, effective_until__isnull=True
        ):
            assignment.effective_until = max(now, assignment.effective_from)
            assignment.end_notes = normalized_reason
            assignment.save(update_fields=["effective_until", "end_notes"])
        rental.status = RentalStatusChoices.CANCELLED.value
        rental.cancelled_at = now
        rental.cancellation_reason = normalized_reason
        rental.save(update_fields=["status", "cancelled_at", "cancellation_reason"])
    return rental


def release_rental_equipment(
    *,
    actor: AbstractBaseUser,
    assignment_uid: UUID,
    released_at: datetime,
) -> EquipmentAssignment:
    """Record a physical return without changing repair status or other commitments."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    if not isinstance(released_at, datetime) or timezone.is_naive(released_at):
        raise ValidationError("Release time must be a timezone-aware datetime.")
    if released_at > timezone.now():
        raise ValidationError("A physical return cannot be recorded in the future.")
    existing = (
        EquipmentAssignment.objects.select_related("equipment", "rental_item__rental")
        .filter(uid=assignment_uid)
        .first()
    )
    if existing is None:
        raise NotFoundError("Equipment assignment not found.", code=10502)

    with transaction.atomic(), acting_as(actor):
        _lock_equipment(uids=[existing.equipment.uid])
        _get_rental(uid=existing.rental_item.rental.uid, lock=True)
        assignment = EquipmentAssignment.objects.select_for_update().get(pk=existing.pk)
        if assignment.effective_until is None or released_at < assignment.effective_until:
            raise ValidationError("Release requires an ended interval and cannot precede its end.")
        if assignment.equipment_released_at is not None:
            raise ValidationError("This physical return has already been recorded.")

        # One return closes this item's earlier unreleased intervals for the same machine.
        held_intervals = list(
            EquipmentAssignment.all_objects.filter(
                rental_item_id=assignment.rental_item_id,
                equipment_id=assignment.equipment_id,
                equipment_released_at__isnull=True,
                effective_from__lte=released_at,
            ).order_by("effective_from", "pk")
        )
        if any(row.effective_until is None or row.effective_until > released_at for row in held_intervals):
            raise ValidationError("The equipment is still performing work at the requested release time.")
        for held_interval in held_intervals:
            held_interval.equipment_released_at = released_at
            held_interval.save(update_fields=["equipment_released_at"])
        assignment.refresh_from_db()
    return assignment


def complete_rental(*, actor: AbstractBaseUser, uid: UUID, completed_on: date) -> Rental:
    """Reserve the explicit lifecycle API until workday closure checks are implemented."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    _get_rental(uid=uid)
    raise ValidationError(
        "Completion remains blocked until authoritative billing eligibility is implemented.", code=10504
    )


def replace_rental_equipment(
    *,
    actor: AbstractBaseUser,
    item_uid: UUID,
    current_assignment_uid: UUID,
    breakdown_uid: UUID,
    replacement_equipment_uid: UUID,
    effective_at: datetime,
    reason: str,
) -> EquipmentAssignment:
    """Hand work to a substitute while retaining the agreement and physical holds."""
    require_permission(actor=actor, permission=REPLACE_RENTAL_EQUIPMENT)
    if not reason.strip() or timezone.is_naive(effective_at) or effective_at > timezone.now():
        raise ValidationError("Supply a reason and timezone-aware, nonfuture handover time.")
    item = RentalItem.objects.select_related("rental", "original_equipment").filter(uid=item_uid).first()
    current = EquipmentAssignment.objects.filter(uid=current_assignment_uid, rental_item=item).first()
    replacement = Equipment.objects.filter(uid=replacement_equipment_uid, active=True).first()
    if item is None or current is None or replacement is None:
        raise NotFoundError("Select an existing item, assignment and active substitute.")
    BreakdownIncident = apps.get_model("breakdowns", "BreakdownIncident")
    WorkEntry = apps.get_model("workdays", "WorkEntry")
    with transaction.atomic(), acting_as(actor):
        _lock_equipment(
            uids=[
                item.original_equipment.uid,
                replacement.uid,
                Equipment.objects.get(pk=current.equipment_id).uid,
            ]
        )
        rental = _get_rental(uid=item.rental.uid, lock=True)
        incident = BreakdownIncident.objects.select_for_update().filter(uid=breakdown_uid).first()
        current = EquipmentAssignment.objects.select_for_update().get(pk=current.pk)
        if incident is None or incident.source_work_entry.planned_work_day.rental_item_id != item.pk:
            raise ValidationError("The incident must belong to the selected rental item.")
        if rental.status != "ACTIVE" or current.effective_until is not None:
            raise ValidationError("Replacement requires an active rental and current assignment.")
        if incident.equipment_id != current.equipment_id or replacement.pk in (
            item.original_equipment_id,
            incident.equipment_id,
        ):
            raise ValidationError("Select a substitute different from the original and failed performer.")
        if effective_at <= current.effective_from or effective_at <= incident.occurred_at:
            raise ValidationError("Handover must follow the assignment start and breakdown.")
        if (
            WorkEntry.objects.filter(
                assignment=current, voided_at__isnull=True, work_date__gte=timezone.localdate(effective_at)
            )
            .exclude(pk=incident.source_work_entry_id)
            .exists()
        ):
            raise ValidationError(
                "Recorded date-only work overlaps this handover. Correct its attribution first."
            )
        _validate_item_allocation(equipment=replacement, item=item, start=effective_at)
        current.effective_until = effective_at
        current.end_notes = reason.strip()
        current.save()
        return EquipmentAssignment.objects.create(
            rental_item=item,
            equipment=replacement,
            breakdown=incident,
            replaces_assignment=current,
            effective_from=effective_at,
            reason=reason.strip(),
        )


def end_rental_replacement(
    *,
    actor: AbstractBaseUser,
    assignment_uid: UUID,
    effective_at: datetime,
    return_to_original: bool,
    end_notes: str = "",
) -> EquipmentAssignment:
    """Return the performer role explicitly; physical possession stays independent."""
    require_permission(actor=actor, permission=REPLACE_RENTAL_EQUIPMENT)
    if not end_notes.strip() or timezone.is_naive(effective_at) or effective_at > timezone.now():
        raise ValidationError("Supply a reason and timezone-aware, nonfuture end time.")
    previous = (
        EquipmentAssignment.objects.select_related(
            "equipment", "rental_item__original_equipment", "rental_item__rental"
        )
        .filter(uid=assignment_uid)
        .first()
    )
    if previous is None:
        raise NotFoundError("Assignment not found.", code=10502)
    WorkEntry = apps.get_model("workdays", "WorkEntry")
    with transaction.atomic(), acting_as(actor):
        original = previous.rental_item.original_equipment
        _lock_equipment(uids=[original.uid, previous.equipment.uid])
        rental = _get_rental(uid=previous.rental_item.rental.uid, lock=True)
        assignment = EquipmentAssignment.objects.select_for_update().get(pk=previous.pk)
        if assignment.replaces_assignment_id is None or assignment.effective_until is not None:
            raise ValidationError("Select a current replacement assignment.")
        if effective_at <= assignment.effective_from:
            raise ValidationError("Assignment end must follow its start.")
        if rental.status == "ACTIVE" and not return_to_original:
            raise ValidationError(
                "An active rental requires an explicit successor; choose return to original."
            )
        if WorkEntry.objects.filter(
            assignment=assignment, voided_at__isnull=True, work_date__gte=timezone.localdate(effective_at)
        ).exists():
            raise ValidationError("Recorded work overlaps the handover date. Review its attribution first.")
        if return_to_original:
            _validate_item_allocation(equipment=original, item=assignment.rental_item, start=effective_at)
        assignment.effective_until = effective_at
        assignment.end_notes = end_notes.strip()
        assignment.save()
        if return_to_original:
            EquipmentAssignment.objects.create(
                rental_item=assignment.rental_item,
                equipment=original,
                replaces_assignment=assignment,
                effective_from=effective_at,
                reason=end_notes.strip(),
            )
        return assignment


def extend_rental(*, actor: AbstractBaseUser, uid: UUID, planned_end_date: date, reason: str) -> Rental:
    """Extend a fixed agreement without changing its prices or recorded work."""
    require_permission(actor=actor, permission=MANAGE_RENTALS)
    if not reason.strip():
        raise ValidationError("Explain the rental extension.")
    previous = _get_rental(uid=uid)
    with transaction.atomic(), acting_as(actor):
        equipment_uids = list(previous.items.values_list("original_equipment__uid", flat=True))
        _lock_equipment(uids=equipment_uids)
        rental = _get_rental(uid=uid, lock=True)
        if rental.status != "ACTIVE" or rental.period_type != "FIXED":
            raise ValidationError("Only active fixed rentals can be extended.")
        if planned_end_date <= rental.planned_end_date:
            raise ValidationError("The extended end must follow the current planned end.")
        rental.planned_end_date = planned_end_date
        rental.notes = (rental.notes + "\nExtension: " + reason.strip()).strip()
        rental.save()
        return rental
