"""Furnace-lot registration and withdrawal of calibration reference coupons."""
from core.errors import DomainError
from core.jobs import enqueue
from domain.changeover_book import find_changeover
from domain.grade_policy import Phase
from pydantic import BaseModel, StringConstraints
from typing import Annotated

FurnaceCode = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=2, max_length=40, pattern=r"^[A-Z0-9][A-Z0-9-]+$",
)]


class FurnaceWithdrawal(BaseModel):
    furnace_code: FurnaceCode


def ensure_furnace(conn, furnace_code: str):
    """Register a furnace on first reference, re-using an active lot if it already exists."""
    return conn.execute(
        """
        INSERT INTO furnace_lots(code) VALUES (%s)
        ON CONFLICT (code) DO UPDATE SET code = EXCLUDED.code
        RETURNING code, active
        """,
        (furnace_code,),
    ).fetchone()


def withdraw_furnace(conn, furnace_code: str, actor: str):
    # 行锁让“撤回和签字同时提交”串行化：先办成的事务先生效。
    lot = conn.execute("SELECT * FROM furnace_lots WHERE code=%s FOR UPDATE", (furnace_code,)).fetchone()
    if lot is None:
        raise DomainError(404, "Furnace lot not found")
    if not lot["active"]:
        raise DomainError(409, "Furnace lot already withdrawn")
    conn.execute(
        "UPDATE furnace_lots SET active=false, withdrawn_at=now(), withdrawn_by=%s WHERE code=%s",
        (actor, furnace_code),
    )
    affected = _invalidate_pending_screens(conn, furnace_code)
    return {"furnace_code": furnace_code, "active": False, "withdrawn_by": actor, "affected_coupons": affected}


def _invalidate_pending_screens(conn, furnace_code: str) -> list[dict]:
    """Invalidate verdicts of coupons still awaiting first-article sign-off."""
    affected = []
    # 先锁换色单：与首件签放、worker 统一锁顺序，使“撤回和签字同时提交”由锁串行，
    # 先办成的事务先生效，后到者在锁上等待并读到已提交的最新 phase。
    candidates = conn.execute(
        """
        SELECT DISTINCT c.serial AS coupon_serial, c.changeover_code
        FROM screening_runs r
        JOIN check_coupons c ON c.serial = r.coupon_serial
        JOIN color_changeovers v ON v.code = c.changeover_code
        WHERE r.status IN ('running', 'complete', 'blocked')
          AND v.phase IN ('screening', 'release_ready', 'held')
          AND EXISTS (
              SELECT 1 FROM pigment_history h
              WHERE h.furnace_code = %s
                AND r.sample_ids ? h.sample_id
          )
        ORDER BY c.serial
        """,
        (furnace_code,),
    ).fetchall()
    for record in candidates:
        change = find_changeover(conn, record["changeover_code"], lock=True)
        # 已签交接留原判：签字先办成时，撤回不再推翻 released。
        if change["phase"] == Phase.RELEASED:
            continue
        latest = _latest_run(conn, record["coupon_serial"], lock=True)
        if latest is None or latest["status"] == "superseded":
            continue
        conn.execute(
            "UPDATE screening_runs SET status='superseded', completed_at=now() WHERE id=%s",
            (latest["id"],),
        )
        conn.execute(
            "DELETE FROM contamination_screens WHERE coupon_serial=%s", (record["coupon_serial"],),
        )
        conn.execute(
            """
            INSERT INTO screening_invalidations(run_id, coupon_serial, furnace_code)
            VALUES (%s,%s,%s)
            """,
            (latest["id"], record["coupon_serial"], furnace_code),
        )
        job = enqueue(conn, "screen_coupon", {"serial": record["coupon_serial"]})
        new_run = conn.execute(
            """
            INSERT INTO screening_runs(coupon_serial, version, status, sample_ids, training_count, job_id)
            SELECT %s, %s + 1, 'running', COALESCE(jsonb_agg(h.sample_id ORDER BY h.sample_id), '[]'::jsonb),
                COUNT(h.*), %s
            FROM pigment_history h
            JOIN furnace_lots f ON f.code = h.furnace_code AND f.active
            RETURNING id, coupon_serial, version, status, sample_ids, training_count, job_id
            """,
            (record["coupon_serial"], latest["version"], job["id"]),
        ).fetchone()
        # 待签试片用过这炉，旧判即失效：回到筛查，按有效标样重算，前拒签。
        conn.execute(
            "UPDATE color_changeovers SET phase=%s WHERE code=%s",
            (Phase.SCREENING.value, record["changeover_code"]),
        )
        conn.execute(
            "UPDATE check_coupons SET job_id=%s WHERE serial=%s",
            (job["id"], record["coupon_serial"]),
        )
        affected.append({
            "coupon_serial": record["coupon_serial"],
            "changeover_code": record["changeover_code"],
            "invalidated_run": latest["id"],
            "rescreen_run": new_run["id"],
            "rescreen_job": job["id"],
        })
    return affected


def _latest_run(conn, coupon_serial: str, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    return conn.execute(
        f"SELECT * FROM screening_runs WHERE coupon_serial=%s ORDER BY version DESC LIMIT 1{clause}",
        (coupon_serial,),
    ).fetchone()
