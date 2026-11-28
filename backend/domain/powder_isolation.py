"""Track sealed powder recovery before opening each measurement round."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain.changeover_book import find_changeover
from domain.grade_policy import MAX_CLEANOUT_ROUNDS, Phase, ShopCode


class IsolationEntry(BaseModel):
    quarantine_bin: ShopCode
    recovered_grams: int = Field(ge=1, le=30000)
    purge_seconds: int = Field(ge=15, le=900)
    old_powder_sealed: bool


def isolate(conn, code, body, actor):
    change = find_changeover(conn, code, lock=True)
    if change["phase"] not in (Phase.PLANNED, Phase.HELD):
        raise DomainError(409, "Isolation is only available for a planned or held changeover")
    if not body.old_powder_sealed:
        raise DomainError(409, "The old powder container must be sealed in quarantine")
    next_round = change["cleanout_round"] + 1
    if next_round > MAX_CLEANOUT_ROUNDS:
        raise DomainError(409, "Cleanout rounds exhausted; keep the booth out of production")
    entry = conn.execute(
        """
        INSERT INTO powder_isolations(changeover_code,round,quarantine_bin,recovered_grams,purge_seconds,wiped_by)
        VALUES (%s,%s,%s,%s,%s,%s)
        RETURNING *
        """,
        (code, next_round, body.quarantine_bin, body.recovered_grams, body.purge_seconds, actor),
    ).fetchone()
    conn.execute("UPDATE color_changeovers SET cleanout_round=%s, phase='isolated' WHERE code=%s", (next_round, code))
    return entry
