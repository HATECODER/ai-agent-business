"""Self-service workspaces, staff invitations and member management.

Creating a workspace and accepting an invitation need a verified email, read from the
identity provider's userinfo endpoint with the caller's own access token. Both run as
SECURITY DEFINER functions through the authenticator role. Member changes run in the
tenant transaction as the runtime role, with the role rules checked here.
"""

from __future__ import annotations

import os
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from urllib.parse import urlsplit
from uuid import UUID, uuid4

import requests
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import Connection, Engine, text
from sqlalchemy.exc import SQLAlchemyError

from backend.app.authorization import (
    MerchantRole,
    Permission,
    TenantAuthority,
    granted_permissions,
    require_permission,
)
from backend.app.database import tenant_transaction
from backend.app.identity import VerifiedIdentity
from backend.app.pay_links import TOKEN_PATTERN, new_token, public_app_url, token_hash

INVITE_TTL = timedelta(days=7)
MAX_PENDING_INVITES = 20
EMAIL_PATTERN = re.compile(r"^[^@\s<>]+@[^@\s<>]+\.[^@\s<>]+$")


def has_permission(authority: TenantAuthority, permission: Permission) -> bool:
    return permission in granted_permissions(authority)


class WorkspaceUnavailable(RuntimeError):
    """The workspace service could not answer safely."""


class WorkspaceRejected(ValueError):
    """A request broke a rule; the message is safe to show."""


class EmailNotVerified(PermissionError):
    """The identity provider did not confirm a verified email."""


# --- Verified email -------------------------------------------------------------------

def userinfo_url() -> str:
    value = os.getenv("BIZPILOT_OIDC_USERINFO_URL", "").strip()
    if not value:
        issuer = os.getenv("BIZPILOT_OIDC_ISSUER", "").strip()
        value = issuer.rstrip("/") + "/userinfo" if issuer else ""
    parsed = urlsplit(value)
    if parsed.scheme != "https" or not parsed.hostname or parsed.query or parsed.username:
        raise WorkspaceUnavailable("Userinfo endpoint is not configured.")
    return value


EmailLookup = Callable[[str], str]


def userinfo_email_lookup(url: str | None = None, timeout: float = 5.0) -> EmailLookup:
    """Return a function that maps an access token to its verified email, or raises."""

    def lookup(access_token: str) -> str:
        endpoint = url or userinfo_url()
        try:
            response = requests.get(endpoint, headers={"Authorization": f"Bearer {access_token}"},
                                    timeout=timeout, allow_redirects=False)
        except requests.RequestException as error:
            raise WorkspaceUnavailable("Identity provider unavailable.") from error
        if response.status_code in (401, 403):
            raise EmailNotVerified("Sign in again to confirm your email.")
        if response.status_code != 200:
            raise WorkspaceUnavailable("Identity provider unavailable.")
        try:
            claims = response.json()
        except ValueError as error:
            raise WorkspaceUnavailable("Identity provider unavailable.") from error
        email = str(claims.get("email") or "").strip().lower()
        if claims.get("email_verified") is not True or not EMAIL_PATTERN.fullmatch(email) or len(email) > 254:
            raise EmailNotVerified("Verify your email address, then sign in again.")
        return email

    return lookup


# --- Workspace directory (authenticator role) -----------------------------------------

class WorkspaceChoice(BaseModel):
    workspace_id: UUID
    workspace_name: str
    role: MerchantRole


class WorkspaceName(BaseModel):
    name: str = Field(min_length=2, max_length=80)

    @field_validator("name", mode="before")
    @classmethod
    def _clean(cls, value: object) -> str:
        name = " ".join(str(value or "").split())
        if re.search(r"[<>\x00-\x1f\x7f]", name):
            raise ValueError("name cannot contain < or > or control characters")
        return name


class InviteAcceptance(BaseModel):
    outcome: str
    workspace_id: UUID | None = None
    workspace_name: str | None = None


ACCEPT_MESSAGES = {
    "accepted": "You joined the workspace.",
    "not_found": "This invitation link is not valid.",
    "used": "This invitation was already used or was cancelled.",
    "expired": "This invitation has expired. Ask for a new one.",
    "wrong_email": "This invitation is for a different email address. Sign in with the invited email.",
    "denied": "This login is not allowed to join workspaces.",
}


