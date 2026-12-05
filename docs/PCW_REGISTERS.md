# PCW Register API

The API provides customer, equipment, operator, currency, rental, Work Log,
breakdown and maintenance records. Operational workflows and rollout requirements
are described in [Operational modules](OPERATIONS.md). Financial features remain
deferred; there is no live billing calculation or receipt posting API.

## Access and operations

Run `manage.py seed` after applying migrations to synchronize permissions and
roles. Service operations and GraphQL resolvers enforce their permissions.
`SUPER_ADMIN` receives the declared permission catalogue through RBAC sync.

| Register | Main reads | Main writes |
| --- | --- | --- |
| Customers | `getCustomer`, `getCustomerPageable` | `createUpdateCustomer`, `deleteCustomer` |
| Equipment | `getEquipment`, `getEquipmentPageable`, `getEquipmentAvailability`, `getEquipmentAvailabilityPageable` | `createUpdateEquipment`, `createUpdateEquipmentUnavailability`, `endEquipmentUnavailability` |
| Operators | `getOperator`, `getOperatorPageable` | `createUpdateOperator`, `deleteOperator` |
| Currencies | `getCurrency`, `getCurrencyPageable` | `saveCurrency`, `deactivateCurrency` |
| Work categories | `getWorkCategory`, `getWorkCategoryPageable` | `saveWorkCategory`, `archiveWorkCategory` |
| Rentals and operations | See [Operational modules](OPERATIONS.md) | See [Operational modules](OPERATIONS.md) |

Paged reads use the shared `searchDto` contract. Reference registers omit inactive
records by default; use `filters: {includeInactive: true}` to include them.
The [schema snapshot](schema.graphql) is the complete API contract.

## Data and history

- Customers and operators are business contacts, separate from authentication
  users. Customers carry a representative and an optional TIN and VRN, each unique when
  given. See the [customers guide](../apps/customers/README.md).
- Operators carry date of birth, a licence number unique among operators that are
  not deleted, next of kin, and the equipment they can operate (one audited link per
  machine). See the [operators guide](../apps/operators/README.md).
- Shared validators handle names, phones, email and monetary values. Currency
  precision is limited to the two decimal places supported by monetary storage.
  Referenced currency codes and precision cannot change.
- Reference records retain history through the existing active/deleted lifecycle.
  Equipment codes remain reserved after archival.
- Equipment stores its current catalogue daily rate and currency. Rental items
  retain their agreed price snapshots; later catalogue edits do not rewrite them.
  Missing catalogue prices remain explicit unresolved values.
- Rental items retain their original machine and price when the physical
  performer changes. Working assignment intervals and physical possession are
  independent records. See the [rental guide](../apps/rentals/README.md).
- Availability reads require a `from` timestamp and accept an optional exclusive
  `until`. They account for downtime, rental commitments and physical holds.
- Manual downtime commands cannot alter blocks owned by breakdown or maintenance
  workflows. Each owning workflow closes only its own block.

Business migration files were removed from the workspace after preparation.
Resolve their restoration or regeneration before rollout; see
[Operational modules](OPERATIONS.md). The schema snapshot has been generated;
tests, builds and database migrations have not been run.
