from fastapi import APIRouter

from app.gpx.router import router as gpx_router

router = APIRouter(prefix="/api/v1")
router.include_router(gpx_router)
