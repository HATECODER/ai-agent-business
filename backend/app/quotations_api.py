"""HTTP routes for quotations: member screens, the PDF and the customer's public page."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Request, Response
from pydantic import BaseModel, Field

from backend.app.actions import ActionUnavailable, Proposal, ProposalRejected, ProposalStore
from backend.app.api_auth import deny_request, require_tenant_authority
from backend.app.authorization import AuthorizationDenied, Permission, TenantAuthority
from backend.app.business_profile import ProfileStore, ProfileUnavailable
from backend.app.pay_api import SlidingWindowLimiter, TokenBody
from backend.app.pay_links import token_hash, whatsapp_url
from backend.app.quotation_pdf import quotation_pdf
from backend.app.quotations import (
    QUOTE_KEY,
    CatalogItem,
    DatabaseQuotationStore,
    PublicQuotation,
    Quotation,
    QuotationRejected,
    QuotationRow,
    QuotationsUnavailable,
    QuoteRequest,
    ShareLink,
    database_public_quotations,
    taka,
    with_discount,
)

ACCEPT_MESSAGES = {
    "accepted": "Thank you! The shop has been told and will contact you. · ধন্যবাদ! দোকান আপনার সাথে যোগাযোগ করবে।",
    "expired": "This quotation has expired. Ask the shop for a new one. · মেয়াদ শেষ, নতুন কোটেশন চেয়ে নিন।",
}


@dataclass
class QuotationServices:
    store: DatabaseQuotationStore
    profiles: ProfileStore
    public_read: Callable[[str], PublicQuotation | None]
    public_accept: Callable[[str], str]


def quotation_services_from_env() -> QuotationServices:
    from backend.app.business_profile import DatabaseProfileStore
    from backend.app.database import create_database_engine
    from backend.app.memberships import create_auth_engine

    engine = create_database_engine()
    return QuotationServices(DatabaseQuotationStore(engine), DatabaseProfileStore(engine),
                             *database_public_quotations(create_auth_engine()))


class QuotationList(BaseModel):
    quotations: list[QuotationRow]


class QuotationCatalog(BaseModel):
    items: list[CatalogItem]


class DiscountBody(BaseModel):
    discount_bdt: int = Field(ge=0, le=100_000_000)


class ShareResponse(ShareLink):
    message: str
    whatsapp_url: str


class AcceptResult(BaseModel):
    status: str
    message: str


def share_message(link: ShareLink) -> str:
    where = f" See it and accept here: {link.url} ." if link.url else ""
    return (f"Assalamu alaikum! Quotation {link.quote_key}: BDT {taka(link.total_minor)}, valid until "
            f"{link.valid_until.isoformat()}.{where} Thank you!")


def quotations_router(get_services: Callable[[Request], QuotationServices],
                      get_proposals: Callable[[Request], ProposalStore]) -> APIRouter:
    router = APIRouter()
    reads, accepts = SlidingWindowLimiter(30, 60), SlidingWindowLimiter(5, 600)
    quote_path = Path(pattern=QUOTE_KEY)

    def _guard(request: Request, work: Callable):
        """Run one call and map its failures to responses."""
        try:
            return work(get_services(request))
        except AuthorizationDenied:
            deny_request(request, "quotations_permission_denied", 403, "Permission denied.")
        except (QuotationRejected, ProposalRejected) as error:
            deny_request(request, "quotation_rejected", 409, str(error))
        except (QuotationsUnavailable, ActionUnavailable, ProfileUnavailable, RuntimeError):
            deny_request(request, "quotations_unavailable", 503, "Quotations unavailable.")

    def _found(request: Request, quote: Quotation | None) -> Quotation:
        if quote is None:
            deny_request(request, "quotation_not_found", 404, "Quotation not found.")
        return quote

    @router.get("/api/v1/quotations", response_model=QuotationList)
    def list_quotations(request: Request,
                        authority: TenantAuthority = Depends(require_tenant_authority)) -> QuotationList:
        return QuotationList(quotations=_guard(request, lambda s: s.store.list(authority)))

    @router.get("/api/v1/quotations/catalog", response_model=QuotationCatalog)
    def quotation_catalog(request: Request,
                          authority: TenantAuthority = Depends(require_tenant_authority)) -> QuotationCatalog:
        return QuotationCatalog(items=_guard(request, lambda s: s.store.catalog(authority)))

    @router.post("/api/v1/quotations/propose", response_model=Proposal)
    def propose_quotation(body: QuoteRequest, request: Request,
                          authority: TenantAuthority = Depends(require_tenant_authority)) -> Proposal:
        return _guard(request, lambda s: get_proposals(request).propose(
            authority, "quotation", "draft_quotation", s.store.prepare(authority, body),
            required=Permission.LEADS_LOG))

    @router.post("/api/v1/quotations/proposals/{proposal_id}/discount", response_model=Proposal)
    def set_discount(proposal_id: UUID, body: DiscountBody, request: Request,
                     authority: TenantAuthority = Depends(require_tenant_authority)) -> Proposal:
        """Replace a waiting quotation by the same one with the owner's discount, to be approved next."""
        def work(services: QuotationServices) -> Proposal:
            payload = services.store.pending_payload(authority, proposal_id)
            changed = with_discount(payload, body.discount_bdt * 100)
            proposal = get_proposals(request).propose(authority, "quotation", "draft_quotation", changed,
                                                      required=Permission.QUOTES_APPROVE)
            if proposal.id != proposal_id:
                get_proposals(request).reject(authority, proposal_id, request.state.correlation_id)
            return proposal
        return _guard(request, work)

    @router.get("/api/v1/quotations/{quote_key}", response_model=Quotation)
    def get_quotation(request: Request, quote_key: str = quote_path,
                      authority: TenantAuthority = Depends(require_tenant_authority)) -> Quotation:
        return _found(request, _guard(request, lambda s: s.store.get(authority, quote_key)))

    @router.get("/api/v1/quotations/{quote_key}/pdf")
    def download_pdf(request: Request, quote_key: str = quote_path,
                     authority: TenantAuthority = Depends(require_tenant_authority)) -> Response:
        quote = _found(request, _guard(request, lambda s: s.store.get(authority, quote_key)))
        content = _guard(request, lambda s: quotation_pdf(quote, s.profiles.get(authority)))
        return Response(content, media_type="application/pdf", headers={
            "Content-Disposition": f'attachment; filename="{quote.quote_key}.pdf"', "Cache-Control": "no-store"})

    @router.post("/api/v1/quotations/{quote_key}/share", response_model=ShareResponse)
    def share_quotation(request: Request, quote_key: str = quote_path,
                        authority: TenantAuthority = Depends(require_tenant_authority)) -> ShareResponse:
        link = _guard(request, lambda s: s.store.share(authority, quote_key, request.state.correlation_id))
        message = share_message(link)
        return ShareResponse(**link.model_dump(), message=message, whatsapp_url=whatsapp_url(message))

    @router.post("/api/v1/quotations/{quote_key}/cancel", status_code=204)
    def cancel_quotation(request: Request, quote_key: str = quote_path,
                         authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        _guard(request, lambda s: s.store.cancel(authority, quote_key, request.state.correlation_id))

    @router.post("/api/v1/quotations/{quote_key}/convert", response_model=Proposal)
    def propose_conversion(request: Request, quote_key: str = quote_path,
                           authority: TenantAuthority = Depends(require_tenant_authority)) -> Proposal:
        return _guard(request, lambda s: get_proposals(request).propose(
            authority, "quotation", "convert_quotation", s.store.conversion_payload(authority, quote_key),
            required=Permission.QUOTES_APPROVE))

    # Public routes: no login. The token travels in the body so it stays out of access logs.
    @router.post("/api/v1/public/quotation", response_model=PublicQuotation)
    def public_quotation(body: TokenBody, request: Request) -> PublicQuotation:
        if not reads.allow(token_hash(body.token)):
            deny_request(request, "quotation_rate_limited", 429, "Too many requests. Try again in a minute.")
        quote = _guard(request, lambda s: s.public_read(body.token))
        if quote is None:
            deny_request(request, "quotation_link_not_found", 404, "This link is not valid or has expired.")
        return quote

    @router.post("/api/v1/public/quotation/accept", response_model=AcceptResult)
    def accept_quotation(body: TokenBody, request: Request) -> AcceptResult:
        if not accepts.allow(token_hash(body.token)):
            deny_request(request, "quotation_rate_limited", 429, "Too many tries. Try again later.")
        status = _guard(request, lambda s: s.public_accept(body.token))
        if status == "not_found":
            deny_request(request, "quotation_link_not_found", 404, "This link is not valid or has expired.")
        return AcceptResult(status=status, message=ACCEPT_MESSAGES[status])

    return router
