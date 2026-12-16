"""Approval requires a VRAM figure.
Approving a model succeeds iff at least one runtime has a non-negative numeric `vram_gb`
(directly or for the profile quantization); a refusal names `vram_gb`.
"""
from __future__ import annotations

import asyncio
import math

import pytest
from hypothesis import given, settings, strategies as st

from server.governance.catalog import (
    CatalogService,
    MemoryCatalogStore,
    ModelEntry,
    ModelProfile,
    ModelState,
    VramRequired,
    has_vram_figure,
    validate_vram,
)

_QUANTS = ["fp16", "q4", "q8", "awq"]
_figure = st.one_of(
    st.integers(min_value=-5, max_value=200),
    st.floats(min_value=-50, max_value=200),
    st.sampled_from([math.nan, math.inf, -math.inf]),
)
_scalar = st.one_of(_figure, st.booleans(), st.none(), st.text(max_size=4))
_value = st.one_of(_scalar, st.dictionaries(st.sampled_from(_QUANTS), _scalar, max_size=3))
_vram = st.dictionaries(st.sampled_from(["vllm", "ollama", "llamacpp"]), _value, max_size=3)
_quant = st.one_of(st.none(), st.sampled_from(_QUANTS))


def _is_good(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool) and math.isfinite(v) and v >= 0


def _expected(vram, quant) -> bool:
    for v in vram.values():
        if isinstance(v, dict):
            v = v.get(quant or "")
        if _is_good(v):
            return True
    return False


def _approve(profile: ModelProfile | None):
    async def run():
        store = MemoryCatalogStore()
        await store.insert_model_if_absent(ModelEntry("m", ModelState.PENDING_APPROVAL, "system"))
        if profile is not None:
            await store.insert_profile_if_absent(profile)
        svc = CatalogService(store)
        try:
            entry = await svc.set_state("m", ModelState.AVAILABLE, actor="admin")
        except VramRequired as exc:
            return exc, await store.get_model("m")
        return entry, await store.get_model("m")

    return asyncio.run(run())


@settings(max_examples=100, deadline=None)
@given(vram=_vram, quant=_quant)
def test_approval_succeeds_iff_vram_figure(vram, quant):
    profile = ModelProfile(model="m", updated_by="system", quantization=quant, vram_gb=vram)
    expected = _expected(vram, quant)
    assert has_vram_figure(profile) is expected
    result, stored = _approve(profile)
    if expected:
        validate_vram(profile)
        assert result.state is ModelState.AVAILABLE
        assert stored.state is ModelState.AVAILABLE
    else:
        with pytest.raises(VramRequired):
            validate_vram(profile)
        assert isinstance(result, VramRequired)
        assert "vram_gb" in str(result)
        assert result.code == "vram_required"
        assert stored.state is ModelState.PENDING_APPROVAL


def test_approval_without_profile_is_refused():
    assert has_vram_figure(None) is False
    result, stored = _approve(None)
    assert isinstance(result, VramRequired)
    assert stored.state is ModelState.PENDING_APPROVAL
