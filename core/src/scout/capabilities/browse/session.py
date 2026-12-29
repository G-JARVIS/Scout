"""Scout's own browser window, one confirmed step at a time (F20 section 4).

Every step is looked at twice: before the question is asked, so that there is no
point asking about what would be refused and the question can say where, and
again when it is done, so that what runs is what was agreed to.
"""

from __future__ import annotations

import asyncio
import shutil
import socket
from collections.abc import Awaitable, Callable, Mapping
from pathlib import Path
from typing import Final, Protocol
from urllib.parse import urlsplit

from scout.capabilities.browse.rules import (
    AT_HOME,
    NEVER_FILLED,
    Control,
    address_refusal,
    field_refusal,
    is_local,
    pays,
)
from scout.log import get_logger
from scout.sdk.context import BrowserProblemError, Preview

__all__ = ["MAX_TEXT", "BrowserSession", "Page", "resolve_host"]

log = get_logger(__name__)

MAX_TEXT: Final = 20_000
RESOLVE_SECONDS: Final = 5.0

CHANGED: Final = "The page changed since you said yes, so I did nothing."
NO_PAGE: Final = "Open a page first."
CLOSED: Final = "Scout's browser window was closed, so I stopped."
SIGN_IN: Final = (
    "This page asks you to sign in. Sign in yourself in Scout's window, then ask me again."
)
NO_PAYING: Final = "Scout never pays for anything."


class Page(Protocol):
    """The window, as much of it as the rules need."""

    @property
    def url(self) -> str: ...
    @property
    def closed(self) -> bool: ...
    async def goto(self, url: str) -> None: ...
    async def text(self) -> str: ...
    async def controls(self) -> list[Control]: ...
    async def click(self, index: int) -> None: ...
    async def fill(self, index: int, text: str) -> None: ...
    async def close(self) -> None: ...


async def resolve_host(host: str) -> list[str]:
    """Every address a name stands for. Nothing if it stands for none."""
    try:
        found = await asyncio.wait_for(
            asyncio.get_running_loop().getaddrinfo(host, None, type=socket.SOCK_STREAM),
            RESOLVE_SECONDS,
        )
    except (OSError, TimeoutError):
        return []
    return [str(entry[4][0]) for entry in found]


