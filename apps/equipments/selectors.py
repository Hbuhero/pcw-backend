"""Equipment identity, rate, downtime and interval availability selectors."""

from django.db.models import DateTimeField, Exists, OuterRef, Q, QuerySet, Subquery, Value
from django.utils import timezone

from apps.business_settings.models import Currency
from apps.core.exceptions import NotFoundError, ValidationError
from apps.equipments.availability import (
    availability_status_expression,
    current_availability_status_expression,
)
from apps.equipments.models import Equipment, EquipmentUnavailability
from apps.rentals.models import EquipmentAssignment


def get_equipment(uid, *, include_inactive=True) -> Equipment:
    rows = (
        Equipment.objects.select_related("created_by", "updated_by")
        .filter(uid=uid)
        .annotate(
            evaluated_availability_status=current_availability_status_expression(at=timezone.now()),
        )
    )
    if not include_inactive:
        rows = rows.filter(active=True)
    row = rows.first()
    if row is None:
        raise NotFoundError("Equipment not found", code=10100)
    return row


def equipments_queryset(filters: Q | None = None, *, include_inactive=False) -> QuerySet[Equipment]:
    rows = Equipment.objects.select_related("created_by", "updated_by").annotate(
        evaluated_availability_status=current_availability_status_expression(at=timezone.now()),
    )
    if not include_inactive:
        rows = rows.filter(active=True)
    return rows.filter(filters) if filters is not None else rows


def get_unavailability(uid) -> EquipmentUnavailability:
    row = EquipmentUnavailability.objects.select_related("equipments").filter(uid=uid).first()
    if row is None:
        raise NotFoundError("Equipment unavailability record not found", code=10101)
    return row


def unavailability_queryset(equipment_uid, date_from=None, date_to=None) -> QuerySet[EquipmentUnavailability]:
    """Return retained downtime records overlapping the supplied optional time bounds."""
    for bound in (date_from, date_to):
        if bound is not None and timezone.is_naive(bound):
            raise ValidationError("Unavailability bounds must be timezone-aware datetimes.")
    if date_from and date_to and date_to <= date_from:
        raise ValidationError("The date range must have a later end.")
    equipment = get_equipment(equipment_uid)
    rows = EquipmentUnavailability.objects.filter(equipment=equipment).select_related("equipments")

    # Include periods intersecting the requested window, including those starting earlier.
    if date_from:
        rows = rows.filter(Q(ended_at__isnull=True) | Q(ended_at__gt=date_from))
    if date_to:
        rows = rows.filter(started_at__lt=date_to)
    return rows


def _interval(start, until):
    if start is None or timezone.is_naive(start) or (until is not None and timezone.is_naive(until)):
        raise ValidationError("Availability bounds must be timezone-aware datetimes.")
    if until is not None and until <= start:
        raise ValidationError("Availability end must be later than start.")
    return start, until


def availability_queryset(start, until=None, *, filters: Q | None = None) -> QuerySet[Equipment]:
    """Evaluate [start, until), with an omitted end extending indefinitely.

    evaluated_availability_status describes downtime over the requested interval;
    available_for_assignment additionally checks lifecycle, price and commitments.
    Apply filters to the evaluated interval annotations.
    """
    start, until = _interval(start, until)

    # Resolve downtime, physical possession and working use extending beyond the start.
    blocks = EquipmentUnavailability.objects.filter(equipment_id=OuterRef("pk")).filter(
        Q(ended_at__isnull=True) | Q(ended_at__gt=start)
    )
    assignments = EquipmentAssignment.objects.filter(equipment_id=OuterRef("pk")).filter(
        Q(equipment_released_at__isnull=True) | Q(equipment_released_at__gt=start)
    )
    working_assignments = EquipmentAssignment.objects.filter(equipment_id=OuterRef("pk")).filter(
        Q(effective_until__isnull=True) | Q(effective_until__gt=start)
    )

    # Retain the initial machine's commitment while its rental and item remain active.
    contract_commitments = EquipmentAssignment.objects.filter(
        equipment_id=OuterRef("pk"),
        replaces_assignment__isnull=True,
        rental_item__status="ACTIVE",
        rental_item__rental__status="ACTIVE",
    )

    # Exclude intervals beginning at or after a finite, exclusive end.
    if until is not None:
        blocks = blocks.filter(started_at__lt=until)
        assignments = assignments.filter(effective_from__lt=until)
        working_assignments = working_assignments.filter(effective_from__lt=until)
        contract_commitments = contract_commitments.filter(effective_from__lt=until)

    # Require a current catalogue price in an active, supported currency.
    currencies = Currency.objects.filter(
        code=OuterRef("currency"),
        active=True,
        decimal_places__range=(0, 2),
    )
    has_rate = Q(daily_rate__isnull=False, currency__isnull=False) & ~Q(currency="")
    selectable_rate = has_rate & Q(daily_rate__gte=0) & Exists(currencies)

    # Return each reason independently before combining assignment eligibility.
    rows = equipments_queryset(include_inactive=True)
    rows = rows.annotate(
        evaluated_at=Value(start, output_field=DateTimeField()),
        evaluated_availability_status=availability_status_expression(blocks=blocks),
        operationally_ready=~Exists(blocks),
        physically_held=Exists(assignments),
        assigned=Exists(working_assignments),
        committed=Exists(contract_commitments),
        commitment_rental_number=Subquery(
            contract_commitments.order_by("-effective_from").values("rental_item__rental__number")[:1]
        ),
        current_unavailability_reason=Subquery(blocks.order_by("-started_at").values("reason")[:1]),
        current_rental_number=Subquery(
            assignments.order_by("-effective_from").values("rental_item__rental__number")[:1]
        ),
        current_rental_item_uid=Subquery(
            assignments.order_by("-effective_from").values("rental_item__uid")[:1]
        ),
        current_equipment_assignment_uid=Subquery(assignments.order_by("-effective_from").values("uid")[:1]),
        has_rate=has_rate,
        rate_selectable=selectable_rate,
        available_for_assignment=(
            ~Exists(blocks)
            & ~Exists(assignments)
            & ~Exists(working_assignments)
            & ~Exists(contract_commitments)
            & selectable_rate
            & Q(active=True)
        ),
    )

    # Apply status filters after evaluating the requested interval.
    if filters is not None:
        rows = rows.filter(filters)
    return rows.order_by("code")


def get_availability(equipment_uid, start, until=None) -> Equipment:
    row = availability_queryset(start, until, filters=Q(uid=equipment_uid)).first()
    if row is None:
        raise NotFoundError("Equipment not found", code=10100)
    return row
