"""Failures at the LLM boundary; separate from business exceptions."""


class LLMError(Exception):
    """The LLM client cannot produce a response."""


class InvalidLLMResponse(LLMError):
    """The LLM response does not match the supported result shape."""


class AgentRuntimeError(Exception):
    """A turn stopped safely without persisting an Agent answer."""

    def __init__(self, code: str, message: str) -> None:
        self.code = code
        super().__init__(message)
