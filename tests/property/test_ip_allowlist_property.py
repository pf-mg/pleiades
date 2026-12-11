"""Property 5: the IP list is equivalent to a reference model.

**Validates: Requirements 5.15, 5.16, 5.17, 7.4**

The reference model is written from the requirements, with plain integer arithmetic and no
``ipaddress`` matching: an origin is allowed on the admin listener if and only if it falls in
a stored entry, or, while the list is empty, in a bootstrap range. IPv4-mapped IPv6 origins
count as the IPv4 address they stand for. Unparseable or missing origins are refused. The
worker listener applies the same rule to ``PLEIADES_WORKER_ALLOWED_RANGES`` (no ranges means
no restriction). Every change is visible on the next check even with a long cache time.
Addresses are built at run time from integers, so no address literal is stored here.

Counterexample found by this test (fixed in ``parse_addresses``): a bootstrap or worker range
written in IPv4-mapped form (the mapped form of the all-zero host, ``/128``) was kept as an
IPv6 range, so it never matched the IPv4 origin it stands for. Ranges inside the mapped block
are now folded to IPv4 by ``fold_mapped_network``, as the stored entries already were.
"""

from __future__ import annotations

import asyncio
import ipaddress

from hypothesis import given, settings, strategies as st

from server.auth.custom_auth import parse_addresses
from server.auth.ip_allowlist import (
    AdminIpList,
    DuplicateEntry,
    IpRestrictionMiddleware,
    MemoryAllowlistStore,
    normalize_cidr,
)
from server.config import GatewayConfig

CONFIG = GatewayConfig(client_port=8000, worker_port=8001, admin_port=8002)
MAPPED_BASE = 0xFFFF << 32  # ::ffff:0:0 as an integer


# --- reference model ---------------------------------------------------------------------


def _ref_net(version: int, value: int, prefix: int):
    """Reference form of a range: (version, base, prefix), mapped IPv6 ranges folded to IPv4."""
    bits = 32 if version == 4 else 128
    if version == 6 and prefix >= 96 and (value >> 32) == 0xFFFF:
        version, bits, prefix, value = 4, 32, prefix - 96, value & 0xFFFFFFFF
    base = (value >> (bits - prefix)) << (bits - prefix) if prefix else 0
    return (version, base, prefix)


def _ref_addr(version: int, value: int):
    if version == 6 and (value >> 32) == 0xFFFF:
        return (4, value & 0xFFFFFFFF)
    return (version, value)


def _ref_contains(net, addr) -> bool:
    (nv, base, prefix), (av, value) = net, addr
    if nv != av:
        return False
    bits = 32 if nv == 4 else 128
    shift = bits - prefix
    return (value >> shift) == (base >> shift)


def _to_text_net(version: int, value: int, prefix: int, mapped_form: bool) -> str:
    if version == 4:
        if mapped_form:
            return f"{ipaddress.IPv6Address(MAPPED_BASE | value)}/{96 + prefix}"
        return f"{ipaddress.IPv4Address(value)}/{prefix}"
    return f"{ipaddress.IPv6Address(value)}/{prefix}"


# --- strategies --------------------------------------------------------------------------


@st.composite
def range_specs(draw):
    """(text, reference net). Host bits may be set, and a bare host address may be given."""
    version = draw(st.sampled_from([4, 4, 6]))
    bits = 32 if version == 4 else 128
    value = draw(st.integers(0, 2**bits - 1))
    prefix = draw(st.integers(0, bits))
    mapped = version == 4 and draw(st.booleans())
    if draw(st.integers(0, 4)) == 0:  # a bare host address
        host_text = str(ipaddress.IPv4Address(value) if version == 4 else ipaddress.IPv6Address(value))
        if mapped:
            host_text = f"::ffff:{host_text}"
        return host_text, _ref_net(version, value, bits)
    text = _to_text_net(version, value, prefix, mapped)
    return text, _ref_net(6 if mapped else version, (MAPPED_BASE | value) if mapped else value, prefix + (96 if mapped else 0))


def _near(net, draw_int):
    """An address inside or just outside the reference range."""
    version, base, prefix = net
    bits = 32 if version == 4 else 128
    span = 2 ** (bits - prefix)
    candidates = [base, base + span - 1, base + draw_int % span, base - 1, base + span]
    return version, candidates[draw_int % len(candidates)] % (2**bits)


