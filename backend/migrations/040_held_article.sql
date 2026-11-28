CREATE TABLE held_articles (
    coupon_serial text PRIMARY KEY,
    changeover_code text NOT NULL,
    article_serial text NOT NULL UNIQUE,
    observed_color text NOT NULL CHECK (observed_color IN ('ivory', 'oxide', 'graphite', 'teal')),
    measured_delta double precision NOT NULL CHECK (measured_delta BETWEEN 0 AND 20),
    observed_specks integer NOT NULL CHECK (observed_specks BETWEEN 0 AND 60),
    reviewed_by text NOT NULL,
    reviewed_at timestamptz NOT NULL DEFAULT now(),
    FOREIGN KEY (coupon_serial, changeover_code) REFERENCES check_coupons(serial, changeover_code),
    CHECK (article_serial <> coupon_serial)
);
