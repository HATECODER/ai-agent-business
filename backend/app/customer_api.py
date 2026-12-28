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
from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field

from backend.app.api_auth import (
    SignedIn,
    deny_request,
    require_identity,
    require_tenant_authority,
)
from backend.app.authorization import AuthorizationDenied, TenantAuthority
from backend.app.customers import (
    CreatedCustomerInvite,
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


def customer_services_from_env() -> CustomerServices:
    from backend.app.database import create_database_engine
    from backend.app.memberships import create_auth_engine

    return CustomerServices(CustomerDirectory(create_auth_engine()), userinfo_email_lookup(),
                            DatabaseCustomerInvites(create_database_engine()))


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

    @router.post("/api/v1/my/links", response_model=LinkResponse)
    def link(body: LinkBody, request: Request, signed_in: SignedIn = Depends(require_identity)) -> LinkResponse:
        services = get_services(request)
        if not _LINK_LIMIT.allow(f"{signed_in.identity.issuer}|{signed_in.identity.subject}"):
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
