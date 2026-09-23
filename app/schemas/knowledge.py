from enum import Enum

from pydantic import BaseModel, ConfigDict


class KnowledgeType(str, Enum):
    RETURN_POLICY = "RETURN_POLICY"
    WARRANTY_POLICY = "WARRANTY_POLICY"
    PRODUCT_MANUAL = "PRODUCT_MANUAL"
    TROUBLESHOOTING = "TROUBLESHOOTING"
    FAQ = "FAQ"


class KnowledgeScope(str, Enum):
    GENERAL = "GENERAL"
    CATEGORY = "CATEGORY"
    BRAND = "BRAND"
    PRODUCT = "PRODUCT"


class KnowledgeDocumentRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: str
    title: str
    type: KnowledgeType
    scope: KnowledgeScope
    category: str | None = None
    brand: str | None = None
    product_id: int | None = None
    content: str
    source_path: str
