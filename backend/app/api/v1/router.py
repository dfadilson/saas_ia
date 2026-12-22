from fastapi import APIRouter, Depends

from app.core.rate_limit import enforce_api_rate_limit

from app.api.v1.endpoints import appointments, catalog, conversations, customers, members, me, operations, pickup_knowledge, pets, platform, platform_guard, platform_ops, public_leads, reengagement, services, site_visits, support, webhooks, whatsapp_channel

router = APIRouter(dependencies=[Depends(enforce_api_rate_limit)])  # per-IP budget for every /api/v1 route except the WhatsApp webhooks
router.include_router(me.router, prefix="/api/v1")
router.include_router(services.router, prefix="/api/v1")
router.include_router(catalog.router, prefix="/api/v1")
router.include_router(customers.router, prefix="/api/v1")
router.include_router(pets.router, prefix="/api/v1")
router.include_router(appointments.router, prefix="/api/v1")
router.include_router(operations.router, prefix="/api/v1")
router.include_router(pickup_knowledge.router, prefix="/api/v1")
router.include_router(webhooks.router, prefix="/api/v1")
router.include_router(conversations.router, prefix="/api/v1")
router.include_router(members.router, prefix="/api/v1")
router.include_router(platform.router, prefix="/api/v1")
router.include_router(public_leads.router, prefix="/api/v1")
router.include_router(site_visits.router, prefix="/api/v1")
router.include_router(platform_ops.router, prefix="/api/v1")
router.include_router(platform_guard.router, prefix="/api/v1")
router.include_router(whatsapp_channel.router, prefix="/api/v1")
router.include_router(reengagement.router, prefix="/api/v1")
router.include_router(support.tenant_router, prefix="/api/v1")
router.include_router(support.platform_router, prefix="/api/v1")
