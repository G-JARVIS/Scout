"""Windows' own Edge in a window of Scout's own, driven by Playwright (F20 section 4).

No browser is downloaded, and the profile is Scout's, so the user's cookies and
passwords are not in it. There is no way from here to run a model's script: the
two scripts below are Scout's and take nothing but a number.
"""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import TYPE_CHECKING, Any, Final

from scout.capabilities.browse.rules import Control, controls_from
from scout.log import get_logger
from scout.sdk.context import BrowserProblemError

if TYPE_CHECKING:
    from playwright.async_api import BrowserContext, ElementHandle, JSHandle, Playwright
    from playwright.async_api import Page as PlaywrightPage

__all__ = ["EdgePage", "launch_edge"]

log = get_logger(__name__)

LOAD_MS: Final = 15_000
STEP_MS: Final = 5_000

NO_EDGE: Final = "Scout needs Microsoft Edge for this, and could not start it."
STUCK: Final = "The page did not respond."

#: Everything that can be seen and named.
_FIND: Final = """() => Array.from(document.querySelectorAll(
    'input:not([type=hidden]),textarea,select,button,a[href],[role=button],[role=link]'
)).filter(e => !e.disabled && e.getClientRects().length > 0
    && getComputedStyle(e).visibility !== 'hidden')"""

_DESCRIBE: Final = """(found) => found.map(e => {
    const tag = e.tagName.toLowerCase();
    const type = tag === 'input' || tag === 'button' ? (e.type || '') : '';
    const role = e.getAttribute('role');
    const pressed = tag === 'button' || role === 'button'
        || ['button', 'submit', 'reset', 'image', 'checkbox', 'radio'].includes(type);
    const kind = pressed ? 'button' : (tag === 'a' || role === 'link') ? 'link' : 'field';
    const said = (n) => (n ? (n.innerText || n.textContent || '') : '').trim();
    const by = (e.getAttribute('aria-labelledby') || '').split(/\\s+/)
        .map(id => said(document.getElementById(id))).join(' ').trim();
    const tagged = e.labels && e.labels.length ? said(e.labels[0]) : '';
    const own = kind === 'field' ? '' : said(e) || (tag === 'input' ? e.value || e.alt : '');
    const label = e.getAttribute('aria-label') || by || tagged || own
        || e.getAttribute('title') || e.getAttribute('placeholder') || '';
    let value = '';
    if (type === 'checkbox' || type === 'radio') value = e.checked ? 'ticked' : 'not ticked';
    else if (tag === 'select') value = said(e.selectedOptions[0]);
    else if (kind === 'field') value = e.value || '';
    const form = e.form ? Array.from(document.forms).indexOf(e.form) : null;
    return { kind, type, label: label.slice(0, 200), name: e.getAttribute('name') || e.id || '',
        autocomplete: e.getAttribute('autocomplete') || '',
        placeholder: e.getAttribute('placeholder') || '', value, form };
})"""


class EdgePage:
    """One visible window. New windows and downloads are refused (F20 section 4.9)."""

    def __init__(self, driver: Playwright, context: BrowserContext, page: PlaywrightPage) -> None:
        self._driver = driver
        self._context = context
        self._page = page
        self._found: JSHandle | None = None

    @property
    def url(self) -> str:
        return self._page.url

    @property
    def closed(self) -> bool:
        return self._page.is_closed()

    async def goto(self, url: str) -> None:
        await self._bounded(self._page.goto(url, wait_until="domcontentloaded", timeout=LOAD_MS))

    async def text(self) -> str:
        return str(await self._bounded(self._page.inner_text("body", timeout=STEP_MS)))

    async def controls(self) -> list[Control]:
        self._found = await self._bounded(self._page.evaluate_handle(_FIND))
        return controls_from(await self._bounded(self._found.evaluate(_DESCRIBE)))

    async def click(self, index: int) -> None:
        element = await self._element(index)
        await self._bounded(element.click(timeout=STEP_MS))
        await self._bounded(self._page.wait_for_load_state("domcontentloaded", timeout=LOAD_MS))

    async def fill(self, index: int, text: str) -> None:
        element = await self._element(index)
        if await element.evaluate("e => e.tagName") == "SELECT":
            await self._bounded(element.select_option(label=text, timeout=STEP_MS))
        else:
            await self._bounded(element.fill(text, timeout=STEP_MS))

    async def close(self) -> None:
        for leaving in (self._context.close, self._driver.stop):
            try:
                await asyncio.wait_for(leaving(), STEP_MS / 1000)
            except Exception as error:  # noqa: BLE001 - it may already be gone
                log.debug("browse.close", error=type(error).__name__)

    async def _element(self, index: int) -> ElementHandle:
        if self._found is None:
            raise BrowserProblemError(STUCK)
        handle = await self._found.evaluate_handle("(found, at) => found[at]", index)
        element = handle.as_element()
        if element is None:
            raise BrowserProblemError(STUCK)
        return element

    async def _bounded(self, doing: Any) -> Any:  # noqa: ANN401 - whatever Playwright returns
        from playwright.async_api import Error  # noqa: PLC0415 - heavy, and only for this

        try:
            return await doing
        except Error as error:
            # Its message quotes the page and the address, so only the kind is kept.
            log.warning("browse.failed", error=type(error).__name__)
            raise BrowserProblemError(STUCK) from None


async def launch_edge(profile: Path, *, headless: bool = False) -> EdgePage:
    """Open Scout's window. The window stays until the user or Scout closes it."""
    from playwright.async_api import Error, async_playwright  # noqa: PLC0415 - heavy

    await asyncio.to_thread(profile.mkdir, parents=True, exist_ok=True)
    driver = await async_playwright().start()
    try:
        context = await driver.chromium.launch_persistent_context(
            str(profile),
            channel="msedge",
            headless=headless,
            accept_downloads=False,
            # Camera, location and notifications are refused, not asked about.
            args=["--deny-permission-prompts", "--no-first-run"],
            timeout=LOAD_MS,
        )
    except Error:
        await driver.stop()
        raise BrowserProblemError(NO_EDGE, code="no_edge") from None
    page = context.pages[0] if context.pages else await context.new_page()

    async def refuse(extra: PlaywrightPage) -> None:
        if extra is not page:
            await extra.close()

    context.on("page", refuse)
    return EdgePage(driver, context, page)
