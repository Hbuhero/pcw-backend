"""Runtime settings for the monthly work sheet."""

from apps.core.catalogue import SETTING_INTEGER, SettingSpec

SETTINGS = [
    SettingSpec(
        key="WORKSHEET_VAT_PERCENT",
        group="Work sheets and invoices",
        name="VAT rate (%)",
        description="Value-added tax added to work sheet totals, reports and invoices.",
        type=SETTING_INTEGER,
        default=18,
        minimum=0,
        maximum=30,
    ),
]
