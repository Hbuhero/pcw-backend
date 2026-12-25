# Removing `workdays` — Implementation Plan

Goal: `apps/worksheets` is the only work log. Rentals, breakdowns and the
dashboard stop reading the old tables, the old API goes, then the tables go.
Billing starts after this.

Status: phases 0, 1, 3 and 4 done. Billing is next. Phase 2 moved to the
availability redesign, and phase 5 waits for it.

---

## 1. What depends on `workdays` today

| Where | What it uses | Consequence today |
| --- | --- | --- |
| `rentals/services.py` `_has_work` | `WorkDay` | A rental with sheet marks can be cancelled, or have its start date or customer changed |
| `rentals/services.py` `end_rental` | `WorkEntry` | A rental can be ended before days already marked |
| `rentals/services.py` `end_hire_period` | `WorkEntry` | A machine can be released or replaced before its own later marks |
| `rentals/services.py` `_require_logged_through` | `WorkDay` | Release demands old-style logs that no screen creates |
| `rentals/selectors.py`, `rentals/types.py` | missing-log selector | `missingLogs`, `missingEquipmentLogs`, `workLogState` are wrong; the frontend reads none of the three from rentals |
| `breakdowns` (model, services, inputs, types, queries) | `Breakdown.work_day` FK, `ExpectedHoursInput`, `work_services` | A breakdown knows its rental only through an old work day |
| `dashboard/queries.py` | summary, recent work, missing logs | The dashboard ignores the work sheet |
| `worksheets/permissions.py` | imports the permission codes | The sheet's permissions are declared by the app being removed |
| Frontend dashboard | `WORK_PAGE`, `MISSING_PAGE` in `store/entities/work-log` | Same wrong figures |
| 5 old migrations in `breakdowns`, `rentals`, `business_settings` | depend on `workdays` migrations | The app folder cannot simply be deleted (see 3.4) |

Local database: 5 work days and 6 entries, all on ended October 2026 rentals,
none overlapping a sheet mark; both existing breakdowns point at a work day.
Other environments have not been checked.

---

## 2. What is lost

The sheet has no equivalent for these. They stop being recorded:

- the operator on each day's work;
- night-shift hours and expected hours;
- resuming an interrupted day;
- the correction reason and void history (the audit log still records sheet changes);
- "reported, did not work": a blank sheet cell can mean no work *or* not yet filled in;
- the pooled extension rule in `workdays/rules.py` (8h = 1 day, remainder
  under 5h = half). The sheet charges extra hours by the hour. Which rule
  applies is a billing decision; the old code stays in git history.

---

## 3. Design decisions

### 3.1 Rentals ask through a hook

Rentals sit below the work log, so they may not import it. Today they get round
that with `apps.get_model` and `import_module`, which import-linter cannot see.
Replace both with a small hook, the pattern `apps/core/hooks.py` already uses:

```python
# apps/rentals/hooks.py
class WorkLog(Protocol):
    def has_work(self, *, rental: Rental) -> bool: ...
    def first_work_after(self, *, rental: Rental, day: date) -> date | None: ...
    def first_billable_day_after(self, *, period: HirePeriod, day: date) -> date | None: ...


def set_work_log(provider: WorkLog) -> None: ...
def work_log() -> WorkLog: ...  # raises ImproperlyConfigured when unfilled
```

`WorksheetsConfig.ready()` fills it in. An unfilled hook must fail loudly: a
silent "no work" would allow a worked rental to be cancelled.

Trade-off: one more file than swapping the model name, but the dependency is
explicit, typed and testable.

### 3.2 What counts as work

| Check | Blocks when there is |
| --- | --- |
| `has_work` (cancel, change start date, customer or operator payment mode) | any day mark, extra hours or lowbed trip |
| `first_work_after` (end rental) | any of those after the end date |
| `first_billable_day_after` (release, replace, make active) | a **billable** mark (`FULL`, `HALF`, `HOURLY`) by that machine after its last day |

A `BREAKDOWN` mark does not block a replacement: the broken machine may be
marked broken while its replacement works. Remarks, site moves and off-hire
never block.

`_require_logged_through` is **removed**, not ported. The sheet cannot tell "no
work" from "not filled in", so the rule would block releases wrongly.

