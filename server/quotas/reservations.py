"""Quota reservations.

A chat request holds an estimated number of weighted tokens from admission until it settles. This module keeps the
pure functions of that mechanism; it does not import the gateway, so it can be tested alone.

* ``estimate_tokens``: prompt estimate (UTF-8 bytes of ``messages`` and ``tools`` divided by 3, rounded up) plus the
  output estimate (``max_tokens`` capped at the Output_Cap, or the Output_Default when absent).
* ``estimated_weighted_tokens``: the estimate multiplied by the weight that applies at admission.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from datetime import datetime
from typing import Mapping, Optional, Sequence

from server.quotas.admission import LOW, NORMAL, WAIT_LOW, Admission, AdmissionState, admit
from server.scheduler.queue import NORMAL_PRIORITY

DEFAULT_OUTPUT_TOKENS = 2048
MAX_OUTPUT_TOKENS = 8192
BYTES_PER_TOKEN = 3
DEFAULT_MAX_INFLIGHT = 4
DEFAULT_RESERVATION_TTL_SECONDS = 900
TOO_MANY_REQUESTS = "too_many_requests"
TOO_MANY_RETRY_AFTER_SECONDS = 5
HELD = "held"
SETTLED = "settled"
PARTIAL_SETTLED = "partial_settled"
RELEASED = "released"
EXPIRED = "expired"


def _positive_int_setting(env: Optional[Mapping[str, str]], name: str, default: int) -> int:
    env = os.environ if env is None else env
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(f"{name} must be a whole number of tokens") from None
    if value < 1:
        raise ValueError(f"{name} must be at least 1")
    return value


def default_output_tokens(env: Optional[Mapping[str, str]] = None) -> int:
    """Output_Default: output tokens assumed when the request has no ``max_tokens``."""
    return _positive_int_setting(env, "PLEIADES_RESERVATION_DEFAULT_OUTPUT_TOKENS", DEFAULT_OUTPUT_TOKENS)


def max_output_tokens(env: Optional[Mapping[str, str]] = None) -> int:
    """Output_Cap: the largest output estimate a reservation may hold."""
    return _positive_int_setting(env, "PLEIADES_RESERVATION_MAX_OUTPUT_TOKENS", MAX_OUTPUT_TOKENS)


def estimate_tokens(
    messages_bytes: int,
    tools_bytes: int,
    max_tokens: Optional[int],
    *,
    default_output: int = DEFAULT_OUTPUT_TOKENS,
    output_cap: int = MAX_OUTPUT_TOKENS,
) -> int:
    """Token_Estimate of a chat request. Deterministic, non-decreasing in the prompt size and in ``max_tokens``, never negative."""
    prompt_bytes = max(messages_bytes, 0) + max(tools_bytes, 0)
    prompt_estimate = -(-prompt_bytes // BYTES_PER_TOKEN)
    output_estimate = default_output if max_tokens is None else max_tokens
    output_estimate = max(min(output_estimate, output_cap), 0)
    return prompt_estimate + output_estimate


def estimated_weighted_tokens(token_estimate: int, weight: float) -> float:
    """Weighted_Tokens held by a reservation: the estimate times the weight that applies at admission."""
    return token_estimate * weight


def partial_charge(prompt_estimate: int, text_bytes_received: int, weight: float) -> float:
    """Partial_Charge of a cancelled or timed-out request: (prompt estimate + received output estimate) times the weight.

    The received output estimate is the UTF-8 bytes of the text so far divided by 3, rounded up. The caller releases
    the reservation instead of settling when no text was received, so this is not called with zero bytes. The
    ``partial`` flag belongs to the usage row, not to this function.
    """
    received_estimate = -(-max(text_bytes_received, 0) // BYTES_PER_TOKEN)
    return (max(prompt_estimate, 0) + received_estimate) * weight


def max_inflight_per_user(env: Optional[Mapping[str, str]] = None) -> int:
    """In_Flight_Cap: the largest number of ``held`` reservations of one user."""
    return _positive_int_setting(env, "PLEIADES_MAX_INFLIGHT_PER_USER", DEFAULT_MAX_INFLIGHT)


def reservation_ttl_seconds(env: Optional[Mapping[str, str]] = None) -> int:
    """Reservation_TTL: seconds after creation at which a ``held`` reservation expires."""
    return _positive_int_setting(env, "PLEIADES_RESERVATION_TTL_SECONDS", DEFAULT_RESERVATION_TTL_SECONDS)


@dataclass(frozen=True)
class ReservationRow:
    user_id: str
    estimated_weighted_tokens: float
    state: str
    expires_at: datetime


def is_live(row: ReservationRow, now: datetime) -> bool:
    """A reservation counts only while ``held`` and before its expiry."""
    return row.state == HELD and row.expires_at > now


def held_total(reservations: Sequence[ReservationRow], now: datetime) -> float:
    """Held_Total: estimated weighted tokens of the ``held`` reservations that have not expired."""
    return sum(row.estimated_weighted_tokens for row in reservations if is_live(row, now))


def held_count(reservations: Sequence[ReservationRow], now: datetime) -> int:
    """Number of ``held`` reservations that have not expired (the In_Flight_Cap count)."""
    return sum(1 for row in reservations if is_live(row, now))


def in_flight_ok(held_count: int, cap: int) -> bool:
    """True while the user is below the In_Flight_Cap."""
    return held_count < cap


def admit_with_reservation(
    state: AdmissionState,
    held: Mapping[str, float],
    *,
    held_count: int = 0,
    in_flight_cap: int = DEFAULT_MAX_INFLIGHT,
    own_worker: bool = False,
) -> Admission:
    """Admission that counts the held total of each window. Extends ``admit``; does not replace it.

    A window is exceeded when settled usage plus ``held[window]`` (before the new reservation is added) reaches its
    limit. Over-quota behavior is then the one of ``admit``. A user at the In_Flight_Cap gets ``too_many_requests``
    whatever the windows say. ``own_worker`` requests consume no quota: always ``normal``, no cap, no reservation.
    """
    if own_worker:
        return Admission(NORMAL, NORMAL_PRIORITY)
    if not in_flight_ok(held_count, in_flight_cap):
        return Admission(TOO_MANY_REQUESTS, NORMAL_PRIORITY, TOO_MANY_RETRY_AFTER_SECONDS)
    windows = {
        name: replace(window, used=window.used + held.get(name, 0.0)) for name, window in state.windows.items()
    }
    return admit(replace(state, windows=windows))


def holds_reservation(admission: Admission, *, own_worker: bool = False) -> bool:
    """True when the request is admitted (``normal``, ``low`` or ``wait_low``) and consumes quota."""
    return not own_worker and admission.kind in (NORMAL, LOW, WAIT_LOW)

def settle_reservation(row: ReservationRow, *, partial: bool = False) -> Optional[ReservationRow]:
    """Transition ``held`` to ``settled`` (or ``partial_settled``). Returns ``None``, changing nothing, when not ``held``.

    The store enforces the same guard atomically with ``UPDATE ... WHERE state = 'held'``. When the usage row cannot
    be written the caller does not apply this transition, so the reservation stays ``held`` until it expires.
    """
    if row.state != HELD:
        return None
    return replace(row, state=PARTIAL_SETTLED if partial else SETTLED)


def release_reservation(row: ReservationRow) -> Optional[ReservationRow]:
    """Transition ``held`` to ``released`` (no usage row). Returns ``None``, changing nothing, when not ``held``."""
    if row.state != HELD:
        return None
    return replace(row, state=RELEASED)


def expire_reservation(row: ReservationRow, now: datetime) -> Optional[ReservationRow]:
    """Transition ``held`` to ``expired`` once ``now`` reaches ``expires_at``. ``None`` when not ``held`` or not yet due."""
    if row.state != HELD or row.expires_at > now:
        return None
    return replace(row, state=EXPIRED)