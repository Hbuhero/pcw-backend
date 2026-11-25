"""Sample customers for demos; only when SEED_DEMO_DATA is on."""

from django.conf import settings

from apps.customers.models import Customer

ORDER = 200

CUSTOMERS = [
    ("Mwanza Builders Ltd", "+255754100201", "info@mwanzabuilders.example.com", "Ilemela, Mwanza"),
    ("Dar Roads & Bridges Co.", "+255754100202", "ops@darroads.example.com", "Kurasini, Dar es Salaam"),
    ("Kilimanjaro Construction", "+255754100203", "site@kiliconstruction.example.com", "Moshi, Kilimanjaro"),
    ("Bahari Estates", "+255754100204", "projects@bahari.example.com", "Mbezi Beach, Dar es Salaam"),
    ("Dodoma Water Works", "+255754100205", "works@dodomawater.example.com", "Area D, Dodoma"),
]


def run(command) -> None:
    if not settings.SEED_DEMO_DATA:
        command.stdout.write("  • demo customers skipped (SEED_DEMO_DATA is off)")
        return
    created = 0
    for name, phone, email, address in CUSTOMERS:
        _, new = Customer.objects.get_or_create(
            phone=phone, defaults={"name": name, "email": email, "address": address}
        )
        created += new
    command.stdout.write(f"  • {created} demo customers added, {len(CUSTOMERS) - created} already present")
