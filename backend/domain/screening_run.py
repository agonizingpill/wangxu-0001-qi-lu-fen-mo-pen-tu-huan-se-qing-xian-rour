"""Pin the calibration corpus when a coupon is sent in and snapshot it for the worker."""
from core.errors import DomainError
from core.jobs import enqueue


def open_run(conn, serial: str, job: dict) -> dict:
    """Snapshot every active, furnace-registered reference used to train this screen.

    试片送检时定下用样：只收已登记炉号且未撤回的标样，按编号固化快照。
    筛查中断后 worker 仍读取这一版快照，按原用样恢复。
    """
    return conn.execute(
        """
        INSERT INTO screening_runs(coupon_serial, version, status, sample_ids, training_count, job_id)
        SELECT %s,
            COALESCE((SELECT max(version) FROM screening_runs WHERE coupon_serial=%s), 0) + 1,
            'running',
            COALESCE(jsonb_agg(h.sample_id ORDER BY h.sample_id), '[]'::jsonb),
            COUNT(h.*),
            %s
        FROM pigment_history h
        JOIN furnace_lots f ON f.code = h.furnace_code AND f.active
        RETURNING id, coupon_serial, version, status, sample_ids, training_count, job_id
        """,
        (serial, serial, job["id"]),
    ).fetchone()


def queue_run(conn, serial: str) -> dict:
    """Enqueue the screening job; callers persist the coupon before opening the run."""
    return enqueue(conn, "screen_coupon", {"serial": serial})


def latest_run(conn, serial: str, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT * FROM screening_runs WHERE coupon_serial=%s ORDER BY version DESC LIMIT 1{clause}",
        (serial,),
    ).fetchone()


def snapshot_ids(run) -> list[str]:
    return list(run["sample_ids"])


def require_live_verdict(conn, coupon_serial: str):
    """Guard first-article sign-off against stale, running or blocked screens."""
    run = latest_run(conn, coupon_serial, lock=True)
    if run is None or run["status"] == "superseded":
        raise DomainError(409, "The screening verdict was invalidated; wait for recomputation")
    if run["status"] == "running":
        raise DomainError(409, "Screening is still running for the current samples")
    if run["status"] == "blocked":
        raise DomainError(409, "Furnace screening blocked release; first-article sign-off is suspended")
    return run
