"""Public service entry point for the tenant-bound WhatsApp AI agent."""

from app.integrations.whatsapp.agent import WhatsAppAgent


class PetShopAIAgent(WhatsAppAgent):
    """Gemini function-calling agent with backend-controlled tools only."""
