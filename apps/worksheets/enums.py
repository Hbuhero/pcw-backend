import graphene

from apps.core.enums import BaseEnum


class DayMarkChoices(BaseEnum):
    """What a machine did on a day. Only FULL and HALF are billed; work paid by the hour is ``ExtraHours``."""

    FULL = "FULL"
    HALF = "HALF"
    BREAKDOWN = "BREAKDOWN"


BILLABLE_MARKS = frozenset({DayMarkChoices.FULL.value, DayMarkChoices.HALF.value})

DayMarkEnum = graphene.Enum.from_enum(DayMarkChoices)
