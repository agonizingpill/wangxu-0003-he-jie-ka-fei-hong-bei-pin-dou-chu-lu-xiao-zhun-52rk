CREATE TABLE blends (
    code text PRIMARY KEY,
    display_name text NOT NULL,
    base_origin text NOT NULL,
    accent_origin text NOT NULL,
    accent_percent smallint NOT NULL CHECK (accent_percent BETWEEN 10 AND 70),
    CHECK (base_origin <> accent_origin)
);
CREATE TABLE roast_batches (
    code text PRIMARY KEY,
    blend_code text NOT NULL REFERENCES blends(code),
    roaster text NOT NULL CHECK (roaster IN ('drum-a', 'drum-b')),
    roasted_at timestamptz NOT NULL,
    green_weight_g integer NOT NULL CHECK (green_weight_g BETWEEN 500 AND 10000),
    registered_by bigint NOT NULL REFERENCES users(id),
    registered_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX roast_batches_timeline ON roast_batches(roasted_at DESC);
CREATE TABLE roast_traces (
    batch_code text PRIMARY KEY REFERENCES roast_batches(code),
    probe_file text NOT NULL,
    first_crack_seconds smallint NOT NULL CHECK (first_crack_seconds BETWEEN 120 AND 1300),
    drop_seconds smallint NOT NULL CHECK (drop_seconds BETWEEN 180 AND 1600),
    drop_celsius double precision NOT NULL CHECK (drop_celsius BETWEEN 130 AND 245),
    development_percent double precision NOT NULL CHECK (development_percent BETWEEN 0 AND 100),
    final_rise_celsius_per_min double precision NOT NULL,
    mean_exhaust_celsius double precision NOT NULL,
    points jsonb NOT NULL CHECK (jsonb_typeof(points)='array'),
    recorded_by bigint NOT NULL REFERENCES users(id),
    recorded_at timestamptz NOT NULL DEFAULT now(),
    CHECK (first_crack_seconds < drop_seconds)
);
