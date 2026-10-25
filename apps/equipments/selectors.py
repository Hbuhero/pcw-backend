"""Equipment identity, rate, downtime and interval availability selectors."""

from datetime import datetime, time

from django.apps import apps
from django.db.models import (
    CharField,
    DateTimeField,
    Exists,
    F,
    OuterRef,
    Q,
    QuerySet,
    Subquery,
    UUIDField,
    Value,
)
from django.utils import timezone

from apps.business_settings.models import Currency
from apps.core.exceptions import NotFoundError, ValidationError
from apps.equipments.availability import (
    availability_status_expression,
    current_availability_status_expression,
)
from apps.equipments.models import Equipment, EquipmentUnavailability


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
    row = EquipmentUnavailability.objects.select_related("equipment").filter(uid=uid).first()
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
    rows = EquipmentUnavailability.objects.filter(equipment=equipment).select_related("equipment")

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


def _with_rental_availability(
    rows: QuerySet[Equipment],
    *,
    start: datetime,
    until: datetime | None,
    exclude_rental_id: int | None,
) -> QuerySet[Equipment]:
    """Annotate current possession and reservations across [start, until)."""
    if not apps.is_installed("apps.rentals"):
        return rows.annotate(
            physically_held=Value(False),
            assigned=Value(False),
            committed=Value(False),
            allocation_conflict=Value(False),
            commitment_rental_number=Value(None, output_field=CharField()),
            current_rental_number=Value(None, output_field=CharField()),
            current_rental_item_uid=Value(None, output_field=UUIDField()),
            current_equipment_assignment_uid=Value(None, output_field=UUIDField()),
        )

    # Resolve optional rental models without a startup callback or circular import.
    EquipmentAssignment = apps.get_model("rentals", "EquipmentAssignment")
    RentalItem = apps.get_model("rentals", "RentalItem")
    assignments = EquipmentAssignment.all_objects.filter(equipment_id=OuterRef("pk")).exclude(
        rental_item__rental__status="CANCELLED",
        effective_from__gt=F("rental_item__rental__cancelled_at"),
    )
    commitments = RentalItem.all_objects.filter(
        original_equipment_id=OuterRef("pk"),
        rental__status="ACTIVE",
    )
    if exclude_rental_id is not None:
        assignments = assignments.exclude(rental_item__rental_id=exclude_rental_id)
        commitments = commitments.exclude(rental_id=exclude_rental_id)

    # Count possession only after an assignment starts, until its actual return.
    holds = assignments.filter(effective_from__lte=start).filter(
        Q(equipment_released_at__isnull=True) | Q(equipment_released_at__gt=start)
    )
    working = assignments.filter(effective_from__lte=start).filter(
        Q(effective_until__isnull=True) | Q(effective_until__gt=start)
    )

    # Reserve future assignments too; a planned end is not a physical return.
    conflicts = assignments.filter(Q(equipment_released_at__isnull=True) | Q(equipment_released_at__gt=start))
    if until is not None:
        conflicts = conflicts.filter(effective_from__lt=until)
        local_end = timezone.localtime(until, timezone.get_default_timezone())
        if local_end.time() == time.min:
            commitments = commitments.filter(rental__start_date__lt=local_end.date())
        else:
            commitments = commitments.filter(rental__start_date__lte=local_end.date())

    current_holds = holds.order_by("-effective_from", "-pk")
    return rows.annotate(
        physically_held=Exists(holds),
        assigned=Exists(working),
        committed=Exists(commitments),
        allocation_conflict=Exists(conflicts),
        commitment_rental_number=Subquery(
            commitments.order_by("rental__start_date", "pk").values("rental__reference")[:1]
        ),
        current_rental_number=Subquery(current_holds.values("rental_item__rental__reference")[:1]),
        current_rental_item_uid=Subquery(current_holds.values("rental_item__uid")[:1]),
        current_equipment_assignment_uid=Subquery(current_holds.values("uid")[:1]),
    )


def availability_queryset(
    start: datetime,
    until: datetime | None = None,
    *,
    filters: Q | None = None,
    exclude_rental_id: int | None = None,
) -> QuerySet[Equipment]:
    """Evaluate [start, until), with an omitted end extending indefinitely.

    evaluated_availability_status describes downtime over the requested interval;
    available_for_assignment checks lifecycle and commitments independently of price.
    Apply filters to the evaluated interval annotations.
    """
    start, until = _interval(start, until)

    # Resolve operational blocks over the requested interval.
    blocks = EquipmentUnavailability.objects.filter(equipment_id=OuterRef("pk")).filter(
        Q(ended_at__isnull=True) | Q(ended_at__gt=start)
    )
    # Exclude intervals beginning at or after a finite, exclusive end.
    if until is not None:
        blocks = blocks.filter(started_at__lt=until)

    # Report catalogue readiness without forbidding an agreed or unresolved item price.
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
        current_unavailability_reason=Subquery(blocks.order_by("-started_at").values("reason")[:1]),
        has_rate=has_rate,
        rate_selectable=selectable_rate,
    )
    rows = _with_rental_availability(
        rows,
        start=start,
        until=until,
        exclude_rental_id=exclude_rental_id,
    ).annotate(
        available_for_assignment=Q(
            operationally_ready=True,
            allocation_conflict=False,
            committed=False,
            active=True,
        )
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
