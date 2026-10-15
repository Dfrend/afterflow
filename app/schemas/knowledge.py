from enum import Enum

from pydantic import BaseModel, ConfigDict


class KnowledgeType(str, Enum):
    POLICY = "POLICY"
    PRODUCT_INFO = "PRODUCT_INFO"
    USER_GUIDE = "USER_GUIDE"
    TROUBLESHOOTING = "TROUBLESHOOTING"
    SERVICE_INFO = "SERVICE_INFO"
    FAQ = "FAQ"


class KnowledgeScope(str, Enum):
    PLATFORM = "PLATFORM"
    CATEGORY = "CATEGORY"
    BRAND = "BRAND"
    STORE = "STORE"
    PRODUCT = "PRODUCT"


class KnowledgeDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    knowledge_type: KnowledgeType
    topic: str | None = None
    scope: KnowledgeScope
    scope_key: str
    content: str
    source_path: str
