"""CSV import without antivirus: content checks, the import mode, and the apply request."""

import pytest
from fastapi.testclient import TestClient

from backend.app.actions import ProposalRejected, validate_payload
from backend.app.api_auth import AuthServices
from backend.app.authorization import MerchantRole, Permission
from backend.app.import_policy import (
    MAX_LINE_BYTES,
    check_csv_content,
    import_checker_from_environment,
    import_mode_from_environment,
)
from backend.app.inventory_import import ImportRejected, validate_inventory_csv
from backend.app.main import create_app
from backend.tests.test_inventory_import import (
    CSV_HEADER,
    PREVIEW_ID,
    RecordingPreviewer,
    Verifier,
    auth_headers,
    authority,
)

GOOD_ROW = "Kurti,Blue M,BP-KUR-BLU-M,DHK,ঢাকা দোকান,10,3,{},1200.00,\n"
DIGEST = "a" * 64


@pytest.mark.parametrize("content, code", [
    (b"PK\x03\x04rest-of-an-xlsx", "not_csv"),
    (b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1old-xls", "not_csv"),
    (b"%PDF-1.7", "not_csv"),
    (b"MZ\x90\x00program", "not_csv"),
    (b"\x7fELF", "not_csv"),
    (b"\x1f\x8b\x08gzip", "not_csv"),
    (b"\xef\xbb\xbf  <html><body>", "not_csv"),
    (b'{"product_name": "x"}', "not_csv"),
    (CSV_HEADER.encode() + b"a,b\x00,c\n", "invalid_encoding"),
    (CSV_HEADER.encode() + b"a,b\x07,c\n", "invalid_encoding"),
    (CSV_HEADER.encode() + b"x" * (MAX_LINE_BYTES + 1) + b"\n", "line_too_long"),
])
def test_disguised_or_oversized_files_are_rejected_before_parsing(content, code):
    with pytest.raises(ImportRejected) as raised:
        check_csv_content(content)
    assert raised.value.code == code


def test_a_real_utf8_csv_with_bangla_passes_and_still_validates():
    content = ("﻿" + CSV_HEADER + GOOD_ROW).encode("utf-8")
    check_csv_content(content)
    _, parsed = validate_inventory_csv("stock.csv", "text/csv", content)
    assert parsed.rows[0].location_name == "ঢাকা দোকান"
    formula = (CSV_HEADER + GOOD_ROW.replace("Kurti", "=HYPERLINK(1)")).encode()
    check_csv_content(formula)  # text-shaped, so it reaches the validator, which rejects the cell
    _, parsed = validate_inventory_csv("stock.csv", "text/csv", formula)
    assert parsed.rows == [] and "formula" in parsed.errors[0].message


def test_import_mode_defaults_off_and_keeps_the_old_flag(monkeypatch):
    monkeypatch.delenv("BIZPILOT_IMPORT_MODE", raising=False)
    monkeypatch.delenv("BIZPILOT_IMPORT_PREVIEW_ENABLED", raising=False)
    assert import_mode_from_environment() == "off"
    assert import_checker_from_environment() is None
    monkeypatch.setenv("BIZPILOT_IMPORT_PREVIEW_ENABLED", "true")
    assert import_mode_from_environment() == "clamav"
    monkeypatch.setenv("BIZPILOT_IMPORT_MODE", "validated")
    assert import_mode_from_environment() == "validated"
    monkeypatch.setenv("BIZPILOT_IMPORT_MODE", "antivirus")
    with pytest.raises(ValueError):
        import_mode_from_environment()


def test_validated_mode_checks_content_and_clamav_mode_adds_the_scan(monkeypatch):
    monkeypatch.setenv("BIZPILOT_IMPORT_MODE", "validated")
    checker = import_checker_from_environment()
    checker((CSV_HEADER + GOOD_ROW).encode())
    with pytest.raises(ImportRejected):
        checker(b"PK\x03\x04")

    scanned = []
    monkeypatch.setenv("BIZPILOT_IMPORT_MODE", "clamav")
    checker = import_checker_from_environment(lambda: scanned.append)
    with pytest.raises(ImportRejected):
        checker(b"%PDF")
    assert scanned == []  # content checks run first
    checker((CSV_HEADER + GOOD_ROW).encode())
    assert len(scanned) == 1


class Planner:
    def __init__(self, error=None):
        self.error, self.calls = error, []

    def __call__(self, tenant_authority, preview_id):
        self.calls.append(preview_id)
        if self.error:
            raise self.error
        return {"preview_id": str(preview_id), "filename": "stock.csv", "content_sha256": DIGEST,
                "new_rows": 1, "change_rows": 2, "unchanged_rows": 0, "price_differences": 1}


class Proposals:
    def __init__(self):
        self.calls = []

    def propose(self, tenant_authority, agent_id, action_type, payload, required=Permission.COPILOT_USE):
        from datetime import datetime, timezone
        from uuid import uuid4

        from backend.app.actions import Proposal
        self.calls.append((agent_id, action_type, required))
        now = datetime.now(timezone.utc)
        return Proposal(id=uuid4(), agent_id=agent_id, action_type=action_type,
                        payload=validate_payload(action_type, payload), status="pending",
                        created_at=now, expires_at=now)


def client(role=MerchantRole.OWNER, planner=None, proposals=None, previewer=None):
    services = AuthServices(Verifier(), lambda *_: authority(role))
    return TestClient(create_app(services, import_previewer=previewer, import_apply_planner=planner,
                                 proposal_store=proposals))


def test_request_apply_files_an_approval_card_for_members_who_may_import():
    planner, proposals = Planner(), Proposals()
    url = f"/api/v1/inventory/imports/{PREVIEW_ID}/propose-apply"
    assert client(MerchantRole.VIEWER, planner, proposals).post(url, headers=auth_headers()).status_code == 403
    assert planner.calls == []

    response = client(MerchantRole.OPERATIONS, planner, proposals).post(url, headers=auth_headers())
    assert response.status_code == 200
    body = response.json()
    assert body["action_type"] == "apply_inventory_import" and body["status"] == "pending"
    assert proposals.calls == [("inventory", "apply_inventory_import", Permission.INVENTORY_IMPORT)]


def test_request_apply_explains_why_a_preview_cannot_be_applied():
    refused = Planner(ImportRejected("preview_not_ready", "Fix the file and upload it again."))
    response = client(planner=refused, proposals=Proposals()).post(
        f"/api/v1/inventory/imports/{PREVIEW_ID}/propose-apply", headers=auth_headers())
    assert response.status_code == 409
    assert response.json() == {"detail": "Fix the file and upload it again."}


def test_request_apply_is_unavailable_when_import_is_off(monkeypatch):
    monkeypatch.delenv("BIZPILOT_IMPORT_MODE", raising=False)
    monkeypatch.delenv("BIZPILOT_IMPORT_PREVIEW_ENABLED", raising=False)
    response = client(proposals=Proposals()).post(
        f"/api/v1/inventory/imports/{PREVIEW_ID}/propose-apply", headers=auth_headers())
    assert response.status_code == 503


def test_daily_preview_limit_answers_429():
    class Limited(RecordingPreviewer):
        def __call__(self, *args):
            raise ImportRejected("daily_limit", "Try again tomorrow.")

    files = {"file": ("stock.csv", (CSV_HEADER + GOOD_ROW).encode(), "text/csv")}
    response = client(previewer=Limited()).post(
        "/api/v1/inventory/imports/preview", headers=auth_headers(), files=files)
    assert response.status_code == 429


def test_apply_payload_is_bound_to_the_file_digest():
    payload = {"preview_id": str(PREVIEW_ID), "filename": "stock.csv", "content_sha256": DIGEST,
               "new_rows": 1, "change_rows": 0, "unchanged_rows": 0, "price_differences": 0}
    assert validate_payload("apply_inventory_import", payload)["content_sha256"] == DIGEST
    with pytest.raises(ProposalRejected):
        validate_payload("apply_inventory_import", {**payload, "content_sha256": "not-a-digest"})
    with pytest.raises(ProposalRejected):
        validate_payload("apply_inventory_import", {**payload, "new_rows": -1})


def test_markup_in_a_cell_is_a_row_error_not_stored_text():
    content = (CSV_HEADER + GOOD_ROW.replace("Kurti", "<script>alert(1)</script>")).encode()
    check_csv_content(content)
    _, parsed = validate_inventory_csv("stock.csv", "text/csv", content)
    assert parsed.rows == [] and "< or >" in parsed.errors[0].message
