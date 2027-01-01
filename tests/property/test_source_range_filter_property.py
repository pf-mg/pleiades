"""The worker listener accepts a source if and only if the range list is empty or a range holds it.
Feature: distributed-inference-workers, Property 14: Source range filter
**Validates: Requirements 9.7**
"""
from __future__ import annotations

import ipaddress

from hypothesis import given, settings, strategies as st

from server.auth.ip_allowlist import source_allowed

# Documentation ranges only (RFC 5737).
_BLOCKS = [int(ipaddress.IPv4Address(a)) for a in ("198.51.100.0", "203.0.113.0", "192.0.2.0")]

_addresses = st.builds(lambda block, host: block + host, st.sampled_from(_BLOCKS), st.integers(0, 255))
_ranges = st.builds(
    lambda block, host, prefix: ipaddress.ip_network((block + host, prefix), strict=False),
    st.sampled_from(_BLOCKS),
    st.integers(0, 255),
    st.integers(24, 32),
)


def _inside(address: int, network: ipaddress.IPv4Network) -> bool:
    mask = (0xFFFFFFFF << (32 - network.prefixlen)) & 0xFFFFFFFF
    return address & mask == int(network.network_address)


@settings(max_examples=300)
@given(_addresses, st.lists(_ranges, min_size=1, max_size=5))
def test_accepted_iff_inside_a_range(address, ranges):
    expected = any(_inside(address, n) for n in ranges)
    assert source_allowed(str(ipaddress.IPv4Address(address)), ranges) is expected


@settings(max_examples=100)
@given(st.one_of(_addresses.map(lambda a: str(ipaddress.IPv4Address(a))), st.none(), st.just("")))
def test_empty_list_accepts_every_source(origin):
    assert source_allowed(origin, []) is True


@settings(max_examples=100)
@given(st.lists(_ranges, min_size=1, max_size=5))
def test_missing_origin_is_refused_when_ranges_are_set(ranges):
    assert source_allowed(None, ranges) is False
