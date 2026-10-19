# Equipment availability walkthrough

Equipment exposes `availability_status` with `AVAILABLE` and `UNAVAILABLE`. It records operational downtime. Rental eligibility also depends on lifecycle, possession, commitments and price.

## Status and lifecycle

| Value | Meaning |
| --- | --- |
| `active` | The equipment record may be selected for business use. |
| Stored `availability_status` | Snapshot of whether downtime covers now. |
| `evaluated_availability_status` | Query annotation calculated for now or for a requested interval. GraphQL exposes it as `availabilityStatus`. |
| `available_for_assignment` | Combined answer after all availability checks. |

A machine can have no operational downtime while still being inactive, physically held, assigned or committed to a rental. Its operational enum can therefore be `AVAILABLE` while `availableForAssignment` is false.

The enum is maintained by downtime commands; it is not an editable `saveEquipment` input.

## Registering and ending downtime

[Equipment commands](../apps/equipments/services.py) authorize the actor and lock the equipment before writing a manual period. They save the period and synchronize its equipment's current status in one transaction.

- A period covers now when `started_at <= now` and its end is null or later than now.
- A current period makes the status `UNAVAILABLE`.
- A future period is retained without marking the machine unavailable now. An already finished period remains history.
- Ending or correcting a period recomputes status from **all** retained periods. Ending one of several current blocks keeps the status `UNAVAILABLE`.

[Breakdown commands](../apps/breakdowns/services.py) use the same synchronization helper when they create or correct downtime or mark equipment ready. Repair completion and return to site do not close downtime. Readiness can close the breakdown's period, provided no other incident sharing it still blocks that period. Other current downtime keeps the machine unavailable. Manual commands cannot close breakdown-owned periods.

Scheduled starts and ends can pass without another command. The existing Celery beat/worker setup runs `equipment.refresh_availability_statuses` every minute to refresh stored snapshots. Each candidate is rechecked under an equipment lock. Normal equipment reads independently calculate current status from dates, so their output remains current between scheduled sweeps.

## Getting availability

[availability_queryset](../apps/equipments/selectors.py) builds one annotated equipment query. [get_availability](../apps/equipments/selectors.py) limits that query to one equipment UID.

1. **Validate the interval.** Bounds must be timezone-aware, and an explicit end must be later than the start. The interval is `[from, until)`: start included, end excluded. An omitted end extends indefinitely.
2. **Find overlapping downtime.** A period overlaps when its end is null or after `from`, and its start is before an explicit `until`.
3. **Find rental use and possession.** Working assignments use `effective_until`; physical possession uses the separate `equipment_released_at`. An original assignment also counts as a commitment while its rental and item remain active.
4. **Check price eligibility.** Equipment needs an amount/currency and a nonnegative rate in an active currency with supported precision.
5. **Return each reason and the combined result.** Correlated `Exists` expressions calculate booleans; `Subquery` expressions supply a relevant reason or rental reference.

```text
available_for_assignment =
    active
    AND operationally_ready
    AND rate_selectable
    AND NOT physically_held
    AND NOT assigned
    AND NOT committed
```

| Query output | Source |
| --- | --- |
| `availabilityStatus` | `UNAVAILABLE` if any downtime overlaps the requested interval; otherwise `AVAILABLE`. |
| `operationallyReady` | No overlapping downtime. |
| `physicallyHeld` | An assignment's possession extends into the interval. |
| `assigned` | An assignment's working use extends into the interval. |
| `committed` | An initial assignment belongs to a currently active rental and item and begins before the requested end. |
| `hasRate` | Catalogue amount and currency are present. |
| `rateSelectable` | Catalogue amount is nonnegative and the currency is active/supported. |

The commitment rule currently reserves the original machine until the rental or item becomes terminal, including after a replacement. Completing work does not itself record physical return.

Requested dates apply to downtime and assignment intervals. Lifecycle flags, catalogue pricing and rental/item lifecycle checks use current stored values; the complete result is not a reconstruction of every historical business state.

## Why current status and an interval result can differ

Suppose maintenance is scheduled for 10:00–11:00 and it is now 09:00:

| Read | Operational result |
| --- | --- |
| `getEquipment` now | `AVAILABLE` |
| Availability for 09:00–10:00 | `AVAILABLE` |
| Availability from 09:00 with no end | `UNAVAILABLE`, because the indefinite interval includes maintenance |
| `getEquipment` at 10:00 | `UNAVAILABLE` |
| `getEquipment` at 11:00 | `AVAILABLE`, unless another period covers that instant |

Rental creation currently requests availability with no end, so scheduled future downtime can prevent a new indefinite hire.

## Getting unavailability

- `get_unavailability(uid)` returns one retained period and its equipment.
- `unavailability_queryset(equipment_uid)` returns the equipment's retained history, newest start first.
- Optional `date_from`/`date_to` select periods overlapping that window. A period ending exactly at `date_from` or starting exactly at `date_to` is excluded.
- `isCurrent` indicates whether a returned period covers now. Reading history does not change a period or equipment state.

## Delivery status

[Migration 0005](../apps/equipments/migrations/0005_equipment_availability_status.py) adds the enum field, backfills current downtime and restricts stored values. It has not been applied; the missing historical migration parents described in the [pricing report](RENTAL_PRICING_CHANGE_REPORT.md) still require recovery.

Added [regression tests](../tests/test_equipment_availability.py) for overlapping blocks, scheduled boundaries, current API reads, historical windows, physical holds and breakdown readiness. Tests and validation commands were not run, as instructed.
