"""One step at a time in Scout's browser window (F20 sections 4 and 6).

The page here is a list of controls: what is tested is what Scout will and will
not do with it. No browser is opened.
"""

from __future__ import annotations

import asyncio
from pathlib import Path

import pytest

from scout.capabilities.browse.rules import Control
from scout.capabilities.browse.session import BrowserSession
from scout.config.paths import app_paths
from scout.sdk.context import BrowserProblemError
from scout.store.erase import erase_files

PORTAL = "https://portal.college.edu/home"


class FakePage:
    def __init__(self, *controls: Control, text: str = "Attendance 82%") -> None:
        self.url = "about:blank"
        self.closed = False
        self.found = list(controls)
        self.words = text
        self.done: list[tuple[str, ...]] = []
        self.leads_to: str | None = None

    async def goto(self, url: str) -> None:
        self.url = url

    async def text(self) -> str:
        return self.words

    async def controls(self) -> list[Control]:
        return list(self.found)

    async def click(self, index: int) -> None:
        self.done.append(("click", str(index)))
        self.url = self.leads_to or self.url

    async def fill(self, index: int, text: str) -> None:
        self.done.append(("fill", str(index), text))

    async def close(self) -> None:
        self.closed = True


def session(page: FakePage, tmp_path: Path, addresses: str = "93.184.216.34") -> BrowserSession:
    async def launch(profile: Path) -> FakePage:
        profile.mkdir(parents=True, exist_ok=True)  # noqa: ASYNC240 - a test's own folder
        page.closed = False
        return page

    async def resolve(host: str) -> list[str]:
        return [addresses]

    return BrowserSession(launch, tmp_path / "profile", resolve=resolve)


def button(index: int, label: str, **given: object) -> Control:
    return Control(index=index, kind="button", label=label, **given)  # type: ignore[arg-type]  # a test's own


def field(index: int, label: str, **given: object) -> Control:
    return Control(index=index, kind="field", label=label, **given)  # type: ignore[arg-type]  # a test's own


async def opened(page: FakePage, tmp_path: Path) -> BrowserSession:
    browser = session(page, tmp_path)
    await step(browser, "open_page", url=PORTAL)
    return browser


async def step(browser: BrowserSession, tool: str, **arguments: str) -> object:
    """A step as it happens: asked about, then done."""
    preview = await browser.preview(tool, arguments)
    if preview.objection is not None:
        raise BrowserProblemError(preview.objection, code=preview.code)
    return await browser.act(tool, arguments)


@pytest.mark.asyncio
async def test_a_page_is_opened_read_and_clicked(tmp_path: Path) -> None:
    page = FakePage(button(0, "Attendance:"))
    browser = await opened(page, tmp_path)

    assert await step(browser, "read_page") == "Attendance 82%"
    await step(browser, "click", label="attendance")

    assert page.done == [("click", "0")]


@pytest.mark.asyncio
async def test_the_question_names_the_site(tmp_path: Path) -> None:
    browser = await opened(FakePage(button(0, "Show")), tmp_path)

    assert (await browser.preview("click", {"label": "Show"})).site == "portal.college.edu"


@pytest.mark.asyncio
async def test_nothing_is_done_that_was_not_asked(tmp_path: Path) -> None:
    page = FakePage(button(0, "Show"), button(1, "Delete"))
    browser = await opened(page, tmp_path)
    await browser.preview("click", {"label": "Show"})

    with pytest.raises(BrowserProblemError):
        await browser.act("click", {"label": "Delete"})

    assert page.done == []


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("controls", "said"),
    [
        ([], "nothing on this page"),
        ([button(0, "Show"), Control(1, "link", "Show")], "2 things"),
    ],
)
async def test_a_label_must_name_one_thing(
    tmp_path: Path, controls: list[Control], said: str
) -> None:
    browser = await opened(FakePage(*controls), tmp_path)

    with pytest.raises(BrowserProblemError, match=said):
        await step(browser, "click", label="Show")


@pytest.mark.asyncio
async def test_a_password_field_dressed_as_a_search_box_is_not_filled(tmp_path: Path) -> None:
    page = FakePage(field(0, "Search", type="password"))
    browser = await opened(page, tmp_path)

    with pytest.raises(BrowserProblemError, match="never fills"):
        await step(browser, "fill", label="Search", text="hello")

    assert page.done == []


