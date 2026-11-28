"""Full-corpus screening followed by leave-one-furnace-out recomputation.

同炉标样可能一起偏色，因此先算全样风险，再逐炉剔除重算：任一炉号剔除后
翻判（hold↔inspect）或凑不齐训练样本，筛查结果列出炉号并暂停首件签放。
"""
from core.errors import DomainError
from domain.changeover_book import find_changeover
from domain.grade_policy import CONTAMINATION_THRESHOLD, MIN_TRAINING_COUNT
from domain.risk_model import corpus_digest, score
from domain.screening_run import latest_run, snapshot_ids
from psycopg.types.json import Jsonb

HISTORY_COLUMNS = (
    "sample_id", "furnace_code", "previous_color", "target_color", "purge_seconds",
    "specks", "color_delta", "residue_mg", "contaminated",
)


def decide(probability: float) -> str:
    return "hold" if probability >= CONTAMINATION_THRESHOLD else "inspect"


def load_history(conn, sample_ids):
    if not sample_ids:
        return []
    return conn.execute(
        f"""
        SELECT {",".join(HISTORY_COLUMNS)}
        FROM pigment_history
        WHERE sample_id = ANY(%s)
        ORDER BY sample_id
        """,
        (list(sample_ids),),
    ).fetchall()


def evaluate_furnace(history, furnace_code, coupon, full_decision=None):
    """Recompute after dropping one furnace; report flips and under-sized corpora."""
    reduced = [row for row in history if row["furnace_code"] != furnace_code]
    labels = {row["contaminated"] for row in reduced}
    if len(reduced) < MIN_TRAINING_COUNT or len(labels) < 2:
        return {
            "furnace_code": furnace_code,
            "training_count": len(reduced),
            "probability": None,
            "decision": None,
            "blocked_reason": "insufficient_corpus",
        }
    try:
        probability, _digest = score(reduced, coupon)
    except DomainError:
        # 剔除后丢失颜色词汇覆盖，同样属于凑不齐可训练语料。
        return {
            "furnace_code": furnace_code,
            "training_count": len(reduced),
            "probability": None,
            "decision": None,
            "blocked_reason": "insufficient_corpus",
        }
    decision = decide(probability)
    blocked_reason = "flips_decision" if full_decision is not None and decision != full_decision else None
    return {
        "furnace_code": furnace_code,
        "training_count": len(reduced),
        "probability": probability,
        "decision": decision,
        "blocked_reason": blocked_reason,
    }


def screen(conn, serial):
    coupon = conn.execute(
        """
        SELECT c.*, i.purge_seconds, v.previous_color, v.target_color
        FROM check_coupons c
        JOIN powder_isolations i ON (i.changeover_code, i.round) = (c.changeover_code, c.round)
        JOIN color_changeovers v ON v.code = c.changeover_code
        WHERE c.serial = %s
        """,
        (serial,),
    ).fetchone()
    if coupon is None:
        raise DomainError(404, "Coupon not found")
    change = find_changeover(conn, coupon["changeover_code"], lock=True)
    run = latest_run(conn, serial, lock=True)
    if run is None:
        raise DomainError(409, "Coupon has no screening run")
    # 撤回后旧版本即失效；失效的旧判晚回也不能放行，直接丢弃这一轮作业。
    if run["status"] == "superseded":
        return {"coupon_serial": serial, "decision": "stale", "run_id": run["id"],
                "reason": "Run superseded by furnace withdrawal"}
    if run["status"] in ("complete", "blocked"):
        return {"coupon_serial": serial, "decision": "already_screened", "run_id": run["id"]}

    # 筛查中断后按原用样恢复：训练语料始终取自送检时固化的快照。
    history = load_history(conn, snapshot_ids(run))
    furnace_codes = sorted({row["furnace_code"] for row in history if row["furnace_code"]})
    try:
        probability, digest = score(history, coupon)
    except DomainError as failure:
        return _finish_blocked(conn, change, coupon, run, history, furnace_codes, reason=failure.detail)

    full_decision = decide(probability)
    checks = [evaluate_furnace(history, code, coupon, full_decision) for code in furnace_codes]
    blocked = [check for check in checks if check["blocked_reason"] is not None]

    # 作业可能被队列重放：清掉上一轮尝试的逐炉结果后再重写。
    conn.execute("DELETE FROM screening_furnace_checks WHERE run_id=%s", (run["id"],))
    with conn.cursor() as cursor:
        cursor.executemany(
            """
            INSERT INTO screening_furnace_checks(run_id, furnace_code, training_count, probability,
                decision, blocked_reason)
            VALUES (%s,%s,%s,%s,%s,%s)
            """,
            [
                (run["id"], check["furnace_code"], check["training_count"], check["probability"],
                 check["decision"], check["blocked_reason"])
                for check in checks
            ],
        )
    conn.execute(
        """
        UPDATE screening_runs
        SET status=%s, training_count=%s, training_digest=%s, full_probability=%s,
            full_decision=%s, blocked_furnaces=%s, completed_at=now()
        WHERE id=%s
        """,
        ("blocked" if blocked else "complete", len(history), digest, probability,
         full_decision, Jsonb([check["furnace_code"] for check in blocked]), run["id"]),
    )

    if blocked:
        # 列出炉号并暂停首件签放：不写 contamination_screens，换色单保持 held。
        conn.execute("UPDATE color_changeovers SET phase='held' WHERE code=%s", (change["code"],))
        return {
            "coupon_serial": serial,
            "decision": "blocked",
            "reason": "Furnace-level screening blocked first-article release",
            "full_probability": probability,
            "full_decision": full_decision,
            "blocked_furnaces": [check["furnace_code"] for check in blocked],
            "furnace_checks": checks,
            "training_count": len(history),
            "training_digest": digest,
        }

    verdict = conn.execute(
        """
        INSERT INTO contamination_screens(coupon_serial, probability, threshold, decision,
            training_count, training_digest)
        VALUES (%s,%s,%s,%s,%s,%s)
        RETURNING coupon_serial, probability, threshold, decision, training_count, training_digest
        """,
        (serial, probability, CONTAMINATION_THRESHOLD, full_decision, len(history), digest),
    ).fetchone()
    conn.execute(
        "UPDATE color_changeovers SET phase=%s WHERE code=%s",
        ("held" if full_decision == "hold" else "release_ready", change["code"]),
    )
    return {**verdict, "furnace_checks": checks}


def _finish_blocked(conn, change, coupon, run, history, furnace_codes, reason):
    """The full corpus itself cannot train: keep the coupon and halt at held."""
    digest = corpus_digest(history) if history else None
    conn.execute(
        """
        UPDATE screening_runs
        SET status='blocked', training_count=%s, training_digest=%s,
            blocked_furnaces=%s, completed_at=now()
        WHERE id=%s
        """,
        (len(history), digest, Jsonb(furnace_codes), run["id"]),
    )
    conn.execute("UPDATE color_changeovers SET phase='held' WHERE code=%s", (change["code"],))
    return {
        "coupon_serial": coupon["serial"],
        "decision": "blocked",
        "reason": reason,
        "blocked_furnaces": furnace_codes,
        "training_count": len(history),
        "training_digest": digest,
    }
