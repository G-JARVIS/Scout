"""Which addresses and which fields Scout's browser stays away from (F20 section 6)."""

from __future__ import annotations

import pytest

from scout.capabilities.browse.rules import Control, address_refusal, field_refusal, is_local


@pytest.mark.parametrize(
    "url",
    [
        "https://portal.college.edu/attendance",
        "http://library.example.org/search?q=book",
        "https://www.india.gov.in/about",
        "https://foodbank-volunteers.example.org/",
        "https://en.wikipedia.org/wiki/Bank",
    ],
)
def test_an_ordinary_site_is_allowed(url: str) -> None:
    assert address_refusal(url) is None


@pytest.mark.parametrize(
    "url",
    [
        "file:///C:/Users/a/secret.txt",
        "javascript:alert(1)",
        "http://localhost:8765/",
        "http://127.0.0.1/",
        "http://2130706433/",
        "http://0x7f.0.0.1/",
        "http://[::1]/",
        "http://192.168.1.1/",
        "http://10.0.0.5/",
        "http://169.254.0.1/",
        "http://router/",
        "http://printer.local/",
        "https://user:pw@portal.college.edu/",
        "https://portal.college.edu\\@www.paypal.com/",
    ],
)
def test_this_laptop_and_the_local_network_are_refused(url: str) -> None:
    assert address_refusal(url) is not None


@pytest.mark.parametrize(
    "url",
    [
        "https://www.onlinesbi.sbi/",
        "https://netbanking.hdfcbank.com/",
        "https://www.icicibank.com/login",
        "https://www.paypal.com/signin",
        "https://checkout.razorpay.com/v1",
        "https://secure.billdesk.com/x",
        "https://pay.college.edu/fees",
        "https://secure.login.gov/",
        "https://eportal.incometax.gov.in/iec/foservices/",
        "https://myaadhaar.uidai.gov.in/",
        "https://services.example.gov.in/citizen/login",
        "https://WWW.PayPal.COM./",
    ],
)
def test_banks_payments_and_government_sign_in_are_refused(url: str) -> None:
    refused = address_refusal(url)
    assert refused is not None
    assert "bank" in refused


def test_a_name_that_points_home_is_local() -> None:
    assert is_local(["93.184.216.34", "192.168.0.1"])
    assert is_local(["::1"])
    assert not is_local(["93.184.216.34"])


def field(**given: object) -> Control:
    return Control(index=0, kind="field", label="Search", **given)  # type: ignore[arg-type]  # a test's own fields


@pytest.mark.parametrize(
    "control",
    [
        field(type="password"),
        field(autocomplete="current-password"),
        field(autocomplete="one-time-code"),
        field(autocomplete="cc-number"),
        field(autocomplete="section-a cc-csc"),
        field(autocomplete="username"),
        field(name="cvv"),
        field(name="card_number"),
        field(name="userOTP"),
        field(placeholder="Enter the one-time code"),
        field(name="txtPassword", type="text"),
        field(name="user_id"),
        field(name="atm-pin"),
        field(in_secret_form=True),
    ],
)
def test_a_secret_field_is_refused_whatever_it_is_called(control: Control) -> None:
    assert field_refusal(control) is not None


@pytest.mark.parametrize(
    "control",
    [
        field(),
        field(name="pincode"),
        field(placeholder="PIN code"),
        field(name="feedback", type="textarea"),
        field(name="discard_reason"),
        field(name="shipping_note"),
    ],
)
def test_an_ordinary_field_is_not(control: Control) -> None:
    assert field_refusal(control) is None
