"""Sign the first article, or return a failed article for another isolation."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain.changeover_book import find_changeover
from domain.grade_policy import Color, MAX_RELEASE_DELTA, MAX_RELEASE_SPECKS, Phase, ShopCode
from domain.screening_run import require_live_verdict


class FirstArticle(BaseModel):
    serial: ShopCode
    coupon_serial: ShopCode
    observed_color: Color
    measured_delta: float = Field(ge=0, le=20)
    observed_specks: int = Field(ge=0, le=60)


def verify_article(conn, code, body, actor):
    # Plans and sign-offs acquire the line lock first so concurrent transitions serialize.
    line_code = find_changeover(conn, code)["line_code"]
    conn.execute("SELECT code FROM coating_lines WHERE code=%s FOR UPDATE", (line_code,))
    change = find_changeover(conn, code, lock=True)
    if change["phase"] != Phase.RELEASE_READY:
        raise DomainError(409, "The current cleanout coupon must clear screening before first-article review")
    # 撤回与签字同时提交时由行锁串行；失效的旧判晚回也不能放行。
    require_live_verdict(conn, body.coupon_serial)
    current = conn.execute(
        """
        SELECT c.serial,c.taken_by FROM check_coupons c
        JOIN contamination_screens s ON s.coupon_serial=c.serial AND s.decision='inspect'
        WHERE c.changeover_code=%s AND c.round=%s
        """,
        (code, change["cleanout_round"]),
    ).fetchone()
    if current is None or current["serial"] != body.coupon_serial or body.serial == body.coupon_serial:
        raise DomainError(409, "Provide the current round coupon and a separate first-article serial")
    if current["taken_by"] == actor:
        raise DomainError(409, "First article sign-off must be independent of the coupon operator")
    if (body.observed_color != change["target_color"] or body.measured_delta > MAX_RELEASE_DELTA
            or body.observed_specks > MAX_RELEASE_SPECKS):
        conn.execute("UPDATE color_changeovers SET phase='held' WHERE code=%s", (code,))
        rejection = conn.execute(
            """
            INSERT INTO held_articles(changeover_code, coupon_serial, article_serial, observed_color,
                measured_delta, observed_specks, reviewed_by)
            VALUES (%s,%s,%s,%s,%s,%s,%s)
            RETURNING *
            """,
            (code, body.coupon_serial, body.serial, body.observed_color.value, body.measured_delta,
             body.observed_specks, actor),
        ).fetchone()
        return {"decision": "hold", "article": rejection}
    release = conn.execute(
        """
        INSERT INTO first_article_releases(changeover_code,coupon_serial,first_article_serial,
            measured_delta,observed_specks,signed_by)
        VALUES (%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (code, body.coupon_serial, body.serial, body.measured_delta, body.observed_specks, actor),
    ).fetchone()
    conn.execute("UPDATE coating_lines SET mounted_color=%s WHERE code=%s", (change["target_color"], line_code))
    conn.execute("UPDATE color_changeovers SET phase='released' WHERE code=%s", (code,))
    return {"decision": "release", "article": release}
