"""Capture one check coupon per witnessed isolation round and schedule screening."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain.changeover_book import find_changeover
from domain.grade_policy import Phase, ShopCode
from domain.screening_run import open_run, queue_run


class CouponReading(BaseModel):
    serial: ShopCode
    specks: int = Field(ge=0, le=60)
    color_delta: float = Field(ge=0, le=20)
    residue_mg: float = Field(ge=0, le=1000)


def record_coupon(conn, code, body, actor):
    change = find_changeover(conn, code, lock=True)
    if change["phase"] != Phase.ISOLATED:
        raise DomainError(409, "A sealed quarantine witness for the current round is required")
    # 先建作业、落试片，再固化用样（screening_runs 外键要求试片已存在）。
    job = queue_run(conn, body.serial)
    coupon = conn.execute(
        """
        INSERT INTO check_coupons(serial,changeover_code,round,specks,color_delta,residue_mg,taken_by,job_id)
        VALUES (%s,%s,%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (body.serial, code, change["cleanout_round"], body.specks, body.color_delta,
         body.residue_mg, actor, job["id"]),
    ).fetchone()
    # 送检时定下用样：固化当前有效且带炉号的标样，筛查中断也按这版快照恢复。
    run = open_run(conn, body.serial, job)
    conn.execute("UPDATE color_changeovers SET phase='screening' WHERE code=%s", (code,))
    return {"coupon": coupon, "run": run}


def evidence(conn, code):
    find_changeover(conn, code)
    return conn.execute(
        """
        SELECT i.round,i.quarantine_bin,i.recovered_grams,i.purge_seconds,i.wiped_by,
            c.serial AS coupon_serial,c.specks,c.color_delta,c.residue_mg,
            c.job_id,s.probability,s.threshold,s.decision,
            r.status AS screening_status,r.blocked_furnaces,r.version AS screening_version
        FROM powder_isolations i LEFT JOIN check_coupons c
            ON c.changeover_code=i.changeover_code AND c.round=i.round
        LEFT JOIN contamination_screens s ON s.coupon_serial=c.serial
        LEFT JOIN LATERAL (
            SELECT status, blocked_furnaces, version
            FROM screening_runs WHERE coupon_serial=c.serial
            ORDER BY version DESC LIMIT 1
        ) r ON true
        WHERE i.changeover_code=%s ORDER BY i.round
        """,
        (code,),
    ).fetchall()
