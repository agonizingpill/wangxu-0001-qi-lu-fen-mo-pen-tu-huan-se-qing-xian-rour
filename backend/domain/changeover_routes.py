"""Read the booth handoff and append an allowed color transition."""
from fastapi import APIRouter, Depends, Query

from core.access import allow
from core.db import transaction
from domain.changeover_book import ChangeoverPlan, LineRegistration, add_line, find_changeover, plan
from domain.grade_policy import Phase

router = APIRouter(tags=["换色序列"])


@router.get("/lines")
def lines(_actor=Depends(allow())):
    with transaction() as conn:
        return {"lines": conn.execute(
            "SELECT l.*, c.code AS active_changeover, c.phase AS active_phase FROM coating_lines l "
            "LEFT JOIN color_changeovers c ON l.code=c.line_code AND c.phase<>'released' ORDER BY l.code"
        ).fetchall()}


@router.get("/changeovers")
def list_changeovers(phase: Phase | None = None, limit: int = Query(30, ge=1, le=100), _actor=Depends(allow())):
    with transaction() as conn:
        if phase:
            items = conn.execute(
                "SELECT * FROM color_changeovers WHERE phase=%s ORDER BY opened_at DESC,code LIMIT %s",
                (phase.value, limit),
            ).fetchall()
        else:
            items = conn.execute(
                "SELECT * FROM color_changeovers ORDER BY opened_at DESC,code LIMIT %s", (limit,),
            ).fetchall()
        return {"changeovers": items}


@router.get("/changeovers/{code}")
def detail(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return find_changeover(conn, code)


@router.post("/changeovers", status_code=201)
def create(body: ChangeoverPlan, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return plan(conn, body, actor["username"])


@router.post("/lines", status_code=201)
def register_line(body: LineRegistration, _actor=Depends(allow("admin"))):
    with transaction() as conn:
        return add_line(conn, body)