@dataclass
class WorkspaceDirectory:
    engine: Engine  # authenticator-capable engine

    def _call(self, sql: str, params: dict) -> list[dict]:
        try:
            with self.engine.begin() as connection:
                connection.execute(text("SET LOCAL ROLE bizpilot_authenticator"))
                return [dict(row) for row in connection.execute(text(sql), params).mappings().all()]
        except SQLAlchemyError as error:
            raise WorkspaceUnavailable("Workspace service unavailable.") from error

    def list(self, identity: VerifiedIdentity) -> list[WorkspaceChoice]:
        rows = self._call(
            "SELECT workspace_id, workspace_name, member_role FROM bizpilot_list_workspaces(:i, :s, :at)",
            {"i": identity.issuer, "s": identity.subject, "at": identity.issued_at})
        return [WorkspaceChoice(workspace_id=r["workspace_id"], workspace_name=r["workspace_name"],
                                role=MerchantRole(r["member_role"])) for r in rows]

    def create(self, identity: VerifiedIdentity, email: str, name: WorkspaceName) -> tuple[str, UUID | None]:
        rows = self._call(
            "SELECT outcome, workspace_id FROM bizpilot_create_workspace(:i, :s, :e, :n)",
            {"i": identity.issuer, "s": identity.subject, "e": email, "n": name.name})
        return (rows[0]["outcome"], rows[0]["workspace_id"]) if rows else ("invalid", None)

    def accept(self, identity: VerifiedIdentity, email: str, token: str) -> InviteAcceptance:
        if not TOKEN_PATTERN.fullmatch(token):
            return InviteAcceptance(outcome="not_found")
        rows = self._call(
            "SELECT outcome, workspace_id, workspace_name FROM bizpilot_accept_invitation(:i, :s, :e, :h)",
            {"i": identity.issuer, "s": identity.subject, "e": email, "h": token_hash(token)})
        return InviteAcceptance(**rows[0]) if rows else InviteAcceptance(outcome="not_found")


# --- Members and invitations (runtime role) -------------------------------------------

class Member(BaseModel):
    membership_id: UUID
    email: str | None
    role: MerchantRole
    status: str
    is_you: bool
    employee_key: str | None
    employee_name: str | None


class Invitation(BaseModel):
    id: UUID
    email: str
    role: MerchantRole
    created_at: datetime
    expires_at: datetime


class EmployeeChoice(BaseModel):
    employee_key: str
    name: str
    membership_id: UUID | None


class MembersView(BaseModel):
    members: list[Member]
    invitations: list[Invitation]
    employees: list[EmployeeChoice]
    can_invite: bool
    can_manage: bool
    can_assign_owner: bool
    can_link_employees: bool


