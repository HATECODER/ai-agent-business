"""Commercial API shell with managed identity and tenant authorization."""

from dataclasses import replace
from datetime import datetime, timedelta
from typing import Literal
from uuid import UUID, uuid4

from fastapi import Depends, FastAPI, File, Query, Request, Response, UploadFile
from pydantic import BaseModel, Field

from backend.app.actions import (
    ActionUnavailable,
    DatabaseProposalStore,
    Proposal,
    ProposalRejected,
    ProposalStore,
)
from backend.app.agents.registry import (
    AGENTS_BY_ID,
    AgentStatus,
    can_open,
    visible_agents,
)
from backend.app.agents.tools import AgentServices
from backend.app.ai.assistant import ASSISTANT_ID, routable_agents, run_assistant
from backend.app.ai.model import ChatModel, model_from_environment
from backend.app.ai.policy import DailyRunCounter, RunLimitError, RunLimits
from backend.app.ai.runtime import (
    AgentReply,
    AgentRunFailed,
    AgentSource,
    build_context,
    run_agent,
)
from backend.app.api_auth import AuthServices, deny_request, require_tenant_authority
from backend.app.audit import AuditPage, AuditReader, AuditUnavailable, database_audit_reader
from backend.app.authorization import (
    AuthorizationDenied,
    Permission,
    TenantAuthority,
    granted_permissions,
    require_permission,
)
from backend.app.business_date import (  # noqa: F401 (DEMO_REFERENCE_DATE re-exported)
    BUSINESS_TIMEZONE,
    DEMO_REFERENCE_DATE,
    business_date,
)
from backend.app.business_facts import (
    BusinessFactsUnavailable,
    database_attention_task_reader,
    database_customer_timeline_reader,
    database_customer_value_reader,
    database_finance_reader,
    database_inactive_customer_reader,
    database_period_reader,
    database_product_sales_reader,
    database_stock_history_reader,
    database_unpaid_order_reader,
)
from backend.app.business_profile import (
    BusinessProfile,
    BusinessProfileInput,
    DatabaseProfileStore,
    ProfileStore,
    ProfileUnavailable,
)
from backend.app.bookings import (
    HOURS_TEXT,
    BookingsUnavailable,
    Service,
    database_schedule_reader,
    local_view,
)
from backend.app.hiring import database_hiring_reader
from backend.app.performance import database_task_history_reader
from backend.app.invoices import (
    Invoice,
    InvoiceListReader,
    InvoiceRow,
    InvoicesUnavailable,
    database_invoice_list_reader,
    database_invoice_reader,
    invoice_as_text,
)
from backend.app.inbox import DatabaseInbox
from backend.app.inbox_api import inbox_router
from backend.app.leads import DatabaseLeadStore
from backend.app.next_actions import DatabaseNextActions
from backend.app.next_actions_api import next_actions_router
from backend.app.leads_api import leads_router
from backend.app.quotations import DatabaseQuotationStore
from backend.app.quotations_api import (
    QuotationServices,
    quotation_services_from_env,
    quotations_router,
)
from backend.app.money import database_cash_flow_reader, database_profit_reader
from backend.app.people import (
    database_own_people_reader,
    database_people_reader,
    database_policy_reader,
)
from backend.app.procurement import (
    DatabasePurchaseDraftStore,
    ProcurementUnavailable,
    PurchaseDraft,
    PurchaseDraftNotFound,
    PurchaseDraftStore,
    Supplier,
    database_supplier_reader,
    draft_as_text,
)
from backend.app.workflows import (
    DatabaseWorkflowStore,
    RuleResult,
    WorkflowRule,
    WorkflowRuleInvalid,
    WorkflowStore,
    WorkflowUnavailable,
    run_workflows,
)
from backend.app.conversations import (
    ConversationDetail,
    ConversationNotFound,
    ConversationStore,
    ConversationSummary,
    ConversationUnavailable,
    DatabaseConversationStore,
)
from backend.app.copilot import (
    CopilotAnswer,
    CopilotReader,
    UnsupportedQuestion,
    build_copilot_reader,
)
from backend.app.database import create_database_engine
from backend.app.drafts import (
    DatabaseDraftStore,
    Draft,
    DraftNotFound,
    DraftStore,
    DraftsUnavailable,
)
from backend.app.inventory import (
    InventoryPage,
    InventoryReader,
    InventoryUnavailable,
    database_inventory_reader,
)
from backend.app.inventory_import import (
    MAX_FILE_BYTES,
    ImportApplyPlanner,
    ImportErrorReporter,
    ImportPreviewUnavailable,
    ImportRejected,
    InventoryImportPreview,
    InventoryImportPreviewer,
    database_error_reporter,
    database_import_apply_planner,
    database_import_previewer,
)
from backend.app.import_policy import import_checker_from_environment
from backend.app.pay_api import PayServices, pay_router, pay_services_from_env
from backend.app.widget_api import WidgetServices, widget_router, widget_services_from_env
from backend.app.workspaces_api import WorkspaceServices, workspace_services_from_env, workspaces_router
from backend.app.customer_api import CustomerServices, customer_router, customer_services_from_env