@st.composite
def probes(draw, nets):
    kind = draw(st.sampled_from(["near", "near", "v4", "v6", "mapped", "bad", "missing"]))
    if kind == "missing":
        return None
    if kind == "bad":
        return draw(st.sampled_from(["", "garbage", "300.1.1.1", "1.2.3", "::g"]))
    if kind == "v4":
        return str(ipaddress.IPv4Address(draw(st.integers(0, 2**32 - 1))))
    if kind == "v6":
        return str(ipaddress.IPv6Address(draw(st.integers(0, 2**128 - 1))))
    if kind == "mapped":
        return str(ipaddress.IPv6Address(MAPPED_BASE | draw(st.integers(0, 2**32 - 1))))
    pool = list(nets) or [_ref_net(4, 0, 0)]
    version, value = _near(draw(st.sampled_from(pool)), draw(st.integers(0, 2**40)))
    as_mapped = version == 4 and draw(st.booleans())
    if as_mapped:
        return str(ipaddress.IPv6Address(MAPPED_BASE | value))
    return str(ipaddress.IPv4Address(value) if version == 4 else ipaddress.IPv6Address(value))


def _model_allows(origin, nets) -> bool:
    if origin is None:
        return False
    try:
        address = ipaddress.ip_address(origin)
    except ValueError:
        return False
    ref = _ref_addr(address.version, int(address))
    return any(_ref_contains(net, ref) for net in nets)


@st.composite
def scenarios(draw):
    bootstrap = draw(st.lists(range_specs(), max_size=3))
    ops = draw(
        st.lists(
            st.one_of(
                st.tuples(st.just("add"), range_specs()),
                st.tuples(st.just("remove"), st.integers(0, 6)),
            ),
            max_size=10,
        )
    )
    worker = draw(st.lists(range_specs(), max_size=3))
    return bootstrap, ops, worker


async def _run_middleware(middleware, port: int, origin):
    async def noop(*_args, **_kwargs):
        return None

    middleware.app = recorder = _Recorder()
    scope = {"type": "http", "path": "/anything", "server": ("gateway", port), "client": (origin, 50000) if origin else None}
    await middleware(scope, noop, noop)
    return recorder.reached


@settings(max_examples=200, deadline=None)
@given(data=st.data(), scenario=scenarios())
def test_ip_list_equals_the_reference_model(data, scenario):
    bootstrap, ops, worker = scenario

    async def run():
        store = MemoryAllowlistStore()
        ip_list = AdminIpList(store, parse_addresses(",".join(text for text, _ in bootstrap)), cache_seconds=3600)
        bootstrap_nets = [net for _, net in bootstrap]
        stored: list[tuple[int, tuple]] = []  # (entry id, reference net) in insertion order
        worker_nets = [net for _, net in worker]
        worker_mw = IpRestrictionMiddleware(
            lambda *a: None, CONFIG.port_to_listener, None, parse_addresses(",".join(text for text, _ in worker))
        )

        async def check():
            effective = [net for _, net in stored] or bootstrap_nets
            for _ in range(4):
                origin = data.draw(probes(effective))
                assert await ip_list.allows(origin) == _model_allows(origin, effective), (origin, effective)
            origin = data.draw(probes(effective))
            admin_mw = IpRestrictionMiddleware(_Recorder(), CONFIG.port_to_listener, ip_list, ())
            assert await _run_middleware(admin_mw, 8002, origin) == _model_allows(origin, effective)
            # The client listener is never restricted.
            assert await _run_middleware(admin_mw, 8000, origin)
            # The worker listener follows the worker ranges, and no ranges means no restriction.
            origin = data.draw(probes(worker_nets))
            expected = _model_allows(origin, worker_nets) if worker_nets else True
            assert await _run_middleware(worker_mw, 8001, origin) == expected

        await check()
        for op, arg in ops:
            if op == "add":
                text, net = arg
                duplicate = any(known == net for _, known in stored)
                try:
                    # The route normalizes before storing; do the same here.
                    entry = await ip_list.add(str(normalize_cidr(text)), "entry", "admin")
                except DuplicateEntry:
                    assert duplicate
                else:
                    assert not duplicate
                    stored.append((entry.id, net))
            else:
                known_ids = [i for i, _ in stored]
                target = known_ids[arg % len(known_ids)] if known_ids and arg < 5 else 10_000 + arg
                removed = await ip_list.remove(target)
                assert (removed is not None) == (target in known_ids)
                stored = [(i, n) for i, n in stored if i != target]
            await check()

    asyncio.run(run())


class _Recorder:
    """ASGI app that records that the request went through."""

    def __init__(self) -> None:
        self.reached = False

    async def __call__(self, scope, receive, send):
        self.reached = True
