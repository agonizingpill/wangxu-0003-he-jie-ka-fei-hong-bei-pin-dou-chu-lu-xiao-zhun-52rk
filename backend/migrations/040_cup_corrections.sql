-- Correcting a historical cupping record: append-only revisions, recalulation of
-- every scored roast of the same blend and drum roasted after the reference day.

CREATE TABLE cup_reference_revisions (
    revision_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reference_code text NOT NULL REFERENCES calibration_roasts(reference_code),
    version integer NOT NULL CHECK (version >= 1),
    cup_class text NOT NULL CHECK (cup_class IN ('underdeveloped','balanced','overdeveloped')),
    reason text NOT NULL CHECK (length(btrim(reason)) BETWEEN 10 AND 350),
    corrected_by bigint NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (reference_code, version)
);

CREATE TABLE calibration_corrections (
    correction_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    reference_code text NOT NULL REFERENCES calibration_roasts(reference_code),
    revision_id bigint NOT NULL UNIQUE REFERENCES cup_reference_revisions(revision_id),
    previous_class text NOT NULL CHECK (previous_class IN ('underdeveloped','balanced','overdeveloped')),
    corrected_class text NOT NULL CHECK (corrected_class IN ('underdeveloped','balanced','overdeveloped')),
    reason text NOT NULL,
    affected_batches integer NOT NULL DEFAULT 0 CHECK (affected_batches >= 0),
    corrected_by bigint NOT NULL REFERENCES users(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    CHECK (previous_class <> corrected_class)
);
CREATE INDEX calibration_corrections_reference ON calibration_corrections(reference_code, correction_id);

ALTER TABLE calibration_roasts
    ADD COLUMN current_revision_id bigint REFERENCES cup_reference_revisions(revision_id);

ALTER TABLE roast_scores
    ADD COLUMN calibration_revision_id bigint REFERENCES cup_reference_revisions(revision_id),
    ADD COLUMN recalculating boolean NOT NULL DEFAULT false;

-- One queued recalculation at a time per roast; stale or completed jobs stay in the ledger.
CREATE UNIQUE INDEX one_waiting_recalc
    ON jobs ((payload->>'batch_code')) WHERE kind='recalc_roast' AND status='queued';

-- Every sealed score version is retained so a signed ticket keeps the basis it relied on.
CREATE TABLE roast_score_history (
    history_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_code text NOT NULL REFERENCES roast_batches(code),
    sequence integer NOT NULL CHECK (sequence >= 1),
    job_id bigint NOT NULL REFERENCES jobs(id),
    calibration_revision_id bigint REFERENCES cup_reference_revisions(revision_id),
    predicted_class text NOT NULL CHECK (predicted_class IN ('underdeveloped','balanced','overdeveloped')),
    confidence double precision NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    balanced_accuracy double precision NOT NULL CHECK (balanced_accuracy BETWEEN 0 AND 1),
    evidence jsonb NOT NULL,
    superseded_at timestamptz NOT NULL DEFAULT now(),
    UNIQUE (batch_code, sequence)
);
CREATE INDEX roast_score_history_batch ON roast_score_history(batch_code, sequence);

-- A signed ticket records exactly which score job (and therefore cupping version) it relied on.
ALTER TABLE roast_dispositions
    ADD COLUMN score_job_id bigint REFERENCES jobs(id);