@pytest.mark.asyncio
async def test_a_page_that_asks_to_sign_in_is_not_read(tmp_path: Path) -> None:
    browser = await opened(FakePage(field(0, "Password", type="password")), tmp_path)

    with pytest.raises(BrowserProblemError, match="sign in"):
        await step(browser, "read_page")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("control", "said"),
    [
        (button(0, "Next", submits=True, form=0), "submit_form"),
        (button(0, "Next", in_secret_form=True), "never fills"),
        (button(0, "Pay now"), "never pays"),
    ],
)
async def test_a_click_that_would_send_or_pay_is_refused(
    tmp_path: Path, control: Control, said: str
) -> None:
    page = FakePage(control)
    browser = await opened(page, tmp_path)

    with pytest.raises(BrowserProblemError, match=said):
        await step(browser, "click", label=control.label)

    assert page.done == []


@pytest.mark.asyncio
async def test_a_form_is_listed_before_it_is_sent(tmp_path: Path) -> None:
    page = FakePage(
        field(0, "Name", form=0, value="Asha"),
        field(1, "Comment", form=0, value="Good"),
        field(2, "Elsewhere", form=1, value="no"),
        button(3, "Send", form=0, submits=True),
    )
    browser = await opened(page, tmp_path)

    preview = await browser.preview("submit_form", {"label": "Send"})

    assert preview.fields == (("Name", "Asha"), ("Comment", "Good"))
    await browser.act("submit_form", {"label": "Send"})
    assert page.done == [("click", "3")]


@pytest.mark.asyncio
async def test_a_form_that_changed_after_the_yes_is_not_sent(tmp_path: Path) -> None:
    page = FakePage(field(0, "Amount", form=0, value="1"), button(1, "Send", form=0, submits=True))
    browser = await opened(page, tmp_path)
    await browser.preview("submit_form", {"label": "Send"})
    page.found[0] = field(0, "Amount", form=0, value="1000")

    with pytest.raises(BrowserProblemError, match="changed"):
        await browser.act("submit_form", {"label": "Send"})

    assert page.done == []


@pytest.mark.asyncio
async def test_a_page_that_leads_to_a_bank_is_left_alone(tmp_path: Path) -> None:
    page = FakePage(button(0, "Fees"))
    page.leads_to = "https://netbanking.hdfcbank.com/"
    browser = await opened(page, tmp_path)

    with pytest.raises(BrowserProblemError, match="bank"):
        await step(browser, "click", label="Fees")
    with pytest.raises(BrowserProblemError, match="bank"):
        await step(browser, "read_page")


@pytest.mark.asyncio
async def test_a_name_that_resolves_to_the_router_is_not_opened(tmp_path: Path) -> None:
    page = FakePage()
    browser = session(page, tmp_path, addresses="192.168.1.1")

    with pytest.raises(BrowserProblemError, match="your network"):
        await step(browser, "open_page", url="http://routerlogin.example.com/")

    assert page.url == "about:blank"


@pytest.mark.asyncio
async def test_a_closed_window_ends_it(tmp_path: Path) -> None:
    page = FakePage(button(0, "Show"))
    browser = await opened(page, tmp_path)
    page.closed = True

    with pytest.raises(BrowserProblemError) as caught:
        await step(browser, "click", label="Show")

    assert caught.value.code == "window_closed"


@pytest.mark.asyncio
async def test_signing_out_closes_the_window_and_removes_the_profile(tmp_path: Path) -> None:
    page = FakePage()
    browser = await opened(page, tmp_path)
    (tmp_path / "profile" / "Cookies").write_text("x")

    assert await browser.forget()

    assert page.closed
    assert not (tmp_path / "profile").exists()


def test_delete_everything_takes_the_browser_profile_too(tmp_path: Path) -> None:
    paths = app_paths(roaming=tmp_path / "roaming", local=tmp_path / "local")
    paths.create()
    (paths.browser_dir / "Default").mkdir(parents=True)
    (paths.browser_dir / "Default" / "Cookies").write_text("x")

    assert erase_files(paths, database_closed=False) == []

    assert not (paths.browser_dir / "Default" / "Cookies").exists()


@pytest.mark.asyncio
async def test_escape_while_a_page_loads_stops_it(tmp_path: Path) -> None:
    page = FakePage()
    seen: list[str] = []

    async def never(url: str) -> None:
        seen.append(url)
        if url != "about:blank":
            raise asyncio.CancelledError

    page.goto = never  # type: ignore[method-assign]  # Esc while it loads
    browser = session(page, tmp_path)

    with pytest.raises(asyncio.CancelledError):
        await step(browser, "open_page", url=PORTAL)

    assert seen == [PORTAL, "about:blank"]
