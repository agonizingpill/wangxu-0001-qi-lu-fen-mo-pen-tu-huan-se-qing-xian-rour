-- 标样炉号登记、逐炉剔除筛查，以及撤回导致的判失效与重算。
CREATE TABLE furnace_lots (
    code text PRIMARY KEY,
    active boolean NOT NULL DEFAULT true,
    registered_at timestamptz NOT NULL DEFAULT now(),
    withdrawn_at timestamptz,
    withdrawn_by text
);

ALTER TABLE pigment_history ADD COLUMN furnace_code text REFERENCES furnace_lots(code);
-- 没炉号的标样不进训练；同一炉号的标样一起参与或一起剔除。
CREATE INDEX pigment_history_furnace_idx ON pigment_history(furnace_code)
    WHERE furnace_code IS NOT NULL;

-- 试片送检时定下用样：快照当时有效且已登记炉号的标样，中断后按原用样恢复。
CREATE TABLE screening_runs (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    coupon_serial text NOT NULL REFERENCES check_coupons(serial),
    version integer NOT NULL CHECK (version >= 1),
    status text NOT NULL CHECK (status IN ('running', 'complete', 'blocked', 'superseded')),
    sample_ids jsonb NOT NULL,
    training_count integer NOT NULL CHECK (training_count >= 0),
    training_digest text CHECK (training_digest IS NULL OR length(training_digest) = 64),
    full_probability double precision CHECK (full_probability IS NULL OR full_probability BETWEEN 0 AND 1),
    full_decision text CHECK (full_decision IS NULL OR full_decision IN ('hold', 'inspect')),
    blocked_furnaces jsonb NOT NULL DEFAULT '[]'::jsonb,
    job_id bigint NOT NULL UNIQUE REFERENCES jobs(id),
    created_at timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz,
    UNIQUE (coupon_serial, version)
);
CREATE INDEX screening_runs_pending_idx ON screening_runs(coupon_serial) WHERE status = 'running';

-- 逐炉剔除重算的留一炉结果；翻判或凑不齐训练样本的炉号单独成列。
CREATE TABLE screening_furnace_checks (
    run_id bigint NOT NULL REFERENCES screening_runs(id) ON DELETE CASCADE,
    furnace_code text NOT NULL REFERENCES furnace_lots(code),
    training_count integer NOT NULL CHECK (training_count >= 0),
    probability double precision CHECK (probability IS NULL OR probability BETWEEN 0 AND 1),
    decision text CHECK (decision IS NULL OR decision IN ('hold', 'inspect')),
    blocked_reason text CHECK (blocked_reason IS NULL OR blocked_reason IN ('flips_decision', 'insufficient_corpus')),
    checked_at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (run_id, furnace_code)
);

-- 撤回使旧判失效的留痕，支持“失效的旧判晚回也不能放行”。
CREATE TABLE screening_invalidations (
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id bigint NOT NULL REFERENCES screening_runs(id),
    coupon_serial text NOT NULL REFERENCES check_coupons(serial),
    furnace_code text NOT NULL REFERENCES furnace_lots(code),
    reason text NOT NULL DEFAULT 'furnace_withdrawn' CHECK (reason = 'furnace_withdrawn'),
    invalidated_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX screening_invalidations_coupon_idx ON screening_invalidations(coupon_serial);
