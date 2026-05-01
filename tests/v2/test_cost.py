from __future__ import annotations
import pytest
from mnemosyne import cost


def test_count_tokens_short():
    n = cost.count_tokens("hello world")
    assert n >= 2 and n <= 5


def test_count_tokens_long():
    text = "x" * 4000
    n = cost.count_tokens(text)
    assert 400 <= n <= 600


def test_count_tokens_unicode():
    n = cost.count_tokens("你好世界" * 10)
    assert n > 0


def test_truncate_to_tokens_under_limit():
    text = "hello world"
    out = cost.truncate_to_tokens(text, 100)
    assert out == text


def test_truncate_to_tokens_over_limit():
    text = "lorem ipsum " * 1000
    out = cost.truncate_to_tokens(text, 50)
    n = cost.count_tokens(out)
    assert n <= 50


def test_estimate_cost_haiku():
    usd = cost.estimate_cost("claude-haiku-4-5", input_tokens=1000, output_tokens=500)
    assert 0.003 <= usd <= 0.004


def test_estimate_cost_unknown_model_falls_back():
    usd = cost.estimate_cost("does-not-exist-model", input_tokens=1000, output_tokens=500)
    assert usd > 0


def test_estimate_cost_zero_tokens():
    assert cost.estimate_cost("claude-haiku-4-5", input_tokens=0, output_tokens=0) == 0.0
