"""Link the classifier decision to its exact coupon and isolation round."""
from core.errors import DomainError
from domain.changeover_book import find_changeover
from domain.grade_policy import CONTAMINATION_THRESHOLD, Phase
from domain.risk_model import score


def screen(conn, serial):
    coupon = conn.execute(
        """
        SELECT c.*, i.purge_seconds, v.previous_color, v.target_color
        FROM check_coupons c JOIN powder_isolations i ON (i.changeover_code,i.round)=(c.changeover_code,c.round)
        JOIN color_changeovers v ON v.code=c.changeover_code
        WHERE c.serial=%s
        """,
        (serial,),
    ).fetchone()
    if coupon is None:
        raise DomainError(404, "Coupon not found")
    change = find_changeover(conn, coupon["changeover_code"], lock=True)
    if change["phase"] != Phase.SCREENING or change["cleanout_round"] != coupon["round"]:
        raise DomainError(409, "Coupon belongs to a round that is no longer screening")
    history = conn.execute(
        """
        SELECT sample_id,previous_color,target_color,purge_seconds,specks,color_delta,residue_mg,contaminated
        FROM pigment_history ORDER BY sample_id
        """
    ).fetchall()
    try:
        probability, digest = score(history, coupon)
    except DomainError as failure:
        # Preserve the failed coupon and let the next cleanout round proceed.
        conn.execute("UPDATE color_changeovers SET phase='held' WHERE code=%s", (change["code"],))
        return {"coupon_serial": serial, "decision": "hold", "reason": failure.detail}
    hold = probability >= CONTAMINATION_THRESHOLD
    verdict = conn.execute(
        """
        INSERT INTO contamination_screens(coupon_serial,probability,threshold,decision,training_count,training_digest)
        VALUES (%s,%s,%s,%s,%s,%s)
        RETURNING coupon_serial,probability,threshold,decision,training_count,training_digest
        """,
        (serial, probability, CONTAMINATION_THRESHOLD, "hold" if hold else "inspect", len(history), digest),
    ).fetchone()
    conn.execute(
        "UPDATE color_changeovers SET phase=%s WHERE code=%s",
        ("held" if hold else "release_ready", change["code"]),
    )
    return verdict
