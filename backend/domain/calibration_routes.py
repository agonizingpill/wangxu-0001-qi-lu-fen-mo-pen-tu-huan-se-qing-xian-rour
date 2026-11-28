"""Accept confirmed reference checks and expose calibration support by transition."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator

from core.access import allow
from core.db import transaction
from core.errors import DomainError
from domain.furnace import ensure_furnace
from domain.grade_policy import Color, ShopCode

router = APIRouter(prefix="/calibration", tags=["标样校准"])


class ReferenceCoupon(BaseModel):
    sample_id: ShopCode
    furnace_code: ShopCode | None = None
    previous_color: Color
    target_color: Color
    purge_seconds: int = Field(ge=15, le=900)
    specks: int = Field(ge=0, le=60)
    color_delta: float = Field(ge=0, le=20)
    residue_mg: float = Field(ge=0, le=1000)
    contaminated: bool

    @model_validator(mode="after")
    def confirm_transition(self):
        if self.previous_color == self.target_color:
            raise ValueError("A reference coupon must describe a color transition")
        return self


@router.post("/references", status_code=201)
def register_reference(body: ReferenceCoupon, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        furnace = None
        if body.furnace_code is not None:
            # 标样登记炉号；炉号首次出现即建档，已撤回的炉号不能再挂新标样。
            furnace = ensure_furnace(conn, body.furnace_code)
            if not furnace["active"]:
                raise DomainError(409, "Furnace lot has been withdrawn")
        return conn.execute(
            """
            INSERT INTO pigment_history(sample_id,furnace_code,previous_color,target_color,purge_seconds,
                specks,color_delta,residue_mg,contaminated)
            VALUES (%(sample_id)s,%(furnace_code)s,%(previous_color)s,%(target_color)s,%(purge_seconds)s,
                %(specks)s,%(color_delta)s,%(residue_mg)s,%(contaminated)s)
            RETURNING sample_id,furnace_code,previous_color,target_color,contaminated
            """,
            body.model_dump(mode="json"),
        ).fetchone()


@router.get("/coverage")
def coverage(_actor=Depends(allow())):
    with transaction() as conn:
        return {
            "transitions": conn.execute(
                """
                SELECT previous_color, target_color, count(*) AS coupons,
                    count(*) FILTER (WHERE contaminated) AS positives,
                    count(*) FILTER (WHERE furnace_code IS NOT NULL) AS furnace_registered,
                    count(*) FILTER (WHERE furnace_code IS NULL) AS without_furnace
                FROM pigment_history
                GROUP BY previous_color, target_color
                ORDER BY previous_color, target_color
                """
            ).fetchall(),
            "furnaces": conn.execute(
                "SELECT code, active, withdrawn_by, withdrawn_at FROM furnace_lots ORDER BY code"
            ).fetchall(),
        }
