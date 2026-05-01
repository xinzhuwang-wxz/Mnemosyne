"""Token estimation + LLM cost calculation.

Both used by α (single-shot distillation) to enforce caps:
  - pre-call: truncate prompts to fit input-token cap
  - post-call: reject if measured cost > cost_cap_usd

Tokenization uses tiktoken's cl100k_base (also used by v1 context.py for
budget accounting); good-enough proxy across Claude/OpenAI families.

Pricing table is hard-coded for v2.0-alpha. Update prices manually when
LLM vendors change them. v2.1 may add an auto-refresh from litellm's
model_cost lookup.
"""

from __future__ import annotations

# Per-model price in USD per 1M tokens. (input_per_mtok, output_per_mtok)
_PRICE_TABLE: dict[str, tuple[float, float]] = {
    "claude-haiku-4-5": (1.00, 5.00),
    "claude-sonnet-4-6": (3.00, 15.00),
    "claude-opus-4-7": (15.00, 75.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (3.00, 12.00),
    "deepseek/deepseek-chat": (0.27, 1.10),
}
_FALLBACK_PRICE = (5.00, 20.00)


_TOKENIZER = None


def _enc():
    global _TOKENIZER
    if _TOKENIZER is None:
        import tiktoken
        _TOKENIZER = tiktoken.get_encoding("cl100k_base")
    return _TOKENIZER


def count_tokens(text: str) -> int:
    """Token count via tiktoken cl100k_base. Used as a budget proxy."""
    if not text:
        return 0
    return len(_enc().encode(text))


def truncate_to_tokens(text: str, max_tokens: int) -> str:
    """Truncate text to at most max_tokens. Returns text unchanged if under."""
    if max_tokens <= 0:
        return ""
    enc = _enc()
    ids = enc.encode(text)
    if len(ids) <= max_tokens:
        return text
    return enc.decode(ids[:max_tokens])


def estimate_cost(model: str, *, input_tokens: int, output_tokens: int) -> float:
    """Estimate USD cost for a single call. Unknown models use a fallback price."""
    in_price, out_price = _PRICE_TABLE.get(model, _FALLBACK_PRICE)
    return (input_tokens / 1_000_000.0) * in_price + (output_tokens / 1_000_000.0) * out_price
