# Rental system ERD

Analyzed on 2026-10-19. This diagram describes the **current ORM model declarations in the working tree**, including uncommitted files. It does not establish the schema or migration state of a running database. See the [short report](RENTALS_MODEL_REPORT.md) for usage, constraints and observed inconsistencies.

## Scope and notation

- Includes 15 models from the configured customer, operator, equipment, rental, workday, breakdown and business settings apps.
- Excludes billing/payment models, including `workdays.FieldPaymentConfirmation`, and user, authentication, audit, SSO and RBAC models and relationships. Rental fields dedicated to billing/payment control are omitted. Equipment rates, rental rate snapshots, currencies and repair costs remain as attributes of the included domain models.
- `||` means exactly one; `o|` means zero or one; `o{` means zero or many. Cardinalities describe stored foreign keys, not minimum child counts required by services.
- Labels identify the relationship field. All shown relationships use `on_delete=PROTECT` and target integer `id` values.
- All models except `RentalNumberSequence` inherit a unique public `uid`, timestamps, activation and soft deletion fields from the abstract `BaseModel`. Register availability uses `active`; other shared lifecycle fields and inherited user references are omitted from the boxes.

## Entity relationships

```mermaid
erDiagram
    Customer ||--o{ Rental : customer
    Rental ||--o{ RentalItem : rental
    RentalItem ||--o{ EquipmentAssignment : rental_item
    Equipment ||--o{ EquipmentAssignment : equipment
    EquipmentAssignment o|--o| EquipmentAssignment : replaces_assignment
    RentalItem ||--o{ OperatorAssignment : rental_item
    Operator ||--o{ OperatorAssignment : operator

    Rental ||--o{ WorkDay : rental
    WorkDay ||--o{ WorkShift : work_day
    RentalItem ||--o{ WorkShift : rental_item
    EquipmentAssignment ||--o{ WorkShift : equipment_assignment
    Operator ||--o{ WorkShift : operator
    WorkShift o|--o{ WorkShift : continuation_of
    WorkShift o|--o{ WorkShift : related_shift

    Equipment ||--o{ EquipmentUnavailability : equipment

    Equipment ||--o{ BreakdownIncident : equipment
    EquipmentAssignment o|--o{ BreakdownIncident : equipment_assignment
    Rental o|--o{ BreakdownIncident : rental
    RentalItem o|--o{ BreakdownIncident : rental_item
    WorkShift o|--o{ BreakdownIncident : affected_shift
    Operator o|--o{ BreakdownIncident : operator
    EquipmentUnavailability o|--o{ BreakdownIncident : unavailable_period
    BreakdownIncident o|--o| EquipmentAssignment : replacement_assignment
    BreakdownIncident o|--o{ WorkShift : caused_by_breakdown
    BreakdownIncident ||--o{ RepairRecord : incident

    Customer {
        bigint id PK
        uuid uid UK
        string name
        string phone
        string email
        text address
        string tin
        string vrn
        string representative_name
        string representative_phone
        boolean active
    }

    Operator {
        bigint id PK
        uuid uid UK
        string name
        string phone
        boolean active
    }

    Equipment {
        bigint id PK
        uuid uid UK
        string code UK "Case insensitive uniqueness"
        string name
        text description
        decimal daily_rate "Nullable current catalogue price"
        string currency "Nullable catalogue currency code"
        boolean active
        string availability_status "AVAILABLE, UNAVAILABLE"
    }

    Rental {
        bigint id PK
        uuid uid UK
        string number UK
        bigint customer_id FK
        date start_date
        string status "ACTIVE, COMPLETED, CANCELLED"
        string currency "Text snapshot"
        date completion_work_date "Nullable"
        datetime completed_at "Nullable"
        datetime cancelled_at "Nullable"
        text cancellation_reason
        text notes
        int version
    }

    RentalItem {
        bigint id PK
        uuid uid UK
        bigint rental_id FK
        decimal agreed_rate
        boolean is_rate_negotiated
        string currency "Text snapshot"
        date start_date
        string status "ACTIVE, COMPLETED, CANCELLED"
        date completion_work_date "Nullable"
        datetime completed_at "Nullable"
        datetime cancelled_at "Nullable"
        text cancellation_reason
        int version
    }

    EquipmentAssignment {
        bigint id PK
        uuid uid UK
        bigint rental_item_id FK
        bigint equipment_id FK
        bigint replaces_assignment_id FK, UK "Nullable predecessor"
        datetime effective_from
        datetime effective_until "Nullable end of working use"
        datetime equipment_released_at "Nullable physical return"
        text reason
        int version
    }

    OperatorAssignment {
        bigint id PK
        uuid uid UK
        bigint rental_item_id FK
        bigint operator_id FK
        datetime effective_from
        datetime effective_until "Nullable"
    }

    WorkDay {
        bigint id PK
        uuid uid UK
        bigint rental_id FK
        date work_date "Unique together with rental_id"
        text notes
        int version
    }

    WorkShift {
        bigint id PK
        uuid uid UK
        bigint work_day_id FK
        bigint rental_item_id FK
        bigint equipment_assignment_id FK
        bigint operator_id FK
        bigint continuation_of_id FK "Nullable root shift"
        bigint related_shift_id FK "Nullable associated shift"
        bigint caused_by_breakdown_id FK "Nullable"
        string type "DAY, NIGHT, EXTENSION"
        int actual_minutes
        int expected_minutes "Nullable"
        datetime started_at "Nullable"
        datetime ended_at "Nullable"
        string work_status "OPEN, INTERRUPTED, CLOSED"
        text closure_reason
        text correction_reason
        datetime voided_at "Nullable"
        text void_reason
        int version
    }

    Currency {
        bigint id PK
        uuid uid UK
        string code UK
        string name
        string symbol
        int decimal_places
        boolean active
    }

    EquipmentUnavailability {
        bigint id PK
        uuid uid UK
        bigint equipment_id FK
        datetime started_at
        datetime ended_at "Nullable"
        string reason
        text notes
        text end_reason
    }

    BreakdownIncident {
        bigint id PK
        uuid uid UK
        bigint equipment_id FK
        bigint equipment_assignment_id FK "Nullable failed assignment"
        bigint rental_id FK "Nullable"
        bigint rental_item_id FK "Nullable"
        bigint affected_shift_id FK "Nullable interrupted contribution"
        bigint replacement_assignment_id FK, UK "Nullable successor"
        bigint operator_id FK "Nullable"
        bigint unavailable_period_id FK "Nullable"
        datetime occurred_at
        text description
        text required_repairs
        string repair_status "OPEN, UNDER_REPAIR, REPAIRED"
        datetime repair_completed_at "Nullable"
        datetime returned_to_site_at "Nullable"
        datetime ready_for_work_at "Nullable"
        int captured_actual_minutes "Nullable"
        int captured_expected_minutes "Nullable"
        text correction_reason
        int version
    }

    RepairRecord {
        bigint id PK
        uuid uid UK
        bigint incident_id FK
        text description
        datetime performed_at
        decimal cost
        string currency "Text snapshot"
        string reference
        text correction_reason
        int version
    }

    RentalNumberSequence {
        bigint id PK
        string key UK
        bigint next_value
    }

    WorkCategory {
        bigint id PK
        uuid uid UK
        string name
        int minimum_base_minutes "Nullable"
        int maximum_base_minutes "Nullable"
        boolean active
    }
```

