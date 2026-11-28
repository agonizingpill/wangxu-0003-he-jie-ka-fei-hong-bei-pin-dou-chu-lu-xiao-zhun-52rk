CREATE TABLE calibration_roasts (
    reference_code text PRIMARY KEY,
    blend_code text NOT NULL REFERENCES blends(code),
    roaster text NOT NULL CHECK (roaster IN ('drum-a', 'drum-b')),
    roast_day date NOT NULL,
    probe_file text NOT NULL,
    cup_class text NOT NULL CHECK (cup_class IN ('underdeveloped','balanced','overdeveloped')),
    drop_seconds smallint NOT NULL,
    drop_celsius double precision NOT NULL,
    development_percent double precision NOT NULL,
    final_rise_celsius_per_min double precision NOT NULL,
    mean_exhaust_celsius double precision NOT NULL,
    UNIQUE (blend_code, roaster, roast_day, probe_file)
);
CREATE INDEX calibration_scope ON calibration_roasts(blend_code,roaster,roast_day);
CREATE TABLE roast_scores (
    batch_code text PRIMARY KEY REFERENCES roast_traces(batch_code),
    job_id bigint NOT NULL UNIQUE REFERENCES jobs(id),
    predicted_class text NOT NULL CHECK (predicted_class IN ('underdeveloped','balanced','overdeveloped')),
    confidence double precision NOT NULL CHECK (confidence BETWEEN 0 AND 1),
    balanced_accuracy double precision NOT NULL CHECK (balanced_accuracy BETWEEN 0 AND 1),
    evidence jsonb NOT NULL,
    scored_at timestamptz NOT NULL DEFAULT now()
);
CREATE UNIQUE INDEX one_waiting_roast_score
    ON jobs ((payload->>'batch_code')) WHERE kind='roast_profile' AND status='queued';