### 3.3 Breakdowns let go in two steps

The availability redesign reshapes the breakdown table anyway, so the table is
migrated once, there. Until then `Breakdown.work_day` stays: existing breakdowns
keep their rental, and nothing writes the column any more.

- **Now (phase 4):** `reportBreakdown` stops recording old-style hours. It loses
  `workDayUid`, `itemUid`, `operatorUid`, the minute fields and `expected`. No
  screen uses it, so new breakdowns having no rental link affects nobody yet.
- **With the redesign:** replace `work_day` with a nullable `rental_item`,
  backfilled from the old link. Use three migrations (add, backfill, remove):
  PostgreSQL can refuse to alter a table in the transaction that has just
  updated its foreign keys. Store the line rather than deriving it from hire
  periods, because two machines can cover the same handover day.

### 3.4 The app remains as a migrations-only shell

Five existing migrations name `workdays` as a dependency. Deleting the folder
would stop Django from building its migration graph. Keep only `__init__.py`,
`apps.py`, `migrations/` and, until phase 5, `models.py`, listed in `INSTALLED_APPS` but not in
`config/modules.py`. It has no API or permissions. A later migration
squash can remove it completely.

### 3.5 Permissions keep their codes

`can_view_workdays` and `can_write_workdays` move to
`apps/worksheets/permissions.py` with the **same codes**, so roles keep them.
`can_export_workdays` is retired: its only check disappears and the frontend
does not use it. `make seed` removes it from roles.

---

## 4. Phases

One commit per phase. Phases 1–4 are safe to reverse; phase 5 deletes data.

### Phase 0 — Clean baseline

`make test` cannot pass today, so regressions would be invisible.

- [x] Run `make schema`: the snapshot misses the off-hire range mutation.
- [x] `tests/test_operational_workflows.py` and `tests/test_rental_pricing.py`
      fail on import (they use models deleted earlier). Port the scenarios that
      still apply (pricing, overlap, maintenance closing only its own downtime),
      then delete both files.

- [x] Fix the four other failing tests. One is a real bug: editing a currency's
      code or precision crashes on a relation deleted with the old repair table.

**Done when** lint, `make check` and the whole test suite pass. `make typecheck`
already reported 44 errors before this work; no phase may add to them, but
clearing them is separate.

### Phase 1 — Rental rules read the sheet (fixes the live bugs)

- [x] Add `apps/rentals/hooks.py`; implement it in `apps/worksheets/work_log.py`
      and register it in `WorksheetsConfig.ready()`.
- [x] Use it in `_has_work`, `end_rental` and `end_hire_period`; delete
      `_work_model` and `_require_logged_through`.
- [x] Remove `missingLogs` from the rental summary, and `missingEquipmentLogs`
      and `workLogState` from `RentalType`.
- [x] Before release, list rentals that already break the new rules: cancelled
      with sheet work, or ended before a mark. Report them; do not auto-correct.
      The local database has none. Run this in `manage.py shell` elsewhere:

```python
from apps.rentals.models import Rental
from apps.worksheets.work_log import SheetWorkLog

log = SheetWorkLog()
for rental in Rental.objects.filter(status="CANCELLED"):
    if log.has_work(rental=rental):
        print(rental.reference, "cancelled with sheet work")
for rental in Rental.objects.filter(status="ENDED"):
    if day := log.first_work_after(rental=rental, day=rental.ended_on):
        print(rental.reference, "ended", rental.ended_on, "but worked", day)
# Old logs alone no longer protect these from being cancelled:
print(Rental.objects.filter(status="ACTIVE", items__work_days__isnull=False).distinct())
```

**Tests:** cancel, start-date change and early end are refused with sheet work
and allowed without; release works with blank days; replacement is refused by a
later billable mark but not by a breakdown mark; an unfilled hook raises.

### Phase 2 — Moved to the availability redesign

See 3.3. Phase 5 waits for it, because breakdowns still point at the old tables.

### Phase 3 — Dashboard reads the sheet

- [x] In `pyproject.toml`, move `apps.dashboard` above `apps.worksheets`; the
      dashboard now imports it.
