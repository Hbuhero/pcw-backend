"""Read a rental's work sheet for a date range, ready for the sheet, report and invoice."""

from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import UUID

from django.contrib.auth.models import AbstractBaseUser
from django.db.models import Exists, OuterRef, Q, QuerySet, Subquery
from django.db.models.functions import Greatest
from django.utils import timezone

from apps.core.business import require_permission
from apps.core.exceptions import ValidationError
from apps.core.hooks import policy
from apps.equipments.models import EquipmentUnavailability
from apps.rentals.enums import RentalStatusChoices
from apps.rentals.models import HirePeriod, Rental, RentalItem
from apps.rentals.selectors import get_rental
from apps.worksheets.enums import BILLABLE_MARKS
from apps.worksheets.models import (
    DayMark,
    DayRemark,
    ExtraHours,
    LowbedTrip,
    OffHire,
    SiteMove,
    UnitReturn,
    Worksheet,
)
from apps.worksheets.permissions import VIEW_WORKDAYS

MAX_RANGE_DAYS = 1100


@dataclass
class SheetUnit:
    """A machine that worked a line, in the order it joined."""

    equipment_uid: UUID
    code: str
    name: str
    start_date: date
    end_date: date | None
    own: bool
    active: bool
    returned_on: date | None


@dataclass
class SheetLine:
    item_uid: UUID
    equipment_uid: UUID
    code: str
    name: str
    daily_rate: Decimal | None
    currency: str
    extra_hour_rate: Decimal | None
    units: list[SheetUnit] = field(default_factory=list)


@dataclass
class SheetView:
    rental: Rental
    revision: int
    vat_percent: int
    currency: str
    date_from: date
    date_to: date
    lines: list[SheetLine]
    marks: list
    extra_hours: list
    remarks: list
    site_moves: list
    off_hires: list
    trips: list
    sites: list[str]


def line_units(item: RentalItem, periods: list[HirePeriod], returns: dict, today: date) -> list[SheetUnit]:
    """Group an item's hire periods by machine; the latest-starting hire covering today is active."""
    periods = sorted(periods, key=lambda row: (row.start_date, str(row.uid)))
    covering = [
        row for row in periods if row.start_date <= today and (row.end_date is None or today <= row.end_date)
    ]
    current = covering[-1].equipment_id if covering else None
    units: dict[int, SheetUnit] = {}
    for period in periods:
        unit = units.get(period.equipment_id)
        if unit is None:
            units[period.equipment_id] = SheetUnit(
                equipment_uid=period.equipment.uid,
                code=period.equipment.code,
                name=period.equipment.name,
                start_date=period.start_date,
                end_date=period.end_date,
                own=period.equipment_id == item.equipment_id,
                active=period.equipment_id == current,
                returned_on=returns.get((item.pk, period.equipment_id)),
            )
        else:
            unit.end_date = (
                None
                if unit.end_date is None or period.end_date is None
                else max(unit.end_date, period.end_date)
            )
    ordered = list(units.values())
    # The line's own machine is always the first column, even when a substitute started first.
    ordered.sort(key=lambda unit: (not unit.own, unit.start_date))
    return ordered


def worksheet_view(*, actor: AbstractBaseUser, rental_uid: UUID, date_from: date, date_to: date) -> SheetView:
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    if date_to < date_from:
        raise ValidationError("The end date cannot precede the start date.")
    if (date_to - date_from).days > MAX_RANGE_DAYS:
        raise ValidationError("Choose a range of at most three years.")
    rental = get_rental(actor=actor, uid=rental_uid)
    today = timezone.localdate()

    items = list(
        rental.items.select_related("equipment", "currency", "sheet_terms").order_by("created_at", "uid")
    )
    periods = list(
        HirePeriod.objects.filter(rental_item__rental=rental)
        .select_related("equipment")
        .order_by("start_date")
    )
    returns = {
        (row.rental_item_id, row.equipment_id): row.returned_on
        for row in UnitReturn.objects.filter(rental_item__rental=rental)
    }
    lines = []
    for item in items:
        terms = getattr(item, "sheet_terms", None)
        lines.append(
            SheetLine(
                item_uid=item.uid,
                equipment_uid=item.equipment.uid,
                code=item.equipment.code,
                name=item.equipment.name,
                daily_rate=item.agreed_daily_rate,
                currency=item.currency_id,
                extra_hour_rate=terms.extra_hour_rate if terms else None,
                units=line_units(
                    item, [row for row in periods if row.rental_item_id == item.pk], returns, today
                ),
            )
        )

    in_range = Q(work_date__range=(date_from, date_to))
    of_rental = Q(rental_item__rental=rental)
    site_moves = list(
        SiteMove.objects.filter(of_rental, moved_on__lte=date_to).select_related("rental_item", "equipment")
    )
    sites = sorted(
        {row.site_name for row in site_moves} | ({rental.site_name} if rental.site_name else set()),
        key=str.lower,
    )
    worksheet = Worksheet.objects.filter(rental=rental).first()
    return SheetView(
        rental=rental,
        revision=worksheet.revision if worksheet else 0,
        vat_percent=int(policy("WORKSHEET_VAT_PERCENT", 18)),
        currency=items[0].currency_id if items else "TZS",
        date_from=date_from,
        date_to=date_to,
        lines=lines,
        marks=list(DayMark.objects.filter(of_rental & in_range).select_related("rental_item", "equipment")),
        extra_hours=list(ExtraHours.objects.filter(of_rental & in_range).select_related("rental_item")),
        remarks=list(DayRemark.objects.filter(rental=rental).filter(in_range).select_related("rental_item")),
        site_moves=site_moves,
        off_hires=list(OffHire.objects.filter(of_rental).select_related("rental_item")),
        trips=list(
            LowbedTrip.objects.filter(rental=rental, trip_date__range=(date_from, date_to)).select_related(
                "equipment"
            )
        ),
        sites=sites,
    )


