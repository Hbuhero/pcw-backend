# PCW Register API

The backend GraphQL API includes the customer, equipment, operator, cash-account, currency, rental and work registers, plus a live billing preview.

## Access

Run `manage.py seed` after migrations to sync the declared permissions and roles. `DATA_ENTRY` can view currencies and maintain the customer, equipment, operator, and cash-account registers. `SUPER_ADMIN` is a locked role automatically granted every declared permission by RBAC sync. GraphQL resolvers enforce API permissions; Django admin enforces its own permissions. Customer, equipment, operator and rental commands also enforce their operation permissions in services.

| Register | Read operations | Write operations |
|---|---|---|
| Customers | `getCustomer`, `getCustomerPageable` | `saveCustomer`, `deleteCustomer` |
| Equipment | `getEquipment`, `getEquipmentPageable`, `getEquipmentAvailabilityPageable` | `saveEquipment`, `saveEquipmentUnavailability`, `endEquipmentUnavailability` |
| Operators | `getOperator`, `getOperatorPageable` | `saveOperator` |
| Cash accounts | `cashAccount`, `cashAccountsPageable` | `createCashAccount`, `updateCashAccount`, `deactivateCashAccount` |
| Currencies | `currency`, `currenciesPageable` | `createCurrency`, `updateCurrency`, `deleteCurrency` (soft delete) |
| Rentals | `rental`, `rentalsPageable`, `activeRentalsPageable`, `rentalItemsPageable`, `rentalAssignmentsPageable` | `createRental`, `updateRentalMetadata`, `addRentalItem`, `assignRentalOperator`, `replaceRentalEquipment`, `cancelRentalItem`, `completeRentalItem`, `reopenRentalItem`, `cancelRental`, `completeRental`, `reopenRental`, `releaseRentalEquipment` |
| Workdays | `workDays`, `workDay`, `workShift`, `unfinishedShiftGroups` | `recordWorkDay`, `updateWorkDay`, `addWorkShift`, `updateWorkShift`, `moveWorkShift`, `voidWorkShift`, `closeShiftGroup`, `confirmFieldOperatorPayment` |
| Billing preview | `billingPreview`, `completionReview` | — (calculated from current rental/work records) |
| Breakdowns | `breakdown`, `breakdownsPageable`, `repairRecordsPageable` | `reportBreakdown`, `reportBreakdownOnWorkShift`, `correctBreakdown`, `recordRepair`, `correctRepairRecord`, `markRepairCompleted`, `markEquipmentReturnedToSite`, `markEquipmentReady` |

Paged list operations use the shared `searchDto` pagination contract. Customer, equipment, operator and work-category lists omit inactive records by default; pass `includeInactive: true` through their `filters` input to include them. Register updates change `active`; historical relationships remain readable.

Currency list queries omit inactive entries unless `includeInactive: true` is passed. Currency codes are normalized to uppercase, must contain three letters, and cannot be changed after creation; codes remain reserved after soft deletion. `deleteCurrency` soft-deletes the record so historical currency identity remains stored.

Customer and operator names are normalized and validated by the shared person-name validator. Optional phone numbers are normalized to E.164 using the configured default country code, and customer e-mail addresses are normalized and checked for valid, non-disposable addresses. Equipment names and codes, currency values, cash-account types, rates, and unavailability periods are validated by their domain services and model constraints before saving.

## Data and history

- Customers and operators are business records; they have no authentication user or equipment relationship. Operator records contain only a name and phone number; they do not collect identification details.
- Equipment code is case-insensitively unique and remains reserved after archival. Rates are exact two-decimal amounts, cannot be negative, and carry a three-letter uppercase currency code. Zero is accepted by the current nonnegative rule; confirm the zero-rate business policy before production billing.
- Cash account UID remains stable when its name changes or it is deactivated. Changes are covered by the platform audit trail. Currency cannot be changed after creation.
- Register records are archived or deactivated rather than deleted. Operators use the shared `active`/`deactivated_at` lifecycle; Django admin delete actions are disabled, and future foreign-key relationships should use protected deletion.
- Each Rental owns one customer, common currency and operator payment mode. Its RentalItems have independent start/lifecycle dates, a fixed `agreed_rate`, an `is_rate_negotiated` flag and a currency snapshot. The agreed rate defaults to the current equipment price; an explicit negotiated price may replace it when the item is created or added.
- Equipment stores its current `daily_rate` and `currency`, maintained through `saveEquipment`. Rate history is removed. Catalogue edits do not change existing agreed rates; billing reads the item's agreed rate.
- Rental creation and item additions lock equipment and reserve it atomically after checking unavailability and existing physical possession. Equipment assignments enforce one unreleased possession per machine and one working machine per billed item.
- Equipment replacement ends the prior working interval and starts a successor in the same item without changing its rate snapshot. The broken machine remains physically held until its assignment is explicitly released; another operator can take over at the handover time.
- Operator assignments use time-based half-open intervals scoped to a billed item. Completing/cancelling an item ends working use but does not return the equipment; `releaseRentalEquipment` records a separate physical return.
- `equipmentAvailabilityPageable(searchDto:, at:)` reports operational readiness and possession separately, including the current rental/item when equipment remains on site after replacement.
- An equipment unavailability period has a start and optional end. Ending an open period records a factual end instant; it does not create work or affect rental billing.
- Breakdown incidents reference the failed machine and, when applicable, the billed item, actual assignment, operator and interrupted work contribution. Several incidents may share one equipment unavailability period.
- Replacing equipment from a breakdown links the successor assignment to the incident. The original machine remains unavailable/held independently until its repair/readiness and physical release milestones are recorded.

## Current limits

This repository contains the backend API; register screens belong to the separate client. Zero-rate policy and register maintenance roles are provisional decisions noted in the Overall Implementation Plan. The rental model refactor and API schema are in progress; reconcile existing database and migration history before applying them to an existing installation.