## Reading the relationships

- **Rental structure:** a customer can have many rentals. Each rental item represents a continuing agreement for one equipment position; equipment and operators are linked through assignment history. There is no direct equipment or operator foreign key on `RentalItem`.
- **Actual work:** `WorkDay` groups a rental's entries by date. Each `WorkShift` identifies the item, actual equipment assignment and actual operator. Its operator reference is independent of the item's default `OperatorAssignment`.
- **Shift history:** `continuation_of` points to a root shift whose work is being completed; `related_shift` records an associated shift, such as an extension link. Both are optional many-to-one self references.
- **Replacement history:** `EquipmentAssignment.replaces_assignment` is an optional one-to-one self reference: each assignment can have at most one predecessor and at most one successor.
- **Breakdowns:** equipment is required; rental, item, failed assignment, affected shift, operator and downtime links are nullable. A breakdown can therefore describe a machine outside a rental. Its replacement assignment is an optional one-to-one link. Resumed work can reference the breakdown through `WorkShift.caused_by_breakdown`.
- **Downtime:** `BreakdownIncident.unavailable_period` is a foreign key, so multiple incidents can share a downtime record at the schema level. The report service creates a new period for each newly reported incident.
- **Agreed prices:** equipment stores its current catalogue rate. Each item stores `agreed_rate` and `is_rate_negotiated`; a catalogue change or equipment replacement does not reprice the item. `EquipmentRateHistory` has been removed from the active model definitions; see the [pricing change report](RENTAL_PRICING_CHANGE_REPORT.md) for migrations.
- **Currency metadata:** equipment has a current text currency code, and rentals/items/repair records retain text currency snapshots. Services resolve catalogue currency codes against active `Currency` records; there is no currency foreign key in these domain models.
- **Independent support tables:** `RentalNumberSequence` allocates readable rental numbers through service code and has no foreign key to rentals. `WorkCategory` currently has no rental, item or shift relationship. `Currency` supports pricing validation without a stored domain relationship.

## Source definitions

| Area | Model source |
| --- | --- |
| Customers and operators | [Customer](../apps/customers/models.py), [Operator](../apps/operators/models.py) |
| Equipment and downtime | [Equipment models](../apps/equipments/models.py) |
| Rentals and assignment history | [Rental models](../apps/rentals/models.py) |
| Recorded work | [Workday models](../apps/workdays/models.py) |
| Breakdowns and repairs | [Breakdown models](../apps/breakdowns/models.py) |
| Reference data | [Business settings models](../apps/business_settings/models.py) |
| Shared identifiers and lifecycle | [BaseModel](../apps/core/models.py), [default manager](../apps/core/managers.py) |
