"""Line-level serialization of consecutive color changeovers."""
from pydantic import BaseModel, Field

from core.errors import DomainError
from domain.grade_policy import Color, ShopCode


class LineRegistration(BaseModel):
    code: ShopCode
    booth: str = Field(min_length=3, max_length=80)
    mounted_color: Color


def add_line(conn, body):
    return conn.execute(
        "INSERT INTO coating_lines(code,booth,mounted_color) VALUES (%s,%s,%s) RETURNING *",
        (body.code, body.booth, body.mounted_color.value),
    ).fetchone()


class ChangeoverPlan(BaseModel):
    code: ShopCode
    line_code: ShopCode
    previous_color: Color
    target_color: Color
    job_reference: ShopCode


def find_changeover(conn, code, *, lock=False):
    clause = " FOR UPDATE" if lock else ""
    record = conn.execute(
        "SELECT * FROM color_changeovers WHERE code=%s" + clause, (code,),
    ).fetchone()
    if record is None:
        raise DomainError(404, "Changeover not found")
    return record


def plan(conn, body, actor):
    values = body.model_dump(mode="json")
    line = conn.execute(
        "SELECT mounted_color FROM coating_lines WHERE code=%(line_code)s FOR UPDATE", values,
    ).fetchone()
    if line is None:
        raise DomainError(404, "Coating line not found")
    if line["mounted_color"] != body.previous_color or body.previous_color == body.target_color:
        raise DomainError(409, "The color transition must start from the currently mounted color")
    competing = conn.execute(
        "SELECT code FROM color_changeovers WHERE line_code=%s AND phase <> 'released'",
        (body.line_code,),
    ).fetchone()
    if competing:
        raise DomainError(409, "The line has an unfinished color changeover")
    return conn.execute(
        """
        INSERT INTO color_changeovers(code,line_code,previous_color,target_color,job_reference,opened_by)
        VALUES (%(code)s,%(line_code)s,%(previous_color)s,%(target_color)s,%(job_reference)s,%(actor)s)
        RETURNING *
        """,
        {**values, "actor": actor},
    ).fetchone()
