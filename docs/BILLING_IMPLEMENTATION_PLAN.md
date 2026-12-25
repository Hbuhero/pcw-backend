# Rental billing and invoices: implementation plan

Goal: the server works out what a rental has cost so far, invoices any part of it
(a period, some machines, or both), records what was paid, and shows what is still
owed.

Status: the screens (phases 4 and 5) are built for review and run on a simulator inside
the frontend. The backend (phases 1–3) is not started. The six questions in
[section 9](#9-questions-to-confirm) have defaults, so phase 1 can begin. Question 1
must be answered before phase 2, because the other answer changes the tables.

Backend branch: `feat/billing`. The frontend gets a branch of the same name.

---

## 1. The module in plain terms

- **Bill:** everything the rental has cost up to today. It grows as days are marked
  on the work sheet. Nobody types it in.
- **Invoice:** a numbered request for payment for part of the bill. Once issued, its
  figures never change.
- **Payment:** money received against one invoice, in full or in part, recorded by
  hand for now.
- **Debt:** the bill minus the payments.

| Figure | How it is worked out |
| --- | --- |
| Invoiced | Total of the rental's invoices that are not void |
| Not invoiced | Work up to today that is on no invoice, plus VAT |
| Billed to date | Invoiced + Not invoiced |
| Paid | Payments on those invoices |
| Outstanding | Invoiced − Paid |
| Debt | Billed to date − Paid |

Example, one excavator at TZS 800,000 a day:

| Step | Amount (TZS) |
| --- | ---: |
| 10 full days + 4 extra hours (4 × 100,000) | 8,400,000 |
| VAT 18% | 1,512,000 |
| **Invoice INV-2026-0001** | **9,912,000** |
| Customer pays part | 5,000,000 |
| Outstanding (invoice is now *Partially paid*) | 4,912,000 |
| 3 more full days + VAT, not invoiced yet | 2,832,000 |
| **Billed to date** | **12,744,000** |
| **Debt** | **7,744,000** |

---

## 2. What existed before this work

| Area | State |
| --- | --- |
| Work to bill | Complete in `apps/worksheets`: day marks, extra hours, off-hire, lowbed trips, VAT setting |
| Prices | Agreed daily rate on `RentalItem`; optional extra-hour rate on `LineTerms` |
| Pricing rules | **Only in the frontend** (`shared/helpers/worksheet-calc.helper.ts`). The server stores marks and never prices them |
| Invoice | Work Log → Export → Invoice prints a page from browser figures. No number, nothing saved, and the same days can be printed twice |
| Rental page | The Billing tab is a placeholder. The "Complete rental" button is permanently disabled, and the API has no such operation |
| `apps/payments` | Only a cash-account register. It is not in `config/modules.py`, so the API does not expose it |
| Protection | None. Marks from an invoiced month can be edited; a rate change reprices the whole rental |

Two faults in the browser pricing that the server version must not copy:

- A machine with **no agreed price** is billed at 0 without warning.
- An **hourly day with no hours** is billed at 0 without warning. The local database
  has one.

Older documents disagree with the code. The frontend's `.codex/…/08-invoices.md`
predates the work sheet (day + night categories, resumed hours, operator money).
`API.md`, `OPERATIONS.md` and the rentals `README.md` describe rental completion
operations that are not in the API. This plan follows the code.

---

## 3. Design decisions

### 3.1 The server prices the work, in `apps/worksheets/pricing.py`

Pricing sits beside the marks it reads, one layer below billing. It takes a rental
and a date range and returns one **charge** per billable thing:

| Kind | One per | Quantity × price |
| --- | --- | --- |
| `WORK` | line and day | 1 or ½ day × daily rate; an hourly day is hours × daily rate ÷ 8 |
| `EXTRA` | line and day | hours × the line's extra-hour rate, or daily rate ÷ 8; a fixed day charge replaces both |
| `TRIP` | lowbed trip record | trips × price per trip |

These are today's sheet rules, ported unchanged:

- a line bills one machine a day, and a replacement bills at the line's rate;
- off-hire days and days after the rental ended are never billed;
- days after today are not billed until they arrive.

Each charge is rounded half-up to the currency's decimal places (0 for TZS). Every
total is then a plain sum, so lines, months and invoices always add up.

Pricing also returns **problems**: a line with work but no price, and an hourly day
with no hours. Each names its contracted item. The "not invoiced" period of a bill
includes the days they hold back, so unpriced work is never left out silently.

*Trade-off:* the grid must price unsaved edits, so the browser keeps its own copy of
the rules. Both copies run against one shared file of cases (phase 1), so they cannot
drift apart unnoticed.

### 3.2 An invoice stores one row per charge, not just a period

The simpler option is to store a from–to range per invoice and forbid overlaps. It
breaks in normal use: a day filled in late, inside a period already invoiced, could
never be billed.

Storing the charges solves four things at once:

- **No double billing.** A unique constraint allows a line, day and kind on one live
  invoice only.
- **Late entries are safe.** An unfilled day stays "not invoiced" and goes on the next
  invoice.
- **Any selection works.** By period, by machine, or both; days already invoiced are
  skipped.
- **Disputes are answerable.** The invoice can list exactly which days it covers.

Charges point at the rental line and date, never at the `DayMark` row: the sheet
hard-deletes marks when a cell is cleared.

### 3.3 Issued figures are copies

An invoice keeps its own rates, VAT percentage, and customer and site details. Later
changes to a price, the VAT setting or a customer's name do not alter it.

A price can therefore still change after invoicing; the new rate applies only to days
not invoiced yet. This replaces the `TODO(invoice)` in `rentals/services.py`, which
planned to refuse the change.

### 3.4 Invoiced days are locked on the work sheet

Otherwise the sheet and the invoice would disagree. Worksheets sit below billing and
may not import it, so they ask through a hook: the pattern `apps/rentals/hooks.py`
already uses.

```python
# apps/worksheets/hooks.py
@dataclass(frozen=True)
class InvoicedCharge:
    kind: str  # WORK | EXTRA | TRIP
    work_date: date
    rental_item_id: int | None
    trip_id: int | None
    reference: str  # shown in the refusal: "3 Dec is on INV-2026-0004"


class Invoices(Protocol):
    def invoiced(self, *, rental: Rental, start: date, end: date | None) -> list[InvoicedCharge]: ...
```

`BillingConfig.ready()` fills it in. An unfilled hook raises, as the rentals one does.

| Sheet command | Refused when |
| --- | --- |
| Set, change or clear a mark | that line and day has an invoiced `WORK` charge |
| Set or clear extra hours | that line and day has an invoiced `EXTRA` charge |
| Off hire, clear month, remove machine | the days it would clear hold any invoiced charge |
| Delete a trip | the trip is invoiced |

Forgotten extra hours can still be added to an invoiced day. They become a new
charge for the next invoice.

### 3.5 Invoice status is worked out, never stored

| Status | When |
| --- | --- |
| `UNPAID` | no payments |
| `PARTIALLY_PAID` | payments below the total |
| `PAID` | payments equal the total |
| `VOID` | the invoice was voided |

`overdue` is a separate flag: a due date has passed and money is still owed. Recording
a payment is therefore the only step needed to update an invoice. A stored status
would need syncing, which is the drift `Equipment.availability_status` suffers from.

### 3.6 One way in for money

`services.record_payment(...)` is the only function that adds a payment. A person calls
it through a form today; a gateway callback or a simulator can call the same function
later. A payment reference is unique per invoice and method, so a repeated callback or
a double click cannot count the same slip twice.

### 3.7 Preview, then issue; no saved drafts

The preview is the draft. Issuing sends back the total the person saw
(`reviewedTotal`), and the server recalculates under the rental lock. If a mark, rate or
VAT changed in between, it refuses and asks for a fresh preview. Creating a rental
already works this way with `reviewedDailyRate`.

---

## 4. Data model: new app `apps/billing`

Four tables. No existing table changes.

**`Invoice`**

| Field | Notes |
| --- | --- |
| `reference` | `INV-2026-0001`, unique; the year comes from `issued_on` |
| `rental`, `currency` | protected foreign keys |
| `period_from`, `period_to` | the period asked for; `period_to` is not after today |
| `issued_on`, `due_on` | `issued_on` may be in the past; `due_on` is optional |
| `customer_name`, `customer_tin`, `customer_vrn`, `site_name` | copies |
| `vat_percent`, `subtotal`, `vat_amount`, `total` | check: total = subtotal + VAT, and total > 0 |
| `notes`, `voided_at`, `void_reason` | check: both void fields set, or neither |

**`InvoiceCharge`**

| Field | Notes |
| --- | --- |
| `invoice`, `kind`, `work_date` | |
| `rental_item` | empty for a trip |
| `trip` | set only for a trip |
| `equipment` | the machine that did the work |
| `quantity`, `unit` | `DAY`, `HOUR` or `TRIP` |
| `unit_price` | five decimals, because a rate ÷ 8 needs them; empty for a fixed day charge |
| `amount` | rounded to the currency |
| `active` | from `BaseModel`; voiding sets it to false, which frees the days |

- Unique (`rental_item`, `work_date`, `kind`) where active and not a trip.
- Unique (`trip`) where active.
- `AUDIT_EXCLUDE = True`: the invoice is audited, and hundreds of charge rows would
  only bury it.

**`InvoicePayment`**

| Field | Notes |
| --- | --- |
| `invoice`, `paid_on`, `amount` | amount > 0; `paid_on` is not in the future |
| `method` | `CASH`, `BANK`, `MOBILE_MONEY`, `CHEQUE` |
| `reference` | required except for cash; unique per invoice and method |
| `notes`, `removal_reason` | removing a payment is a soft delete with a reason |

**`InvoiceSequence`** holds one row per year with the last number used. It is locked
while a number is taken, so numbers have no gaps. A void invoice keeps its number.

Payments live here, not in `apps/payments`: an invoice's status depends on its payments
and a payment on its invoice, so two apps would import each other.

---

## 5. Backend API

Status codes `10700–10799`. Layer: between `apps.dashboard` and `apps.worksheets`.

| Operation | Permission |
| --- | --- |
| `getInvoicePageable`, `getInvoice`, `getInvoiceSummary` | `can_view_invoices` |
| `getRentalBillPageable`, `getRentalBillSummary`: one row per rental with the section 1 figures, and their totals | `can_view_invoices` |
| `getRentalBill(rentalUid)`: one rental's figures in total and per line, its charges and its problems | `can_view_invoices` |
| `previewInvoice(input)` | `can_manage_invoices` |
| `issueInvoice(input)`, `voidInvoice(uid, reason)` | `can_manage_invoices` |
| `recordInvoicePayment(input)`, `removeInvoicePayment(uid, reason)` | `can_record_invoice_payments` |

- **Selection input:** `rentalUid`, `periodFrom`, `periodTo`, `itemUids` (left out means
  every line, an empty list means none, so lowbed can be billed alone), `includeTransport`. Issuing adds `issuedOn`, `dueOn`, `notes` and
  `reviewedTotal`.
- **Invoice filters:** customer, rental, status, overdue, issued between, and one search
  term across reference, customer and site.
- **Bill filters** (`RentalBillFilterInput`): `search`, `customerUid`, and `standing`:
  `TO_INVOICE`, `OWING`, `OVERDUE` or `SETTLED`. The list sorts by any money column.
- **A bill's charges** each carry the uid and reference of the invoice they are on, or
  null. `getRentalBill` also returns `subtotal`, `vatPercent`, `vatAmount`, the "not
  invoiced" period and the customer's TIN and VRN.
- **Payment mutations answer the invoice**, so the screen's row and detail update
  together.
- **Roles:** the system role gets the new permissions from `make seed`. An administrator
  gives them to others on the Roles screen.

Rules in `services.py`:

- **Issue:** lock the rental, then price, then drop charges already invoiced. Refuse if
  nothing is left, if a selected line has work but no price, or if the total differs from
  `reviewedTotal`. An hourly day without hours is only a warning; it stays uninvoiced.
- **Void:** refuse while the invoice has payments, so money never disappears from view.
  Needs a reason.
- **Record a payment:** lock the invoice. Refuse a void invoice, or an amount above the
  balance.
- **Lock order:** rental → invoice → sequence. The sheet also locks the rental first, so
  issuing and editing cannot interleave.

**The bill list prices every rental.** "Not invoiced" exists nowhere until the marks are
priced, and sorting or totalling by debt needs it for all rentals, not one page. So
`pricing.py` takes many rentals at once and loads their marks, terms and trips in bulk:
a fixed number of queries, however many rentals there are. The list and its summary share
that code. *Trade-off:* the work grows with the days logged. If the page becomes slow,
store each rental's not-invoiced total and refresh it when its sheet changes. That is not
worth its upkeep yet.

**Paid per machine** is a calculated share, because a payment covers a whole invoice:
the payment is split across the invoice's lines by their amounts. The last line takes the
rounding remainder, so the columns add up.

---

## 6. Frontend

Follows `docs/GRAPHQL_STORE_PLAN.md`: tables and dialogs through the store, one-off reads
through `GraphqlService`. No new service class is needed.

| Piece | Where |
| --- | --- |
| Entities | `store/entities/invoice/` and `store/entities/bill/`, each with a `.graphql.ts` and a `.model.ts` |
| Bills, `/billing` | `modules/management/billing/`: cards for billed, not invoiced, paid and debt, then one row per rental |
| One bill, `/billing/:rentalUid` | `specific-bill/`: the breakdown (by machine, by month, paid and owed), the figures, and the bill's invoices with "Create invoice" |
| Breakdown | `bill-breakdown/`: each line opens to its days, and each day links to its invoice |
| Invoices, `/invoices` | `modules/management/invoice/`: cards for outstanding, overdue and paid this month, then the table |
| One invoice, `/invoices/:id` | `specific-invoice/`: the invoice as the customer sees it, amount due, payments, a link to its bill |
| Issue dialog | `invoice-issue/`: period, machines and lowbed, with a live preview and its problems |
| Payment dialog | `payment-add/`: amount starts at the balance |
| Reason dialog | `invoice-reason/`: shared by void and remove payment |
| Invoice paper | `invoice-document/`: one layout for the preview, the invoice page and the printed sheet, as a summary or day by day |
| Preview panel | `shared/components/paper-panel/`: the grey panel with pill tabs around a white sheet |

Changes to existing screens:

- **Rental page:** a "View bill" button replaces the placeholder Billing tab, so a bill
  has one home. `completionIssues`, `billingRevision`, `invoiceCount` and the disabled
  button go too.
- **Rental page, equipment table:** Billed, Paid and Owed columns from `getRentalBill`, shown
  only with `can_view_invoices`. Still one row per contracted item.
- **Work Log:** invoiced cells are read-only and name their invoice. Without this, one
  locked cell would make the whole grid save fail.
- **Work Log → Export:** the Invoice option is removed. "Create invoice" opens the issue
  dialog for that rental and month, so every invoice has a number.

---

### The simulator

`src/app/simulation/billing/` answers the billing operations in the browser, using the
real rentals and work sheets. Invoices and payments are kept in that browser only.
`environment.SIMULATE_BILLING` turns it on, and only `environment.ts` does. When the
backend is ready, delete the folder, the flag, its line in `graphql.module.ts` and the
notice on the four billing and invoice pages. The screens already send the operations in
section 5.

---

## 7. Phases

One commit per phase. Each backend phase ends with `make ci`; each frontend phase ends
with a build, `npm run validate:graphql` and a check in the browser. The frontend has no
unit tests today.

### Phase 1: pricing on the server

- [ ] Rentals: every line of a rental uses one currency, and it cannot change once work
      is recorded (`work_log().has_work`). Local data has no mixed rental.
- [ ] `apps/worksheets/pricing.py`, as in 3.1.
- [ ] `apps/worksheets/tests/pricing_cases.json`: full, half, hourly, hourly without
      hours, extra hours (default, custom rate, fixed charge), breakdown, replacement,
      off hire, ended rental, trips, missing price, and a rate that does not divide by 8.
- [ ] Frontend: round each charge as the server does. Add `npm run validate:pricing`,
      which bundles the helper with esbuild and checks it against the same file.

**Done when** both sides give the same amounts for every case.

### Phase 2: issue, void and lock

- [ ] `scripts/new_app.py billing --model Invoice --verbose "Billing and invoices"`.
- [ ] Move the generated line in `pyproject.toml` above `apps.worksheets`. The scaffolder
      puts it at the bottom, where importing worksheets is forbidden.
- [ ] Models and migration; preview, issue and void; list and detail queries.
- [ ] `apps/worksheets/hooks.py`, the four guards, and code `10605`. `getWorksheet` also
      returns the invoiced cells.
- [ ] Replace the `TODO(invoice)` comment with the rule in 3.3.

**Tests:** the same day cannot be invoiced twice, including from two connections at once;
a late day goes on the next invoice; a price, VAT or customer change leaves an issued
invoice as it was; a stale total is refused; each guard refuses; voiding frees the days;
numbers have no gaps; each operation checks its permission.

### Phase 3: payments and figures

- [ ] `InvoicePayment`, record and remove; status and overdue in the list query.
- [ ] `getRentalBill`, `getRentalBillPageable`, `getRentalBillSummary` and
      `getInvoiceSummary`.

**Tests:** the example in section 1, figure by figure; part, full and excess payments; a
repeated reference; removing a payment reopens the balance; line figures add up to the
rental's; bill rows add up to the summary; the bill list runs the same number of queries
for 2 rentals as for 20.

### Phase 4: billing and invoice screens

- [x] Entities, routes, both registers, the bill and invoice pages, the three dialogs and
      the invoice paper, on the simulator.
- [ ] Switch to the backend and delete the simulator.

**Done when** the section 1 example can be done entirely in the browser.

### Phase 5: rental and Work Log screens

- [x] "View bill", equipment columns, locked cells, export change.
- [x] Delete `invoice()` and the invoice branch of `worksheet-export`.

**Done when** no screen can print an invoice that is not saved.

### Phase 6: documentation

- [ ] `apps/billing/README.md`; billing sections of `API.md` and `OPERATIONS.md`.
- [ ] Remove the operations that no longer exist from those files and the rentals README.

### Rollout

1. Deploy the backend (phases 1–3), then run `make migrate` and `make seed`. The current
   screens keep working.
2. Deploy the frontend (phases 4–5). Never before the backend: outside development the
   simulator is off, and the billing screens and the Work Log would fail.
3. **Enter the past before trusting the debt figures.** Existing work starts as "not
   invoiced", so customers who already paid would show as owing. For each such rental,
   issue an invoice with its real date and record the real payments.

The planned availability redesign can follow. Invoices depend only on the rental line,
the machine and the date, none of which it changes.

---

## 8. Not in this version

| Left out | Why, and what would bring it in |
| --- | --- |
| Payment gateway or simulator | You asked to assume none. It plugs into `record_payment` (3.6) once a provider is chosen |
| Discount or final override | Not in your brief; the older spec lists it as optional. See question 4 |
| Credit notes | Correct an unpaid invoice by voiding and reissuing. Add these if paid invoices often need changes |
| Operator money | Nothing records what an operator is owed, so it cannot be calculated |
| Overdue reminders, emailed invoices, an online payment page | The overdue flag and filter come first. Emailing and paying would become two more tabs beside the invoice preview |
| Server-made PDF | Print → Save as PDF already works |
| Linking payments to cash accounts | That register has no screen or API yet |
| TRA fiscal receipts (EFD) | This invoice does not replace one. Confirm the obligation with your accountant |

---

## 9. Questions to confirm

| # | Question | Default in this plan |
| --- | --- | --- |
| 1 | **How are extra hours charged?** The sheet charges by the hour. The rule given on 25 October pools them: each 8h is a day, and a remainder under 5h is half a day | By the hour, as the sheet prints today |
| 2 | Can a customer pay more than an invoice's balance, as an advance? | No, refused |
| 3 | Is VAT added to every invoice, whoever the customer is? | Yes, as today |
| 4 | Is a discount needed when issuing an invoice? | No |
| 5 | Are extra hours charged on a breakdown day or a blank day? The sheet does so today | Yes, unchanged |
| 6 | Can a rate change after some days are invoiced? | Yes, for days not invoiced yet |

Question 1 changes real money. At TZS 800,000 a day, before VAT:

| Extra hours | By the hour | Pooled |
| --- | ---: | ---: |
| 2 | 200,000 | 400,000 |
| 26 | 2,600,000 | 2,800,000 |

Pooling would also change the design: the charge would belong to a whole period instead
of a day, so `EXTRA` could no longer be one row per day.
