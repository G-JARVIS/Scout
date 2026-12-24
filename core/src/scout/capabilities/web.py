"""Opening URLs and building search URLs (T1.22).

`F6-open-and-search.md` §4.3: "`open_url` opens an absolute `http`/`https` URL
in the default browser. Nothing else: no `file:`, no `javascript:`, no custom
scheme." `04-security-privacy.md` §4 says the same thing as a rule that holds
everywhere.

The scheme check is here, in the capability, rather than in the plugin that
calls it. A plugin is where a check can be forgotten; this is the one place a
URL can reach a browser from, so it is the right place to refuse one.
"""

from __future__ import annotations

import webbrowser
from typing import Final
from urllib.parse import quote_plus, urlparse

from scout.log import get_logger

__all__ = ["MAX_URL", "SEARCH_URLS", "UnsafeUrlError", "WindowsBrowser", "search_url"]

log = get_logger(__name__)

ALLOWED_SCHEMES: Final = frozenset({"http", "https"})
MAX_URL: Final = 2000
"""`F6-open-and-search.md` §5: `url` (http/https, ≤2000)."""

SEARCH_URLS: Final[dict[str, str]] = {
    "web": "https://duckduckgo.com/?q={query}",
    "youtube": "https://www.youtube.com/results?search_query={query}",
}
"""Where a search goes.

DuckDuckGo rather than Google: the design spec names no engine, and this one
needs no account, sets no cookie that identifies the user and has a stable URL
shape. Changing it is a one-line change here, which is the point of it being
one table.
"""


class UnsafeUrlError(ValueError):
    """A URL that must not be opened."""


def search_url(kind: str, query: str) -> str:
    """Build a search URL for a query.

    The query is percent-encoded, which is what stops a query containing `&` or
    `#` from becoming extra URL structure.
    """
    template = SEARCH_URLS.get(kind)
    if template is None:
        raise UnsafeUrlError(f"no search URL for {kind!r}")
    if not query.strip():
        raise UnsafeUrlError("a search needs something to search for")
    return template.format(query=quote_plus(query))


def _check(url: str) -> str:
    if len(url) > MAX_URL:
        raise UnsafeUrlError(f"the URL is {len(url)} characters, over the {MAX_URL} limit")
    parsed = urlparse(url)
    if parsed.scheme.lower() not in ALLOWED_SCHEMES:
        # file:, javascript:, ms-settings:, anything a page could suggest.
        raise UnsafeUrlError(f"{parsed.scheme or 'that'} is not a scheme Scout opens")
    if not parsed.netloc:
        raise UnsafeUrlError("a URL needs a host")
    return url


class WindowsBrowser:
    """The `browser` capability: open a URL in the default browser."""

    async def open(self, url: str) -> None:
        checked = _check(url)
        webbrowser.open(checked)
        # The host, never the path: a path can carry a search, an identifier or
        # anything else the user typed (`04-security-privacy.md` §7).
        log.info("web.opened", host=urlparse(checked).netloc)
