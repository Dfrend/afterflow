"""JSON-compatible Tool outcomes for the LLM boundary."""

from pydantic import BaseModel, ConfigDict, Field, JsonValue, model_validator


class ToolError(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    code: str = Field(min_length=1)
    message: str = Field(min_length=1)


class ToolResult(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    success: bool
    data: JsonValue | None = None
    error: ToolError | None = None

    @model_validator(mode="after")
    def matching_payload(self) -> "ToolResult":
        if self.success:
            if self.error is not None or "data" not in self.model_fields_set:
                raise ValueError("Successful ToolResult requires data and no error")
        elif self.error is None or "data" in self.model_fields_set:
            raise ValueError("Failed ToolResult requires error and no data")
        return self

    @classmethod
    def ok(cls, data: JsonValue) -> "ToolResult":
        return cls(success=True, data=data)

    @classmethod
    def failure(cls, code: str, message: str) -> "ToolResult":
        return cls(success=False, error=ToolError(code=code, message=message))
