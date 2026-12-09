"""HTTP routes for the invoice pay page: owner settings, pay links and claims, and the
public (no login) invoice view and payment report."""

from __future__ import annotations

import threading
import time
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from backend.app.actions import ActionUnavailable, Proposal, ProposalRejected, ProposalStore
from backend.app.api_auth import deny_request, require_tenant_authority
from backend.app.authorization import AuthorizationDenied, Permission, TenantAuthority
from backend.app.business_date import business_date
from backend.app.invoices import invoice_number
from backend.app.pay_links import (
    ClaimInput,
    ClaimResult,
    DatabaseClaimStore,
    DatabasePaymentSettingsStore,
    PaymentClaim,
    PaymentSettings,
    PaymentSettingsInput,
    PayRejected,
    PayUnavailable,
    PublicInvoice,
    database_pay_link_creator,
    database_public_pay,
    token_hash,
    whatsapp_url,
)


@dataclass
class PayServices:
    settings: DatabasePaymentSettingsStore
    create_link: Callable
    public_read: Callable[[str], PublicInvoice | None]
    public_claim: Callable[[ClaimInput], ClaimResult]
    claims: DatabaseClaimStore


def pay_services_from_env() -> PayServices:
    from backend.app.database import create_database_engine
    from backend.app.memberships import create_auth_engine

    engine = create_database_engine()
    read, claim = database_public_pay(create_auth_engine())
    return PayServices(DatabasePaymentSettingsStore(engine), database_pay_link_creator(engine),
                       read, claim, DatabaseClaimStore(engine))


class SlidingWindowLimiter:
    """In-process limit per key (a token hash). Each API instance counts on its own."""

    def __init__(self, limit: int, window_seconds: float, clock: Callable[[], float] = time.monotonic):
        self.limit, self.window, self.clock = limit, window_seconds, clock
        self._hits: dict[str, deque[float]] = {}
        self._lock = threading.Lock()

    def allow(self, key: str) -> bool:
        now = self.clock()
        with self._lock:
            if len(self._hits) > 10_000:  # bound memory under a flood of distinct keys
                self._hits.clear()
            hits = self._hits.setdefault(key, deque())
            while hits and now - hits[0] > self.window:
                hits.popleft()
            if len(hits) >= self.limit:
                return False
            hits.append(now)
            return True


class PayLinkResponse(BaseModel):
    order_key: str
    url: str
    expires_at: datetime
    outstanding_bdt: int
    message: str
    whatsapp_url: str


class TokenBody(BaseModel):
    token: str = Field(min_length=1, max_length=64)


class ClaimList(BaseModel):
    claims: list[PaymentClaim]


