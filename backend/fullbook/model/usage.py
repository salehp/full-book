"""Token usage and estimated cost of one model call."""

from __future__ import annotations

from langchain_core.messages import AIMessage, BaseMessage
from pydantic import BaseModel

from fullbook.config import ModelPrice, get_settings


class Usage(BaseModel):
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None  # null when the model has no price in the table


def estimate_cost(
    model_name: str,
    tokens_in: int | None,
    tokens_out: int | None,
    prices: dict[str, ModelPrice] | None = None,
) -> float | None:
    """Dollars at list price, or None when the model or the token counts are unknown.

    An estimate: cached input tokens are counted at the full input price.
    """
    prices = get_settings().model_prices if prices is None else prices
    price = prices.get(model_name)
    if price is None or tokens_in is None or tokens_out is None:
        return None
    cost = tokens_in * price.input_per_million + tokens_out * price.output_per_million
    return round(cost / 1_000_000, 6)


def read_usage(
    message: BaseMessage, model_name: str | None = None, prices: dict[str, ModelPrice] | None = None
) -> Usage:
    """Read token counts from a model reply. The scripted model reports none."""
    metadata = message.usage_metadata if isinstance(message, AIMessage) else None
    if not metadata:
        return Usage()
    tokens_in, tokens_out = metadata.get("input_tokens"), metadata.get("output_tokens")
    name = model_name or get_settings().model_name
    return Usage(
        tokens_in=tokens_in, tokens_out=tokens_out, cost_usd=estimate_cost(name, tokens_in, tokens_out, prices)
    )
