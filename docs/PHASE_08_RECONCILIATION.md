# Catalogue price reconciliation

The phase-08 rate-history design has been superseded by the [agreed-rate change](RENTAL_PRICING_CHANGE_REPORT.md). The adopted replacement folders are the active apps. Their original customer/operator/equipment migration files must be recovered before existing migration chains can be applied.

Equipment now stores its current `daily_rate` and `currency`. Before applying the rate-history removal migration, retain a backup/export of `equipment_rate_history` if its rows must be kept. The migration copies effective history prices into the catalogue and preserves rental prices by renaming the existing snapshot field; it then drops the history table. See the change report for migration order and the recovery limitation.

Use `getEquipmentPageable(filters: {missingRate: true}, ...)` to list equipment missing a catalogue amount or currency. Reconcile each against source records, ensure its currency exists and is active, and use `saveEquipment(input: {uid, dailyRate, currency})` to save the current price. Equipment without a usable catalogue price remains ineligible for new assignment.

Historical agreements use each rental item's `agreed_rate` and currency snapshot. The current catalogue price does not establish an older agreement's price or whether it was negotiated. A new negotiated agreement explicitly supplies `agreedRate` and `isRateNegotiated: true`.

Register availability uses inherited `active`. After recovering historical migrations, preserve existing deactivation states/timestamps while reconciling any legacy customer/equipment lifecycle columns and indexes. The prepared work-category lifecycle migration performs that reconciliation for work categories. No migrations have been applied.
