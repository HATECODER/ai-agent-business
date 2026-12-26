"""HTTP routes for today's follow-ups."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date

from fastapi import APIRouter, Depends, Path, Request
from pydantic import BaseModel, Field

from backend.app.actions import ActionUnavailable, Proposal, ProposalRejected
from backend.app.agents.tools import AgentServices
from backend.app.api_auth import deny_request, require_tenant_authority
from backend.app.authorization import AuthorizationDenied, Permission, TenantAuthority, require_permission
from backend.app.business_date import business_date
from backend.app.next_actions import (
    SUBJECT_KEY,
    NextAction,
    NextActionList,
    NextActionsUnavailable,
    follow_up_message,
    follow_up_payload,
)

FOLLOW_UP_AGENT_ID = "follow_up"


class DismissBody(BaseModel):
    reason: str = Field(default="", max_length=200, pattern=r"^[^<>\x00-\x1f\x7f]*$")


class Dismissed(BaseModel):
    dismissed_until: date


def next_actions_router(get_services: Callable[[Request], AgentServices]) -> APIRouter:
    router = APIRouter()
    subject_path = Path(pattern=SUBJECT_KEY)

    def _guard(request: Request, work: Callable):
        """Run one call and map its failures to responses."""
        services = get_services(request)
        if services.next_actions is None:
            deny_request(request, "follow_ups_configuration", 503, "Follow-ups unavailable.")
        try:
            return work(services)
        except AuthorizationDenied:
            deny_request(request, "follow_ups_permission_denied", 403, "Permission denied.")
        except LookupError:
            deny_request(request, "follow_up_not_found", 404, "This follow-up is no longer on today's list.")
        except ProposalRejected as error:
            deny_request(request, "follow_up_rejected", 409, str(error))
        except (NextActionsUnavailable, ActionUnavailable, RuntimeError):
            deny_request(request, "follow_ups_unavailable", 503, "Follow-ups unavailable.")

    def _find(services: AgentServices, authority: TenantAuthority, subject_key: str) -> NextAction:
        require_permission(authority, Permission.LEADS_LOG)
        action = services.next_actions.find(authority, subject_key, business_date())
        if action is None:
            raise LookupError(subject_key)
        return action

    @router.get("/api/v1/next-actions", response_model=NextActionList)
    def list_actions(request: Request,
                     authority: TenantAuthority = Depends(require_tenant_authority)) -> NextActionList:
        return _guard(request, lambda s: s.next_actions.list(authority, business_date()))

    @router.post("/api/v1/next-actions/{subject_key}/dismiss", response_model=Dismissed)
    def dismiss(body: DismissBody, request: Request, subject_key: str = subject_path,
                authority: TenantAuthority = Depends(require_tenant_authority)) -> Dismissed:
        return Dismissed(dismissed_until=_guard(request, lambda s: s.next_actions.dismiss(
            authority, _find(s, authority, subject_key), body.reason.strip(), request.state.correlation_id)))

    @router.post("/api/v1/next-actions/{subject_key}/draft", response_model=Proposal)
    def draft(request: Request, subject_key: str = subject_path,
              authority: TenantAuthority = Depends(require_tenant_authority)) -> Proposal:
        """A plain starting message, filed for approval. No model is called and nothing is sent."""
        def work(services: AgentServices) -> Proposal:
            action = _find(services, authority, subject_key)
            if action.rule == "open_handoff":
                raise ProposalRejected("Answer this visitor in the Inbox.")
            if services.proposals is None:
                raise NextActionsUnavailable("Approvals unavailable.")
            profile = services.profile(authority) if services.profile else None
            message = follow_up_message(action, profile.shop_name if profile else "[shop name]")
            return services.proposals.propose(authority, FOLLOW_UP_AGENT_ID, "save_draft",
                                              follow_up_payload(action.subject_key, action.name, message),
                                              required=Permission.LEADS_LOG)
        return _guard(request, work)

    return router
