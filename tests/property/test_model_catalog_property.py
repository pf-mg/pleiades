"""The model list equals the reference model.

For generated states (model policy, workers with health, security and announced models, user permissions) the
list of ``GET /v1/models`` is exactly: the Auto model first, then the Available models the user may use that
have at least one healthy, secure worker serving the cluster, then the user's own ``minha-gpu/...`` models.

"""

from __future__ import annotations

import asyncio

from hypothesis import given, settings, strategies as st

from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelState
from server.governance.model_catalog import MemoryWorkerDirectory, ModelCatalog, WorkerOffer

MODELS = ["m1", "m2", "m3", "m4"]
USERS = ["ana-USER", "bob-USER"]
STATES = [None, *ModelState]


async def _audit(event) -> None:  # noqa: ANN001
    return None


offers_st = st.lists(
    st.builds(
        WorkerOffer,
        worker_id=st.sampled_from(["w1", "w2", "w3"]),
        model=st.sampled_from(MODELS),
        runtime=st.just("ollama"),
        healthy=st.booleans(),
        secure=st.booleans(),
        owner_user_id=st.none() | st.sampled_from(USERS),
        sharing=st.sampled_from(["shared", "private"]),
    ),
    max_size=10,
)
states_st = st.fixed_dictionaries({m: st.sampled_from(STATES) for m in MODELS})
denied_st = st.sets(st.tuples(st.sampled_from(USERS), st.sampled_from(MODELS)))


def reference(user_id, states, offers, denied):
    usable = [o for o in offers if o.healthy and o.secure]
    result = ["auto"]
    for m in sorted(MODELS):
        # A private worker serves its owner only, so one without ``owner_user_id`` serves nobody.
        serves = any(o.model == m and o.sharing != "private" for o in usable)
        if serves and states[m] is ModelState.AVAILABLE and (user_id, m) not in denied:
            result.append(m)
    for m in sorted(MODELS):
        own = any(o.model == m and o.owner_user_id == user_id for o in usable)
        if own and states[m] in (ModelState.AVAILABLE, ModelState.LOCAL_ONLY) and (user_id, m) not in denied:
            result.append("minha-gpu/" + m)
    return result


@settings(max_examples=100, deadline=None)
@given(states=states_st, offers=offers_st, denied=denied_st)
def test_model_list_equals_the_reference(states, offers, denied):
    async def scenario():
        service = CatalogService(MemoryCatalogStore(), _audit)
        catalog = ModelCatalog(
            service,
            MemoryWorkerDirectory(offers),
            can_use=lambda user_id, model: (user_id, model) not in denied,
        )
        for model, state in states.items():
            if state is None:
                continue
            await service.announce(model, "ollama", vram_gb=4.0)
            if state is not ModelState.PENDING_APPROVAL:
                await service.set_state(model, state, actor="admin", reason="test")
        for user_id in USERS:
            listed = [item["id"] for item in await catalog.list_for(user_id)]
            assert listed == reference(user_id, states, offers, denied)

    asyncio.run(scenario())
