# Rentals

Manage rental agreements, agreed equipment prices, and physical returns.

## At a glance

```text
Customer
└── Rental · site, dates, payment mode
    ├── Item · excavator A, agreed price + currency
    │   └── Assignments · working intervals + physical returns
    └── Item · truck B, agreed price + currency
        └── Assignments · working intervals + physical returns
```

| Available now | Planned |
| --- | --- |
| Create, update and extend agreements | Billing eligibility for completion |
| Read, filter, and summarize rentals | Invoice price lock — Phase 13 |
| Replace equipment, cancel and record physical returns | Financial documents — Phases 13–14 |

Replacement commands are integrated with Work Log and breakdowns. Completion
remains blocked until authoritative billing eligibility is implemented. See
[Operational modules](../../docs/OPERATIONS.md) for the current workflow rules.

## How prices work

Example catalogue price: **TZS 150,000/day**.

| Input when creating an item | Stored agreed price |
| --- | --- |
| Price omitted or `null` | TZS 150,000 |
| `agreedDailyRate: "125000.00"` | TZS 125,000 |
| `agreedDailyRate: "0.00"` | TZS 0 |
| No input price and no catalogue price | `null` — flagged as missing |

```text
Catalogue: 150,000 ── create item ──► Agreed: 150,000
Catalogue: 180,000 ── later edit  ──► Agreed: 150,000 (unchanged)
```

- Currency defaults from equipment; supply `currencyCode` if unavailable. It must be active.
- Copying a catalogue amount keeps its currency. A supplied amount may use another currency.
- Prices must be finite, nonnegative, and fit storage/currency precision.
- Updates preserve omitted values; explicit `null` price/currency updates are rejected.

## Create → update

Use the same mutation for both examples. Replace `<...>` placeholders with real UUIDs.

```graphql
mutation SaveRental($input: RentalInput!) {
  createUpdateRental(input: $input) {
    code
    message
    data {
      uid
      reference
      items { uid agreedDailyRate currencyCode missingPrice }
    }
  }
}
```

**1. Create:** omit the rental UID. This item copies its equipment's price.

```json
{
  "input": {
    "customerUid": "<customer-uuid>",
    "siteName": "Mikocheni site",
    "periodType": "OPEN_ENDED",
    "startDate": "2026-10-21",
    "operatorPaymentMode": "THROUGH_COMPANY",
    "items": [{ "equipmentUid": "<equipment-uuid>" }]
  }
}
```

Use distinct equipment in a nonempty item list. `FIXED` requires `plannedEndDate` on or after the start; `OPEN_ENDED` leaves it unset. Payment mode also supports `PAID_ON_SITE`.

**2. Update:** use the returned rental and item UIDs. Other fields stay unchanged.

```json
{
  "input": {
    "uid": "<rental-uuid>",
    "items": [{ "uid": "<item-uuid>", "agreedDailyRate": "125000.00" }]
  }
}
```

| Update rule | Result |
| --- | --- |
| Omit a field or item | Keep its stored value |
| Add/remove an item or change original equipment | Not supported |
| Supply a null rental UID | Rejected |
| Edit a cancelled rental | Rejected |
| Correct a price after completion | Allowed; invoice enforcement is pending |

## Cancellation and return

Cancellation requires no valid work or financial documents.

```text
Cancel before assignment starts
  Reservation ── cancelRental ──► Reservation voided; no return recorded

Cancel after assignment starts
  Equipment held ── cancelRental ──► Still held
                 ── releaseRentalEquipment ──► Physical return recorded
```

| Event | Allocation effect |
| --- | --- |
| Future reservation | Blocks competing allocation; no current physical hold |
| Planned end date reached | Does not release equipment |
| Physical return | Ends the hold; maintenance blocks still apply |

Returns use the **assignment UID** and a timezone-aware, nonfuture `releasedAt` on or after the interval end.

Replacement commands preserve repeated-machine history:

```text
One item: A → B → C → A
Return A: closes both ended, unreleased A intervals for this item.
```

## API map

| Read | Operations |
| --- | --- |
| Agreements | `getRental`, `getRentalPageable` |
| Agreed prices | `getRentalItem`, `getRentalItemPageable` |
| Assignment history | `getEquipmentAssignment`, `getEquipmentAssignmentPageable` |
| Counts and blockers | `getRentalSummary`, `getRentalCompletionReview` |

| Write | Operations |
| --- | --- |
| Agreement and prices | `createUpdateRental`, `extendRental` |
| Cancellation and return | `cancelRental`, `releaseRentalEquipment` |
| Replacement assignments | `replaceRentalEquipment`, `endRentalReplacement` |
| Pending billing eligibility | `completeRental` |

| Access | Permission |
| --- | --- |
| Read | `can_view_rentals` |
| Manage agreements and returns | `can_manage_rentals` |
| Replacement commands | `can_replace_rental_equipment` |

## Developer notes

| Area | Rule |
| --- | --- |
| Structure | Customer app conventions; shared `Response` / `Page`; read-only admin |
| Validation | Mutations use `Utils` for required values; services check agreement, price, and lifecycle rules |
| References | `RNT-` + uppercase UUID hex; no sequence or billing revision |
| Lock order | Equipment by primary key → rental → write atomically |
| Availability | Equipment selectors read assignments and reservations directly; missing catalogue prices do not block allocation |
| Activity guards | Existing work and incident history protect cancellation and agreement changes; financial integration remains deferred |
| Assignment rules | One open interval per item; protected predecessor links and breakdown attribution |

### Setup and verification

- **Migrations:** business migration directories were removed from the workspace after preparation. Resolve restoration or regeneration before rollout; preserve existing database records. See [Operational modules](../../docs/OPERATIONS.md).
- **Tests:** [pricing and lifecycle coverage](../../tests/test_rental_pricing.py); concurrency coverage needs PostgreSQL. Tests, migrations, and validation commands were not run during implementation.
- **Schema:** `docs/schema.graphql` was regenerated with system checks skipped.
