"""HTTP routes for the inbox."""

from __future__ import annotations

from collections.abc import Callable

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, Field, field_validator

from backend.app.api_auth import deny_request, require_tenant_authority
from backend.app.authorization import AuthorizationDenied, TenantAuthority
from backend.app.business_date import business_date
from backend.app.inbox import TICKET_KEY, DatabaseInbox, InboxRejected, InboxUnavailable, InboxView, TicketDetail


class ReplyBody(BaseModel):
    message: str = Field(min_length=1, max_length=1000)

    @field_validator("message")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("write a message")
        return value.strip()


def inbox_router(get_inbox: Callable[[Request], DatabaseInbox]) -> APIRouter:
    router = APIRouter()
    ticket_path = Path(pattern=TICKET_KEY)

    def _guard(request: Request, work: Callable):
        """Run one call and map its failures to responses."""
        try:
            return work(get_inbox(request))
        except AuthorizationDenied:
            deny_request(request, "inbox_permission_denied", 403, "Permission denied.")
        except LookupError:
            deny_request(request, "ticket_not_found", 404, "Chat not found.")
        except InboxRejected as error:
            deny_request(request, "inbox_rejected", 409, str(error))
        except (InboxUnavailable, RuntimeError):
            deny_request(request, "inbox_unavailable", 503, "Inbox unavailable.")

    @router.get("/api/v1/inbox", response_model=InboxView)
    def view(request: Request, authority: TenantAuthority = Depends(require_tenant_authority)) -> InboxView:
        return _guard(request, lambda inbox: inbox.view(authority))

    @router.get("/api/v1/inbox/{ticket_key}", response_model=TicketDetail)
    def detail(request: Request, ticket_key: str = ticket_path,
               authority: TenantAuthority = Depends(require_tenant_authority)) -> TicketDetail:
        found = _guard(request, lambda inbox: inbox.detail(authority, ticket_key, business_date()))
        if found is None:
            deny_request(request, "ticket_not_found", 404, "Chat not found.")
        return found

    @router.post("/api/v1/inbox/{ticket_key}/reply", status_code=204)
    def reply(body: ReplyBody, request: Request, ticket_key: str = ticket_path,
              authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        _guard(request, lambda inbox: inbox.reply(authority, ticket_key, body.message))

    @router.post("/api/v1/inbox/{ticket_key}/assign", status_code=204)
    def assign(request: Request, ticket_key: str = ticket_path,
               authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        _guard(request, lambda inbox: inbox.assign_to_me(authority, ticket_key, request.state.correlation_id))

    @router.post("/api/v1/inbox/{ticket_key}/resolve", status_code=204)
    def resolve(request: Request, ticket_key: str = ticket_path,
                authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        _guard(request, lambda inbox: inbox.resolve(authority, ticket_key, request.state.correlation_id))

    return router