class InviteInput(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    role: MerchantRole

    @field_validator("email", mode="before")
    @classmethod
    def _email(cls, value: object) -> str:
        email = str(value or "").strip().lower()
        if not EMAIL_PATTERN.fullmatch(email):
            raise ValueError("enter a valid email address")
        return email


class CreatedInvitation(BaseModel):
    invitation: Invitation
    invite_url: str


def invite_url(token: str, base: str | None = None) -> str:
    return f"{base if base is not None else public_app_url()}/join/{token}"


def _audit(connection: Connection, authority: TenantAuthority, event: str, target_type: str,
           target_id: str, correlation_id: str) -> None:
    connection.execute(text("""
        INSERT INTO audit_events (id, tenant_id, membership_id, identity_id, event_type,
            target_type, target_id, outcome, correlation_id)
        VALUES (:id, :t, :m, :i, :event, :target_type, :target_id, 'succeeded', :c)
    """), {"id": uuid4(), "t": UUID(authority.tenant_id), "m": UUID(authority.membership_id),
           "i": UUID(authority.identity_id), "event": event, "target_type": target_type,
           "target_id": target_id[:80], "c": correlation_id[:80]})


def check_role_change(authority: TenantAuthority, target_id: UUID, current: MerchantRole,
                      new: MerchantRole | None) -> None:
    """Rules for changing or removing a member. ``new`` is None for a removal."""
    if str(target_id) == authority.membership_id:
        raise WorkspaceRejected("You cannot change your own access. Ask another owner.")
    touches_owner = current is MerchantRole.OWNER or new is MerchantRole.OWNER
    if touches_owner and not has_permission(authority, Permission.MEMBERS_ASSIGN_OWNER):
        raise WorkspaceRejected("Only an owner can add, change or remove an owner.")


@dataclass
class DatabaseMemberStore:
    engine: Engine

    def _run(self, authority: TenantAuthority, work: Callable[[Connection], object]):
        try:
            with tenant_transaction(self.engine, authority) as connection:
                return work(connection)
        except (WorkspaceRejected, PermissionError):
            raise
        except SQLAlchemyError as error:
            raise WorkspaceUnavailable("Members unavailable.") from error

    def view(self, authority: TenantAuthority) -> MembersView:
        require_permission(authority, Permission.MEMBERS_READ)
        can_link = has_permission(authority, Permission.PEOPLE_MANAGE)

        def work(connection: Connection) -> MembersView:
            t = UUID(authority.tenant_id)
            members = connection.execute(text("""
                SELECT m.id, m.email, m.role, m.status, e.employee_key, e.name AS employee_name
                FROM memberships m
                LEFT JOIN employees e ON e.tenant_id = m.tenant_id AND e.membership_id = m.id
                WHERE m.tenant_id = :t AND m.status <> 'revoked'
                ORDER BY CASE m.role WHEN 'owner' THEN 0 WHEN 'admin' THEN 1 ELSE 2 END, m.created_at
            """), {"t": t}).mappings().all()
            invitations = connection.execute(text("""
                SELECT id, email, role, created_at, expires_at FROM workspace_invitations
                WHERE tenant_id = :t AND status = 'pending' AND expires_at > CURRENT_TIMESTAMP
                ORDER BY created_at DESC LIMIT 50
            """), {"t": t}).mappings().all() if has_permission(authority, Permission.MEMBERS_INVITE) else []
            employees = connection.execute(text("""
                SELECT employee_key, name, membership_id FROM employees
                WHERE tenant_id = :t AND active ORDER BY employee_key LIMIT 200
            """), {"t": t}).mappings().all() if can_link else []
            return MembersView(
                members=[Member(membership_id=r["id"], email=r["email"], role=MerchantRole(r["role"]),
                                status=r["status"], is_you=str(r["id"]) == authority.membership_id,
                                employee_key=r["employee_key"], employee_name=r["employee_name"])
                         for r in members],
                invitations=[Invitation(id=r["id"], email=r["email"], role=MerchantRole(r["role"]),
                                        created_at=r["created_at"], expires_at=r["expires_at"])
                             for r in invitations],
                employees=[EmployeeChoice(**dict(r)) for r in employees],
                can_invite=has_permission(authority, Permission.MEMBERS_INVITE),
                can_manage=has_permission(authority, Permission.MEMBERS_MANAGE),
                can_assign_owner=has_permission(authority, Permission.MEMBERS_ASSIGN_OWNER),
                can_link_employees=can_link)

        return self._run(authority, work)

    def invite(self, authority: TenantAuthority, invite: InviteInput, correlation_id: str,
               now: datetime | None = None) -> CreatedInvitation:
        require_permission(authority, Permission.MEMBERS_INVITE)
        if invite.role is MerchantRole.OWNER and not has_permission(authority, Permission.MEMBERS_ASSIGN_OWNER):
            raise WorkspaceRejected("Only an owner can invite another owner.")
        base = public_app_url()
        if not base:
            raise WorkspaceUnavailable("BIZPILOT_PUBLIC_APP_URL is not configured.")
        token = new_token()
        created = now or datetime.now(timezone.utc)

        def work(connection: Connection) -> CreatedInvitation:
            t = UUID(authority.tenant_id)
            pending = connection.execute(text(
                "SELECT COUNT(*) FROM workspace_invitations WHERE tenant_id = :t AND status = 'pending' "
                "AND expires_at > CURRENT_TIMESTAMP"), {"t": t}).scalar_one()
            if pending >= MAX_PENDING_INVITES:
                raise WorkspaceRejected(f"At most {MAX_PENDING_INVITES} invitations can wait at once. "
                                        "Cancel an old one first.")
            already = connection.execute(text(
                "SELECT 1 FROM memberships WHERE tenant_id = :t AND lower(email) = :e AND status = 'active'"),
                {"t": t, "e": invite.email}).first()
            if already:
                raise WorkspaceRejected(f"{invite.email} is already a member. Change their role instead.")
            invitation_id = uuid4()
            connection.execute(text("""
                INSERT INTO workspace_invitations (id, tenant_id, email, role, token_hash,
                    invited_by_membership_id, created_at, expires_at)
                VALUES (:id, :t, :e, :r, :h, :m, :c, :x)
            """), {"id": invitation_id, "t": t, "e": invite.email, "r": invite.role.value,
                   "h": token_hash(token), "m": UUID(authority.membership_id), "c": created,
                   "x": created + INVITE_TTL})
            _audit(connection, authority, "invitation.created", "invitation", str(invitation_id), correlation_id)
            return CreatedInvitation(
                invitation=Invitation(id=invitation_id, email=invite.email, role=invite.role,
                                      created_at=created, expires_at=created + INVITE_TTL),
                invite_url=invite_url(token, base))

        return self._run(authority, work)

    def revoke_invitation(self, authority: TenantAuthority, invitation_id: UUID, correlation_id: str) -> None:
        require_permission(authority, Permission.MEMBERS_INVITE)

        def work(connection: Connection) -> None:
            updated = connection.execute(text("""
                UPDATE workspace_invitations SET status = 'revoked'
                WHERE tenant_id = :t AND id = :id AND status = 'pending'
            """), {"t": UUID(authority.tenant_id), "id": invitation_id}).rowcount
            if not updated:
                raise WorkspaceRejected("This invitation was not found or was already used.")
            _audit(connection, authority, "invitation.revoked", "invitation", str(invitation_id), correlation_id)

        self._run(authority, work)

    def _change(self, authority: TenantAuthority, membership_id: UUID, new_role: MerchantRole | None,
                correlation_id: str) -> None:
        require_permission(authority, Permission.MEMBERS_MANAGE)

        def work(connection: Connection) -> None:
            t = UUID(authority.tenant_id)
            row = connection.execute(text(
                "SELECT role, status FROM memberships WHERE tenant_id = :t AND id = :id FOR UPDATE"),
                {"t": t, "id": membership_id}).mappings().one_or_none()
            if row is None or row["status"] == "revoked":
                raise WorkspaceRejected("This member was not found.")
            check_role_change(authority, membership_id, MerchantRole(row["role"]), new_role)
            if new_role is None:
                connection.execute(text("""
                    UPDATE memberships SET status = 'revoked', permission_version = permission_version + 1,
                        updated_at = CURRENT_TIMESTAMP
                    WHERE tenant_id = :t AND id = :id
                """), {"t": t, "id": membership_id})
                _audit(connection, authority, "member.revoked", "membership", str(membership_id), correlation_id)
                return
            connection.execute(text("""
                UPDATE memberships SET role = :r, permission_version = permission_version + 1,
                    updated_at = CURRENT_TIMESTAMP
                WHERE tenant_id = :t AND id = :id
            """), {"t": t, "id": membership_id, "r": new_role.value})
            _audit(connection, authority, f"member.role_changed.{new_role.value}", "membership",
                   str(membership_id), correlation_id)

        self._run(authority, work)

    def change_role(self, authority: TenantAuthority, membership_id: UUID, role: MerchantRole,
                    correlation_id: str) -> None:
        self._change(authority, membership_id, role, correlation_id)

    def revoke_member(self, authority: TenantAuthority, membership_id: UUID, correlation_id: str) -> None:
        self._change(authority, membership_id, None, correlation_id)

    def link_employee(self, authority: TenantAuthority, employee_key: str, membership_id: UUID | None,
                      correlation_id: str) -> None:
        require_permission(authority, Permission.PEOPLE_MANAGE)

        def work(connection: Connection) -> None:
            t = UUID(authority.tenant_id)
            if membership_id is not None:
                member = connection.execute(text(
                    "SELECT 1 FROM memberships WHERE tenant_id = :t AND id = :id AND status = 'active'"),
                    {"t": t, "id": membership_id}).first()
                if member is None:
                    raise WorkspaceRejected("That login is not an active member of this workspace.")
                connection.execute(text(
                    "UPDATE employees SET membership_id = NULL WHERE tenant_id = :t AND membership_id = :m"),
                    {"t": t, "m": membership_id})
            updated = connection.execute(text(
                "UPDATE employees SET membership_id = :m WHERE tenant_id = :t AND employee_key = :k AND active"),
                {"t": t, "k": employee_key, "m": membership_id}).rowcount
            if not updated:
                raise WorkspaceRejected(f"Employee {employee_key} was not found.")
            _audit(connection, authority, "employee.login_linked" if membership_id else "employee.login_unlinked",
                   "employee", employee_key, correlation_id)

        self._run(authority, work)
