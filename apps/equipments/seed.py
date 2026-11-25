"""Sample fleet for demos, priced per day in TZS; only when SEED_DEMO_DATA is on."""

from decimal import Decimal

from django.conf import settings

from apps.business_settings.models import Currency
from apps.equipments.models import Equipment

ORDER = 210

FLEET = [
    # Names are what people see on screens, so each one is distinct; the code stays for search.
    ("EX-01", "Excavator CAT 320", "20 t tracked excavator", "450000"),
    ("EX-02", "Excavator Komatsu PC200", "20 t tracked excavator", "420000"),
    ("BD-01", "Bulldozer CAT D6", "Track-type tractor", "550000"),
    ("WL-01", "Wheel loader CAT 950", "Front loader", "380000"),
    ("BH-01", "Backhoe JCB 3CX", "Backhoe loader", "280000"),
    ("GR-01", "Grader CAT 140K", "Motor grader", "500000"),
    ("RL-01", "Roller Bomag BW213", "12 t vibratory roller", "250000"),
    ("DT-01", "Tipper truck 20 t", "Dump truck", "300000"),
]


def run(command) -> None:
    if not settings.SEED_DEMO_DATA:
        command.stdout.write("  • demo equipment skipped (SEED_DEMO_DATA is off)")
        return
    Currency.objects.get_or_create(
        code="TZS", defaults={"name": "Tanzanian Shilling", "symbol": "TSh", "decimal_places": 2}
    )
    created = 0
    for code, name, description, rate in FLEET:
        if Equipment.all_objects.filter(code__iexact=code).exists():
            continue
        Equipment.objects.create(
            code=code, name=name, description=description, daily_rate=Decimal(rate), currency="TZS"
        )
        created += 1
    command.stdout.write(f"  • {created} demo machines added, {len(FLEET) - created} already present")
