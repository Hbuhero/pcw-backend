# Customer

Registered as `apps.customer`, retaining the `customers` Django label and `customers_customer` table so existing rental references keep their identities.

Customer selection uses `BaseModel.active`. `saveCustomer` exposes contact fields and active state; `deleteCustomer` performs a soft delete while preserving historical references. List filters accept `includeInactive`.

The rewritten contact commands have existing issues with optional contacts, omitted updates and identification references, documented in the [pricing report](../../docs/RENTAL_PRICING_CHANGE_REPORT.md).

Recover the original customer migration files into this package before applying migrations to an existing installation.
