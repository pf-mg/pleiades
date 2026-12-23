"""Messages whose content is an array of text parts reach the worker as a plain string."""
from __future__ import annotations

import pytest
from hypothesis import given
from hypothesis import strategies as st

pytest.importorskip("litellm", reason="gateway package not installed in this environment")
from server.provider.provider import build_payload  # noqa: E402


def _content(payload: dict, index: int = 0):
    return payload["messages"][index]["content"]


def test_text_parts_are_joined_into_a_string():
    parts = [{"type": "text", "text": "Resuma:\r\n"}, {"type": "text", "text": "@perfil"}, {"type": "text", "text": " agora"}]
    payload = build_payload([{"role": "user", "content": parts}], {})
    assert _content(payload) == "Resuma:\r\n@perfil agora"
    assert payload["messages"][0]["role"] == "user"


def test_string_content_and_tool_messages_are_unchanged():
    messages = [
        {"role": "system", "content": "Seja breve."},
        {"role": "assistant", "content": None, "tool_calls": [{"id": "c1", "function": {"name": "f", "arguments": "{}"}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "ok"},
    ]
    assert build_payload(messages, {})["messages"] == messages


def test_message_with_an_image_part_is_left_alone():
    message = {"role": "user", "content": [{"type": "text", "text": "veja"}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AA"}}]}
    assert build_payload([message], {})["messages"] == [message]


def test_the_caller_message_is_not_mutated():
    message = {"role": "user", "content": [{"type": "text", "text": "a"}]}
    build_payload([message], {})
    assert isinstance(message["content"], list)


@given(st.lists(st.text(max_size=20), min_size=1, max_size=6))
def test_joined_text_equals_concatenation_of_parts(texts):
    """Joining text parts equals concatenating them, for any text."""
    parts = [{"type": "text", "text": t} for t in texts]
    assert _content(build_payload([{"role": "user", "content": parts}], {})) == "".join(texts)
