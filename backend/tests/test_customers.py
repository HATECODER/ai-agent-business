"""Customer account inputs and the directory's guards (no database needed)."""

from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from backend.app.customers import CustomerDirectory, CustomerInviteInput, customer_invite_url
from backend.app.identity import VerifiedIdentity


def test_an_invite_names_exactly_one_customer_or_lead():
    assert CustomerInviteInput(customer_key=" cust-001 ").customer_key == "CUST-001"
    assert CustomerInviteInput(lead_key="ld-0001", email=" Buyer@Example.COM ").email == "buyer@example.com"
    assert CustomerInviteInput(customer_key="CUST-001", email="  ").email is None
    for bad in ({}, {"customer_key": "CUST-001", "lead_key": "LD-0001"}, {"customer_key": "   "},
                {"customer_key": "CUST 001"}, {"customer_key": "../x"}, {"customer_key": "CUST-001", "email": "nope"},
                {"customer_key": "C" * 41}):
        with pytest.raises(ValidationError):
            CustomerInviteInput(**bad)


def test_invite_links_go_to_the_customer_area():
    assert customer_invite_url("abc", "https://app.example") == "https://app.example/my/join/abc"


def test_malformed_links_never_reach_the_database():
    class NoDatabase:
        def begin(self):
            raise AssertionError("the database must not be called")

    now = datetime.now(timezone.utc)
    who = VerifiedIdentity("https://identity.example", "someone", now, now)
    directory = CustomerDirectory(NoDatabase())  # type: ignore[arg-type]
    for kind, token in (("pay", "short"), ("pay", "x" * 23), ("quote", "bad token with spaces"),
                        ("other", "A" * 22), ("invite", "")):
        assert directory.link(who, "a@b.example", kind, token).outcome == "not_found"  # type: ignore[arg-type]
