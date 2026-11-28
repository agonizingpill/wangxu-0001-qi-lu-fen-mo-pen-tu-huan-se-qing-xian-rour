"""Supervisor-only sign-off and a traceable handoff to the next shift."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.changeover_book import find_changeover
from domain.first_article import FirstArticle, verify_article

router = APIRouter(prefix="/changeovers/{code}", tags=["首件放行"])


@router.post("/first-article", status_code=201)
def sign_first_article(code: str, body: FirstArticle, actor=Depends(allow("admin"))):
    with transaction() as conn:
        return verify_article(conn, code, body, actor["username"])


@router.get("/handoff")
def handoff(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        change = find_changeover(conn, code)
        release = conn.execute(
            "SELECT * FROM first_article_releases WHERE changeover_code=%s", (code,),
        ).fetchone()
        holds = conn.execute(
            "SELECT * FROM held_articles WHERE changeover_code=%s ORDER BY reviewed_at,coupon_serial", (code,),
        ).fetchall()
        return {"changeover": change, "release": release, "held_articles": holds}
