# Customers

The customer register (`apps.customers`, table `customers_customer`). Rentals point at customers with a
protected foreign key, so customers are soft deleted, never removed.

## Fields and rules

| Field | Required | Rule |
|---|---|---|
| `name` | yes | Trimmed, at most 200 characters. Company names may hold digits and symbols (`Dar Roads & Bridges Co.`). |
| `phone` | yes | Normalised to E.164; unique (`uniq_customer_phone`, code `10001`). |
| `representativeName` | yes | A person's name (`validate_person_name`). |
| `representativePhone` | yes | Normalised to E.164; not unique, since one person may represent several customers. |
| `tin` | no | Written as `123-456-789` (the frontend's `tinNumberValidator`); unique when given (`uniq_customer_tin`, code `10002`). |
| `vrn` | no | TRA VAT registration number written as `40-012345-A`; unique when given (`uniq_customer_vrn`, code `10003`). |
| `email`, `address` | no | Empty text clears them on update. |

TIN and VRN are checked, never reshaped: `123456789` or `40-012345-a` are rejected (`9002`), not rewritten.
Deleted customers keep their phone, TIN and VRN, so a returning customer is restored rather than re-created.

The database constraints back the service checks: a save that loses a race to the same value answers the
duplicate code, not `9004`.

## API

`createUpdateCustomer(input)` creates (no `uid`) or updates. `name`, `phone`, `representativeName` and
`representativePhone` are required on both, through `Utils.empty_and_null_checker` (`9005` names the missing
field). On update an omitted `email`, `address`, `tin` or `vrn` is kept. Customers
registered before representatives were recorded get one the first time they are edited.

`deleteCustomer(uid)` soft deletes. `getCustomer` and `getCustomerPageable` read; the pageable `filters.search`
matches name, phone, email, address, TIN, VRN and the representative. `includeInactive` lists
deactivated customers too.
