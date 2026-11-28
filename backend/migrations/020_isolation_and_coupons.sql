CREATE TABLE powder_isolations (
    changeover_code text NOT NULL REFERENCES color_changeovers(code),
    round smallint NOT NULL CHECK (round BETWEEN 1 AND 12),
    quarantine_bin text NOT NULL UNIQUE,
    recovered_grams integer NOT NULL CHECK (recovered_grams BETWEEN 1 AND 30000),
    purge_seconds integer NOT NULL CHECK (purge_seconds BETWEEN 15 AND 900),
    wiped_by text NOT NULL,
    isolated_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (changeover_code, round)
);

CREATE TABLE check_coupons (
    serial text PRIMARY KEY,
    changeover_code text NOT NULL,
    round smallint NOT NULL,
    specks integer NOT NULL CHECK (specks BETWEEN 0 AND 60),
    color_delta double precision NOT NULL CHECK (color_delta BETWEEN 0 AND 20),
    residue_mg double precision NOT NULL CHECK (residue_mg BETWEEN 0 AND 1000),
    taken_by text NOT NULL,
    measured_at timestamptz NOT NULL DEFAULT now(),
    job_id bigint NOT NULL UNIQUE REFERENCES jobs(id),
    FOREIGN KEY (changeover_code, round) REFERENCES powder_isolations(changeover_code, round),
    UNIQUE (changeover_code, round),
    UNIQUE (serial, changeover_code)
);
