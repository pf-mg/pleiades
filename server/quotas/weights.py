"""Consumption weights (Requirements 27.1, 27.2 and 28.4).

``weight`` is 0 when the job ran on the worker of the requesting user, 1 for the Auto model and the
Perfil_Modelo multiplier for any other model. The weighted tokens are what the quota windows add up.
"""

from __future__ import annotations

from typing import Optional

AUTO_MODEL = "auto"
OWN_GPU_PREFIX = "minha-gpu/"
LOCAL_WEIGHT = 0.0
AUTO_WEIGHT = 1.0


def same_person(left: Optional[str], right: Optional[str]) -> bool:
    if not left or not right:
        return False
    return left.strip().lower() == right.strip().lower()


def is_local(email: str, requested_model: str, worker_owner: Optional[str]) -> bool:
    """The job ran on the worker of the requesting user, by name (``minha-gpu/...``) or by routing."""
    return requested_model.startswith(OWN_GPU_PREFIX) or same_person(email, worker_owner)


def weight(email: str, requested_model: str, worker_owner: Optional[str], multiplier: float) -> float:
    if is_local(email, requested_model, worker_owner):
        return LOCAL_WEIGHT
    if requested_model == AUTO_MODEL:
        return AUTO_WEIGHT
    return multiplier


def weighted_tokens(input_tokens: int, output_tokens: int, weight_: float) -> float:
    return (input_tokens + output_tokens) * weight_
