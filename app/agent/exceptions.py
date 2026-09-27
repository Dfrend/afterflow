"""Failures at the LLM boundary; separate from business exceptions."""


class LLMError(Exception):
    """The LLM client cannot produce a response."""

    def __init__(
        self, message: str, *, error_type: str = "PROVIDER_ERROR",
        provider_metadata: dict[str, object] | None = None,
        guard_name: str | None = None,
    ) -> None:
        self.error_type = error_type
        self.provider_metadata = provider_metadata
        self.guard_name = guard_name
        super().__init__(message)


class InvalidLLMResponse(LLMError):
    """The LLM response does not match the supported result shape."""

    def __init__(
        self, message: str, *, guard_name: str = "INVALID_LLM_RESPONSE",
        provider_metadata: dict[str, object] | None = None,
    ) -> None:
        super().__init__(
            message, error_type="INVALID_LLM_RESPONSE",
            provider_metadata=provider_metadata, guard_name=guard_name,
        )


class AgentRuntimeError(Exception):
    """A turn stopped safely without persisting an Agent answer."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)