def pay_router(get_services: Callable[[Request], PayServices],
               get_proposals: Callable[[Request], ProposalStore]) -> APIRouter:
    router = APIRouter()
    reads = SlidingWindowLimiter(30, 60)
    reports = SlidingWindowLimiter(5, 600)

    def _services(request: Request) -> PayServices:
        try:
            return get_services(request)
        except RuntimeError:
            deny_request(request, "pay_configuration", 503, "Payments unavailable.")

    @router.get("/api/v1/payment-settings", response_model=PaymentSettings)
    def get_payment_settings(request: Request,
                             authority: TenantAuthority = Depends(require_tenant_authority)) -> PaymentSettings:
        try:
            return _services(request).settings.get(authority)
        except AuthorizationDenied:
            deny_request(request, "pay_permission_denied", 403, "Permission denied.")
        except PayUnavailable:
            deny_request(request, "pay_unavailable", 503, "Payment settings unavailable.")

    @router.put("/api/v1/payment-settings", response_model=PaymentSettings)
    def save_payment_settings(payload: PaymentSettingsInput, request: Request,
                              authority: TenantAuthority = Depends(require_tenant_authority)) -> PaymentSettings:
        try:
            return _services(request).settings.save(authority, payload, request.state.correlation_id)
        except AuthorizationDenied:
            deny_request(request, "pay_permission_denied", 403, "Only owners and admins can change payment details.")
        except PayUnavailable:
            deny_request(request, "pay_unavailable", 503, "Payment settings unavailable.")

    @router.post("/api/v1/invoices/{order_key}/pay-link", response_model=PayLinkResponse)
    def create_pay_link(order_key: str, request: Request,
                        authority: TenantAuthority = Depends(require_tenant_authority)) -> PayLinkResponse:
        if not order_key or len(order_key) > 120:
            deny_request(request, "invoice_not_found", 404, "Invoice not found.")
        try:
            link = _services(request).create_link(authority, order_key, request.state.correlation_id)
        except AuthorizationDenied:
            deny_request(request, "pay_permission_denied", 403, "Only owners and admins can create pay links.")
        except PayRejected as error:
            deny_request(request, "pay_link_rejected", 409, str(error))
        except PayUnavailable:
            deny_request(request, "pay_unavailable", 503, "Pay links unavailable.")
        message = (f"Assalamu alaikum! Invoice {invoice_number(link.order_key)}: BDT "
                   f"{link.outstanding_bdt:,} is due. You can see the bill and pay by bKash, Nagad "
                   f"or cash on delivery here: {link.url} . Thank you!")
        return PayLinkResponse(**link.model_dump(), message=message, whatsapp_url=whatsapp_url(message))

    @router.get("/api/v1/payment-claims", response_model=ClaimList)
    def list_payment_claims(request: Request,
                            authority: TenantAuthority = Depends(require_tenant_authority)) -> ClaimList:
        try:
            return ClaimList(claims=_services(request).claims.list_pending(authority))
        except AuthorizationDenied:
            deny_request(request, "pay_permission_denied", 403, "Permission denied.")
        except PayUnavailable:
            deny_request(request, "pay_unavailable", 503, "Payment claims unavailable.")

    @router.post("/api/v1/payment-claims/{claim_id}/propose", response_model=Proposal)
    def propose_claim_payment(claim_id: UUID, request: Request,
                              authority: TenantAuthority = Depends(require_tenant_authority)) -> Proposal:
        """Turn a customer's report into a Record payment card. Approval still checks the order."""
        try:
            payload = _services(request).claims.payment_payload(authority, claim_id, business_date())
            return get_proposals(request).propose(authority, "invoice_payment", "record_payment", payload,
                                                  required=Permission.FINANCE_RECORD_PAYMENT)
        except AuthorizationDenied:
            deny_request(request, "pay_permission_denied", 403, "Only owners and admins can record payments.")
        except (PayRejected, ProposalRejected) as error:
            deny_request(request, "claim_rejected", 409, str(error))
        except (PayUnavailable, ActionUnavailable):
            deny_request(request, "pay_unavailable", 503, "Payment claims unavailable.")

    @router.post("/api/v1/payment-claims/{claim_id}/dismiss")
    def dismiss_claim(claim_id: UUID, request: Request,
                      authority: TenantAuthority = Depends(require_tenant_authority)) -> dict[str, str]:
        try:
            _services(request).claims.dismiss(authority, claim_id, request.state.correlation_id)
        except AuthorizationDenied:
            deny_request(request, "pay_permission_denied", 403, "Only owners and admins can dismiss reports.")
        except PayRejected as error:
            deny_request(request, "claim_rejected", 409, str(error))
        except PayUnavailable:
            deny_request(request, "pay_unavailable", 503, "Payment claims unavailable.")
        return {"status": "dismissed"}

    # Public routes: no login. The token travels in the body so it stays out of access logs.
    @router.post("/api/v1/public/pay/invoice", response_model=PublicInvoice)
    def public_invoice(body: TokenBody, request: Request) -> PublicInvoice:
        if not reads.allow(token_hash(body.token)):
            deny_request(request, "pay_rate_limited", 429, "Too many requests. Try again in a minute.")
        try:
            invoice = _services(request).public_read(body.token)
        except PayUnavailable:
            deny_request(request, "pay_unavailable", 503, "This page is unavailable right now.")
        if invoice is None:
            deny_request(request, "pay_link_not_found", 404, "This payment link is not valid or has expired.")
        return invoice

    @router.post("/api/v1/public/pay/claim", response_model=ClaimResult)
    def public_claim(body: ClaimInput, request: Request) -> ClaimResult:
        if not reports.allow(token_hash(body.token)):
            deny_request(request, "pay_rate_limited", 429, "Too many reports. Try again later.")
        try:
            return _services(request).public_claim(body)
        except PayUnavailable:
            deny_request(request, "pay_unavailable", 503, "This page is unavailable right now.")

    return router
