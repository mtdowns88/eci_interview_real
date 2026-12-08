"""Money helpers: all amounts are Decimal, rounded half-up to 2 decimal places."""

from decimal import ROUND_HALF_UP, Decimal
from typing import Annotated, Union

from pydantic import Field, PlainSerializer

CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def q2(value: Union[Decimal, int, str]) -> Decimal:
    """Quantize to 2dp. Never pass floats."""
    return Decimal(value).quantize(CENT, rounding=ROUND_HALF_UP)


def fmt(value: Decimal) -> str:
    return f"{q2(value):.2f}"


# --- Pydantic types -------------------------------------------------------

#: Output: always serialized as a 2dp string, e.g. "1250.00".
MoneyOut = Annotated[
    Decimal,
    PlainSerializer(fmt, return_type=str, when_used="always"),
    Field(json_schema_extra={"type": "string", "pattern": r"^-?\d+\.\d{2}$"}, examples=["1250.00"]),
]

#: Input: string or number, at most 2 decimal places.
MoneyNonNegative = Annotated[Decimal, Field(ge=0, max_digits=12, decimal_places=2, examples=["12.50"])]
MoneyPositive = Annotated[Decimal, Field(gt=0, max_digits=12, decimal_places=2, examples=["625.00"])]
