"""SQLAlchemy models. Importing this package registers all tables on Base.metadata."""

from backend.models.agent import AgentKnowledgeDocument, CustomAgent
from backend.models.app_setting import AppSetting
from backend.models.base import Base
from backend.models.chat import IncidentChatMessage
from backend.models.client import Client
from backend.models.event import IncidentAnalysis, IncidentEvent
from backend.models.incident import Incident, IncidentFile

__all__ = [
    "AgentKnowledgeDocument",
    "AppSetting",
    "CustomAgent",
    "Base",
    "Client",
    "Incident",
    "IncidentChatMessage",
    "IncidentAnalysis",
    "IncidentEvent",
    "IncidentFile",
]
