"""Consumption weights.

``weight`` is 0 when the job ran on the worker of the requesting user, 1 for the Auto model and the
model profile multiplier for any other model. The weighted tokens are what the quota windows add up.
"""

from __future__ import annotations

from typing import Optional

AUTO_MODEL = "auto"
OWN_GPU_PREFIX = "minha-gpu/"
LOCAL_WEIGHT = 0.0
AUTO_WEIGHT = 1.0


def same_user(left: Optional[str], right: Optional[str]) -> bool:
    """Two User_Ids are the same user when their canonical UUIDs are equal, ignoring case. Never an e-mail compare."""
    if not left or not right:
        return False
    return left.strip().lower() == right.strip().lower()


def is_local(user_id: Optional[str], requested_model: str, worker_owner_user_id: Optional[str]) -> bool:
    """The job ran on the worker of the requesting user, by name (``minha-gpu/...``) or by routing."""
    return requested_model.startswith(OWN_GPU_PREFIX) or same_user(user_id, worker_owner_user_id)


def weight(
    user_id: Optional[str], requested_model: str, worker_owner_user_id: Optional[str], multiplier: float
) -> float:
    if is_local(user_id, requested_model, worker_owner_user_id):
        return LOCAL_WEIGHT
    if requested_model == AUTO_MODEL:
        return AUTO_WEIGHT
    return multiplier

def weighted_tokens(input_tokens: int, output_tokens: int, weight_: float) -> float:
    return (input_tokens + output_tokens) * weight_