# ── Every sheet (the register) ───────────────────────────────────────────────


def worksheets_queryset(
    *, actor: AbstractBaseUser, search: str | None = None, status: str | None = None
) -> QuerySet[Rental]:
    """The rentals that have a sheet to open: active ones, and closed ones with recorded work."""
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    of_line = Q(rental_item__rental=OuterRef("pk"))
    marks = DayMark.objects.filter(of_line).order_by("-work_date").values("work_date")
    hours = ExtraHours.objects.filter(of_line).order_by("-work_date").values("work_date")
    trips = LowbedTrip.objects.filter(rental=OuterRef("pk")).order_by("-trip_date").values("trip_date")
    rows = (
        Rental.objects.select_related("customer")
        .prefetch_related("items__equipment")
        # PostgreSQL's GREATEST skips nulls: null only when nothing is recorded.
        .annotate(last_work_on=Greatest(Subquery(marks[:1]), Subquery(hours[:1]), Subquery(trips[:1])))
        .filter(Q(status=RentalStatusChoices.ACTIVE.value) | Q(last_work_on__isnull=False))
    )
    if status:
        rows = rows.filter(status=status)
    if term := (search or "").strip():
        on_line = RentalItem.objects.filter(rental=OuterRef("pk")).filter(
            Q(equipment__code__icontains=term) | Q(equipment__name__icontains=term)
        )
        rows = rows.filter(
            Q(reference__icontains=term)
            | Q(customer__name__icontains=term)
            | Q(site_name__icontains=term)
            | Exists(on_line)
        )
    return rows


# ── One day across every rental (the dashboard) ──────────────────────────────


def _covering(day: date) -> Q:
    return Q(start_date__lte=day) & (Q(end_date__isnull=True) | Q(end_date__gte=day))


def working_equipment_count(*, actor: AbstractBaseUser, day: date) -> int:
    """Distinct machines that worked: a billable mark, or hours on a line with no billable mark.

    Hours belong to the line, so they count for the machine on hire there that day.
    """
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    marks = DayMark.objects.filter(work_date=day, mark__in=BILLABLE_MARKS)
    on_line = HirePeriod.objects.filter(_covering(day), rental_item=OuterRef("rental_item")).order_by(
        "-start_date", "-uid"
    )
    by_the_hour = (
        ExtraHours.objects.filter(work_date=day)
        .exclude(Exists(marks.filter(rental_item=OuterRef("rental_item"))))
        .annotate(machine=Subquery(on_line.values("equipment")[:1]))
        .filter(machine__isnull=False)
    )
    return len({*marks.values_list("equipment", flat=True), *by_the_hour.values_list("machine", flat=True)})


def day_marks_queryset(*, actor: AbstractBaseUser, day: date) -> QuerySet[DayMark]:
    """The day's marks on every sheet, each with its line's extra hours."""
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    extra = ExtraHours.objects.filter(rental_item=OuterRef("rental_item"), work_date=day)
    return (
        DayMark.objects.filter(work_date=day, rental_item__rental__deleted=False)
        .select_related("rental_item__rental__customer", "equipment")
        .annotate(line_extra_hours=Subquery(extra.values("hours")[:1]))
    )


def unmarked_lines_queryset(*, actor: AbstractBaseUser, day: date) -> QuerySet[RentalItem]:
    """Lines on hire that day with no mark or hours yet: not filled in, or simply no work.

    A line is not expected to be marked while it is off hire, or when every machine
    covering it was down for the whole day.
    """
    require_permission(actor=actor, permission=VIEW_WORKDAYS)
    if day > timezone.localdate():
        return RentalItem.objects.none()
    start = timezone.make_aware(datetime.combine(day, time.min), timezone.get_default_timezone())
    down_all_day = EquipmentUnavailability.objects.filter(
        equipment_id=OuterRef("equipment_id"), started_at__lte=start
    ).filter(Q(ended_at__isnull=True) | Q(ended_at__gte=start + timedelta(days=1)))
    covering = HirePeriod.objects.filter(_covering(day), rental_item=OuterRef("pk"))
    current = covering.order_by("-start_date", "-uid")
    return (
        RentalItem.objects.select_related("rental__customer", "equipment")
        .filter(Exists(covering.filter(~Exists(down_all_day))), rental__deleted=False)
        .exclude(rental__status=RentalStatusChoices.CANCELLED.value)
        .exclude(Exists(DayMark.objects.filter(rental_item=OuterRef("pk"), work_date=day)))
        .exclude(Exists(ExtraHours.objects.filter(rental_item=OuterRef("pk"), work_date=day)))
        .exclude(Exists(OffHire.objects.filter(_covering(day), rental_item=OuterRef("pk"))))
        .annotate(
            working_code=Subquery(current.values("equipment__code")[:1]),
            working_name=Subquery(current.values("equipment__name")[:1]),
        )
    )
