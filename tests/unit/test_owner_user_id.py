"""Worker ownership follows ``owner_user_id``: private sharing, ``minha-gpu/<model>`` routing and the queue key.

The e-mail of a worker or of a request is a label. It never makes a worker "mine", never opens a private worker and
never selects a ``minha-gpu/`` model. A worker without ``owner_user_id`` matches nobody.
"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

pytest.importorskip("litellm", reason="gateway package not installed in this environment")

from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelState  # noqa: E402
from server.governance.model_catalog import MemoryWorkerDirectory, ModelCatalog, WorkerOffer  # noqa: E402
from server.provider.broker import set_active_broker  # noqa: E402
from server.provider.provider import PleiadesProvider  # noqa: E402
from server.scheduler.preemption import WorkerLoad  # noqa: E402
from server.scheduler.queue import claim_eligible  # noqa: E402
from server.workers.hub import catalog_announcer  # noqa: E402
from server.workers.protocol import AnnouncedModel, Hello  # noqa: E402

OWNER = "2a7d3c1e-5b6f-4a80-9c1d-0e2f3a4b5c6d"
OTHER = "9e8d7c6b-5a49-4382-b1a0-f9e8d7c6b5a4"
LABEL = "ana" + chr(64) + "example.test"


def run(coro):
    return asyncio.run(coro)


# -- queue: claim_eligible and preemption --------------------------------------------------


def eligible(job_model="m", requester=OWNER, owner=OWNER, sharing="private"):
    return claim_eligible(
        job_model=job_model,
        job_user_id=requester,
        owner_user_id=owner,
        sharing=sharing,
        fit_status="fits",
        catalog_state="approved",
    )


def test_a_private_worker_takes_only_the_jobs_of_its_owner_user_id():
    assert eligible(requester=OWNER) is True
    assert eligible(requester=OTHER) is False
    # An e-mail never matches an owner_user_id, even the label stored with the worker.
    assert eligible(requester=LABEL) is False


def test_minha_gpu_goes_only_to_the_worker_whose_owner_user_id_is_the_requester():
    assert eligible("minha-gpu/m", requester=OWNER, sharing="shared") is True
    assert eligible("minha-gpu/m", requester=OTHER, sharing="shared") is False
    assert eligible("minha-gpu/m", requester=LABEL, sharing="shared") is False


def test_a_worker_without_owner_user_id_matches_nobody():
    for requester in (OWNER, OTHER, LABEL, ""):
        assert eligible("minha-gpu/m", requester=requester, owner=None, sharing="shared") is False
        assert eligible("minha-gpu/m", requester=requester, owner="", sharing="shared") is False
        # Private without an owner serves nobody (it is not read as shared).
        assert eligible(requester=requester, owner=None, sharing="private") is False
    # A shared worker without an owner still serves the cluster.
    assert eligible(requester=OTHER, owner=None, sharing="shared") is True


def test_preemption_treats_the_owner_user_id_as_the_owner_of_the_worker():
    private = WorkerLoad("w", 1, {"m": 1}, {}, owner=OWNER, private=True)
    assert private.accepts(OWNER, own=False) and not private.accepts(OTHER, own=False)
    assert not private.accepts(LABEL, own=False)
    ownerless = WorkerLoad("w", 1, {"m": 1}, {}, owner=None, private=True)
    assert not ownerless.accepts(OWNER, own=True) and not ownerless.accepts(OWNER, own=False)


# -- catalog: private sharing and the minha-gpu list -----------------------------------------


def make_catalog(offers):
    service = CatalogService(MemoryCatalogStore(), _audit)
    catalog = ModelCatalog(service, MemoryWorkerDirectory(offers))

    async def setup():
        await service.announce("a", "ollama", vram_gb=4.0)
        await service.set_state("a", ModelState.AVAILABLE, actor="admin", reason="test")

    run(setup())
    return catalog


async def _audit(event) -> None:  # noqa: ANN001
    return None


def ids(items):
    return [i["id"] for i in items]


def test_minha_gpu_is_listed_by_owner_user_id_and_not_by_the_label():
    offer = WorkerOffer("w1", "a", "ollama", True, True, OWNER, "private")
    catalog = make_catalog([offer])
    assert ids(run(catalog.list_for(OWNER))) == ["auto", "minha-gpu/a"]
    assert ids(run(catalog.list_for(OWNER.upper()))) == ["auto", "minha-gpu/a"]
    assert ids(run(catalog.list_for(OTHER))) == ["auto"]
    assert ids(run(catalog.list_for(LABEL))) == ["auto"]


def test_a_private_worker_without_owner_user_id_serves_nobody_and_lists_no_own_model():
    catalog = make_catalog([WorkerOffer("w1", "a", "ollama", True, True, None, "private")])
    for who in (OWNER, OTHER, LABEL):
        assert ids(run(catalog.list_for(who))) == ["auto"]


def test_a_shared_personal_worker_serves_the_cluster_and_its_owner_still_sees_minha_gpu():
    catalog = make_catalog([WorkerOffer("w1", "a", "ollama", True, True, OWNER, "shared")])
    assert ids(run(catalog.list_for(OTHER))) == ["auto", "a"]
    assert ids(run(catalog.list_for(OWNER))) == ["auto", "a", "minha-gpu/a"]


# -- hub announcer and provider ----------------------------------------------------------------


def test_the_announcer_gives_the_catalog_the_owner_user_id_of_the_worker():
    async def go():
        service = CatalogService(MemoryCatalogStore(), _audit)
        calls: list[Any] = []

        async def owner_of(worker_id: str):
            calls.append(worker_id)
            return OWNER

        announce = catalog_announcer(service, owner_of)
        hello = Hello("w1", "1", ("ollama",), (AnnouncedModel("new", "ollama", vram_gb=4.0),), {}, "strict", {})
        await announce(hello)
        [request] = await service.list_requests()
        assert (request.model, request.worker_id, request.owner_user_id) == ("new", "w1", OWNER)
        assert calls == ["w1"]

    run(go())


class _Broker:
    def __init__(self) -> None:
        self.requester: Any = None

    def submit(self, requester, model, payload, **kwargs):
        self.requester = requester

        async def gen():
            return
            yield  # pragma: no cover

        return gen()


def test_the_provider_submits_the_user_id_not_the_email():
    broker = _Broker()
    set_active_broker(broker)  # type: ignore[arg-type]
    try:
        metadata = {"user_api_key_user_id": OWNER.upper(), "user_api_key_user_email": LABEL}
        PleiadesProvider()._pieces("m", [], {"metadata": metadata}, {}, False, OWNER)
        assert broker.requester == OWNER
    finally:
        set_active_broker(None)


def test_the_provider_begin_uses_the_user_id_and_never_falls_back_to_the_email():
    broker = _Broker()
    set_active_broker(broker)  # type: ignore[arg-type]
    try:

        async def go(metadata):
            await PleiadesProvider()._begin("m", [], {"metadata": metadata}, {}, False)

        run(go({"user_api_key_user_id": OWNER.upper(), "user_api_key_user_email": LABEL}))
        assert broker.requester == OWNER
        # No user_id: the e-mail is not sent in its place, so the queue matches no worker.
        run(go({"user_api_key_user_email": LABEL}))
        assert broker.requester == "unknown"
    finally:
        set_active_broker(None)

