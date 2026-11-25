import graphene

from apps.core.enums import BaseEnum


class DayMarkChoices(BaseEnum):
    """What a machine did on a day. Only FULL, HALF and HOURLY are billed."""

    FULL = "FULL"
    HALF = "HALF"
    BREAKDOWN = "BREAKDOWN"
    HOURLY = "HOURLY"


BILLABLE_MARKS = frozenset(
    {DayMarkChoices.FULL.value, DayMarkChoices.HALF.value, DayMarkChoices.HOURLY.value}
)

DayMarkEnum = graphene.Enum.from_enum(DayMarkChoices)
