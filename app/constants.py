from app.core.config import get_settings


# All provider, schema, rebuild, and retrieval dimensions derive from this setting.
KNOWLEDGE_EMBEDDING_DIMENSIONS = get_settings().afterflow_embedding_dimension
