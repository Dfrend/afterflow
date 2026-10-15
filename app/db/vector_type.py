from __future__ import annotations

import json
import math
from typing import Any

from sqlalchemy import Float
from sqlalchemy.types import UserDefinedType


class VectorType(UserDefinedType[list[float]]):
    """Small pgvector-compatible SQLAlchemy type with a SQLite test fallback."""

    cache_ok = True

    def __init__(self, dimensions: int) -> None:
        if dimensions <= 0:
            raise ValueError("vector dimensions must be positive")
        self.dimensions = dimensions

    def get_col_spec(self, **kwargs: Any) -> str:
        return f"VECTOR({self.dimensions})"

    @property
    def python_type(self) -> type[list[float]]:
        return list

    def bind_processor(self, dialect: Any):
        def process(value: Any) -> str | None:
            if value is None:
                return None
            if not isinstance(value, (list, tuple)) or len(value) != self.dimensions:
                raise ValueError(
                    f"embedding must contain exactly {self.dimensions} numeric values"
                )
            numbers = []
            for item in value:
                if isinstance(item, bool):
                    raise ValueError("embedding values must be finite numbers")
                number = float(item)
                if not math.isfinite(number):
                    raise ValueError("embedding values must be finite numbers")
                numbers.append(number)
            return json.dumps(numbers, separators=(",", ":"), allow_nan=False)

        return process

    class comparator_factory(UserDefinedType.Comparator):
        def l2_distance(self, other: object):
            return self.op("<->", return_type=Float)(other)

        def max_inner_product(self, other: object):
            return self.op("<#>", return_type=Float)(other)

        def cosine_distance(self, other: object):
            return self.op("<=>", return_type=Float)(other)

    def result_processor(self, dialect: Any, coltype: Any):
        def process(value: Any) -> list[float] | None:
            if value is None:
                return None
            if isinstance(value, bytes):
                value = value.decode("utf-8")
            if isinstance(value, str):
                value = json.loads(value)
            if not isinstance(value, (list, tuple)) or len(value) != self.dimensions:
                raise ValueError(
                    f"stored vector must contain exactly {self.dimensions} numeric values"
                )
            return [float(item) for item in value]

        return process
