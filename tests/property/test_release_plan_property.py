"""Property 2: Release plan.

*For any* release document and current manifest, ``plan_release`` returns ``Unchanged`` exactly when the release is
valid and its tag equals the current tag, ``Download`` (URL, size, digest of the asset) when it is valid and the tag
differs, and ``Invalid`` for drafts, prereleases, malformed tags, zero or several ``OllamaSetup.exe`` assets, a
missing or malformed digest, a size outside 1 byte..4 GiB or a URL outside the allowlist.

**Validates: Requirements 1.2, 1.3, 1.4, 1.6**
"""

from __future__ import annotations

import copy

from hypothesis import given, settings, strategies as st

from server.workers.runtime_installers import (
    Download,
    Invalid,
    Manifest,
    Unchanged,
    plan_release,
)

MAX_SIZE = 4 * 1024**3

_tags = st.builds("v{}.{}.{}".format, *[st.integers(0, 999)] * 3)
_hex = st.text("0123456789abcdefABCDEF", min_size=64, max_size=64)
_sizes = st.integers(1, MAX_SIZE)


def _asset(tag, size, digest):
    return {
        "name": "OllamaSetup.exe",
        "size": size,
        "digest": f"sha256:{digest}",
        "browser_download_url": f"https://github.com/ollama/ollama/releases/download/{tag}/OllamaSetup.exe",
    }


@st.composite
def _valid_release(draw):
    tag = draw(_tags)
    others = draw(
        st.lists(
            st.fixed_dictionaries({"name": st.sampled_from(["ollama-linux.tgz", "other.zip", "OllamaSetup.exe.sig"])}),
            max_size=3,
        )
    )
    asset = _asset(tag, draw(_sizes), draw(_hex))
    assets = others + [asset]
    assets = draw(st.permutations(assets))
    release = {
        "tag_name": tag,
        "draft": False,
        "prerelease": False,
        "published_at": draw(st.one_of(st.none(), st.just("2025-01-02T03:04:05Z"))),
        "assets": list(assets),
    }
    return release, asset


def _manifest(tag):
    return Manifest(tag=tag, file=f"OllamaSetup-{tag}.exe", size=1, sha256="0" * 64)


@settings(max_examples=200)
@given(data=_valid_release(), current_tag=_tags, same=st.booleans(), has_current=st.booleans())
def test_valid_release_is_unchanged_or_download(data, current_tag, same, has_current):
    release, asset = data
    tag = release["tag_name"]
    current = _manifest(tag if same else current_tag) if has_current else None
    result = plan_release(release, current)
    if current is not None and current.tag == tag:
        assert result == Unchanged(tag)
    else:
        assert isinstance(result, Download)
        assert result.tag == tag
        assert result.url == asset["browser_download_url"]
        assert result.size == asset["size"]
        assert result.sha256 == asset["digest"].split(":", 1)[1].lower()


_BAD_TAGS = st.one_of(
    st.none(),
    st.integers(),
    st.text(max_size=12).filter(lambda t: not (t.startswith("v") and t[1:].count(".") == 2 and all(p.isascii() and p.isdigit() for p in t[1:].split(".")))),
    st.sampled_from(["v1.2", "1.2.3", "v1.2.3-rc1", "v1.2.3.4", "V1.2.3", "v1.2.3\n", "v1..3"]),
)
_BAD_DIGESTS = st.one_of(
    st.none(),
    st.integers(),
    st.just(""),
    st.text(max_size=70).filter(lambda d: not (d.startswith("sha256:") and len(d) == 71 and all(c in "0123456789abcdefABCDEF" for c in d[7:]))),
    _hex.map(lambda h: h),  # missing the "sha256:" prefix
    _hex.map(lambda h: "sha256:" + h[:-1]),
    _hex.map(lambda h: "sha1:" + h),
)
_BAD_SIZES = st.one_of(
    st.none(),
    st.booleans(),
    st.just("100"),
    st.floats(),
    st.integers(max_value=0),
    st.integers(min_value=MAX_SIZE + 1),
)
_BAD_URLS = st.sampled_from(
    [
        None,
        "",
        "http://github.com/ollama/ollama/releases/download/v1.0.0/OllamaSetup.exe",
        "https://evil.example/ollama/ollama/releases/download/v1.0.0/OllamaSetup.exe",
        "https://github.com/other/repo/releases/download/v1.0.0/OllamaSetup.exe",
        "https://github.com/ollama/ollama/releases/latest/OllamaSetup.exe",
        # User info built at runtime so no e-mail-looking literal is in the source.
        "https://" + "user" + "@" + "github.com/ollama/ollama/releases/download/v1.0.0/OllamaSetup.exe",
        "https://github.com:8443/ollama/ollama/releases/download/v1.0.0/OllamaSetup.exe",
        "https://github.com/ollama/ollama/releases/download/../../x/OllamaSetup.exe",
    ]
)


@st.composite
def _invalid_release(draw):
    release, asset = draw(_valid_release())
    release = copy.deepcopy(release)
    asset = next(a for a in release["assets"] if a["name"] == "OllamaSetup.exe")
    kind = draw(
        st.sampled_from(
            ["draft", "prerelease", "draft_missing", "tag", "zero", "several", "digest", "size", "url", "assets", "not_object"]
        )
    )
    if kind == "draft":
        release["draft"] = True
    elif kind == "prerelease":
        release["prerelease"] = True
    elif kind == "draft_missing":
        del release["draft"]
    elif kind == "tag":
        release["tag_name"] = draw(_BAD_TAGS)
    elif kind == "zero":
        release["assets"] = [a for a in release["assets"] if a["name"] != "OllamaSetup.exe"]
    elif kind == "several":
        release["assets"].append(copy.deepcopy(asset))
    elif kind == "digest":
        if draw(st.booleans()):
            del asset["digest"]
        else:
            asset["digest"] = draw(_BAD_DIGESTS)
    elif kind == "size":
        asset["size"] = draw(_BAD_SIZES)
    elif kind == "url":
        asset["browser_download_url"] = draw(_BAD_URLS)
    elif kind == "assets":
        release["assets"] = draw(st.sampled_from([None, "x", {}]))
    else:
        release = draw(st.sampled_from([None, [], "release", 3]))
    return release


@settings(max_examples=200)
@given(release=_invalid_release(), current_tag=_tags, has_current=st.booleans())
def test_invalid_release_is_always_invalid(release, current_tag, has_current):
    current = _manifest(current_tag) if has_current else None
    assert isinstance(plan_release(release, current), Invalid)
