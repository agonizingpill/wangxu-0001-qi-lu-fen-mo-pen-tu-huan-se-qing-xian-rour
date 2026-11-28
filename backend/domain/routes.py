"""Application routes for changeover planning, cleanout, and sign-off."""
from fastapi import APIRouter

from domain import (
    calibration_routes,
    changeover_routes,
    cleanout_routes,
    furnace_routes,
    release_routes,
)

router = APIRouter()
router.include_router(changeover_routes.router)
router.include_router(cleanout_routes.router)
router.include_router(release_routes.router)
router.include_router(calibration_routes.router)
router.include_router(furnace_routes.router)
