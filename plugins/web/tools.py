"""The `web` plugin: open a URL, search the web or YouTube (T1.22).

`F6-open-and-search.md` §4.3 and §4.4. The scheme check lives in the core's
`web` capability, not here: a plugin is where a check gets forgotten, and that
capability is the only path from a URL to a browser.

`F2-speech-to-text.md` §11 expects "play music on youtube" to reach
`youtube_search` rather than anything that plays audio directly. Searching and
showing the results is what v0.1 does — F6 §4.4 says these build a search URL
and open it — so the reply says "Searching", not "Playing". A tool that claims
to have played something that is merely on screen is a tool that lies in the
action log.
"""

from __future__ import annotations

from scout.capabilities.web import UnsafeUrlError, search_url
from scout.sdk import Context, Result


async def open_url(ctx: Context, url: str) -> Result:
    """Open a web address in the default browser."""
    try:
        await ctx.browser.open(url)
    except UnsafeUrlError as error:
        return Result.failed(f"I can only open web addresses: {error}", code="unsafe_url")
    return Result.ok("Opening that page")


async def web_search(ctx: Context, query: str) -> Result:
    """Search the web for something and show the results."""
    return await _search(ctx, "web", query, f"Searching for {query}")


async def youtube_search(ctx: Context, query: str) -> Result:
    """Search YouTube for something and show the results."""
    return await _search(ctx, "youtube", query, f"Searching YouTube for {query}")


async def _search(ctx: Context, kind: str, query: str, message: str) -> Result:
    try:
        url = search_url(kind, query)
        await ctx.browser.open(url)
    except UnsafeUrlError as error:
        return Result.failed(str(error), code="unsafe_url")
    return Result.ok(message, query=query)
