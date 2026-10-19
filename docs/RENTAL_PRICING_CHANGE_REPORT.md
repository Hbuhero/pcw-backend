# Rental pricing change and improvement report

Updated 2026-10-19. This report describes source changes; the migrations have not been applied. See the updated [ERD](RENTALS_ERD.md) and [model overview](RENTALS_MODEL_REPORT.md).

The pricing change is applied to the adopted replacement apps at `apps.customer`, `apps.operator` and `apps.equipment`. Register availability uses inherited `active` throughout, including work categories, rental selection and breakdown reporting. Django labels `customers` and `operators` and the existing database table names are retained through explicit app configurations.

Equipment also has an operational `availability_status` enum maintained from downtime; the [availability walkthrough](EQUIPMENT_AVAILABILITY.md) explains how that status combines with lifecycle and rental constraints.

## Pricing design

Equipment stores one current catalogue price. Each rental item stores the daily price agreed with the customer. The active `EquipmentRateHistory` model, history selectors, GraphQL queries/mutation and admin registration have been removed.

| Field | Meaning |
| --- | --- |
| `Equipment.daily_rate` | Current catalogue price, Decimal(18, 2); optional until equipment is priced. |
| `Equipment.currency` | Current catalogue currency code, validated against an active currency. |
| `RentalItem.agreed_rate` | Required, nonnegative daily price fixed when the item is created or added. |
| `RentalItem.is_rate_negotiated` | Explicit negotiation marker, default false. |
| `RentalItem.currency` | Agreement currency copied from equipment and matching the rental. |

```mermaid
erDiagram
    Rental ||--o{ RentalItem : contains
    RentalItem ||--o{ EquipmentAssignment : retains_history
    Equipment ||--o{ EquipmentAssignment : supplies_machine

    Equipment {
        decimal daily_rate "Current catalogue price"
        string currency
    }
    RentalItem {
        decimal agreed_rate "Fixed agreement price"
        boolean is_rate_negotiated
        string currency "Agreement snapshot"
    }
```

The flag records a business decision; it is not recalculated against today's catalogue. A negotiated price may equal the catalogue price. Existing agreed amounts and flags survive catalogue changes, equipment replacements, completion and reopening. No operation for repricing an existing item was added.

## API behavior

Both `createRental(input.items)` and `addRentalItem(input)` accept the new terms:

| Supplied terms | Result |
| --- | --- |
| No agreed price or flag | Copy equipment price; flag false. |
| Agreed price equals catalogue, flag false/omitted | Accept as catalogue price. |
| Different price, flag false/omitted | Reject; negotiation must be explicit. |
| Agreed price and flag true | Accept negotiated price. |
| Flag true without a price | Reject at the API boundary. |
| Explicit null price or flag | Reject; omit the field for its default. |

Example negotiated item:

```json
{
  "equipmentUid": "<equipments UUID>",
  "operatorUid": "<operators UUID>",
  "agreedRate": "175.00",
  "isRateNegotiated": true
}
```

Amounts must be finite, nonnegative, below 10^16 and exact at the currency's supported precision of 0–2 decimal places. Zero is valid. Priced equipment with an active currency is required in both modes; mixed-currency rentals remain unsupported.

Catalogue edits use `saveEquipment(input: {uid, dailyRate, currency})`. Omitted fields retain their values; explicitly clearing both price and currency removes the catalogue price. Supplying only a new price retains the currency. Equipment row locks coordinate catalogue changes with rental creation.

The rewritten `update_equipment` service retains explicit typed parameters. Direct callers pass `daily_rate=...` and `currency=...`; `supplied_fields` distinguishes explicit nulls from omissions when clearing a price. Register updates use `active`; list filters use `includeInactive`. Equipment has no separate archive/restore API.

`RentalItemType` exposes `agreedRate` and `isRateNegotiated` instead of `dailyRateSnapshot`. Billing reads the stored agreed amount; its existing `dailyRate` preview output keeps that meaning. Removed API fields are `getEquipmentRateHistory`, `getEquipmentRateHistoryPageable`, `changeEquipmentRate`, `effectiveRateUid` and `currentRateUid`.

Availability uses current catalogue fields for price eligibility alongside downtime, commitments and possession. A time-based availability query no longer reconstructs an older catalogue price.

## Migration and data preservation

