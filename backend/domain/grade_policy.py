"""Shared coating color and shop-floor policy for requests and decisions."""
from enum import StrEnum

from pydantic import StringConstraints
from typing import Annotated


class Color(StrEnum):
    IVORY = "ivory"
    OXIDE = "oxide"
    GRAPHITE = "graphite"
    TEAL = "teal"


class Phase(StrEnum):
    PLANNED = "planned"
    ISOLATED = "isolated"
    SCREENING = "screening"
    HELD = "held"
    RELEASE_READY = "release_ready"
    RELEASED = "released"


ShopCode = Annotated[str, StringConstraints(
    strip_whitespace=True, min_length=3, max_length=50, pattern=r"^[A-Z0-9][A-Z0-9-]+$",
)]
MAX_CLEANOUT_ROUNDS = 12
MAX_RELEASE_DELTA = 1.0
MAX_RELEASE_SPECKS = 2
CONTAMINATION_THRESHOLD = 0.45
MIN_TRAINING_COUNT = 24