class WorkspaceSession(BaseModel):
    workspace_id: str
    role: str
    permission_version: int
    permissions: list[str]


class CopilotRequest(BaseModel):
    message: str = Field(min_length=2, max_length=500)


class ChatTurn(BaseModel):
    role: Literal["user", "assistant"]
    content: str = Field(max_length=4000)


class AgentChatRequest(BaseModel):
    message: str = Field(min_length=2, max_length=1000)
    history: list[ChatTurn] = Field(default_factory=list, max_length=12)
    conversation_id: UUID | None = None


class AgentCard(BaseModel):
    id: str
    group: str
    name_en: str
    name_bn: str
    description: str
    status: str
    available: bool
    examples: list[str]
    data_needed: str


class ProposalList(BaseModel):
    proposals: list[Proposal]


class ConversationList(BaseModel):
    conversations: list[ConversationSummary]


class DraftList(BaseModel):
    drafts: list[Draft]


class PurchaseDraftView(PurchaseDraft):
    text: str


class PurchasesView(BaseModel):
    suppliers: list[Supplier]
    drafts: list[PurchaseDraftView]


class InvoiceView(Invoice):
    text: str


class InvoiceList(BaseModel):
    reference_date: str
    invoices: list[InvoiceRow]


class AppointmentRow(BaseModel):
    appointment_key: str
    date: str
    weekday: str
    time: str
    end_time: str
    service: str
    service_key: str
    customer: str
    customer_key: str | None
    status: str
    note: str


class AppointmentsView(BaseModel):
    reference_date: str
    shop_hours: str
    services: list[Service]
    appointments: list[AppointmentRow]


class WorkflowList(BaseModel):
    rules: list[WorkflowRule]
    can_manage: bool


class WorkflowRuleUpdate(BaseModel):
    enabled: bool
    params: dict[str, int] = Field(default_factory=dict)


class WorkflowRunReply(BaseModel):
    results: list[RuleResult]
    proposals: list[Proposal]


class ProfileView(BaseModel):
    profile: BusinessProfile | None
    can_edit: bool




def _database_agent_services() -> AgentServices:
    engine = create_database_engine()
    return AgentServices(
        inventory=database_inventory_reader(engine),
        finance_day=database_finance_reader(engine),
        period=database_period_reader(engine),
        unpaid_orders=database_unpaid_order_reader(engine),
        inactive_customers=database_inactive_customer_reader(engine),
        customer_timeline=database_customer_timeline_reader(engine),
        tasks=database_attention_task_reader(engine),
        product_sales=database_product_sales_reader(engine),
        customer_value=database_customer_value_reader(engine),
        stock_history=database_stock_history_reader(engine),
        workflows=DatabaseWorkflowStore(engine),
        suppliers=database_supplier_reader(engine),
        schedule=database_schedule_reader(engine),
        cash_flow=database_cash_flow_reader(engine),
        profit=database_profit_reader(engine),
        invoices=database_invoice_reader(engine),
        people=database_people_reader(engine),
        own_people=database_own_people_reader(engine),
        hr_policy=database_policy_reader(engine),
        hiring=database_hiring_reader(engine),
        task_history=database_task_history_reader(engine),
        leads=DatabaseLeadStore(engine),
        quotations=DatabaseQuotationStore(engine),
        inbox=DatabaseInbox(engine),
        next_actions=DatabaseNextActions(engine),
        proposals=DatabaseProposalStore(engine),
        profile=DatabaseProfileStore(engine).get,
    )


def _configure_import_services(app: FastAPI) -> bool:
    """Lazily activate CSV import when BIZPILOT_IMPORT_MODE is validated or clamav."""
    checker = import_checker_from_environment()
    if checker is None:
        return False
    engine = create_database_engine()
    app.state.import_previewer = database_import_previewer(engine, checker)
    app.state.import_error_reporter = database_error_reporter(engine)
    app.state.import_apply_planner = database_import_apply_planner(engine)
    return True


