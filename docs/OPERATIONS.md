# Operational modules

The existing frontend now calls the backend for rentals, Work Log, breakdowns,
maintenance and dashboard data. These modules follow the current UI and the
approved decisions for phases 09–12 and 15. Billing, invoices and receipts remain
deferred. Rental completion returns a billing integration blocker.

## Business rules

- Rental start and fixed end dates are inclusive business dates in
  `Africa/Dar_es_Salaam`. Every calendar day has a reporting obligation. Extend a
  fixed rental before recording work after its end date.
- A planned day belongs to one original rental item and date. Its selected
  category and expected extension are independent of measured hours. Normal,
  resumed and further breakdown contributions can fulfil the same planned day.
- Work entries contain actual base and extension minutes in 15-minute increments.
  Normal and resumed work require a positive contribution; a breakdown may have
  zero actual minutes and still satisfy that day's reporting obligation.
- Completing expected work is an explicit decision. It does not repair equipment,
  close replacement assignments, return equipment or calculate customer charges.
- A breakdown records its physical machine, source contribution and its own
  downtime. Repair completion and equipment readiness are separate commands.
  Reopening retains previous downtime and repair evidence.
- A replacement changes the physical performer while retaining the original
  agreement item and price. Ending a replacement and recording physical return
  are separate actions. Readiness and possession both affect availability.
- Starting maintenance creates a downtime block owned by that task. Completion
  or cancellation closes only that block. Linked breakdowns still require their
  own readiness decision.
- Corrections require reasons. Voiding retains the contribution, excludes it from
  totals and reopens its planned day. Incident source entries cannot be voided
  independently of their incident history. Ambiguous handover dates require
  explicit attribution review.

## API and ownership

| Module | Main reads | Main writes |
| --- | --- | --- |
| Rentals | `getRental`, `getRentalPageable`, `getEquipmentAssignmentPageable`, `getRentalSummary`, `getRentalCompletionReview` | `createUpdateRental`, `extendRental`, `cancelRental`, `replaceRentalEquipment`, `endRentalReplacement`, `releaseRentalEquipment` |
| Work Log | `getWorkEntry`, `getWorkEntryPageable`, `getPlannedWorkDay`, `getPlannedWorkDayPageable`, `getMissingWorkLogPageable`, `getDailyWorkSummary`, `getWorkEntryExportPageable` | `createUpdateWorkEntry`, `createUpdatePlannedWorkDay`, `completePlannedWorkDay`, `reopenPlannedWorkDay`, `voidWorkEntry` |
| Breakdowns | `getBreakdown`, `getBreakdownPageable`, `getBreakdownSummary`, `getEligibleBreakdownPageable`, `getRepairUpdate`, `getRepairUpdatePageable`, `getBreakdownAssignmentPageable` | `recordRepairUpdate`, `markRepairCompleted`, `markEquipmentReady`, `reopenBreakdown`, `correctBreakdown` |
| Maintenance | `getMaintenanceTask`, `getMaintenanceTaskPageable`, `getMaintenanceSummary`, `getMaintenanceHistoryPageable`, `getMaintenanceAssigneePageable` | `createUpdateMaintenanceTask`, `startMaintenance`, `completeMaintenance`, `cancelMaintenance` |
| Dashboard | `getDashboardSummary`, `getDashboardActiveRentalPageable`, `getDashboardRecentWorkPageable`, `getDashboardAttentionPageable` | None |

See [schema.graphql](schema.graphql) for complete input contracts and result
fields. Lists use the existing `searchDto` and `Page` envelope. Commands and single
record reads use `Response`. Combined save inputs retain supplied-field
information; an explicitly null UID is rejected.

Mutations apply the core required-field checker, then call typed services with
named arguments. Services own permission checks, business validation, locking and
atomic writes. Multi-record writes lock equipment by primary key, then rentals,
planned days and incidents. Database constraints protect lifecycle and minute
invariants. Maintenance history uses the existing audit log.

The frontend keeps feature pages and their dialogs together. Feature GraphQL
documents live under `src/app/store/entities/`; the live adapters are
`RentalService`, `WorkLogService` and `MaintenanceService` under
`src/app/pcw/data/`. Record caches use the shared store-item feature; page totals,
loading and errors come from API responses. Development fixture services remain
separate from the production routes. Replacement choices read availability for
the selected handover instant. Detail pages expose earlier assignment, repair and
work history, and maintenance forms load linked records directly when opened by
URL. Planned-day corrections retain omitted fields from the locked record.

## Database and rollout

Business migration files were prepared earlier but have since been removed from
the workspace, including staged deletions of existing business-settings and
payment migrations. Restoration or regeneration needs the repository owner’s
decision before database rollout. No database migrations, historical conversion
or database reset have been executed.

The required dependency order is planned days/work entries, then breakdowns, then
resume and assignment links. Preserve existing migration records when restoring
that graph.

Before deployment, reconcile any existing customer, equipment, operator or rental
tables with their initial migration records. Apply the migrations using the
deployment's normal procedure, then run `manage.py seed` to synchronize the
permission catalogue and reference categories. The workdays seed adds Half day,
Full day and Day + night without deriving prices or completion thresholds.

Work Log uses `can_view_workdays`, `can_write_workdays` and
`can_export_workdays`. Breakdowns use `can_view_breakdowns` and
`can_write_breakdowns`. Maintenance uses `can_view_maintenance` and
`can_manage_maintenance`. Rental replacements retain
`can_replace_rental_equipment`. Dashboard panels respect the owning module's
read permission.

## Verification status and deferred work

The GraphQL snapshot was regenerated with `export_schema --skip-checks`.
Tests, linters, builds, type checks and database migrations have not been run.
Regression scenarios are supplied in
the [rental](../apps/rentals/tests/test_rentals.py) and
[maintenance](../apps/maintenance/tests/test_maintenance.py) tests, and the
frontend Work Log table spec now covers server pagination and search. These still
need execution; concurrent-write behaviour needs PostgreSQL coverage.

Authoritative billing rules, invoice eligibility, receipts and historical rate
versions remain deferred. Existing catalogue prices and agreed item snapshots are
retained. No institution ownership model or historical attribution backfill has
been introduced.
