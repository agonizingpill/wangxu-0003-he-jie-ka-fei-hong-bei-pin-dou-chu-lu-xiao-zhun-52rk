CREATE TABLE blind_cups (
    code text PRIMARY KEY,
    batch_code text NOT NULL UNIQUE REFERENCES roast_scores(batch_code),
    issued_at timestamptz NOT NULL DEFAULT now(),
    issued_by bigint NOT NULL REFERENCES users(id),
    assessor_id bigint REFERENCES users(id),
    cup_class text CHECK (cup_class IN ('underdeveloped','balanced','overdeveloped')),
    sensory_notes text,
    completed_at timestamptz,
    CHECK ((assessor_id IS NULL AND cup_class IS NULL AND sensory_notes IS NULL AND completed_at IS NULL)
        OR (assessor_id IS NOT NULL AND cup_class IS NOT NULL AND sensory_notes IS NOT NULL AND completed_at IS NOT NULL))
);
CREATE TABLE roast_dispositions (
    ticket_id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    batch_code text NOT NULL UNIQUE REFERENCES roast_scores(batch_code),
    blind_code text NOT NULL REFERENCES blind_cups(code),
    decision text NOT NULL CHECK (decision IN ('release','hold')),
    service_destination text,
    note text NOT NULL,
    signed_by bigint NOT NULL REFERENCES users(id),
    signed_at timestamptz NOT NULL DEFAULT now(),
    CHECK ((decision='release' AND service_destination IS NOT NULL)
        OR (decision='hold' AND service_destination IS NULL))
);
