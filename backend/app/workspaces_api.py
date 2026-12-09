"""HTTP routes for workspaces (list, create, join) and members (invite, change, remove)."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from uuid import UUID

from fastapi import APIRouter, Depends, Request
from pydantic import BaseModel, Field

from backend.app.api_auth import SignedIn, deny_request, require_identity, require_tenant_authority
from backend.app.authorization import AuthorizationDenied, MerchantRole, TenantAuthority
from backend.app.pay_api import SlidingWindowLimiter
from backend.app.workspaces import (
    ACCEPT_MESSAGES,
    CreatedInvitation,
    DatabaseMemberStore,
    EmailLookup,
    EmailNotVerified,
    InviteAcceptance,
    InviteInput,
    MembersView,
    WorkspaceChoice,
    WorkspaceDirectory,
    WorkspaceName,
    WorkspaceRejected,
    WorkspaceUnavailable,
    userinfo_email_lookup,
)


@dataclass
class WorkspaceServices:
    directory: WorkspaceDirectory
    members: DatabaseMemberStore
    verified_email: EmailLookup


def workspace_services_from_env() -> WorkspaceServices:
    from backend.app.database import create_database_engine
    from backend.app.memberships import create_auth_engine

    return WorkspaceServices(WorkspaceDirectory(create_auth_engine()),
                             DatabaseMemberStore(create_database_engine()), userinfo_email_lookup())


class WorkspaceList(BaseModel):
    workspaces: list[WorkspaceChoice]


class CreatedWorkspace(BaseModel):
    workspace_id: UUID
    workspace_name: str
    created: bool


class AcceptBody(BaseModel):
    token: str = Field(min_length=1, max_length=64)


class AcceptResult(BaseModel):
    workspace_id: UUID
    workspace_name: str
    message: str


class RoleBody(BaseModel):
    role: MerchantRole


class EmployeeLinkBody(BaseModel):
    membership_id: UUID | None = None


# A login may try to create or join a workspace 10 times an hour (per API instance).
_JOIN_LIMIT = SlidingWindowLimiter(10, 3600)


def workspaces_router(get_services: Callable[[Request], WorkspaceServices]) -> APIRouter:
    router = APIRouter()

    def _correlation(request: Request) -> str:
        return getattr(request.state, "correlation_id", "unavailable")

    def _email(request: Request, services: WorkspaceServices, signed_in: SignedIn) -> str:
        if not _JOIN_LIMIT.allow(f"{signed_in.identity.issuer}|{signed_in.identity.subject}"):
            deny_request(request, "workspace_join_limited", 429, "Too many attempts. Try again in an hour.")
        try:
            return services.verified_email(signed_in.access_token)
        except EmailNotVerified as error:
            deny_request(request, "email_not_verified", 403, str(error))
        except WorkspaceUnavailable:
            deny_request(request, "userinfo_unavailable", 503, "Sign-in service unavailable. Try again.")

    @router.get("/api/v1/me/workspaces", response_model=WorkspaceList)
    def my_workspaces(request: Request, signed_in: SignedIn = Depends(require_identity)) -> WorkspaceList:
        try:
            return WorkspaceList(workspaces=get_services(request).directory.list(signed_in.identity))
        except WorkspaceUnavailable:
            deny_request(request, "workspaces_unavailable", 503, "Workspaces unavailable.")

    @router.post("/api/v1/workspaces", response_model=CreatedWorkspace)
    def create_workspace(body: WorkspaceName, request: Request,
                         signed_in: SignedIn = Depends(require_identity)) -> CreatedWorkspace:
        services = get_services(request)
        email = _email(request, services, signed_in)
        try:
            outcome, workspace_id = services.directory.create(signed_in.identity, email, body)
            if outcome in ("created", "exists") and workspace_id is not None:
                names = {w.workspace_id: w.workspace_name for w in services.directory.list(signed_in.identity)}
                if workspace_id not in names:
                    deny_request(request, "workspace_owner_removed", 409,
                                 "You already created a workspace and are no longer its member.")
                return CreatedWorkspace(workspace_id=workspace_id, workspace_name=names[workspace_id],
                                        created=outcome == "created")
        except WorkspaceUnavailable:
            deny_request(request, "workspace_create_unavailable", 503, "Workspaces unavailable.")
        if outcome == "denied":
            deny_request(request, "workspace_create_denied", 403, "This login cannot create workspaces.")
        deny_request(request, "workspace_create_invalid", 422, "Enter a business name of 2 to 80 characters.")

    @router.post("/api/v1/invitations/accept", response_model=AcceptResult)
    def accept_invitation(body: AcceptBody, request: Request,
                          signed_in: SignedIn = Depends(require_identity)) -> AcceptResult:
        services = get_services(request)
        email = _email(request, services, signed_in)
        try:
            result: InviteAcceptance = services.directory.accept(signed_in.identity, email, body.token)
        except WorkspaceUnavailable:
            deny_request(request, "invite_unavailable", 503, "Invitations unavailable.")
        message = ACCEPT_MESSAGES.get(result.outcome, ACCEPT_MESSAGES["not_found"])
        if result.outcome != "accepted" or result.workspace_id is None:
            status = {"not_found": 404, "wrong_email": 403, "denied": 403}.get(result.outcome, 410)
            deny_request(request, f"invite_{result.outcome}", status, message)
        return AcceptResult(workspace_id=result.workspace_id, workspace_name=result.workspace_name or "",
                            message=message)

    def _members_call(request: Request, work: Callable[[], object], category: str):
        try:
            return work()
        except AuthorizationDenied:
            deny_request(request, f"{category}_permission_denied", 403, "Permission denied.")
        except WorkspaceRejected as error:
            deny_request(request, f"{category}_rejected", 409, str(error))
        except WorkspaceUnavailable:
            deny_request(request, f"{category}_unavailable", 503, "Members unavailable.")

    @router.get("/api/v1/members", response_model=MembersView)
    def members(request: Request, authority: TenantAuthority = Depends(require_tenant_authority)) -> MembersView:
        return _members_call(request, lambda: get_services(request).members.view(authority), "members")

    @router.post("/api/v1/invitations", response_model=CreatedInvitation)
    def invite(body: InviteInput, request: Request,
               authority: TenantAuthority = Depends(require_tenant_authority)) -> CreatedInvitation:
        return _members_call(request, lambda: get_services(request).members.invite(
            authority, body, _correlation(request)), "invite")

    @router.post("/api/v1/invitations/{invitation_id}/revoke", status_code=204)
    def revoke_invitation(invitation_id: UUID, request: Request,
                          authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        _members_call(request, lambda: get_services(request).members.revoke_invitation(
            authority, invitation_id, _correlation(request)), "invite")

    @router.put("/api/v1/members/{membership_id}/role", status_code=204)
    def change_role(membership_id: UUID, body: RoleBody, request: Request,
                    authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        _members_call(request, lambda: get_services(request).members.change_role(
            authority, membership_id, body.role, _correlation(request)), "member")

    @router.post("/api/v1/members/{membership_id}/revoke", status_code=204)
    def revoke_member(membership_id: UUID, request: Request,
                      authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        _members_call(request, lambda: get_services(request).members.revoke_member(
            authority, membership_id, _correlation(request)), "member")

    @router.put("/api/v1/employees/{employee_key}/login", status_code=204)
    def link_employee(employee_key: str, body: EmployeeLinkBody, request: Request,
                      authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        if not 1 <= len(employee_key) <= 40:
            deny_request(request, "employee_key_invalid", 422, "Invalid employee.")
        _members_call(request, lambda: get_services(request).members.link_employee(
            authority, employee_key, body.membership_id, _correlation(request)), "employee")

    return router
