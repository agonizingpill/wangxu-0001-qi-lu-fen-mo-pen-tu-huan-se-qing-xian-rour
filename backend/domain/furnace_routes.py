"""Furnace-lot withdrawal and per-coupon screening traceability."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.furnace import FurnaceWithdrawal, withdraw_furnace

router = APIRouter(tags=["炉号撤回与筛查"])


@router.post("/calibration/furnaces/withdraw", status_code=200)
def withdraw(body: FurnaceWithdrawal, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return withdraw_furnace(conn, body.furnace_code, actor["username"])


@router.get("/calibration/furnaces")
def list_furnaces(_actor=Depends(allow())):
    with transaction() as conn:
        return {"furnaces": conn.execute(
            """
            SELECT f.*, count(h.sample_id) AS reference_count
            FROM furnace_lots f
            LEFT JOIN pigment_history h ON h.furnace_code = f.code
            GROUP BY f.code ORDER BY f.code
            """
        ).fetchall()}


@router.get("/changeovers/{code}/screening")
def screening_detail(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        runs = conn.execute(
            """
            SELECT r.* FROM screening_runs r
            JOIN check_coupons c ON c.serial = r.coupon_serial
            WHERE c.changeover_code = %s
            ORDER BY r.coupon_serial, r.version
            """,
            (code,),
        ).fetchall()
        checks = conn.execute(
            """
            SELECT k.* FROM screening_furnace_checks k
            JOIN screening_runs r ON r.id = k.run_id
            JOIN check_coupons c ON c.serial = r.coupon_serial
            WHERE c.changeover_code = %s
            ORDER BY r.coupon_serial, r.version, k.furnace_code
            """,
            (code,),
        ).fetchall()
        invalidations = conn.execute(
            """
            SELECT x.* FROM screening_invalidations x
            JOIN check_coupons c ON c.serial = x.coupon_serial
            WHERE c.changeover_code = %s
            ORDER BY x.invalidated_at
            """,
            (code,),
        ).fetchall()
        return {"changeover": code, "runs": runs, "furnace_checks": checks,
                "invalidations": invalidations}
