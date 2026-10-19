# Operator

Registered as `apps.operator`, retaining the `operators` Django label and `operators_operator` table for existing assignments and work records.

`saveOperator` accepts explicit contact values and update-only `active`. New operators start active. Empty phone text clears the phone; null or omission retains the existing value. Work-history and utilisation queries remain available.

Recover the original operator migration files into this package before applying migrations to an existing installation.
