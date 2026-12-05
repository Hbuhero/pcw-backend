# Operators

The register of independent machine operators (business contacts, not sign-in users).
Django label `operators`; tables `operators_operator` and `operators_operator_equipment`.

## Record

- **Contact:** `name`, `phone`.
- **Identity:** `dateOfBirth` (not in the future) and `licenceNumber` (trimmed, free-form,
  unique among operators that are not deleted — a deactivated operator keeps theirs; a deleted
  one frees it). Constraint `uniq_operator_licence_number`.
- **Next of kin:** `nextOfKinName`, `nextOfKinPhone` (normalised; must differ from the operator's phone).
- **Equipment they can operate:** one `OperatorEquipment` row per machine, unique while live
  (`uniq_operator_equipment`). A row per link — not a `ManyToManyField` — so each grant is audited
  and stamped, and removal is a soft delete; re-adding a machine creates a new row.

Operators registered before these fields existed hold NULL / blank values until next edited.

## API

`createUpdateOperator` — on create, date of birth, licence and next of kin are required. On update
an omitted (null) field keeps its value; licence and next of kin can change but not be cleared.
`equipmentUids` is the full set (omit to keep it; `[]` clears it). New links need active
equipment; a link to equipment deactivated since it was granted may stay.

`getOperatorPageable` searches name, phone and licence; `filters.equipmentUid` returns operators
qualified on that machine.

Codes `10200–10299`: 10200 not found, 10201 duplicate licence, 10202 next-of-kin phone equals the
operator's, 10203 equipment missing or inactive.
