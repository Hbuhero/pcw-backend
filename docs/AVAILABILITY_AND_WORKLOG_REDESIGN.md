# Availability and Worklog — Redesign

Working design for how the system tracks equipment availability, how a rental
holds equipment, and how the work sheet reacts to both. Captures the decisions
taken so far; implementation plan and migration come later.

Status: draft, pending implementation.

---

## 1. Problem we're solving

Today availability is two truths wearing one name:

- **Operational readiness** — stored on `Equipment.availability_status`
  (`AVAILABLE` / `UNAVAILABLE`), derived from `EquipmentUnavailability` rows
  and kept in step by `sync_availability_status`, with a Celery sweep that
  catches drift. The sweep's existence is the confession that writers forget
  to call the sync.
- **Commercial commitment** — not stored. Computed per query from
  `HirePeriod`, with a Postgres `ExclusionConstraint` forbidding any two
  hire periods on the same equipment from overlapping dates.

The two axes never reference each other, the stored column can only answer
"right now", downtime blocks can overlap, and the hire exclusion makes some
honest real-world scenarios (a machine moving between rentals for a few days)
either impossible or ceremonial.

Two parallel worklog apps also exist today — `apps/workdays` (legacy,
minute-based) and `apps/worksheets` (current, mark-based). The rental layer
still enforces rules against `workdays`. **`workdays` is legacy and will be
retired**; the canonical work log is `worksheets`.

---

## 2. Model

### 2.1 Two tiers of equipment-on-rental

A rental holds equipment through `HirePeriod` rows, with two kinds:

- **`PRIMARY`** — the agreement's own slot: "this customer has booked this
  equipment on this line from date D onward."
  Exclusive across rentals: at most one primary hire per equipment per day.
- **`REPLACEMENT`** — a short-lived fill-in on a line when the primary is
  not available (breakdown, maintenance, off-site, etc.). **Not exclusive**
  across rentals: any equipment can be a replacement anywhere, even if it's
  currently a primary somewhere else. Bills at the **line's** agreed rate,
  never the replacement's.

Both are rows in the same `HirePeriod` table; a new column `kind` tells
them apart. The DB exclusion constraint is scoped to `kind='PRIMARY'`.

### 2.2 Two verbs on a line

On any line, the clerk can bring in a different machine or bring back one
that already worked the line before:

- **Replace** — new equipment on the line. Creates a `REPLACEMENT` hire
  period. New column in the sheet, labelled R1, R2…
- **Resume** — an equipment that already has a hire period on this line
  becomes active again. Extends the earlier period; **no new column**, no
  "R-of-R" badge.

**Rule the system enforces:** if the chosen equipment already has a hire
period on this line, treat as Resume. Otherwise, Replace. The clerk does
not pick between the two verbs; the data picks.

### 2.3 Availability — two axes, no stored status

`Equipment.availability_status` and `sync_availability_status` go away.
Availability is a question answered by a selector; nothing is cached.

- **Operational axis:** `EquipmentUnavailability` rows.
  Values: `READY` when no block covers the moment/interval, `DOWN` otherwise.
- **Commercial axis:** `HirePeriod(kind=PRIMARY)` rows.
  Values: `FREE`, `ASSIGNED`.

The selector answers for a point in time or for an interval, and composes a
summary label the UI can show. No denormalised column; no sweep task; no
drift.

### 2.4 Breakdown × availability × sheet

Three facts, kept separate:

1. **Breakdown record** — one record per incident, may span many days.
   Started by a `BREAKDOWN` mark on the sheet (or directly on the
   breakdowns page). Dedup: a BREAKDOWN mark on a day inside an open,
   unresolved breakdown for the same equipment attaches to it; a BREAKDOWN
   mark separated by a gap of ≥1 non-breakdown day starts a new record.
2. **Unavailability block** — an `EquipmentUnavailability` row. Only
   exists when a breakdown is **marked unavailable**, or when a maintenance
   task is active. Operational `DOWN` is strictly block-based.
3. **Sheet marks** — allowed on a day only when the active machine's
   column accepts them (see §2.5). The sheet refuses marks on days that
   fall inside an unavailability block for the active machine.

Consequences:

- A breakdown that is never marked unavailable leaves no trace on the
  availability axis. Planners ignore it. Sheet logging continues as usual.
- A breakdown marked unavailable gates the sheet from its start date
  (inclusive). The line needs a replacement or stays loggable-free.
- After resolution, the equipment is `READY` again but **not active** on
  its line. Clerk must explicitly Resume it to log on it.

### 2.5 Active-only logging (symmetric across tiers)

A machine's column accepts marks **only while that machine is the line's
active machine on that day.** Same rule applies to primary and replacement:
outside its active days, its column is read-only.

