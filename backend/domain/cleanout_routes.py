"""Authenticated evidence capture for a coating-booth changeover."""
from fastapi import APIRouter, Depends

from core.access import allow
from core.db import transaction
from domain.coupon_book import CouponReading, evidence, record_coupon
from domain.powder_isolation import IsolationEntry, isolate

router = APIRouter(prefix="/changeovers", tags=["清线见证"])


@router.get("/{code}/cleanout")
def cleanout(code: str, _actor=Depends(allow())):
    with transaction() as conn:
        return {"changeover": code, "rounds": evidence(conn, code)}


@router.post("/{code}/isolation", status_code=201)
def add_isolation(code: str, body: IsolationEntry, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return isolate(conn, code, body, actor["username"])


@router.post("/{code}/coupons", status_code=202)
def add_coupon(code: str, body: CouponReading, actor=Depends(allow("operator", "admin"))):
    with transaction() as conn:
        return record_coupon(conn, code, body, actor["username"])
