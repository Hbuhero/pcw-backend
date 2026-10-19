# Equipment

Registered as `apps.equipment` with the existing `equipment` Django label and database tables.

Equipment lifecycle uses `BaseModel.active`. Its `availability_status` enum is `AVAILABLE` or `UNAVAILABLE`, derived from current downtime. `saveEquipment` creates or updates explicit identity fields, current `dailyRate`/`currency` and update-only `active`. The catalogue price and currency can be explicitly cleared together; omitted update fields retain their values.

Rental items retain their fixed `agreed_rate` and `is_rate_negotiated`; catalogue changes and machine replacements do not reprice them. The rate-history model and API have been removed.

Manual downtime uses the explicit end command. Availability intervals are `[start, until)`; an omitted end extends indefinitely. Operational blocks, commitments, physical holds and catalogue-price eligibility all affect selection.

Manual block services use `create_equipment_unavailability` and `update_equipment_unavailability`. Creation requires equipment, a timezone-aware start, and a reason of 1 to 240 trimmed characters. Updates preserve omitted fields; `supplied_fields` distinguishes explicit nulls. Notes can be cleared, but equipment, start, reason, and a recorded end cannot be cleared. A block cannot move to another equipment record, and closing an open block requires `end_equipment_unavailability`. `saveEquipmentUnavailability` dispatches to the appropriate service.

Manual and breakdown downtime commands synchronize the stored enum atomically. A Celery task is scheduled every minute for future start/end boundaries; read queries evaluate downtime directly. See the [availability walkthrough](../../docs/EQUIPMENT_AVAILABILITY.md) for the point-in-time and interval rules.

Original equipment migration parents were removed with the previous folder and must be recovered before applying the prepared rate-history removal migration. See the [pricing report](../../docs/RENTAL_PRICING_CHANGE_REPORT.md).