- EQ-B primary active days 1–10, EQ-A replacement 11–15, EQ-B resumed 16+:
  - EQ-B column: marks on 1–10 and 16+ only.
  - EQ-A column: marks on 11–15 only.
- A day with no active machine on a line accepts no mark at all; the line
  shows "needs replacement".

### 2.6 Downtime constraints

- Range-exclusion on `EquipmentUnavailability`: no two downtime rows per
  equipment overlap. (Today has no such constraint; two overlapping blocks
  can exist.)
- A downtime row carries its cause (breakdown vs maintenance) and a
  reference to its source record, so the equipment log can show *why*.

---

## 3. What this collapses

| Weakness today | Why it goes away |
| --- | --- |
| Availability is inconsistent (stored column drifts) | Stored column removed; availability is derived. |
| `log_trip` picks any hire period for the equipment | Trips reference a hire period that covers the trip date; cross-rental mixing impossible. |
| `remove_machine` can wipe arbitrary history | Removing a replacement is "delete this hire period"; marks outside its active days were already unreachable. |
| Cross-rental double-booking a primary | Prevented by the scoped exclusion constraint on `PRIMARY` hire periods. |
| `OffHire` as a separate table | Expressed as unavailability + sheet-gating on the line. One truth. |
| Two overlapping downtime blocks | Forbidden by range-exclusion. |
| Two parallel worklog apps | `apps/workdays` retired; `apps/worksheets` canonical. |

---

## 4. What this does **not** fix (separate follow-ups)

- **Server-side billing / persisted invoices.** Invoices still render
  client-side in the browser. Needs its own design pass.
- **Finalisation / close-month.** Nothing yet prevents a clerk from
  rewriting a prior month after invoicing. Needs a `closed_through`
  concept.
- **Dialog-level optimistic lock.** Every dialog command still skips
  `expected_revision`. One-line fix across `_command` in
  `apps/worksheets/mutations.py`, deferred.
- **`DayMark` HOURLY-with-null-hours constraint.** Check constraint
  should require `hours > 0` when `mark='HOURLY'`.
- **`FIXED` rental period enum.** Dead code in `apps/rentals/enums.py`;
  rentals are open-ended by rule.
- **`planned_end_date` lies.** Today informational, never bounds hires.
  Either delete or move to the hire period as an expected end.
- **Loan billing surface.** Within this design, a machine helping another
  rental for a few days is modelled as a `REPLACEMENT` on the receiving
  rental; its own primary rental keeps billing untouched. Billing
  mechanics are as they are today.

---

## 5. Decisions locked in

1. **Loans / shared equipment are modelled as replacements on the
   receiving rental.** No "shared assignment" concept, no relaxed
   exclusion on primaries.
2. **`HirePeriod.kind` ∈ `{PRIMARY, REPLACEMENT}`.** Exclusion constraint
   scoped to `PRIMARY`.
3. **Replacement rate = line's rate.** A replacement never carries its
   own rate.
4. **Replacement vs Resume is determined by data.** If the chosen
   equipment already has a hire period on the line, Resume (extend);
   else Replace (new period).
5. **Logging is active-only, symmetric across tiers.**
6. **Breakdown alone does nothing to availability.** Only "marked
   unavailable" creates an `EquipmentUnavailability` block.
7. **A breakdown is one record, may span days.** Adjacent BREAKDOWN
   marks attach to the open record; a gap starts a new one.
8. **Unavailability gates the sheet from the block's start date
   inclusive.**
9. **After resolution, the original equipment is READY but not active.**
   Clerk must Resume it.
10. **`apps/workdays` is legacy** and will be retired; `apps/worksheets`
    is canonical.
11. **`Equipment.availability_status` column, `sync_availability_status`,
    and the Celery sweep task are removed.** Availability is derived.
12. **Range-exclusion on `EquipmentUnavailability`** — no overlapping
    downtime rows per equipment.

---

## 6. Open items (not yet decided)

- Shape of the `HirePeriod.kind` enum (text choice vs small int).
- How `Breakdown` and `EquipmentUnavailability` refer to each other
  (FK direction) and whether maintenance uses the same shape.
- Whether `EquipmentUnavailability` keeps `MANUAL` as a cause or drops
  it (the earlier lean was: drop; everything becomes breakdown or
  maintenance).
- Whether the sheet's "line has no active machine" state is a first-class
  UI slot ("needs replacement") or just an empty column.
- Exact migration path from today's `RentalItem` + `HirePeriod` +
  `OffHire` to this shape. Needs a dedicated plan.

---

## 7. Next steps

1. Draw the concrete models and constraints for `HirePeriod` (with
   `kind`), `EquipmentUnavailability` (with range-exclusion and cause),
   and the worksheet entities under this redesign.
2. Write the migration plan and the retirement path for `apps/workdays`.
3. Pick up the separate follow-ups in §4 one at a time, each in its own
   PR.
