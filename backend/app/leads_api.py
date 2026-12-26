"""HTTP routes for leads and the shared customer timeline."""

from __future__ import annotations

from collections.abc import Callable
from typing import Literal

from fastapi import APIRouter, Depends, File, Query, Request, UploadFile
from pydantic import BaseModel, Field

from backend.app.actions import ActionUnavailable, Proposal, ProposalRejected, ProposalStore
from backend.app.api_auth import deny_request, require_tenant_authority
from backend.app.authorization import AuthorizationDenied, Permission, TenantAuthority
from backend.app.business_date import business_date
from backend.app.import_policy import import_checker_from_environment
from backend.app.inventory_import import ImportPreviewUnavailable, ImportRejected
from backend.app.leads import (
    Band,
    DatabaseLeadStore,
    ImportResult,
    LeadDetail,
    LeadInput,
    LeadList,
    LeadRejected,
    LeadsUnavailable,
    LeadSource,
    LeadStatus,
    parse_leads_csv,
)
from backend.app.timeline import TimelinePage

MAX_CSV_BYTES = 512 * 1024


class LeadCreated(BaseModel):
    lead_key: str


class LeadContact(BaseModel):
    kind: Literal["call", "message", "note"]
    note: str = Field(min_length=2, max_length=300)


class LeadChange(BaseModel):
    record_version: int = Field(ge=1)
    status: LeadStatus | None = None
    next_follow_up_on: str | None = Field(default=None, max_length=10)
    assign_to_me: bool = False
    lost_reason: str = Field(default="", max_length=200)


class CustomerHistory(BaseModel):
    customer_key: str
    name: str
    timeline: TimelinePage


def leads_router(get_store: Callable[[Request], DatabaseLeadStore],
                 get_proposals: Callable[[Request], ProposalStore]) -> APIRouter:
    router = APIRouter()

    def _guard(request: Request, work: Callable):
        """Run one store call and map its failures to responses."""
        try:
            return work()
        except AuthorizationDenied:
            deny_request(request, "leads_permission_denied", 403, "Permission denied.")
        except (LeadRejected, ProposalRejected) as error:
            deny_request(request, "lead_rejected", 409, str(error))
        except (LeadsUnavailable, ActionUnavailable, RuntimeError):
            deny_request(request, "leads_unavailable", 503, "Leads unavailable.")
        except ValueError:
            deny_request(request, "leads_invalid", 422, "The request is not valid.")

    @router.get("/api/v1/leads", response_model=LeadList)
    def list_leads(request: Request, status: LeadStatus | None = Query(default=None),
                   source: LeadSource | None = Query(default=None), band: Band | None = Query(default=None),
                   authority: TenantAuthority = Depends(require_tenant_authority)) -> LeadList:
        return _guard(request, lambda: get_store(request).list(
            authority, business_date(), status=status, source=source, band=band))

    @router.post("/api/v1/leads", response_model=LeadCreated, status_code=201)
    def create_lead(lead: LeadInput, request: Request,
                    authority: TenantAuthority = Depends(require_tenant_authority)) -> LeadCreated:
        return LeadCreated(lead_key=_guard(request, lambda: get_store(request).create(
            authority, lead, request.state.correlation_id)))

    @router.post("/api/v1/leads/import", response_model=ImportResult)
    async def import_leads(request: Request, file: UploadFile = File(...),
                           authority: TenantAuthority = Depends(require_tenant_authority)) -> ImportResult:
        _guard(request, lambda: _require_manage(authority))
        try:
            check = import_checker_from_environment()
        except (RuntimeError, ValueError):
            check = None
        if check is None:
            deny_request(request, "lead_import_configuration", 503, "CSV import is not enabled.")
        content = await file.read(MAX_CSV_BYTES + 1)
        if len(content) > MAX_CSV_BYTES:
            deny_request(request, "lead_import_size", 413, "The file must be under 512 KB.")
        try:
            check(content)
        except ImportRejected as error:
            deny_request(request, "lead_import_rejected", 422, str(error))
        except ImportPreviewUnavailable:
            deny_request(request, "lead_import_unavailable", 503, "CSV import is unavailable.")
        return _guard(request, lambda: get_store(request).import_rows(
            authority, parse_leads_csv(content), request.state.correlation_id))

    @router.get("/api/v1/leads/{lead_key}", response_model=LeadDetail)
    def lead_detail(lead_key: str, request: Request, before: str | None = Query(default=None, max_length=200),
                    authority: TenantAuthority = Depends(require_tenant_authority)) -> LeadDetail:
        found = _guard(request, lambda: get_store(request).detail(authority, lead_key[:40], business_date(), before))
        if found is None:
            deny_request(request, "lead_not_found", 404, "Lead not found.")
        return found

    @router.post("/api/v1/leads/{lead_key}/contact", status_code=204)
    def log_contact(lead_key: str, body: LeadContact, request: Request,
                    authority: TenantAuthority = Depends(require_tenant_authority)) -> None:
        if not _guard(request, lambda: get_store(request).log_contact(
                authority, lead_key[:40], body.kind, " ".join(body.note.split()))):
            deny_request(request, "lead_not_found", 404, "Lead not found.")

    @router.post("/api/v1/leads/{lead_key}/propose-update", response_model=Proposal)
    def propose_update(lead_key: str, body: LeadChange, request: Request,
                       authority: TenantAuthority = Depends(require_tenant_authority)) -> Proposal:
        """The page asks like an agent does: a proposal that someone with leads.manage approves."""
        def propose() -> Proposal | None:
            found = get_store(request).detail(authority, lead_key[:40], business_date())
            if found is None:
                return None
            return get_proposals(request).propose(
                authority, "lead_manager", "update_lead",
                {**body.model_dump(mode="json", exclude={"assign_to_me"}),
                 "owner_membership_id": authority.membership_id if body.assign_to_me else None,
                 "lead_key": found.lead.lead_key, "lead_name": found.lead.name},
                required=Permission.LEADS_LOG)
        proposal = _guard(request, propose)
        if proposal is None:
            deny_request(request, "lead_not_found", 404, "Lead not found.")
        return proposal

    @router.get("/api/v1/customers/{customer_key}/timeline", response_model=CustomerHistory)
    def customer_timeline(customer_key: str, request: Request,
                          before: str | None = Query(default=None, max_length=200),
                          authority: TenantAuthority = Depends(require_tenant_authority)) -> CustomerHistory:
        found = _guard(request, lambda: get_store(request).customer_timeline(
            authority, customer_key[:120], before))
        if found is None:
            deny_request(request, "customer_not_found", 404, "Customer not found.")
        return CustomerHistory(customer_key=customer_key, name=found[0], timeline=found[1])

    return router


def _require_manage(authority: TenantAuthority) -> None:
    from backend.app.authorization import require_permission
    require_permission(authority, Permission.LEADS_MANAGE)
