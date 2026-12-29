"""What Scout's browser stays away from (F20 section 6).

Pure rules, decided by the address and by what kind of field it is. Nothing a
model or a page says reaches them. The list of refused sites cannot be complete,
which is why the rule about fields holds on every site.
"""

from __future__ import annotations

import ipaddress
import re
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Any, Final, Literal
from urllib.parse import urlsplit

__all__ = ["Control", "address_refusal", "controls_from", "field_refusal", "is_local", "pays"]

NOT_WEB: Final = "Scout opens only web addresses."
AT_HOME: Final = "Scout does not open addresses on this laptop or your network."
MONEY: Final = "Scout stays away from bank, payment and government sign-in pages."
NEVER_FILLED: Final = "Scout never fills in sign-in, password, code or card fields."

LOCAL_ENDINGS: Final = (
    ".localhost",
    ".local",
    ".lan",
    ".internal",
    ".intranet",
    ".corp",
    ".home",
    ".home.arpa",
)

#: Refused with every name under them.
REFUSED_SITES: Final = frozenset(
    """
    onlinesbi.sbi sbi.co.in onlinesbi.com pnbindia.in kotak.com indusind.com
    bankofbaroda.in canarabank.com unionbankofindia.co.in idfcfirstbank.com
    chase.com wellsfargo.com bankofamerica.com citi.com hsbc.com barclays.co.uk
    paypal.com paypal.me razorpay.com paytm.com phonepe.com billdesk.com payu.in
    ccavenue.com cashfree.com instamojo.com stripe.com wise.com venmo.com
    pay.google.com payments.google.com npci.org.in zerodha.com groww.in upstox.com
    coinbase.com binance.com
    login.gov id.me digilocker.gov.in uidai.gov.in incometax.gov.in gst.gov.in
    nsdl.com epfindia.gov.in passportindia.gov.in
    """.split()  # noqa: SIM905 - sixty names, one per line would bury the rules
)

#: A name part that says what the site is for, on any domain.
REFUSED_PARTS: Final = frozenset({"pay", "payment", "payments", "checkout", "netbanking"})

_GOVERNMENT: Final = re.compile(r"\.(gov|mil|nic)(\.[a-z]{2})?$")
_SIGN_IN: Final = re.compile(r"log-?in|sign-?in|auth|sso", re.IGNORECASE)


def address_refusal(url: str) -> str | None:
    """Why Scout will not act at this address, or None.

    The name alone: whether it resolves to somewhere local is `is_local`, which
    needs the network.
    """
    parsed = _host_and_path(url)
    if parsed is None:
        return NOT_WEB
    host, path = parsed
    try:
        return None if ipaddress.ip_address(host).is_global else AT_HOME
    except ValueError:
        return _name_refusal(host, path)


def _host_and_path(url: str) -> tuple[str, str] | None:
    """A plain web address taken apart, or None for anything else."""
    # A browser reads a backslash as a slash, so the two would disagree about the host.
    if "\\" in url or any(character <= " " for character in url):
        return None
    try:
        parts = urlsplit(url)
        host = (parts.hostname or "").rstrip(".")
        _ = parts.port
    except ValueError:
        return None
    web = parts.scheme.lower() in ("http", "https") and host
    signed_in = parts.username is not None or parts.password is not None
    return (host, parts.path) if web and not signed_in else None


def _name_refusal(host: str, path: str) -> str | None:
    labels = host.split(".")
    # `http://2130706433/` and `0x7f.1` are addresses to a browser.
    numeric = labels[-1].isdigit() or labels[-1].startswith("0x")
    bare = len(labels) == 1
    if bare or numeric or f".{host}".endswith(LOCAL_ENDINGS):
        return AT_HOME
    listed = any(".".join(labels[start:]) in REFUSED_SITES for start in range(len(labels)))
    says = set(labels[:-1]) & REFUSED_PARTS or labels[-1] == "bank"
    banks = any(label.endswith("bank") and label != "foodbank" for label in labels[:-1])
    government = _GOVERNMENT.search(host) and _SIGN_IN.search(f"{host}{path}")
    return MONEY if listed or says or banks or government else None


def is_local(addresses: Iterable[str]) -> bool:
    """Whether any of what a name resolved to is not out on the internet."""
    return any(not ipaddress.ip_address(each.split("%")[0]).is_global for each in addresses)


@dataclass(frozen=True, slots=True)
class Control:
    """Something on a page that can be named: a field, a button or a link."""

    index: int
    kind: Literal["field", "button", "link"]
    label: str
    type: str = ""
    name: str = ""
    autocomplete: str = ""
    placeholder: str = ""
    value: str = ""
    form: int | None = None
    in_secret_form: bool = False
    """Its form also holds a password, a code or a card."""
    submits: bool = False


_SECRET_WORDS: Final = re.compile(
    r"pass.?word|passwd|passcode|\bpwd|otp|one.?time|verification.?code|\bcvv|\bcvc|"
    r"card.?(number|no\b|num)|credit.?card|debit.?card|expiry|\bupi|"
    r"\bpin\b(?!.?code)|user.?(name|id)\b|log.?in|net.?banking",
    re.IGNORECASE,
)
_CAMEL: Final = re.compile(r"(?<=[a-z])(?=[A-Z])")
_PAYS: Final = re.compile(
    r"\bpay\b|\bpay now\b|place order|buy now|confirm (and )?pay|make payment|checkout",
    re.IGNORECASE,
)


def field_refusal(control: Control) -> str | None:
    """Why nothing may be typed here, or None."""
    tokens = control.autocomplete.lower().split()
    if control.type.lower() == "password" or control.in_secret_form:
        return NEVER_FILLED
    if any(
        token.startswith("cc-")
        or token in ("username", "one-time-code", "webauthn")
        or token.endswith("password")
        for token in tokens
    ):
        return NEVER_FILLED
    for said in (control.label, control.name, control.placeholder):
        # `userOTP` and `atm-pin` are several words to a person.
        words = _CAMEL.sub(" ", said).replace("_", " ").replace("-", " ")
        if _SECRET_WORDS.search(words) or _SECRET_WORDS.search(said):
            return NEVER_FILLED
    return None


def pays(label: str) -> bool:
    """Whether pressing this would be paying for something. Scout never does."""
    return _PAYS.search(label) is not None


_SIGNS_IN: Final = re.compile(r"\b(sign|log).?in\b", re.IGNORECASE)


def controls_from(found: Sequence[Mapping[str, Any]]) -> list[Control]:
    """What a page holds, from what was read off it.

    Two things are decided here and not by the page: every button of a form
    sends it, whatever it calls itself, and a form that signs in or holds a
    secret is closed to Scout as a whole. Fields outside any form are one group.
    """
    controls = [
        Control(
            index=index,
            kind=each["kind"],
            label=str(each.get("label", "")),
            type=str(each.get("type", "")),
            name=str(each.get("name", "")),
            autocomplete=str(each.get("autocomplete", "")),
            placeholder=str(each.get("placeholder", "")),
            value=str(each.get("value", "")),
            form=each.get("form"),
        )
        for index, each in enumerate(found)
    ]
    secret = {each.form for each in controls if each.kind == "field" and field_refusal(each)}
    secret |= {
        each.form
        for each in controls
        if each.kind == "button" and each.form is not None and _SIGNS_IN.search(each.label)
    }
    return [
        replace(
            each,
            in_secret_form=each.form in secret,
            submits=each.kind == "button"
            and each.form is not None
            and each.type not in ("reset", "checkbox", "radio"),
        )
        for each in controls
    ]
