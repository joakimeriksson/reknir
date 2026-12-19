"""Amounts in API responses: Decimal inside, a JSON number outside (like the older schemas)."""

from decimal import Decimal
from typing import Annotated

from pydantic import PlainSerializer

Amount = Annotated[Decimal, PlainSerializer(float, return_type=float, when_used="json")]