def create_app(
    auth_services: AuthServices | None = None,
    inventory_reader: InventoryReader | None = None,
    import_previewer: InventoryImportPreviewer | None = None,
    import_error_reporter: ImportErrorReporter | None = None,
    copilot_reader: CopilotReader | None = None,
    agent_services: AgentServices | None = None,
    agent_model: ChatModel | None = None,
    proposal_store: ProposalStore | None = None,
    run_limits: RunLimits | None = None,
    conversation_store: ConversationStore | None = None,
    draft_store: DraftStore | None = None,
    profile_store: ProfileStore | None = None,
    workflow_store: WorkflowStore | None = None,
    purchase_store: PurchaseDraftStore | None = None,
    invoice_list_reader: InvoiceListReader | None = None,
    import_apply_planner: ImportApplyPlanner | None = None,
    pay_services: PayServices | None = None,
    workspace_services: WorkspaceServices | None = None,
    audit_reader: AuditReader | None = None,
    widget_services: WidgetServices | None = None,
    quotation_services: QuotationServices | None = None,
    customer_services: CustomerServices | None = None,
) -> FastAPI:
    app = FastAPI(
        title="BizPilot API",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    app.state.auth_services = auth_services
    app.state.inventory_reader = inventory_reader
    app.state.import_previewer = import_previewer
    app.state.import_error_reporter = import_error_reporter
    app.state.import_apply_planner = import_apply_planner
    app.state.pay_services = pay_services
    app.state.workspace_services = workspace_services
    app.state.audit_reader = audit_reader
    app.state.widget_services = widget_services
    app.state.quotation_services = quotation_services
    app.state.customer_services = customer_services

    def _import_service(request: Request, name: str):
        """One of the import services, configured on first use; 503 when imports are off."""
        service = getattr(request.app.state, name)
        if service is None:
            try:
                configured = _configure_import_services(request.app)
            except (RuntimeError, ValueError):
                configured = False
            if not configured:
                deny_request(request, "inventory_import_configuration", 503, "Import preview unavailable.")
            service = getattr(request.app.state, name)
        return service
    app.state.copilot_reader = copilot_reader
    app.state.agent_services = agent_services
    app.state.agent_model = agent_model
    app.state.agent_model_loaded = agent_model is not None
    app.state.proposal_store = proposal_store
    app.state.run_limits = run_limits or RunLimits.from_env()
    app.state.run_counter = DailyRunCounter()
    app.state.conversation_store = conversation_store
    app.state.draft_store = draft_store
    app.state.profile_store = profile_store
    app.state.workflow_store = workflow_store
    app.state.purchase_store = purchase_store
    app.state.invoice_list_reader = invoice_list_reader

    @app.middleware("http")
    async def correlation_id(request: Request, call_next):
        request.state.correlation_id = uuid4().hex
        response: Response = await call_next(request)
        response.headers["X-Correlation-ID"] = request.state.correlation_id
        return response

    @app.get("/health/live", include_in_schema=False)
    def liveness() -> dict[str, str]:
        return {"service": "bizpilot-api", "status": "ok"}

    @app.get("/api/v1/workspace", response_model=WorkspaceSession)
    def current_workspace(
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> WorkspaceSession:
        require_permission(authority, Permission.WORKSPACE_READ)
        return WorkspaceSession(
            workspace_id=authority.tenant_id,
            role=authority.role.value,
            permission_version=authority.permission_version,
            permissions=[
                permission.value for permission in granted_permissions(authority)
            ],
        )

    @app.get("/api/v1/inventory", response_model=InventoryPage)
    def list_inventory(
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        after: UUID | None = Query(default=None),
        low_stock_only: bool = Query(default=False),
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> InventoryPage:
        try:
            require_permission(authority, Permission.INVENTORY_READ)
        except AuthorizationDenied:
            deny_request(
                request, "inventory_permission_denied", 403, "Permission denied."
            )

        reader = request.app.state.inventory_reader
        if reader is None:
            try:
                reader = database_inventory_reader(create_database_engine())
            except RuntimeError:
                deny_request(
                    request, "inventory_configuration", 503, "Inventory unavailable."
                )
            request.app.state.inventory_reader = reader
        try:
            return reader(authority, limit, after, low_stock_only)
        except InventoryUnavailable:
            deny_request(
                request, "inventory_unavailable", 503, "Inventory unavailable."
            )

    @app.post(
        "/api/v1/inventory/imports/preview",
        response_model=InventoryImportPreview,
    )
    async def preview_inventory_import(
        request: Request,
        file: UploadFile = File(...),
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> InventoryImportPreview:
        try:
            require_permission(authority, Permission.INVENTORY_IMPORT)
        except AuthorizationDenied:
            deny_request(
                request, "inventory_import_permission_denied", 403, "Permission denied."
            )
        previewer = _import_service(request, "import_previewer")
        try:
            content = await file.read(MAX_FILE_BYTES + 1)
        finally:
            await file.close()
        try:
            return previewer(
                authority, file.filename or "", file.content_type or "", content
            )
        except ImportRejected as error:
            deny_request(request, error.code, 429 if error.code == "daily_limit" else 422, error.message)
        except ImportPreviewUnavailable:
            deny_request(
                request,
                "inventory_import_unavailable",
                503,
                "Import preview unavailable.",
            )

    @app.get("/api/v1/inventory/imports/{preview_id}/errors.csv")
    def inventory_import_error_report(
        request: Request,
        preview_id: UUID,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> Response:
        try:
            require_permission(authority, Permission.INVENTORY_IMPORT)
        except AuthorizationDenied:
            deny_request(
                request, "inventory_import_permission_denied", 403, "Permission denied."
            )
        reporter = _import_service(request, "import_error_reporter")
        try:
            body = reporter(authority, preview_id)
        except ImportRejected as error:
            deny_request(request, error.code, 404, error.message)
        except ImportPreviewUnavailable:
            deny_request(
                request,
                "inventory_import_unavailable",
                503,
                "Import preview unavailable.",
            )
        return Response(
            content=body,
            media_type="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="inventory-import-errors.csv"'
            },
        )

    @app.post("/api/v1/inventory/imports/{preview_id}/propose-apply", response_model=Proposal)
    def propose_inventory_import_apply(
        request: Request,
        preview_id: UUID,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> Proposal:
        """Turn a ready preview into an approval card. Nothing changes until it is approved."""
        try:
            require_permission(authority, Permission.INVENTORY_IMPORT)
        except AuthorizationDenied:
            deny_request(request, "inventory_import_permission_denied", 403, "Permission denied.")
        planner = _import_service(request, "import_apply_planner")
        try:
            payload = planner(authority, preview_id)
            return _proposals(request).propose(authority, "inventory", "apply_inventory_import", payload,
                                               required=Permission.INVENTORY_IMPORT)
        except ImportRejected as error:
            deny_request(request, error.code, 409, error.message)
        except AuthorizationDenied:
            deny_request(request, "inventory_import_permission_denied", 403, "Permission denied.")
        except (ImportPreviewUnavailable, ActionUnavailable):
            deny_request(request, "inventory_import_unavailable", 503, "Import preview unavailable.")

    @app.post("/api/v1/copilot/query", response_model=CopilotAnswer)
    def query_copilot(
        payload: CopilotRequest,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> CopilotAnswer:
        try:
            require_permission(authority, Permission.COPILOT_USE)
        except AuthorizationDenied:
            deny_request(
                request, "copilot_permission_denied", 403, "Permission denied."
            )
        reader = request.app.state.copilot_reader
        if reader is None:
            try:
                engine = create_database_engine()
                reader = build_copilot_reader(
                    database_inventory_reader(engine),
                    database_finance_reader(engine),
                    database_inactive_customer_reader(engine),
                    database_attention_task_reader(engine),
                )
            except RuntimeError:
                deny_request(
                    request, "copilot_configuration", 503, "Copilot unavailable."
                )
            request.app.state.copilot_reader = reader
        try:
            return reader(authority, payload.message, business_date())
        except AuthorizationDenied:
            deny_request(
                request,
                "copilot_domain_permission_denied",
                403,
                "Permission denied for this question.",
            )
        except UnsupportedQuestion as error:
            deny_request(request, "copilot_question_unsupported", 422, str(error))
        except (BusinessFactsUnavailable, InventoryUnavailable, ValueError):
            deny_request(
                request, "copilot_facts_unavailable", 503, "Source facts unavailable."
            )

    def _services(request: Request) -> AgentServices:
        services = request.app.state.agent_services
        if services is None:
            try:
                services = _database_agent_services()
            except RuntimeError:
                deny_request(request, "agents_configuration", 503, "Agents unavailable.")
            request.app.state.agent_services = services
        return services

    def _proposals(request: Request) -> ProposalStore:
        store = request.app.state.proposal_store or _services(request).proposals
        if store is None:
            deny_request(request, "proposals_configuration", 503, "Approvals unavailable.")
        return store

    def _model(request: Request) -> ChatModel | None:
        if not request.app.state.agent_model_loaded:
            request.app.state.agent_model = model_from_environment()
            request.app.state.agent_model_loaded = True
        return request.app.state.agent_model

    @app.get("/api/v1/agents", response_model=list[AgentCard])
    def list_agents(
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> list[AgentCard]:
        require_permission(authority, Permission.WORKSPACE_READ)
        return [
            AgentCard(
                id=agent.id, group=agent.group.value, name_en=agent.name_en,
                name_bn=agent.name_bn, description=agent.description,
                status=agent.status.value, available=available,
                examples=list(agent.examples), data_needed=agent.data_needed,
            )
            for agent, available in visible_agents(authority)
        ]

    @app.post("/api/v1/agents/{agent_id}/chat", response_model=AgentReply)
    def chat_with_agent(
        agent_id: str,
        payload: AgentChatRequest,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> AgentReply:
        spec = AGENTS_BY_ID.get(agent_id)
        if spec is None:
            deny_request(request, "agent_not_found", 404, "Agent not found.")
        if spec.status is AgentStatus.PLANNED:
            deny_request(request, "agent_planned", 409, "This agent is not available yet.")
        if not can_open(authority, spec):
            deny_request(request, "agent_permission_denied", 403, "Permission denied.")
        conversations = _conversations(request)
        history, conversation_id = _chat_history(request, conversations, authority, payload, spec.id)
        model = _model(request)
        if model is None:
            reply = _deterministic_fallback(request, spec.id, authority, payload.message)
        else:
            limits = _reserve_run(request, authority)
            context = build_context(authority, spec.id, business_date(), _services(request))
            try:
                reply = run_agent(
                    spec=spec, message=payload.message, history=history,
                    context=context, model=model, limits=limits,
                )
            except AgentRunFailed as error:
                deny_request(request, "agent_run_failed", 502, str(error))
        return _remember(request, conversations, authority, spec.id, conversation_id,
                         payload.message, reply)

    @app.post("/api/v1/assistant/chat", response_model=AgentReply)
    def chat_with_assistant(
        payload: AgentChatRequest,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> AgentReply:
        """One chat box for everything: route to the right agent, then let it answer."""
        if not routable_agents(authority):
            deny_request(request, "assistant_permission_denied", 403, "Permission denied.")
        conversations = _conversations(request)
        history, conversation_id = _chat_history(request, conversations, authority, payload, ASSISTANT_ID)
        model = _model(request)
        if model is None:
            reply = _deterministic_fallback(request, ASSISTANT_ID, authority, payload.message,
                                            mode="offline")
        else:
            limits = _reserve_run(request, authority)
            try:
                reply = run_assistant(
                    message=payload.message, history=history, authority=authority,
                    reference_date=business_date(), services=_services(request),
                    model=model, limits=limits,
                )
            except AgentRunFailed as error:
                # The AI failed: answer offline when the question allows, else report it.
                reply = _deterministic_fallback(request, ASSISTANT_ID, authority, payload.message,
                                                mode="offline", required=False)
                if reply is None:
                    deny_request(request, "agent_run_failed", 502, str(error))
        return _remember(request, conversations, authority, ASSISTANT_ID, conversation_id,
                         payload.message, reply)

    def _chat_history(request, conversations, authority, payload: AgentChatRequest, key: str):
        """Server-side history for a saved conversation, else the turns the client sent."""
        history = [turn.model_dump() for turn in payload.history]
        conversation_id = payload.conversation_id
        if conversations is not None and conversation_id is not None:
            try:
                history = conversations.history(authority, conversation_id, key)
            except ConversationNotFound:
                deny_request(request, "conversation_not_found", 404, "Conversation not found.")
            except ConversationUnavailable:
                conversation_id = None
        return history, conversation_id

    def _reserve_run(request: Request, authority: TenantAuthority) -> RunLimits:
        limits: RunLimits = request.app.state.run_limits
        try:
            request.app.state.run_counter.reserve(
                authority.tenant_id, datetime.now(BUSINESS_TIMEZONE).date(), limits.daily_runs_per_tenant
            )
        except RunLimitError as error:
            deny_request(request, "agent_daily_limit", 429, str(error))
        return limits

    def _conversations(request: Request) -> ConversationStore | None:
        store = request.app.state.conversation_store
        if store is None and request.app.state.agent_services is None:
            try:
                store = DatabaseConversationStore(create_database_engine())
            except RuntimeError:
                return None
            request.app.state.conversation_store = store
        return store

    def _remember(request, conversations, authority, agent_id, conversation_id,
                  message, reply: AgentReply) -> AgentReply:
        """Save the exchange; a storage failure never loses the answer itself."""
        if conversations is None:
            return reply
        try:
            if conversation_id is None:
                conversation_id = conversations.start(authority, agent_id, message)
            conversations.append(authority, conversation_id, message, reply.answer, {
                "agent_id": reply.agent_id, "language": reply.language, "mode": reply.mode,
                "reference_date": reply.reference_date.isoformat(),
                "sources": [source.model_dump() for source in reply.sources],
                "proposals": [proposal.model_dump(mode="json") for proposal in reply.proposals],
            })
        except (ConversationUnavailable, ConversationNotFound, ValueError):
            return reply
        return reply.model_copy(update={"conversation_id": conversation_id})

    def _deterministic_fallback(request, agent_id, authority, message, *, mode: str = "deterministic",
                                required: bool = True) -> AgentReply | None:
        """No usable model: answer the November demo question families without one.

        With ``required=False`` a question the fallback cannot answer returns None.
        """
        try:
            answer = query_copilot(CopilotRequest(message=message[:500]), request, authority)
        except Exception:  # noqa: BLE001 - any fallback failure means AI is required
            if not required:
                return None
            deny_request(
                request, "agent_ai_not_configured", 503,
                "AI is not configured. Set BIZPILOT_AI_MODE=gemini and GEMINI_API_KEY.",
            )
        return AgentReply(
            agent_id=agent_id, answer=answer.answer, language=answer.language,
            mode=mode, reference_date=answer.reference_date,
            sources=[AgentSource(label=s.label, value=s.value) for s in answer.sources],
            limitations=answer.limitations,
        )

    @app.get("/api/v1/proposals", response_model=ProposalList)
    def list_proposals(
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> ProposalList:
        try:
            return ProposalList(proposals=_proposals(request).list_pending(authority))
        except AuthorizationDenied:
            deny_request(request, "approvals_permission_denied", 403, "Permission denied.")
        except ActionUnavailable:
            deny_request(request, "approvals_unavailable", 503, "Approvals unavailable.")

    @app.post("/api/v1/proposals/{proposal_id}/{decision}", response_model=Proposal)
    def decide_proposal(
        proposal_id: UUID,
        decision: Literal["approve", "reject"],
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> Proposal:
        store = _proposals(request)
        try:
            if decision == "approve":
                return store.approve(authority, proposal_id, request.state.correlation_id)
            return store.reject(authority, proposal_id, request.state.correlation_id)
        except AuthorizationDenied:
            deny_request(request, "approvals_permission_denied", 403, "Permission denied.")
        except ProposalRejected as error:
            deny_request(request, "proposal_rejected", 409, str(error))
        except ActionUnavailable:
            deny_request(request, "approvals_unavailable", 503, "Approvals unavailable.")

    @app.get("/api/v1/audit", response_model=AuditPage)
    def list_audit_events(
        request: Request,
        limit: int = Query(default=50, ge=1, le=100),
        before: UUID | None = Query(default=None),
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> AuditPage:
        try:
            require_permission(authority, Permission.AUDIT_READ)
        except AuthorizationDenied:
            deny_request(request, "audit_permission_denied", 403, "Permission denied.")
        reader = request.app.state.audit_reader
        if reader is None:
            try:
                reader = database_audit_reader(create_database_engine())
            except RuntimeError:
                deny_request(request, "audit_configuration", 503, "Activity unavailable.")
            request.app.state.audit_reader = reader
        try:
            return reader(authority, limit, before)
        except AuditUnavailable:
            deny_request(request, "audit_unavailable", 503, "Activity unavailable.")

    @app.get("/api/v1/agents/{agent_id}/conversations", response_model=ConversationList)
    def list_conversations(
        agent_id: str,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> ConversationList:
        if agent_id not in AGENTS_BY_ID and agent_id != ASSISTANT_ID:
            deny_request(request, "agent_not_found", 404, "Agent not found.")
        store = _conversations(request)
        if store is None:
            return ConversationList(conversations=[])
        try:
            return ConversationList(conversations=store.list(authority, agent_id))
        except AuthorizationDenied:
            deny_request(request, "conversations_permission_denied", 403, "Permission denied.")
        except ConversationUnavailable:
            deny_request(request, "conversations_unavailable", 503, "Conversations unavailable.")

    @app.get("/api/v1/conversations/{conversation_id}", response_model=ConversationDetail)
    def get_conversation(
        conversation_id: UUID,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> ConversationDetail:
        store = _conversations(request)
        if store is None:
            deny_request(request, "conversation_not_found", 404, "Conversation not found.")
        try:
            return store.get(authority, conversation_id)
        except AuthorizationDenied:
            deny_request(request, "conversations_permission_denied", 403, "Permission denied.")
        except ConversationNotFound:
            deny_request(request, "conversation_not_found", 404, "Conversation not found.")
        except ConversationUnavailable:
            deny_request(request, "conversations_unavailable", 503, "Conversations unavailable.")

    def _drafts(request: Request) -> DraftStore:
        store = request.app.state.draft_store
        if store is None:
            try:
                store = DatabaseDraftStore(create_database_engine())
            except RuntimeError:
                deny_request(request, "drafts_configuration", 503, "Drafts unavailable.")
            request.app.state.draft_store = store
        return store

    @app.get("/api/v1/drafts", response_model=DraftList)
    def list_drafts(
        request: Request,
        kind: str | None = Query(default=None, max_length=20),
        include_archived: bool = Query(default=False),
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> DraftList:
        try:
            return DraftList(drafts=_drafts(request).list(authority, kind, include_archived))
        except AuthorizationDenied:
            deny_request(request, "drafts_permission_denied", 403, "Permission denied.")
        except ValueError:
            deny_request(request, "drafts_kind_invalid", 422, "Unknown draft kind.")
        except DraftsUnavailable:
            deny_request(request, "drafts_unavailable", 503, "Drafts unavailable.")

    @app.post("/api/v1/drafts/{draft_id}/archive", response_model=Draft)
    def archive_draft(
        draft_id: UUID,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> Draft:
        try:
            return _drafts(request).archive(authority, draft_id)
        except AuthorizationDenied:
            deny_request(request, "drafts_permission_denied", 403, "Permission denied.")
        except DraftNotFound:
            deny_request(request, "draft_not_found", 404, "Draft not found.")
        except DraftsUnavailable:
            deny_request(request, "drafts_unavailable", 503, "Drafts unavailable.")

    def _workflows(request: Request) -> WorkflowStore:
        store = request.app.state.workflow_store or _services(request).workflows
        if store is None:
            deny_request(request, "workflows_configuration", 503, "Workflows unavailable.")
        return store

    def _can_manage_workflows(authority: TenantAuthority) -> bool:
        try:
            require_permission(authority, Permission.TASKS_MANAGE)
        except AuthorizationDenied:
            return False
        return True

    @app.get("/api/v1/workflows", response_model=WorkflowList)
    def list_workflows(
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> WorkflowList:
        try:
            rules = _workflows(request).list(authority)
        except AuthorizationDenied:
            deny_request(request, "workflows_permission_denied", 403, "Permission denied.")
        except WorkflowUnavailable:
            deny_request(request, "workflows_unavailable", 503, "Workflows unavailable.")
        return WorkflowList(rules=rules, can_manage=_can_manage_workflows(authority))

    @app.put("/api/v1/workflows/{rule_type}", response_model=WorkflowRule)
    def save_workflow(
        rule_type: str,
        body: WorkflowRuleUpdate,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> WorkflowRule:
        try:
            return _workflows(request).save(authority, rule_type, body.enabled, body.params,
                                            request.state.correlation_id)
        except AuthorizationDenied:
            deny_request(request, "workflows_permission_denied", 403, "Permission denied.")
        except WorkflowRuleInvalid as error:
            deny_request(request, "workflow_rule_invalid", 422, str(error))
        except WorkflowUnavailable:
            deny_request(request, "workflows_unavailable", 503, "Workflows unavailable.")

    @app.post("/api/v1/workflows/run", response_model=WorkflowRunReply)
    def run_workflows_now(
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> WorkflowRunReply:
        store = _workflows(request)
        services = _services(request)
        if request.app.state.proposal_store is not None:
            services = replace(services, proposals=request.app.state.proposal_store)
        try:
            run = run_workflows(authority, services, business_date(), store.list(authority))
            store.record_run(authority, run.summaries)
        except AuthorizationDenied:
            deny_request(request, "workflows_permission_denied", 403, "Permission denied.")
        except WorkflowUnavailable:
            deny_request(request, "workflows_unavailable", 503, "Workflows unavailable.")
        return WorkflowRunReply(results=run.results, proposals=run.proposals)

    def _purchases(request: Request) -> PurchaseDraftStore:
        store = request.app.state.purchase_store
        if store is None:
            try:
                store = DatabasePurchaseDraftStore(create_database_engine())
            except RuntimeError:
                deny_request(request, "purchases_configuration", 503, "Purchases unavailable.")
            request.app.state.purchase_store = store
        return store

    def _draft_view(request: Request, authority: TenantAuthority,
                    draft: PurchaseDraft) -> PurchaseDraftView:
        shop = None
        loader = _services(request).profile
        if loader is not None:
            try:
                profile = loader(authority)
                shop = profile.shop_name if profile else None
            except Exception:  # noqa: BLE001 - the shop name only changes the heading
                shop = None
        return PurchaseDraftView(**draft.model_dump(), text=draft_as_text(draft, shop))

    @app.get("/api/v1/purchases", response_model=PurchasesView)
    def list_purchases(
        request: Request,
        include_archived: bool = Query(default=False),
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> PurchasesView:
        reader = _services(request).suppliers
        if reader is None:
            deny_request(request, "purchases_configuration", 503, "Purchases unavailable.")
        try:
            suppliers = reader(authority)
            drafts = _purchases(request).list(authority, include_archived)
        except AuthorizationDenied:
            deny_request(request, "purchases_permission_denied", 403, "Permission denied.")
        except ProcurementUnavailable:
            deny_request(request, "purchases_unavailable", 503, "Purchases unavailable.")
        return PurchasesView(suppliers=suppliers,
                             drafts=[_draft_view(request, authority, d) for d in drafts])

    @app.post("/api/v1/purchases/{draft_id}/archive", response_model=PurchaseDraftView)
    def archive_purchase(
        draft_id: UUID,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> PurchaseDraftView:
        try:
            draft = _purchases(request).archive(authority, draft_id)
        except AuthorizationDenied:
            deny_request(request, "purchases_permission_denied", 403, "Permission denied.")
        except PurchaseDraftNotFound:
            deny_request(request, "purchase_not_found", 404, "Purchase draft not found.")
        except ProcurementUnavailable:
            deny_request(request, "purchases_unavailable", 503, "Purchases unavailable.")
        return _draft_view(request, authority, draft)

    def _shop_profile(request: Request, authority: TenantAuthority):
        loader = _services(request).profile
        if loader is None:
            return None
        try:
            return loader(authority)
        except Exception:  # noqa: BLE001 - the profile only adds the shop heading
            return None

    @app.get("/api/v1/invoices", response_model=InvoiceList)
    def list_invoices(
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> InvoiceList:
        reader = request.app.state.invoice_list_reader
        if reader is None:
            try:
                reader = database_invoice_list_reader(create_database_engine())
            except RuntimeError:
                deny_request(request, "invoices_configuration", 503, "Invoices unavailable.")
            request.app.state.invoice_list_reader = reader
        today = business_date()
        try:
            rows = reader(authority, today)
        except AuthorizationDenied:
            deny_request(request, "invoices_permission_denied", 403, "Permission denied.")
        except InvoicesUnavailable:
            deny_request(request, "invoices_unavailable", 503, "Invoices unavailable.")
        return InvoiceList(reference_date=today.isoformat(), invoices=rows)

    @app.get("/api/v1/invoices/{order_key}", response_model=InvoiceView)
    def get_invoice(
        order_key: str,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> InvoiceView:
        if not order_key or len(order_key) > 120:
            deny_request(request, "invoice_not_found", 404, "Invoice not found.")
        reader = _services(request).invoices
        if reader is None:
            deny_request(request, "invoices_configuration", 503, "Invoices unavailable.")
        try:
            invoice = reader(authority, order_key)
        except AuthorizationDenied:
            deny_request(request, "invoices_permission_denied", 403, "Permission denied.")
        except InvoicesUnavailable:
            deny_request(request, "invoices_unavailable", 503, "Invoices unavailable.")
        if invoice is None:
            deny_request(request, "invoice_not_found", 404, "Invoice not found.")
        return InvoiceView(**invoice.model_dump(),
                           text=invoice_as_text(invoice, _shop_profile(request, authority)))

    @app.get("/api/v1/appointments", response_model=AppointmentsView)
    def list_appointments(
        request: Request,
        days: int = Query(default=14, ge=1, le=60),
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> AppointmentsView:
        reader = _services(request).schedule
        if reader is None:
            deny_request(request, "appointments_configuration", 503, "Appointments unavailable.")
        start = business_date()
        try:
            schedule = reader(authority, start, start + timedelta(days=days - 1))
        except AuthorizationDenied:
            deny_request(request, "appointments_permission_denied", 403, "Permission denied.")
        except BookingsUnavailable:
            deny_request(request, "appointments_unavailable", 503, "Appointments unavailable.")
        return AppointmentsView(
            reference_date=start.isoformat(), shop_hours=HOURS_TEXT, services=schedule.services,
            appointments=[AppointmentRow(**local_view(a)) for a in schedule.appointments])

    def _profiles(request: Request) -> ProfileStore:
        store = request.app.state.profile_store
        if store is None:
            try:
                store = DatabaseProfileStore(create_database_engine())
            except RuntimeError:
                deny_request(request, "profile_configuration", 503, "Business profile unavailable.")
            request.app.state.profile_store = store
        return store

    def _can_edit_profile(authority: TenantAuthority) -> bool:
        try:
            require_permission(authority, Permission.WORKSPACE_UPDATE)
        except AuthorizationDenied:
            return False
        return True

    @app.get("/api/v1/business-profile", response_model=ProfileView)
    def get_business_profile(
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> ProfileView:
        try:
            profile = _profiles(request).get(authority)
        except AuthorizationDenied:
            deny_request(request, "profile_permission_denied", 403, "Permission denied.")
        except ProfileUnavailable:
            deny_request(request, "profile_unavailable", 503, "Business profile unavailable.")
        return ProfileView(profile=profile, can_edit=_can_edit_profile(authority))

    @app.put("/api/v1/business-profile", response_model=ProfileView)
    def save_business_profile(
        body: BusinessProfileInput,
        request: Request,
        authority: TenantAuthority = Depends(require_tenant_authority),
    ) -> ProfileView:
        try:
            profile = _profiles(request).save(authority, body, request.state.correlation_id)
        except AuthorizationDenied:
            deny_request(request, "profile_permission_denied", 403, "Permission denied.")
        except ProfileUnavailable:
            deny_request(request, "profile_unavailable", 503, "Business profile unavailable.")
        return ProfileView(profile=profile, can_edit=True)

    def _pay(request: Request) -> PayServices:
        if request.app.state.pay_services is None:
            request.app.state.pay_services = pay_services_from_env()
        return request.app.state.pay_services

    app.include_router(pay_router(_pay, _proposals))

    def _workspaces(request: Request) -> WorkspaceServices:
        if request.app.state.workspace_services is None:
            request.app.state.workspace_services = workspace_services_from_env()
        return request.app.state.workspace_services

    app.include_router(workspaces_router(_workspaces))

    def _leads(request: Request) -> DatabaseLeadStore:
        store = _services(request).leads
        if store is None:
            deny_request(request, "leads_configuration", 503, "Leads unavailable.")
        return store

    app.include_router(leads_router(_leads, _proposals))

    def _inbox(request: Request) -> DatabaseInbox:
        inbox = _services(request).inbox
        if inbox is None:
            deny_request(request, "inbox_configuration", 503, "Inbox unavailable.")
        return inbox

    app.include_router(inbox_router(_inbox))
    app.include_router(next_actions_router(_services))

    def _widget(request: Request) -> WidgetServices:
        if request.app.state.widget_services is None:
            request.app.state.widget_services = widget_services_from_env()
        return request.app.state.widget_services

    app.include_router(widget_router(_widget))

    def _quotations(request: Request) -> QuotationServices:
        if request.app.state.quotation_services is None:
            request.app.state.quotation_services = quotation_services_from_env()
        return request.app.state.quotation_services

    app.include_router(quotations_router(_quotations, _proposals))

    def _customers(request: Request) -> CustomerServices:
        if request.app.state.customer_services is None:
            request.app.state.customer_services = customer_services_from_env()
        return request.app.state.customer_services

    app.include_router(customer_router(_customers))
    return app


app = create_app()
