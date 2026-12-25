-- shortcut: no migrations, so changing a table means recreating the database volume;
-- add a migration tool once there is data worth keeping.
CREATE EXTENSION IF NOT EXISTS vector;

CREATE TABLE IF NOT EXISTS claims (
    id uuid PRIMARY KEY,
    idempotency_key text NOT NULL UNIQUE,
    state text NOT NULL DEFAULT 'submitted'
        CHECK (state IN ('submitted', 'assessing', 'in_review', 'decided', 'refused', 'failed')),
    submitted_at timestamptz NOT NULL DEFAULT now(),
    tax_paise bigint,
    discount_paise bigint,
    printed_total_paise bigint,
    decision text CHECK (decision IN ('approved', 'rejected')),
    decided_by text,
    decision_reason text,
    decided_at timestamptz,
    CHECK ((state = 'decided') = (decision IS NOT NULL)),
    CHECK (num_nulls(decision, decided_by, decision_reason, decided_at) IN (0, 4))
);

CREATE TABLE IF NOT EXISTS uploads (
    id uuid PRIMARY KEY,
    claim_id uuid NOT NULL REFERENCES claims ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('photo', 'bill')),
    position int NOT NULL,
    content_type text NOT NULL,
    UNIQUE (claim_id, kind, position)
);

CREATE TABLE IF NOT EXISTS bill_lines (
    claim_id uuid NOT NULL REFERENCES claims ON DELETE CASCADE,
    line_no int NOT NULL,
    description text NOT NULL,
    amount_paise bigint NOT NULL,
    finding text NOT NULL
        CHECK (finding IN ('supported', 'linked', 'unsupported', 'unexplained')),
    photo_area jsonb,
    linked_line_no int,
    PRIMARY KEY (claim_id, line_no),
    FOREIGN KEY (claim_id, linked_line_no) REFERENCES bill_lines DEFERRABLE INITIALLY DEFERRED
);
