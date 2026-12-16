"""The allocation respects the VRAM.

An allocation is accepted if and only if the VRAM its models need, on the runtime of each one, fits the
usable VRAM of the worker (``check_allocation``, per-runtime rule: each Ollama model alone, the vLLM models
together plus the largest Ollama model). The workers fit for a profile are exactly the ones with enough free VRAM.

The reference restatement of ``check_allocation`` is in ``test_fit_property.py``; this file adds the
worker-list property (``fit_workers``) and the order, duplicate and Ollama-swap invariants of the verdict.

"""

from __future__ import annotations

from dataclasses import dataclass

from hypothesis import given, settings, strategies as st

from server.governance.allocation import Gpu, WorkerHardware, fit_workers
from server.governance.catalog import ModelProfile
from server.governance.fit import AllocationItem, check_allocation

RUNTIMES = ["ollama", "vllm"]
gb = st.integers(0, 60).map(float)

gpus = st.builds(
    Gpu,
    name=st.just("gpu"),
    vram_total_gb=st.integers(0, 80).map(float),
    vram_free_gb=st.integers(0, 80).map(float),
)
workers = st.lists(st.lists(gpus, max_size=3), min_size=0, max_size=6).map(
    lambda groups: [WorkerHardware(f"w{i}", tuple(g)) for i, g in enumerate(groups)]
)


def _profile(model: str, **vram: float) -> ModelProfile:
    return ModelProfile(model=model, updated_by="test", vram_gb=vram)


@settings(max_examples=100, deadline=None)
@given(
    ws=workers,
    runtime=st.sampled_from(RUNTIMES),
    figure=st.none() | gb,
    other=st.none() | gb,
)
def test_fit_workers_are_exactly_the_workers_with_enough_free_vram(ws, runtime, figure, other):
    # The profile may have a figure for the other runtime only: then no worker is fit for ``runtime``.
    vram = {}
    if figure is not None:
        vram[runtime] = figure
    if other is not None:
        vram["vllm" if runtime == "ollama" else "ollama"] = other
    result = fit_workers(_profile("m", **vram), runtime, ws)

    if figure is None:
        assert result == []
    else:
        expected = sorted(w.worker_id for w in ws if sum(g.vram_free_gb for g in w.gpus) >= figure)
        assert result == expected


@st.composite
def allocations(draw):
    names = draw(st.lists(st.sampled_from(list("abcdef")), min_size=0, max_size=6, unique=True))
    profiles = {n: _profile(n, ollama=draw(gb), vllm=draw(gb)) for n in names}
    items = [AllocationItem(n, draw(st.sampled_from(RUNTIMES))) for n in names]
    return items, profiles


@settings(max_examples=100, deadline=None)
@given(
    alloc=allocations(),
    total=st.integers(0, 80).map(float),
    reserve=st.integers(0, 4).map(float),
    seed=st.randoms(use_true_random=False),
)
def test_verdict_is_independent_of_order_and_duplicates_and_matches_the_sum(alloc, total, reserve, seed):
    items, profiles = alloc
    hw = WorkerHardware("w", (Gpu("g", total, total),))
    usable = max(0.0, total - reserve)

    vllm = sum(profiles[i.model].vram_gb["vllm"] for i in items if i.runtime == "vllm")
    ollama = [profiles[i.model].vram_gb["ollama"] for i in items if i.runtime == "ollama"]
    need = vllm + max(ollama, default=0.0)

    verdict = check_allocation(items, profiles, hw, reserve_gb=reserve)
    assert verdict.fits == (need <= usable)

    shuffled = list(items) + list(items)  # duplicates
    seed.shuffle(shuffled)
    again = check_allocation(shuffled, profiles, hw, reserve_gb=reserve)
    assert again.fits == verdict.fits
    assert abs(again.required_gb - verdict.required_gb) < 1e-9


@settings(max_examples=100, deadline=None)
@given(alloc=allocations(), total=st.integers(0, 80).map(float))
def test_an_ollama_model_no_larger_than_the_largest_does_not_change_the_verdict(alloc, total):
    items, profiles = alloc
    hw = WorkerHardware("w", (Gpu("g", total, total),))
    ollama = [profiles[i.model].vram_gb["ollama"] for i in items if i.runtime == "ollama"]
    if not ollama:
        return
    profiles = {**profiles, "extra": _profile("extra", ollama=min(ollama))}
    base = check_allocation(items, profiles, hw)
    more = check_allocation([*items, AllocationItem("extra", "ollama")], profiles, hw)
    assert more.fits == base.fits
    assert more.required_gb == base.required_gb
