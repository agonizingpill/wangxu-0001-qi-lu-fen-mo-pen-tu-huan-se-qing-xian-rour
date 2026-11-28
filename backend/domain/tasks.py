"""Process booth coupon screening requests from the durable worker queue."""
from core.errors import DomainError
from domain.coupon_screening import screen


def run(conn, kind, payload):
    if kind == "screen_coupon":
        return screen(conn, payload["serial"])
    raise DomainError(422, "Unknown coating worker job")
