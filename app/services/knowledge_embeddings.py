from __future__ import annotations

import hashlib
import json
import math
import urllib.error
import urllib.request
from typing import Protocol, Sequence, runtime_checkable

from pydantic import SecretStr

from app.constants import KNOWLEDGE_EMBEDDING_DIMENSIONS
from app.core.config import Settings, get_settings


class EmbeddingProviderError(RuntimeError):
    """Embedding provider failure, optionally identifying a batch item index."""

    def __init__(self, message: str, *, item_index: int | None = None) -> None:
        super().__init__(message)
        self.item_index = item_index


@runtime_checkable
class EmbeddingProvider(Protocol):
    dimensions: int

    def embed_text(self, text: str) -> list[float]:
        """Return one embedding for text."""

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        """Return embeddings in input order or raise EmbeddingProviderError."""


class DeterministicEmbeddingProvider:
    """Stable local provider for tests and offline rebuilds; it is not semantic."""

    def __init__(self, dimensions: int = KNOWLEDGE_EMBEDDING_DIMENSIONS) -> None:
        if dimensions <= 0:
            raise ValueError("embedding dimensions must be positive")
        self.dimensions = dimensions

    def embed_text(self, text: str) -> list[float]:
        if not isinstance(text, str) or not text.strip():
            raise ValueError("embedding input must be a non-empty string")
        raw = hashlib.shake_256(text.encode("utf-8")).digest(self.dimensions * 4)
        values = [
            (int.from_bytes(raw[offset:offset + 4], "little") / 4294967295.0) * 2.0 - 1.0
            for offset in range(0, len(raw), 4)
        ]
        norm = math.sqrt(sum(value * value for value in values))
        if not math.isfinite(norm) or norm == 0:
            raise ValueError("could not normalize deterministic embedding")
        return [value / norm for value in values]

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        vectors = []
        for index, text in enumerate(texts):
            try:
                vectors.append(self.embed_text(text))
            except Exception as exc:
                raise EmbeddingProviderError(
                    f"deterministic embedding failed: {exc}", item_index=index
                ) from exc
        return vectors


class HTTPCompatibleEmbeddingProvider:
    """Provider for configurable HTTP services exposing a /embeddings endpoint."""

    def __init__(
        self,
        *,
        base_url: str,
        model: str,
        api_key: SecretStr | None = None,
        dimensions: int | None = None,
        timeout_seconds: float = 30.0,
    ) -> None:
        if not base_url.strip():
            raise ValueError("knowledge embedding base URL is required")
        if not model.strip():
            raise ValueError("knowledge embedding model is required")
        resolved_dimensions = (
            get_settings().afterflow_embedding_dimension
            if dimensions is None else dimensions
        )
        if resolved_dimensions <= 0:
            raise ValueError("embedding dimensions must be positive")
        self.endpoint = self._endpoint(base_url)
        self.model = model
        self.api_key = api_key
        self.dimensions = resolved_dimensions
        self.timeout_seconds = timeout_seconds

    def embed_text(self, text: str) -> list[float]:
        return self.embed_batch([text])[0]

    def embed_batch(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            index = next(
                index for index, text in enumerate(texts)
                if not isinstance(text, str) or not text.strip()
            )
            raise EmbeddingProviderError(
                "embedding input must be a non-empty string", item_index=index
            )

        payload = json.dumps({
            "model": self.model,
            "input": list(texts),
            "dimensions": self.dimensions,
        }).encode("utf-8")
        headers = {"Content-Type": "application/json"}
        if self.api_key is not None and self.api_key.get_secret_value():
            headers["Authorization"] = f"Bearer {self.api_key.get_secret_value()}"
        request = urllib.request.Request(self.endpoint, data=payload, headers=headers)
        try:
            with urllib.request.urlopen(request, timeout=self.timeout_seconds) as response:
                response_body = response.read()
        except urllib.error.HTTPError as exc:
            raise EmbeddingProviderError(
                f"embedding HTTP request failed with status {exc.code}"
            ) from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise EmbeddingProviderError(
                f"embedding HTTP request failed: {exc}"
            ) from exc

        try:
            response_data = json.loads(response_body)
        except (UnicodeError, json.JSONDecodeError) as exc:
            raise EmbeddingProviderError("embedding response is not valid JSON") from exc
        if not isinstance(response_data, dict) or not isinstance(response_data.get("data"), list):
            raise EmbeddingProviderError("embedding response must contain a data list")

        vectors: list[list[float] | None] = [None] * len(texts)
        for position, item in enumerate(response_data["data"]):
            if not isinstance(item, dict):
                raise EmbeddingProviderError(
                    "embedding response item must be an object", item_index=position
                )
            item_index = item.get("index", position)
            if not isinstance(item_index, int) or not 0 <= item_index < len(texts):
                raise EmbeddingProviderError(
                    "embedding response item has an invalid index", item_index=position
                )
            if vectors[item_index] is not None:
                raise EmbeddingProviderError(
                    "embedding response contains a duplicate index", item_index=item_index
                )
            vectors[item_index] = self._read_vector(item.get("embedding"), item_index)

        for index, vector in enumerate(vectors):
            if vector is None:
                raise EmbeddingProviderError(
                    "embedding response is missing an item", item_index=index
                )
        return [vector for vector in vectors if vector is not None]

    def _read_vector(self, value: object, item_index: int) -> list[float]:
        if not isinstance(value, list) or len(value) != self.dimensions:
            raise EmbeddingProviderError(
                f"embedding response vector must contain {self.dimensions} values",
                item_index=item_index,
            )
        if any(isinstance(number, bool) or not isinstance(number, (int, float)) for number in value):
            raise EmbeddingProviderError(
                "embedding response vector contains a non-numeric value",
                item_index=item_index,
            )
        vector = [float(number) for number in value]
        if any(not math.isfinite(number) for number in vector):
            raise EmbeddingProviderError(
                "embedding response vector contains a non-finite value",
                item_index=item_index,
            )
        return vector

    @staticmethod
    def _endpoint(base_url: str) -> str:
        normalized = base_url.rstrip("/")
        if normalized.endswith("/embeddings"):
            return normalized
        return f"{normalized}/embeddings"


def create_embedding_provider(settings: Settings | None = None) -> EmbeddingProvider:
    active_settings = settings or get_settings()
    if active_settings.knowledge_embedding_provider == "deterministic":
        return DeterministicEmbeddingProvider(
            dimensions=active_settings.afterflow_embedding_dimension
        )
    if active_settings.knowledge_embedding_provider == "http":
        base_url = active_settings.knowledge_embedding_base_url
        if not base_url:
            raise ValueError(
                "KNOWLEDGE_EMBEDDING_BASE_URL is required when provider is 'http'"
            )
        return HTTPCompatibleEmbeddingProvider(
            base_url=base_url,
            model=active_settings.knowledge_embedding_model,
            api_key=active_settings.knowledge_embedding_api_key,
            dimensions=active_settings.afterflow_embedding_dimension,
            timeout_seconds=active_settings.knowledge_embedding_timeout_seconds,
        )
    raise ValueError(
        f"unsupported knowledge embedding provider: {active_settings.knowledge_embedding_provider}"
    )
