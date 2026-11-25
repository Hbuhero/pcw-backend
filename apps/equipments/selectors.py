"""Equipment identity, rate, downtime and interval availability selectors."""

from datetime import date, datetime, timedelta

from django.apps import apps
from django.db.models import (
    CharField,
    DateTimeField,
    Exists,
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


def _local_dates(start: datetime, until: datetime | None) -> tuple[date, date | None]:
    """Inclusive business dates touched by [start, until); hires are recorded in dates."""
    zone = timezone.get_default_timezone()
    first = timezone.localtime(start, zone).date()
    last = timezone.localtime(until - timedelta(microseconds=1), zone).date() if until else None
    return first, last


def _with_rental_availability(
    rows: QuerySet[Equipment],
    *,
    start: datetime,
    until: datetime | None,
    exclude_rental_id: int | None,
) -> QuerySet[Equipment]:
    """Annotate hire periods overlapping the window's dates, and the one covering its first day."""
    if not apps.is_installed("apps.rentals"):
        return rows.annotate(
            hired=Value(False),
            on_hire=Value(False),
            hire_rental_number=Value(None, output_field=CharField()),
            current_rental_number=Value(None, output_field=CharField()),
            current_rental_item_uid=Value(None, output_field=UUIDField()),
            current_hire_period_uid=Value(None, output_field=UUIDField()),
        )

    # Resolve the optional rental model without a startup callback or circular import.
    HirePeriod = apps.get_model("rentals", "HirePeriod")
    first, last = _local_dates(start, until)
    periods = HirePeriod.objects.filter(equipment_id=OuterRef("pk")).filter(
        Q(end_date__isnull=True) | Q(end_date__gte=first)
    )
    if last is not None:
        periods = periods.filter(start_date__lte=last)
    if exclude_rental_id is not None:
        periods = periods.exclude(rental_item__rental_id=exclude_rental_id)
    current = periods.filter(start_date__lte=first).order_by("-start_date")
    return rows.annotate(
        hired=Exists(periods),
        on_hire=Exists(current),
        hire_rental_number=Subquery(
            periods.order_by("start_date").values("rental_item__rental__reference")[:1]
        ),
        current_rental_number=Subquery(current.values("rental_item__rental__reference")[:1]),
        current_rental_item_uid=Subquery(current.values("rental_item__uid")[:1]),
        current_hire_period_uid=Subquery(current.values("uid")[:1]),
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
    hired means another hire period overlaps its dates. available_for_assignment
    combines lifecycle, hire and downtime independently of price.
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
    ).annotate(available_for_assignment=Q(operationally_ready=True, hired=False, active=True))

    # Apply status filters after evaluating the requested interval.
    if filters is not None:
        rows = rows.filter(filters)
    return rows.order_by("code")


def get_availability(equipment_uid, start, until=None) -> Equipment:
    row = availability_queryset(start, until, filters=Q(uid=equipment_uid)).first()
    if row is None:
        raise NotFoundError("Equipment not found", code=10100)
    return row
