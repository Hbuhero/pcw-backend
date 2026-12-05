"""Sample customers for demos; only when SEED_DEMO_DATA is on."""

from django.conf import settings

from apps.customers.models import Customer

ORDER = 200

# name, phone, email, address, TIN, VRN, representative name, representative phone
CUSTOMERS = [
    (
        "Mwanza Builders Ltd",
        "+255754100201",
        "info@mwanzabuilders.example.com",
        "Ilemela, Mwanza",
        "101-234-501",
        "40-012345-A",
        "Neema Masanja",
        "+255754200201",
    ),
    (
        "Dar Roads & Bridges Co.",
        "+255754100202",
        "ops@darroads.example.com",
        "Kurasini, Dar es Salaam",
        "101-234-502",
        "40-012346-B",
        "Baraka Mushi",
        "+255754200202",
    ),
    (
        "Kilimanjaro Construction",
        "+255754100203",
        "site@kiliconstruction.example.com",
        "Moshi, Kilimanjaro",
        "101-234-503",
        "",
        "Rehema Lyimo",
        "+255754200203",
    ),
    (
        "Bahari Estates",
        "+255754100204",
        "projects@bahari.example.com",
        "Mbezi Beach, Dar es Salaam",
        "101-234-504",
        "40-012348-D",
        "Salim Omari",
        "+255754200204",
    ),
    (
        "Dodoma Water Works",
        "+255754100205",
        "works@dodomawater.example.com",
        "Area D, Dodoma",
        "",
        "",
        "Upendo Chaula",
        "+255754200205",
    ),
]


def run(command) -> None:
    if not settings.SEED_DEMO_DATA:
        command.stdout.write("  • demo customers skipped (SEED_DEMO_DATA is off)")
        return
    created = 0
    for name, phone, email, address, tin, vrn, representative_name, representative_phone in CUSTOMERS:
        _, new = Customer.objects.get_or_create(
            phone=phone,
            defaults={
                "name": name,
                "email": email,
                "address": address,
                "tin": tin,
                "vrn": vrn,
                "representative_name": representative_name,
                "representative_phone": representative_phone,
            },
        )
        created += new
    command.stdout.write(f"  • {created} demo customers added, {len(CUSTOMERS) - created} already present")
