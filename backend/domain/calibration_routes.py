"""Accept confirmed reference checks and expose calibration support by transition."""
from fastapi import APIRouter, Depends
from pydantic import BaseModel, Field, model_validator

from core.access import allow
from core.db import transaction
from domain.grade_policy import Color, ShopCode

router = APIRouter(prefix="/calibration", tags=["标样校准"])


class ReferenceCoupon(BaseModel):
    sample_id: ShopCode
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
        return conn.execute(
            """
            INSERT INTO pigment_history(sample_id,previous_color,target_color,purge_seconds,specks,
                color_delta,residue_mg,contaminated)
            VALUES (%(sample_id)s,%(previous_color)s,%(target_color)s,%(purge_seconds)s,%(specks)s,
                %(color_delta)s,%(residue_mg)s,%(contaminated)s)
            RETURNING sample_id,previous_color,target_color,contaminated
            """,
            body.model_dump(mode="json"),
        ).fetchone()


@router.get("/coverage")
def coverage(_actor=Depends(allow())):
    with transaction() as conn:
        return {"transitions": conn.execute(
            """
            SELECT previous_color,target_color,count(*) AS coupons,
                count(*) FILTER (WHERE contaminated) AS positives
            FROM pigment_history
            GROUP BY previous_color,target_color ORDER BY previous_color,target_color
            """
        ).fetchall()}
