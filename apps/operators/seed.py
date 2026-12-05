"""Sample operators for demos; only when SEED_DEMO_DATA is on."""

from datetime import date

from django.conf import settings

from apps.equipments.models import Equipment
from apps.operators.models import Operator, OperatorEquipment

ORDER = 220  # after the demo fleet (210), so qualifications can link to it

# name, phone, date of birth, licence, next of kin name, next of kin phone, equipment codes
OPERATORS = [
    (
        "Juma Mwakalinga",
        "+255765200301",
        date(1984, 3, 12),
        "4000123401",
        "Asha Mwakalinga",
        "+255765300301",
        ["EX-01", "EX-02"],
    ),
    (
        "Neema Kisanga",
        "+255765200302",
        date(1990, 7, 25),
        "4000123402",
        "Peter Kisanga",
        "+255765300302",
        ["WL-01", "BH-01"],
    ),
    (
        "Baraka Mushi",
        "+255765200303",
        date(1987, 11, 3),
        "4000123403",
        "Grace Mushi",
        "+255765300303",
        ["BD-01", "GR-01"],
    ),
    (
        "Rehema Said",
        "+255765200304",
        date(1993, 1, 18),
        "4000123404",
        "Omary Said",
        "+255765300304",
        ["RL-01"],
    ),
    (
        "Elia Massawe",
        "+255765200305",
        date(1979, 9, 30),
        "4000123405",
        "Joyce Massawe",
        "+255765300305",
        ["DT-01", "WL-01"],
    ),
    (
        "Hamisi Omary",
        "+255765200306",
        date(1995, 5, 7),
        "4000123406",
        "Mwanaidi Omary",
        "+255765300306",
        ["EX-01", "BH-01", "RL-01"],
    ),
]


def run(command) -> None:
    if not settings.SEED_DEMO_DATA:
        command.stdout.write("  • demo operators skipped (SEED_DEMO_DATA is off)")
        return
    created = 0
    for name, phone, dob, licence, kin_name, kin_phone, codes in OPERATORS:
        # update_or_create backfills the new details on databases seeded before they existed.
        operator, new = Operator.objects.update_or_create(
            name=name,
            phone=phone,
            defaults={
                "date_of_birth": dob,
                "licence_number": licence,
                "next_of_kin_name": kin_name,
                "next_of_kin_phone": kin_phone,
            },
        )
        created += new
        for equipment in Equipment.objects.filter(code__in=codes):
            OperatorEquipment.objects.get_or_create(operator=operator, equipment=equipment)
    command.stdout.write(f"  • {created} demo operators added, {len(OPERATORS) - created} already present")
