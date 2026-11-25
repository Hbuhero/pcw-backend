"""Sample operators for demos; only when SEED_DEMO_DATA is on."""

from django.conf import settings

from apps.operators.models import Operator

ORDER = 220

OPERATORS = [
    ("Juma Mwakalinga", "+255765200301"),
    ("Neema Kisanga", "+255765200302"),
    ("Baraka Mushi", "+255765200303"),
    ("Rehema Said", "+255765200304"),
    ("Elia Massawe", "+255765200305"),
    ("Hamisi Omary", "+255765200306"),
]


def run(command) -> None:
    if not settings.SEED_DEMO_DATA:
        command.stdout.write("  • demo operators skipped (SEED_DEMO_DATA is off)")
        return
    created = 0
    for name, phone in OPERATORS:
        _, new = Operator.objects.get_or_create(name=name, phone=phone)
        created += new
    command.stdout.write(f"  • {created} demo operators added, {len(OPERATORS) - created} already present")
