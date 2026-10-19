# Rental models: short report

Analyzed on 2026-10-19 from current source files and available migrations. The [ERD](RENTALS_ERD.md) covers 15 models in the configured business apps. The [pricing change report](RENTAL_PRICING_CHANGE_REPORT.md) explains the pricing/lifecycle changes and remaining improvements. Billing, payments, `FieldPaymentConfirmation` and account infrastructure are excluded. The adopted apps are registered as `apps.customer`, `apps.operator` and `apps.equipment`; customer/operator Django labels remain `customers`/`operators` to preserve existing relationships and table identities.

## Model roles

The domain is **equipment hire**. `Rental` is the customer agreement; `RentalItem` is an independently managed item within it. Assignment records preserve which machine and default operator served that item over time.

| Model | Database table | Use |
| --- | --- | --- |
| Customer | `customers_customer` | Hirer contact details; one customer can hold many rentals. |
| Operator | `operators_operator` | Machine operator contact and activation status, separate from login accounts. |
| Equipment | `equipment_equipment` | Machine identity, unique code, active state, operational availability enum and current catalogue rate/currency. |
| EquipmentUnavailability | `equipment_unavailability` | Manual or breakdown downtime that blocks equipment use. |
| Currency | `business_settings_currency` | Currency catalogue and supported decimal precision. |
| WorkCategory | `business_settings_work_category` | Standalone work category register with optional minute bounds; no current connection to recorded work. |
| Rental | `rentals_rental` | Customer, readable number, start date and overall lifecycle. |
| RentalItem | `rentals_item` | Item start/lifecycle, fixed agreed rate, negotiated flag and currency snapshot. |
| EquipmentAssignment | `rentals_equipment_assignment` | Machine working intervals, replacement chain and separate physical return history. |
| OperatorAssignment | `rentals_operator_assignment` | Default operator history for an item. |
| RentalNumberSequence | `rentals_number_sequence` | Locked counter used to generate numbers such as `RNT-000001`; no rental foreign key. |
| WorkDay | `workdays_work_day` | Daily container, unique per rental and work date. |
| WorkShift | `workdays_work_shift` | Actual work minutes, operator, equipment assignment, continuations, extensions and corrections. |
| BreakdownIncident | `breakdowns_incident` | Machine failure, optional rental/work context, downtime and recovery milestones. |
| RepairRecord | `breakdowns_repair_record` | Repair activities attached to an incident, including date, description and cost. |

## How the models are used

1. **Prepare the registers.** [Operator services](../apps/operators/services.py) maintain contact details and active state. [Equipment services](../apps/equipments/services.py) maintain machines, current catalogue prices, active state and manual downtime. Customer, equipment and operator selection uses `active=True`; historical references remain readable. Equipment's `availability_status` tracks current operational downtime. [Availability selectors](../apps/equipments/selectors.py) evaluate downtime, working assignments, physical holds, rental commitments and catalogue price eligibility for the requested interval; see the [walkthrough](EQUIPMENT_AVAILABILITY.md).

2. **Create a rental.** [Rental services](../apps/rentals/services.py) require at least one item, distinct initial machines, an initial operator for each item and a common currency. They allocate a number, create the rental/items and add initial equipment/operator assignments atomically. Each item's `agreed_rate` defaults to the current equipment rate; a negotiated amount requires `is_rate_negotiated=true`. The amount remains fixed through catalogue changes, replacements and reopening.

3. **Record work.** [Workday services](../apps/workdays/services.py) attach DAY, NIGHT or EXTENSION contributions to a rental date. Each contribution stores its actual operator and assignment. DAY/NIGHT root groups expect 1–480 minutes; continuation contributions point directly to the root and accumulate toward that target. Voiding preserves the original row. Services check that the day, item and assignment agree.

4. **Handle a breakdown.** [Breakdown services](../apps/breakdowns/services.py) create an incident and downtime; a work-linked incident also captures progress and interrupts its shift group. Replacement closes the failed assignment's working interval and inserts a successor on the same item. A continuation on the replacement must link to the matching breakdown. Repair completion, return to site and readiness are separate milestones; readiness closes associated downtime when no other incident still blocks it.

5. **Finish the hire.** Items can be completed or cancelled individually. Rental completion requires every item to be completed or cancelled, a suitable completion work date and acknowledgement of unfinished work groups. Ending work closes assignment intervals; physical return is recorded separately through `release_rental_equipment`. A completed item can therefore still hold a machine.

## Relationship rules

- Database constraints allow at most one open working equipment assignment per item and one unreleased hold per machine. Replacements retain the item's agreed rate; a database check rejects negative agreed rates.
- Database constraints enforce rental/item lifecycle metadata, ordered intervals, one workday per rental/date and one nonvoid root DAY/NIGHT shift per item/day/type.
- Default operator intervals are half open: `[effective_from, effective_until)`. Their database constraint checks interval order; it does not enforce one open assignment or prevent historical overlaps.
- Transactions, row locks and version/revision checks coordinate service writes. Cross-record consistency, including matching shift/rental/assignment ownership, relies on service rules beyond the individual foreign keys.
- Domain references use `PROTECT`. Shared soft deletion preserves rows; the default manager hides deleted records but does not automatically exclude inactive records.

## Observed implementation gaps

These are source observations, not results from executing the application.

- **Missing migration parents:** the replacement customer/operator/equipment folders no longer contain their original migrations. Available rental/workday/breakdown migrations still depend on them. Recover the historical files before applying migrations to an existing installation.
- **Work category drift:** its [migration](../apps/business_settings/migrations/0003_work_category.py) defines `code`, uniqueness and a minute-bounds constraint. The [current model](../apps/business_settings/models.py) omits `code` and those constraints. Categories use inherited `active` and currently do not drive shift rules.
- **Business settings execution gaps:** [commands](../apps/business_settings/services.py) contain `with transaction.atomic:` without calling it and pass field names positionally to `save()`. The work-category mutation also references undefined values. These paths need correction before their workflows can be treated as working end to end.

The adopted registers use `active` throughout their models, APIs and rental/breakdown callers. The ERD describes current model declarations; migrations have not been applied. No live database inspection, tests, linters, formatters or other validation commands were run. An earlier schema documentation generation attempt could not start because the configured interpreter has no Django installation.