1. [Rental migration 0003](../apps/rentals/migrations/0003_rental_item_agreed_rate.py) renames the snapshot column to `agreed_rate`, preserving stored amounts. It adds the flag as false for existing items, matching the previous catalogue-copy creation path, and adds a database nonnegative constraint. Imported/manual negotiations cannot be inferred retrospectively.
2. [Equipment migration 0004](../apps/equipments/migrations/0004_remove_equipment_rate_history.py) copies each machine's effective nondeleted history rate at cutover into its catalogue columns. Where no history interval covers cutover, it retains existing catalogue values. It runs after the rental rename and then drops the history table.
3. [Work-category migration 0004](../apps/business_settings/migrations/0004_work_category_active_lifecycle.py) preserves legacy inactive states and deactivation timestamps, then removes the duplicate lifecycle column. Runtime category selection and output use `active`.

**The migrations are unapplied and the historical dependency chain needs recovery.** The replaced customer/operator/equipment directories no longer contain their original migrations, while rental/workday/breakdown migrations still depend on their original names. No copies were found in Git history. Recover those migration files before applying migrations to an existing installation; customer/operator files belong under their new package paths while retaining their existing Django labels. Once recovered, reconcile any legacy customer/equipment lifecycle columns and the equipment index with the active-based model definitions.

Removing the history table discards its rows. Preserve a database backup/export of `equipment_rate_history` before migration if those rows are needed for retention or recovery. The removal migration is deliberately irreversible. Existing rental agreement amounts are preserved independently.

## Related improvements implemented

- Shared catalogue/agreed-rate amount validation, exact decimal normalization and a database nonnegative check on agreed rates.
- Permission checks inside rental operations, including direct service calls.
- Restored missing `apps/core/business.py` helpers already imported by the register apps, reusing existing permission, required-value and field-name utilities.
- Adopted the renamed apps and retained existing Django labels/table identities. Updated imports, settings and the API module catalogue.
- Replaced duplicate lifecycle lookups with `active` across customer/equipment selection, breakdown reporting and work categories.
- Corrected enum `values()` calls in work recording and rental payment-mode validation.
- Updated API documentation, register guidance, model report and ERD; the ERD's original scope now contains 15 models.

## Further improvements

| Priority | Observation | Suggested action |
| --- | --- | --- |
| High | [Business settings commands](../apps/business_settings/services.py) use uncalled `transaction.atomic` and positional field names in `save()`; [work-category mutations](../apps/business_settings/mutations.py) reference undefined variables. | Repair their contracts, transactions and validation. Currency setup through these commands is currently unreliable. |
| High | [WorkCategory](../apps/business_settings/models.py) omits its migrated `code` and constraints. No shift references a category. | Reconcile the model/migration contract and decide whether categories should govern work targets. |
| High | [Customer services](../apps/customers/services.py) validate optional empty contacts as required, ignore supplied identification references and overwrite the address with an omitted value during updates. | Align contact handling and partial updates with the rewritten input contract. |
| High | Catalogue currency is text; direct writes can bypass service currency and amount checks. | Consider a protected catalogue currency foreign key and a nonnegative catalogue-price database constraint; retain agreement snapshots. |
| Medium | Catalogue edits lack a reviewed version. | Add optimistic concurrency to prevent stale edits overwriting newer prices. A supplied nonnegotiated agreed price already detects amount changes at agreement time. |
| Medium | Operator assignments lack an open-interval uniqueness constraint; reopening an item restores equipment without a default operator assignment. | Enforce one open operator assignment per item and require a default operator when reopening. |
| Medium | Negotiation has no business reason or approval reference. | Add these if discount accountability is required; define a correction process before allowing existing agreement prices to change. |
| High | Original customer/operator/equipment migration parents are missing after folder replacement. | Recover the historical migration files and then prepare lifecycle reconciliation; preserve installed migration identities. |
| Medium | The generated [schema snapshot](schema.graphql) predates the registered business API. | Regenerate it in a working environment, then update frontend operations/code generation for the removed fields. |

## Review status

Updated [pricing regression tests](../tests/test_rental_pricing.py) for the renamed imports and explicit rewritten service signature. Coverage includes default/negotiated/zero amounts, invalid-price rollback, catalogue/replacement/reopening stability, adding items, authorization, API missing/null values, inactive customer/equipment selection, and explicit catalogue-price clearing. **Tests were not run**, as instructed. No linters, formatters, type checks, builds or database validation commands were run.

An earlier schema documentation generation attempt with `export_schema --skip-checks` could not start because the configured interpreter has no Django installation (`ModuleNotFoundError: django`). It was not retried during this adaptation. The generated snapshot remains unchanged. No dependencies or interpreter settings were changed.
