from fastapi import APIRouter

from app.api.v1.endpoints import appointments, customers, me, operations, pickup_knowledge, pets, services

router = APIRouter()
router.include_router(me.router, prefix="/api/v1")
router.include_router(services.router, prefix="/api/v1")
router.include_router(customers.router, prefix="/api/v1")
router.include_router(pets.router, prefix="/api/v1")
router.include_router(appointments.router, prefix="/api/v1")
router.include_router(operations.router, prefix="/api/v1")
router.include_router(pickup_knowledge.router, prefix="/api/v1")
