CREATE TABLE coating_lines (
    code text PRIMARY KEY,
    booth text NOT NULL UNIQUE,
    mounted_color text NOT NULL CHECK (mounted_color IN ('ivory', 'oxide', 'graphite', 'teal')),
    created_at timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE color_changeovers (
    code text PRIMARY KEY,
    line_code text NOT NULL REFERENCES coating_lines(code),
    previous_color text NOT NULL CHECK (previous_color IN ('ivory', 'oxide', 'graphite', 'teal')),
    target_color text NOT NULL CHECK (target_color IN ('ivory', 'oxide', 'graphite', 'teal')),
    job_reference text NOT NULL,
    phase text NOT NULL DEFAULT 'planned' CHECK (phase IN
        ('planned', 'isolated', 'screening', 'held', 'release_ready', 'released')),
    cleanout_round smallint NOT NULL DEFAULT 0 CHECK (cleanout_round BETWEEN 0 AND 12),
    opened_by text NOT NULL,
    opened_at timestamptz NOT NULL DEFAULT now(),
    CHECK (previous_color <> target_color),
    UNIQUE (line_code, job_reference),
    UNIQUE (code, line_code)
);

CREATE UNIQUE INDEX one_open_color_change_per_line ON color_changeovers(line_code)
WHERE phase <> 'released';
