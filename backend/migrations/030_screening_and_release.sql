CREATE TABLE pigment_history (
    sample_id text PRIMARY KEY,
    previous_color text NOT NULL CHECK (previous_color IN ('ivory', 'oxide', 'graphite', 'teal')),
    target_color text NOT NULL CHECK (target_color IN ('ivory', 'oxide', 'graphite', 'teal')),
    purge_seconds integer NOT NULL,
    specks integer NOT NULL CHECK (specks >= 0),
    color_delta double precision NOT NULL CHECK (color_delta >= 0),
    residue_mg double precision NOT NULL CHECK (residue_mg >= 0),
    contaminated boolean NOT NULL,
    CHECK (previous_color <> target_color)
);

CREATE TABLE contamination_screens (
    coupon_serial text PRIMARY KEY REFERENCES check_coupons(serial),
    probability double precision NOT NULL CHECK (probability BETWEEN 0 AND 1),
    threshold double precision NOT NULL CHECK (threshold BETWEEN 0 AND 1),
    decision text NOT NULL CHECK (decision IN ('hold', 'inspect')),
    training_count integer NOT NULL CHECK (training_count >= 24),
    training_digest text NOT NULL CHECK (length(training_digest) = 64),
    screened_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE first_article_releases (
    changeover_code text PRIMARY KEY,
    coupon_serial text NOT NULL UNIQUE,
    first_article_serial text NOT NULL UNIQUE,
    measured_delta double precision NOT NULL CHECK (measured_delta BETWEEN 0 AND 1),
    observed_specks integer NOT NULL CHECK (observed_specks BETWEEN 0 AND 2),
    signed_by text NOT NULL,
    released_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (coupon_serial, changeover_code) REFERENCES check_coupons(serial, changeover_code),
    CHECK (first_article_serial <> coupon_serial)
);