- [x] Add worksheet selectors:
  - `working_equipment(day)`: distinct machines with a billable mark;
  - `recent_marks(day)`: machine, rental, mark, hours, extra hours;
  - `unmarked_lines(day)`: lines on hire that day with no mark, excluding
    cancelled rentals, off-hire lines, future dates, and lines whose every
    machine was down all day.
- [x] Keep the summary's `missingLogs` field name, so either side can deploy first.
- [x] Point `getDashboardSummary` and the `MISSING` attention list at them.
- [x] Change `getDashboardRecentWorkPageable` to return a sheet row type and add
      `getDashboardUnmarkedLinePageable`.
- [x] Frontend: switch the two panels to these queries, delete
      `store/entities/work-log`, show mark and extra hours instead of operator
      and minutes, link to `/work-logs?rental=…`, and rename "Missing work logs"
      to "Not marked yet".

**Tests:** each exclusion in `unmarked_lines`; permission scoping;
`npm run validate:graphql` and `npm run build`.

### Phase 4 — Remove the old API and code

Deploy only once the phase 3 frontend is live, or its dashboard breaks.

- [x] Move the two permission declarations to `apps/worksheets/permissions.py`
      (3.5), in the same commit that removes the old app: a code declared twice or
      not at all fails the build.
- [x] Remove `apps.workdays` from `config/modules.py`.
- [x] Delete its `queries`, `mutations`, `inputs`, `types`, `services`,
      `selectors`, `rules`, `permissions` and `status_codes.json`. Keep
      `models.py` until phase 5.
- [x] Remove the old-hours part of breakdown reporting (3.3).
- [x] `make schema`, `make validate-fe`; run `make seed` on every deployment.
- [x] Update `docs/API.md`, `docs/OPERATIONS.md` and the links to deleted files
      in `docs/RENTALS_ERD.md` and `docs/RENTALS_MODEL_REPORT.md`.

**Done when** this finds nothing outside the shell, migrations, the settings and
layer entries, and the `Breakdown.work_day` link with its test:
`grep -rnE "apps\.workdays|WorkDay|WorkEntry" apps config tests`

### Phase 5 — Drop the tables (irreversible)

Needs the redesign's breakdown migration first (3.3).

- [ ] In every environment, count the rows in `workdays_workday` and
      `workdays_workentry`.
- [ ] Take a database backup **and** an archive:
      `manage.py dumpdata workdays --indent 2 -o <safe location>/workdays.json`.
      Store it outside the repository; it is business data.
- [ ] Get the owner's sign-off on the counts.
- [ ] Migration `workdays/0003`: delete `WorkEntry`, then `WorkDay`; depends on
      the redesign's breakdown migration. Delete `models.py`.
- [ ] Prove a fresh database migrates from zero, and a copy of production
      migrates forward.

---

## 5. Rollout

1. Deploy phases 0 and 1.
2. Deploy phase 3 backend, then its frontend. The old API is still there, so
   the order cannot break the dashboard.
3. Deploy phase 4.
4. Build billing, then the availability redesign (which moves the breakdown link).
5. After that has run cleanly for an agreed period, deploy phase 5.

Rollback: phases 1, 3 and 4 by redeploying the previous version. Phase 5 is undone only from the backup.

Billing can start after phase 4; it does not need the tables dropped.

---

## 6. Risks

| Risk | Handling |
| --- | --- |
| Users meet new refusals when ending or replacing | Intended; messages name the first blocking day |
| Existing rentals already break the new rules | Reported in phase 1, corrected by hand |
| Roles lose work-log access | Same permission codes; checked by a test and after `make seed` |
| Old hours are needed later | Archive plus backup before phase 5 |
| Blank days are misread as missing | Panel says "Not marked yet"; a "no work" mark is a separate decision |

---

## 7. Decisions needed

1. **Before phase 5: archive the old records, or convert them into sheet marks?**
   Recommended: archive. Night shifts, resumed days and operators have no place
   on the sheet, so conversion would lose or distort them.
2. **Before phase 5: is it acceptable to stop recording operators and night
   shifts?** If not, add them to the sheet first.
3. **Optional: add a "no work" mark to the sheet?** Without it, idle days keep
   appearing as "Not marked yet". It would be a small, separate change.
