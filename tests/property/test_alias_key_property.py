"""Alias key groups e-mails by account-identifying address only.

Feature: quota-identity-hardening, Property 23: Alias key groups e-mails by account-identifying address only
**Validates: Requirements 14.7**
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from server.identity.aliasing import alias_key

_local = st.text(alphabet="abcdefg.", min_size=1, max_size=8).filter(lambda s: s.strip("."))
_tag = st.text(alphabet="xyz.", max_size=4)
_domain = st.sampled_from(["gmail.com", "googlemail.com", "example.com", "corp.org"])


def _reference(local: str, domain: str) -> tuple[str, str]:
    base = local.lower()
    if domain in ("gmail.com", "googlemail.com"):
        base = base.replace(".", "")
    return base, domain


def _case(text: str, flips: list[bool]) -> str:
    return "".join(c.upper() if flips[i % len(flips)] else c for i, c in enumerate(text))


@settings(max_examples=200)
@given(_local, _tag, _domain, st.lists(st.booleans(), min_size=1, max_size=5))
def test_variants_are_grouped(local, tag, domain, flips):
    variant = _case(local, flips) + "+" + tag + "@" + _case(domain, flips)
    assert alias_key(variant) == alias_key(f"{local}@{domain}")


@settings(max_examples=200)
@given(_local, _domain, _local, _domain)
def test_equal_iff_reference_equal(l1, d1, l2, d2):
    same = _reference(l1, d1) == _reference(l2, d2)
    assert (alias_key(f"{l1}@{d1}") == alias_key(f"{l2}@{d2}")) == same




AT = "@"


def test_examples():
    assert alias_key("Jo.Hn+x" + AT + "Gmail.com") == "john" + AT + "gmail.com"
    assert alias_key("jo.hn+x" + AT + "example.com") == "jo.hn" + AT + "example.com"
    assert alias_key("a" + AT + "gmail.com") != alias_key("a" + AT + "googlemail.com")
