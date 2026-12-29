"""HTTP routes for signed-in customers: their shops, what they may see in one, and linking.

The ``/api/v1/my`` routes use ``require_identity`` (a verified login) and never a workspace
authority, so a customer is never treated as a member. Everything there goes through
``CustomerDirectory``, whose definer functions decide what the login may see.

The ``/api/v1/customer-portal`` routes are the shop's side: a member who may manage leads
invites a customer or lead to the portal, sees who has access, and takes it away.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Path, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.app.ai.model import ChatModel
from backend.app.api_auth import (
    SignedIn,
    deny_request,
    require_identity,
    require_tenant_authority,
)
from backend.app.authorization import AuthorizationDenied, TenantAuthority
from backend.app.business_date import business_date
from backend.app.customers import (
    CreatedCustomerInvite,
    CustomerChats,
    CustomerDirectory,
    CustomerInviteInput,
    CustomerRejected,
    CustomerShop,
    CustomerShopView,
    CustomerUnavailable,
    DatabaseCustomerInvites,
    LinkKind,
    PortalAccess,
)
from backend.app.pay_api import SlidingWindowLimiter
from backend.app.pay_links import ClaimResult, PublicInvoice
from backend.app.quotations import PublicQuotation
from backend.app.quotations_api import ACCEPT_MESSAGES, AcceptResult
from backend.app.reply_stream import stream_reply, wants_stream
from backend.app.widget import (
    MAX_MESSAGE_CHARS,
    ChatReply,
    DatabaseWidgetChat,
    MessageList,
    WidgetUnavailable,
    answer_visitor,
    session_hash,
    widget_model,
)
from backend.app.workspaces import (
    EmailLookup,
    EmailNotVerified,
    WorkspaceUnavailable,
    userinfo_email_lookup,
)


@dataclass
class CustomerServices:
    directory: CustomerDirectory
    verified_email: EmailLookup
    invites: DatabaseCustomerInvites | None = None
    chat: DatabaseWidgetChat | None = None
    model: Callable[[], ChatModel | None] = lambda: None


def customer_services_from_env() -> CustomerServices:
    from backend.app.database import create_database_engine
    from backend.app.memberships import create_auth_engine

    auth_engine, model = create_auth_engine(), widget_model()
    return CustomerServices(CustomerDirectory(auth_engine), userinfo_email_lookup(),
                            DatabaseCustomerInvites(create_database_engine()), DatabaseWidgetChat(auth_engine),
                            lambda: model)


class MyShops(BaseModel):
    shops: list[CustomerShop]


class LinkBody(BaseModel):
    kind: LinkKind
    token: str = Field(min_length=1, max_length=64)


class LinkResponse(BaseModel):
    shop_id: UUID
    shop_name: str
    added: bool
    message: str


LINK_MESSAGES = {
    "linked": "Saved to your account.",
    "already": "This is already in your account.",
    "not_found": "This link is not valid any more. Ask the shop for a new one.",
    "used": "This invitation was already used. Ask the shop for a new one.",
    "expired": "This invitation has expired. Ask the shop for a new one.",
    "wrong_email": "This invitation is for a different email address. Sign in with that email.",
    "invalid": "Your sign-in has no usable email address.",
    "denied": "This login cannot be used here. Sign in again.",
}
_LINK_STATUS = {"not_found": 404, "used": 410, "expired": 410, "wrong_email": 403, "invalid": 403, "denied": 403}

# A login may try 20 links an hour (per API instance): links are 128-bit, this only slows abuse.
_LINK_LIMIT = SlidingWindowLimiter(20, 3600)
# Opening documents, and accepting or reporting a payment, per login (per API instance).
_OPEN_LIMIT = SlidingWindowLimiter(60, 60)
_ACT_LIMIT = SlidingWindowLimiter(10, 3600)


# Chat from the customer area: per login (per API instance). The AI caps are in the database.
_CHAT_SENDS, _CHAT_READS, _CHAT_STARTS = SlidingWindowLimiter(10, 60), SlidingWindowLimiter(40, 60), SlidingWindowLimiter(10, 3600)
_CHAT_ENDED = "This chat has ended. Start a new one."


class ChatToken(BaseModel):
    token: str


class ChatSend(BaseModel):
    token: str = Field(min_length=22, max_length=22)
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)


class ChatPoll(BaseModel):
    token: str = Field(min_length=22, max_length=22)
    after: int = Field(default=0, ge=0, le=100_000)


class ClaimBody(BaseModel):
    method: Literal["bkash", "nagad", "cod"]
    trx_id: str = Field(default="", max_length=20)
    sender_last3: str = Field(default="", max_length=3)


def _doc_key():  # a new Path for each route: FastAPI binds one to the parameter it first meets
    return Path(min_length=1, max_length=40, pattern=r"^[A-Za-z0-9][A-Za-z0-9_.-]*$")
_GONE = "This is not available here any more. Ask the shop for a new link."


def customer_router(get_services: Callable[[Request], CustomerServices]) -> APIRouter:
    router = APIRouter()

    def _directory_call(request: Request, work: Callable[[], object]):
        try:
            return work()
        except CustomerUnavailable:
            deny_request(request, "customer_unavailable", 503, "Your account is unavailable right now. Try again.")

    @router.get("/api/v1/my/shops", response_model=MyShops)
    def my_shops(request: Request, signed_in: SignedIn = Depends(require_identity)) -> MyShops:
        directory = get_services(request).directory
        return MyShops(shops=_directory_call(request, lambda: directory.shops(signed_in.identity)))

    @router.get("/api/v1/my/shops/{shop_id}", response_model=CustomerShopView)
    def my_shop(shop_id: UUID, request: Request, signed_in: SignedIn = Depends(require_identity)) -> CustomerShopView:
        directory = get_services(request).directory
        view = _directory_call(request, lambda: directory.view(signed_in.identity, shop_id))
        if view is None:  # the same answer for "no such shop" and "not yours"
            deny_request(request, "customer_shop_not_found", 404, "This shop is not in your account.")
        return view

    def _login(signed_in: SignedIn) -> str:
        return f"{signed_in.identity.issuer}|{signed_in.identity.subject}"

    def _limit(request: Request, limiter: SlidingWindowLimiter, signed_in: SignedIn) -> None:
        if not limiter.allow(_login(signed_in)):
            deny_request(request, "customer_rate_limited", 429, "Too many tries. Try again later.")

    @router.get("/api/v1/my/shops/{shop_id}/quotations/{quote_key}", response_model=PublicQuotation)
    def my_quotation(shop_id: UUID, request: Request, quote_key: str = _doc_key(),
                     signed_in: SignedIn = Depends(require_identity)) -> PublicQuotation:
        _limit(request, _OPEN_LIMIT, signed_in)
        directory = get_services(request).directory
        quote = _directory_call(request, lambda: directory.quotation(signed_in.identity, shop_id, quote_key))
        if quote is None:
            deny_request(request, "customer_document_not_found", 404, _GONE)
        return quote

    @router.post("/api/v1/my/shops/{shop_id}/quotations/{quote_key}/accept", response_model=AcceptResult)
    def my_accept(shop_id: UUID, request: Request, quote_key: str = _doc_key(),
                  signed_in: SignedIn = Depends(require_identity)) -> AcceptResult:
        _limit(request, _ACT_LIMIT, signed_in)
        directory = get_services(request).directory
        status = _directory_call(request, lambda: directory.accept_quotation(signed_in.identity, shop_id, quote_key))
        if status not in ACCEPT_MESSAGES:
            deny_request(request, "customer_document_not_found", 404, _GONE)
        return AcceptResult(status=status, message=ACCEPT_MESSAGES[status])

    @router.get("/api/v1/my/shops/{shop_id}/invoices/{order_key}", response_model=PublicInvoice)
    def my_invoice(shop_id: UUID, request: Request, order_key: str = _doc_key(),
                   signed_in: SignedIn = Depends(require_identity)) -> PublicInvoice:
        _limit(request, _OPEN_LIMIT, signed_in)
        directory = get_services(request).directory
        invoice = _directory_call(request, lambda: directory.invoice(signed_in.identity, shop_id, order_key))
        if invoice is None:
            deny_request(request, "customer_document_not_found", 404, _GONE)
        return invoice

    @router.post("/api/v1/my/shops/{shop_id}/invoices/{order_key}/claim", response_model=ClaimResult)
    def my_claim(shop_id: UUID, body: ClaimBody, request: Request, order_key: str = _doc_key(),
                 signed_in: SignedIn = Depends(require_identity)) -> ClaimResult:
        _limit(request, _ACT_LIMIT, signed_in)
        directory = get_services(request).directory
        return _directory_call(request, lambda: directory.claim(
            signed_in.identity, shop_id, order_key, body.method, body.trx_id, body.sender_last3))

    def _chat(request: Request) -> DatabaseWidgetChat:
        chat = get_services(request).chat
        if chat is None:
            deny_request(request, "customer_chat_configuration", 503, "The chat is unavailable.")
        return chat

    def _own_chat(request: Request, signed_in: SignedIn, shop_id: UUID, token: str) -> str:
        directory = get_services(request).directory
        if not _directory_call(request, lambda: directory.chat_owns(signed_in.identity, shop_id, token)):
            deny_request(request, "customer_chat_ended", 404, _CHAT_ENDED)
        return session_hash(token)

    @router.get("/api/v1/my/shops/{shop_id}/chat", response_model=CustomerChats)
    def my_chats(shop_id: UUID, request: Request, signed_in: SignedIn = Depends(require_identity)) -> CustomerChats:
        directory = get_services(request).directory
        chats = _directory_call(request, lambda: directory.chats(signed_in.identity, shop_id))
        if chats is None:
            deny_request(request, "customer_shop_not_found", 404, "This shop is not in your account.")
        return chats

    @router.post("/api/v1/my/shops/{shop_id}/chat/start", response_model=ChatToken)
    def my_chat_start(shop_id: UUID, request: Request, signed_in: SignedIn = Depends(require_identity)) -> ChatToken:
        _limit(request, _CHAT_STARTS, signed_in)
        directory = get_services(request).directory
        status, token = _directory_call(request, lambda: directory.chat_start(signed_in.identity, shop_id))
        if status == "off":
            deny_request(request, "customer_chat_off", 409, "This shop's chat is switched off. Contact the shop directly.")
        if status != "started":
            deny_request(request, "customer_shop_not_found", 404, "This shop is not in your account.")
        return ChatToken(token=token)

    @router.post("/api/v1/my/shops/{shop_id}/chat/message", response_model=ChatReply)
    def my_chat_send(shop_id: UUID, body: ChatSend, request: Request,
                     signed_in: SignedIn = Depends(require_identity)) -> ChatReply | StreamingResponse:
        message = " ".join(body.message.split())
        if not message:
            deny_request(request, "customer_chat_invalid", 422, "Write a message first.")
        _limit(request, _CHAT_SENDS, signed_in)
        session = _own_chat(request, signed_in, shop_id, body.token)
        services, chat = get_services(request), _chat(request)

        def answer() -> ChatReply:
            return answer_visitor(chat, session, message, business_date(), services.model, signed_in=True)

        if wants_stream(request):
            return stream_reply(answer)
        try:
            return answer()
        except WidgetUnavailable:
            deny_request(request, "customer_chat_unavailable", 503, "The chat is unavailable.")

    @router.post("/api/v1/my/shops/{shop_id}/chat/messages", response_model=MessageList)
    def my_chat_read(shop_id: UUID, body: ChatPoll, request: Request,
                     signed_in: SignedIn = Depends(require_identity)) -> MessageList:
        _limit(request, _CHAT_READS, signed_in)
        session = _own_chat(request, signed_in, shop_id, body.token)
        try:
            messages = _chat(request).messages(session, body.after)
        except WidgetUnavailable:
            deny_request(request, "customer_chat_unavailable", 503, "The chat is unavailable.")
        if messages is None:
            deny_request(request, "customer_chat_ended", 404, _CHAT_ENDED)
        return messages

    @router.post("/api/v1/my/links", response_model=LinkResponse)
    def link(body: LinkBody, request: Request, signed_in: SignedIn = Depends(require_identity)) -> LinkResponse:
        services = get_services(request)
        if not _LINK_LIMIT.allow(_login(signed_in)):
            deny_request(request, "customer_link_limited", 429, "Too many attempts. Try again in an hour.")
        try:
            email = services.verified_email(signed_in.access_token)
        except EmailNotVerified as error:
            deny_request(request, "email_not_verified", 403, str(error))
        except WorkspaceUnavailable:
            deny_request(request, "userinfo_unavailable", 503, "Sign-in service unavailable. Try again.")
        result = _directory_call(request, lambda: services.directory.link(signed_in.identity, email, body.kind, body.token))
        message = LINK_MESSAGES[result.outcome]
        if result.outcome not in ("linked", "already") or result.shop_id is None:
            deny_request(request, f"customer_link_{result.outcome}", _LINK_STATUS.get(result.outcome, 404), message)
        return LinkResponse(shop_id=result.shop_id, shop_name=result.shop_name or "", added=result.outcome == "linked",
                            message=message)

    # --- The shop's side -----------------------------------------------------------------

    def _shop_call(request: Request, work: Callable[[DatabaseCustomerInvites], object]):
        invites = get_services(request).invites
        if invites is None:
            deny_request(request, "customer_portal_configuration", 503, "Customer portal unavailable.")
        try:
            return work(invites)
        except AuthorizationDenied:
            deny_request(request, "customer_portal_denied", 403, "Permission denied.")
        except CustomerRejected as error:
            deny_request(request, "customer_portal_rejected", 409, str(error))
        except CustomerUnavailable:
            deny_request(request, "customer_portal_unavailable", 503, "Customer portal unavailable.")
        except ValueError:
            deny_request(request, "customer_portal_invalid", 422, "Use a customer or lead key, and a valid email.")

    @router.get("/api/v1/customer-portal", response_model=PortalAccess)
    def portal_access(request: Request,
                      customer_key: str | None = Query(default=None, max_length=40),
                      lead_key: str | None = Query(default=None, max_length=40),
                      authority: TenantAuthority = Depends(require_tenant_authority)) -> PortalAccess:
        found = _shop_call(request, lambda invites: invites.access(
            authority, customer_key=customer_key, lead_key=lead_key))
        if found is None:
            deny_request(request, "customer_portal_not_found", 404, "Customer or lead not found.")
        return found

    @router.post("/api/v1/customer-portal/invitations", response_model=CreatedCustomerInvite)
    def portal_invite(body: CustomerInviteInput, request: Request,
                      authority: TenantAuthority = Depends(require_tenant_authority)) -> CreatedCustomerInvite:
        return _shop_call(request, lambda invites: invites.invite(authority, body, request.state.correlation_id))

    @router.post("/api/v1/customer-portal/invitations/{invitation_id}/revoke", status_code=204)
    def portal_revoke_invite(invitation_id: UUID, request: Request,
                             authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        _shop_call(request, lambda invites: invites.revoke_invitation(
            authority, invitation_id, request.state.correlation_id))

    @router.post("/api/v1/customer-portal/links/{link_id}/revoke", status_code=204)
    def portal_revoke_link(link_id: UUID, request: Request,
                           authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        _shop_call(request, lambda invites: invites.revoke_link(authority, link_id, request.state.correlation_id))

    return router
