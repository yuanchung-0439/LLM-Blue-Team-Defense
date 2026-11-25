"""集中匯入所有 ORM model，確保 Alembic 能完整掃描 metadata。"""

from app.db.models.dlp import DetectionRule, Keyword, KeywordDictionary
from app.db.models.evaluation import EvalDataset, EvalResult, EvalRun, EvalSample
from app.db.models.flywheel import FlywheelCandidate, GoldenDataset, GoldenItem
from app.db.models.gateway import AuditLog, GuardResult, Request, Review, SecurityEvent
from app.db.models.identity import (
    ApiKey,
    Policy,
    PolicyVersion,
    PromptTemplate,
    Tenant,
    User,
)
from app.db.models.knowledge import Document, DocumentChunk
from app.db.models.memory import Memory
from app.db.models.review import ReviewTask
from app.db.models.tool import ToolCall

__all__ = [
    "ApiKey",
    "AuditLog",
    "DetectionRule",
    "Document",
    "DocumentChunk",
    "EvalDataset",
    "EvalResult",
    "EvalRun",
    "EvalSample",
    "FlywheelCandidate",
    "GoldenDataset",
    "GoldenItem",
    "GuardResult",
    "Keyword",
    "KeywordDictionary",
    "Memory",
    "Policy",
    "PolicyVersion",
    "PromptTemplate",
    "Request",
    "Review",
    "ReviewTask",
    "SecurityEvent",
    "Tenant",
    "ToolCall",
    "User",
]
