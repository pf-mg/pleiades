"""Admission hook: the subject is the User_Id, and no request is admitted without a reservation."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace

import pytest

pytest.importorskip("litellm")

from litellm.proxy._types import ProxyException  # noqa: E402

from server.quotas.admission import (  # noqa: E402
    NORMAL,
    RESERVATION_KEY,
    Admission,
    set_active_admission,
)
from server.quotas.admission_hook import AdmissionHook, _subject_of  # noqa: E402
from server.quotas.reservations import TOO_MANY_REQUESTS  # noqa: E402
from server.scheduler.queue import NORMAL_PRIORITY  # noqa: E402

USER_ID = "5a1f3c2e-9b44-4d6a-8e07-1c2d3e4f5a6b"
EMAIL = "person" + chr(64) + "example.test"


class _Service:
    def __init__(self, result=None, error=None):
        self.result, self.error, self.calls = result, error, []

    async def decide(self, user_id, model, now=None, *, token_estimate=0):
        self.calls.append((user_id, model, token_estimate))
        if self.error:
            raise self.error
        return self.result


@pytest.fixture(autouse=True)
def _reset():
    yield
    set_active_admission(None)


def _call(token, data=None):
    data = data if data is not None else {"model": "m", "messages": [{"role": "user", "content": "hi"}]}
    return asyncio.run(AdmissionHook().async_pre_call_hook(token, None, data, "acompletion")), data


def test_subject_is_the_user_id_and_never_the_e_mail():
    assert _subject_of(SimpleNamespace(user_id=USER_ID.upper(), user_email=EMAIL)) == USER_ID
    assert _subject_of(SimpleNamespace(user_id=None, end_user_id=USER_ID, user_email=EMAIL)) == ""
    assert _subject_of(SimpleNamespace(user_id=EMAIL, user_email=EMAIL)) == ""


def test_the_reservation_id_goes_to_the_request_metadata():
    service = _Service(Admission(NORMAL, NORMAL_PRIORITY, reservation_id=7))
    set_active_admission(service)
    out, _ = _call(SimpleNamespace(user_id=USER_ID, user_email=EMAIL))
    assert out["metadata"][RESERVATION_KEY] == 7
    assert service.calls[0][0] == USER_ID and service.calls[0][2] > 0


def test_database_failure_answers_503_service_unavailable():
    set_active_admission(_Service(error=RuntimeError("database down")))
    with pytest.raises(ProxyException) as caught:
        _call(SimpleNamespace(user_id=USER_ID, user_email=EMAIL))
    assert str(caught.value.code) == "503"
    assert caught.value.openai_code == "service_unavailable"


def test_in_flight_cap_answers_429_with_retry_after_5():
    set_active_admission(_Service(Admission(TOO_MANY_REQUESTS, NORMAL_PRIORITY, 5)))
    with pytest.raises(ProxyException) as caught:
        _call(SimpleNamespace(user_id=USER_ID, user_email=EMAIL))
    assert str(caught.value.code) == "429"
    assert caught.value.headers["Retry-After"] == "5"
    assert caught.value.openai_code == "too_many_requests"