class BrowserSession:
    """The `browser.automate` capability.

    Args:
        launch: Opens the window with the profile in this folder.
        profile: Where the window keeps its cookies, apart from the user's own.
        resolve: Looks a name up.
    """

    def __init__(
        self,
        launch: Callable[[Path], Awaitable[Page]],
        profile: Path,
        *,
        resolve: Callable[[str], Awaitable[list[str]]] = resolve_host,
    ) -> None:
        self._launch = launch
        self._profile = profile
        self._resolve = resolve
        self._page: Page | None = None
        #: What the last question was about: the step, where, and the form's values.
        self._asked: tuple[str, str, str, tuple[tuple[str, str], ...]] | None = None

    async def preview(self, tool: str, arguments: Mapping[str, object]) -> Preview:
        """What the question about this step should say, or why not to ask it."""
        self._asked = None
        fields: tuple[tuple[str, str], ...] = ()
        try:
            if tool == "open_page":
                url = str(arguments.get("url", ""))
                await self._allowed(url)
                site, about = "", url
            else:
                page = self._current()
                label = str(arguments.get("label", ""))
                _control, fields = await self._look(page, tool, label)
                site, about = _site(page.url), page.url
        except BrowserProblemError as error:
            return Preview(objection=str(error), code=error.code)
        self._asked = (tool, str(arguments.get("label", "")), about, fields)
        return Preview(site=site, fields=fields)

    async def act(self, tool: str, arguments: Mapping[str, object]) -> str:
        """Do the step that was asked about. Returns what there is to say or read."""
        asked, self._asked = self._asked, None
        label = str(arguments.get("label", ""))
        if asked is None or asked[:2] != (tool, label):
            raise BrowserProblemError(CHANGED)
        if tool == "open_page":
            return await self._open(str(arguments.get("url", "")), asked[2])

        page = self._current()
        if page.url != asked[2]:
            raise BrowserProblemError(CHANGED)
        control, fields = await self._look(page, tool, label)
        if fields != asked[3]:
            raise BrowserProblemError(CHANGED)
        if tool == "read_page":
            return (await page.text())[:MAX_TEXT]
        assert control is not None  # noqa: S101 - every other step names one
        if tool == "fill":
            await page.fill(control.index, str(arguments.get("text", "")))
        else:
            await page.click(control.index)
            # Where it led is looked at at once; nothing more is done at a refused one.
            await self._allowed(page.url)
        log.info("browse.step", tool=tool)
        return _site(page.url)

    async def close(self) -> None:
        page, self._page = self._page, None
        self._asked = None
        if page is not None and not page.closed:
            await page.close()

    async def forget(self) -> bool:
        """Sign out everywhere: the window closes and its profile goes (F20 AC10)."""
        await self.close()
        for _attempt in range(5):
            try:
                await asyncio.to_thread(shutil.rmtree, self._profile)
            except FileNotFoundError:
                return True
            except OSError:
                # Edge lets go of its files a moment after its window has gone.
                await asyncio.sleep(0.5)
        log.warning("browse.profile_left")
        return not self._profile.exists()

    async def _open(self, url: str, agreed: str) -> str:
        if url != agreed:
            raise BrowserProblemError(CHANGED)
        await self._allowed(url)
        if self._page is not None and self._page.closed:
            # Its profile is held until the driver behind the closed window stops.
            await self._page.close()
            self._page = None
        if self._page is None:
            self._page = await self._launch(self._profile)
        try:
            await self._page.goto(url)
        except asyncio.CancelledError:
            # Esc: the page stops loading, and the window stays (F20 §5).
            await self._page.goto("about:blank")
            raise
        await self._allowed(self._page.url)
        log.info("browse.step", tool="open_page")
        return _site(self._page.url)

    async def _allowed(self, url: str) -> None:
        refused = address_refusal(url)
        if refused is None and is_local(await self._resolve(urlsplit(url).hostname or "")):
            refused = AT_HOME
        if refused is not None:
            raise BrowserProblemError(refused, code="refused")

    def _current(self) -> Page:
        if self._page is None:
            raise BrowserProblemError(NO_PAGE)
        if self._page.closed:
            raise BrowserProblemError(CLOSED, code="window_closed")
        return self._page

    async def _look(
        self, page: Page, tool: str, label: str
    ) -> tuple[Control | None, tuple[tuple[str, str], ...]]:
        """The control a step names, and the values of the form it would send."""
        await self._allowed(page.url)
        controls = await page.controls()
        if tool == "read_page":
            if any(each.type == "password" for each in controls):
                raise BrowserProblemError(SIGN_IN, code="sign_in")
            return None, ()
        kinds = ("field",) if tool == "fill" else ("button", "link")
        control = _one(controls, label, kinds)
        if tool == "fill":
            if (refused := field_refusal(control)) is not None:
                raise BrowserProblemError(refused, code="refused")
            return control, ()
        if control.in_secret_form:
            raise BrowserProblemError(NEVER_FILLED, code="refused")
        if pays(control.label):
            raise BrowserProblemError(NO_PAYING, code="refused")
        if tool == "click":
            if control.submits:
                raise BrowserProblemError(f"{control.label} sends the form. Use submit_form.")
            return control, ()
        if not control.submits:
            raise BrowserProblemError(f"{control.label} does not send a form.")
        fields = tuple(
            (each.label, each.value)
            for each in controls
            if (each.kind == "field" or each.type in ("checkbox", "radio"))
            and each.form == control.form
            and control.form is not None
        )
        return control, fields


def _plain(label: str) -> str:
    return " ".join(label.split()).rstrip(" :*").casefold()


def _one(controls: list[Control], label: str, kinds: tuple[str, ...]) -> Control:
    """The one control of these kinds with this label (F20 section 4.5)."""
    found = [
        each for each in controls if each.kind in kinds and _plain(each.label) == _plain(label)
    ]
    if not found:
        raise BrowserProblemError(f"There is nothing on this page called {label}.")
    if len(found) > 1:
        which = ", ".join(f"a {each.kind}" for each in found)
        raise BrowserProblemError(
            f"There are {len(found)} things called {label}: {which}. Scout will not guess."
        )
    return found[0]


def _site(url: str) -> str:
    return urlsplit(url).hostname or ""
