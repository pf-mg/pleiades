import asyncio
import time

import pytest

from server.provider.auto import AutoSettings, Needs, classify, needs_of, score_text

DATA_URL = {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}


def run(coro):
    return asyncio.run(coro)


def user(content):
    return [{"role": "user", "content": content}]


def test_greeting_is_tier_one():
    assert score_text("hello, thanks")[0] == 1


def test_reasoning_request_is_tier_four():
    text = (
        "Please think step by step and evaluate the pros and cons of this distributed architecture, "
        "then implement the database schema and optimize the api."
    )
    assert score_text(text)[0] == 4


def test_tier_grows_with_technical_content():
    plain = score_text("Tell me about the history of Rome in a few paragraphs please.")[0]
    code = score_text("Refactor this python function and debug the sql query in the api endpoint.")[0]
    assert code > plain


def test_tier_is_always_in_range():
    for text in ("", "?" * 50, "x" * 100_000, "step 1. first then " * 200):
        assert 1 <= score_text(text)[0] <= 4


def test_keyword_needs_word_boundary():
    assert score_text("the capital of France")[1] == score_text("the c of France")[1]


def test_needs_from_images_and_tools():
    assert needs_of(user([{"type": "text", "text": "look"}, DATA_URL])) == Needs(vision=True)
    assert needs_of(user("hi"), {"tools": [{"type": "function"}]}) == Needs(tools=True)
    assert needs_of(user("hi"), {"tools": []}) == Needs()
    assert Needs(vision=True, tools=True).capabilities() == ("vision", "tools")


def test_only_newest_user_message_is_scored():
    messages = [
        {"role": "user", "content": "Please think step by step, evaluate the pros and cons and implement the api"},
        {"role": "assistant", "content": "ok"},
        {"role": "user", "content": "hello"},
    ]
    assert run(classify(messages)).tier == 1


def test_classify_reports_needs_and_tier():
    result = run(classify(user([{"type": "text", "text": "hello"}, DATA_URL]), {"tools": [1]}))
    assert result.tier == 1
    assert result.needs == Needs(vision=True, tools=True)
    assert not result.timed_out


def test_slow_classification_uses_default_tier():
    def slow(_text):
        time.sleep(0.5)
        return 4, 1.0

    result = run(classify(user("hello"), settings=AutoSettings(classify_ms=20, default_tier=3), scorer=slow))
    assert result.tier == 3
    assert result.timed_out


def test_settings_from_env():
    assert AutoSettings.from_env({}) == AutoSettings(classify_ms=300, default_tier=2)
    parsed = AutoSettings.from_env({"PLEIADES_AUTO_CLASSIFY_MS": "50", "PLEIADES_AUTO_DEFAULT_TIER": "4"})
    assert (parsed.classify_ms, parsed.default_tier) == (50, 4)


@pytest.mark.parametrize(
    "env",
    [
        {"PLEIADES_AUTO_DEFAULT_TIER": "5"},
        {"PLEIADES_AUTO_DEFAULT_TIER": "x"},
        {"PLEIADES_AUTO_CLASSIFY_MS": "0"},
    ],
)
def test_invalid_settings_are_rejected(env):
    with pytest.raises(ValueError):
        AutoSettings.from_env(env)
