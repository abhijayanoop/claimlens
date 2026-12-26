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
    recommendation text CHECK (recommendation IN ('approve', 'reject')),
    review_reasons text[],
    refusal_reasons text[],
    -- The boxes that passed the cut-offs, each part's status and the model version.
    detections jsonb,
    -- Which of the claim's photos are in another claim, and which photo each one copies.
    reused_photos jsonb NOT NULL DEFAULT '[]',
    decision text CHECK (decision IN ('approved', 'rejected')),
    decided_by text CHECK (decided_by IN ('system', 'reviewer')),
    decision_reason text,
    decided_at timestamptz,
    -- The claim's trace, as a W3C traceparent, for later requests to join.
    trace_parent text,
    -- When the wait for a reviewer began.
    in_review_at timestamptz,
    CHECK (state <> 'in_review' OR (recommendation IS NOT NULL AND review_reasons IS NOT NULL)),
    -- Only a reviewer may reject (ADR-0001).
    CHECK (NOT (decision = 'rejected' AND decided_by = 'system')),
    CHECK ((state = 'decided') = (decision IS NOT NULL)),
    CHECK ((state = 'refused') = (refusal_reasons IS NOT NULL)),
    CHECK (num_nulls(decision, decided_by, decision_reason, decided_at) IN (0, 4))
);

-- For databases made before tracing.
ALTER TABLE claims ADD COLUMN IF NOT EXISTS trace_parent text;
ALTER TABLE claims ADD COLUMN IF NOT EXISTS in_review_at timestamptz;

CREATE TABLE IF NOT EXISTS uploads (
    id uuid PRIMARY KEY,
    claim_id uuid NOT NULL REFERENCES claims ON DELETE CASCADE,
    kind text NOT NULL CHECK (kind IN ('photo', 'bill')),
    position int NOT NULL,
    content_type text NOT NULL,
    sha256 text NOT NULL,
    -- How a photo looks, from DINOv2. NULL until a check needs it, and on the bill.
    -- shortcut: the shortlist compares every photo; give this a fixed size and an HNSW index when
    -- that gets slow.
    embedding vector,
    UNIQUE (claim_id, kind, position)
);

CREATE TABLE IF NOT EXISTS bill_lines (
    claim_id uuid NOT NULL REFERENCES claims ON DELETE CASCADE,
    line_no int NOT NULL,
    -- NULL means unreadable on the bill.
    description text,
    amount_paise bigint,
    finding text NOT NULL
        CHECK (finding IN ('supported', 'linked', 'unsupported', 'unexplained')),
    photo_area jsonb,
    linked_line_no int,
    disputed boolean NOT NULL,
    -- The finding before the Opus re-check, on a line Opus looked at or changed.
    before_opus text
        CHECK (before_opus IN ('supported', 'linked', 'unsupported', 'unexplained')),
    -- The reviewer's correction. The finding above stays as the system made it.
    corrected_finding text
        CHECK (corrected_finding IN ('supported', 'linked', 'unsupported', 'unexplained')),
    corrected_linked_line_no int,
    PRIMARY KEY (claim_id, line_no),
    FOREIGN KEY (claim_id, linked_line_no) REFERENCES bill_lines DEFERRABLE INITIALLY DEFERRED,
    FOREIGN KEY (claim_id, corrected_linked_line_no) REFERENCES bill_lines
);

CREATE INDEX IF NOT EXISTS uploads_sha256 ON uploads (sha256);

-- One row for each model each Claude call was billed to. Until a call is settled its row holds the
-- most it could cost.
CREATE TABLE IF NOT EXISTS claude_calls (
    id uuid PRIMARY KEY,
    claim_id uuid NOT NULL REFERENCES claims ON DELETE CASCADE,
    model text NOT NULL,
    day date NOT NULL,
    cost_microusd bigint NOT NULL
);

CREATE INDEX IF NOT EXISTS claude_calls_day ON claude_calls (day);
CREATE INDEX IF NOT EXISTS claude_calls_claim ON claude_calls (claim_id);
