"""HTTP routes for the website chat: owner settings, and the public (no login) chat."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field

from backend.app.ai.model import ChatModel
from backend.app.api_auth import deny_request, require_tenant_authority
from backend.app.authorization import AuthorizationDenied, TenantAuthority
from backend.app.business_date import business_date
from backend.app.pay_api import SlidingWindowLimiter
from backend.app.reply_stream import stream_reply, wants_stream
from backend.app.widget import (
    KEY_PATTERN,
    MAX_MESSAGE_CHARS,
    MessageList,
    ChatReply,
    DatabaseWidgetChat,
    DatabaseWidgetSettings,
    WidgetConfig,
    WidgetRejected,
    WidgetSettings,
    WidgetSettingsInput,
    WidgetUnavailable,
    answer_visitor,
    session_hash,
    turnstile_secret,
    verify_turnstile,
    widget_model,
)


@dataclass
class WidgetServices:
    settings: DatabaseWidgetSettings
    chat: DatabaseWidgetChat
    verify_visitor: Callable[[str], bool]
    model: Callable[[], ChatModel | None]


def widget_services_from_env() -> WidgetServices:
    from backend.app.database import create_database_engine
    from backend.app.memberships import create_auth_engine

    model = widget_model()
    return WidgetServices(DatabaseWidgetSettings(create_database_engine()),
                          DatabaseWidgetChat(create_auth_engine()), verify_turnstile, lambda: model)


class SessionStart(BaseModel):
    origin: str = Field(min_length=8, max_length=200)
    turnstile_token: str = Field(min_length=1, max_length=2048)
    # The visitor's address as the web server saw it. Used only to slow down floods.
    visitor: str = Field(default="", max_length=64)


class SessionToken(BaseModel):
    token: str


class VisitorMessage(BaseModel):
    token: str = Field(min_length=22, max_length=22)
    message: str = Field(min_length=1, max_length=MAX_MESSAGE_CHARS)
    visitor: str = Field(default="", max_length=64)


class MessagesQuery(BaseModel):
    token: str = Field(min_length=22, max_length=22)
    after: int = Field(default=0, ge=0, le=100_000)


def widget_router(get_services: Callable[[Request], WidgetServices]) -> APIRouter:
    router = APIRouter()
    # Per address and per session. The caps that protect the AI budget are in the database.
    starts, sends = SlidingWindowLimiter(10, 60), SlidingWindowLimiter(10, 60)
    session_sends, reads = SlidingWindowLimiter(10, 60), SlidingWindowLimiter(40, 60)

    def _services(request: Request) -> WidgetServices:
        try:
            return get_services(request)
        except RuntimeError:
            deny_request(request, "widget_configuration", 503, "The chat is unavailable.")

    def _limit(request: Request, *checks: tuple[SlidingWindowLimiter, str]) -> None:
        if not all(limiter.allow(key) for limiter, key in checks if key):
            deny_request(request, "widget_rate_limited", 429, "Too many messages. Wait a minute and try again.")

    @router.get("/api/v1/widget-settings", response_model=WidgetSettings)
    def get_settings(request: Request,
                     authority: TenantAuthority = Depends(require_tenant_authority)) -> WidgetSettings:
        try:
            return _services(request).settings.get(authority)
        except AuthorizationDenied:
            deny_request(request, "widget_permission_denied", 403, "Permission denied.")
        except WidgetUnavailable:
            deny_request(request, "widget_unavailable", 503, "Chat settings unavailable.")

    @router.put("/api/v1/widget-settings", response_model=WidgetSettings)
    def save_settings(body: WidgetSettingsInput, request: Request,
                      authority: TenantAuthority = Depends(require_tenant_authority)) -> WidgetSettings:
        try:
            return _services(request).settings.save(authority, body, request.state.correlation_id)
        except AuthorizationDenied:
            deny_request(request, "widget_permission_denied", 403, "Only owners and admins can change the chat.")
        except WidgetRejected as error:
            deny_request(request, "widget_rejected", 409, str(error))
        except WidgetUnavailable:
            deny_request(request, "widget_unavailable", 503, "Chat settings unavailable.")

    # Public routes: no login.
    @router.get("/api/v1/public/widget/{public_key}", response_model=WidgetConfig)
    def config(public_key: str, request: Request) -> WidgetConfig:
        try:
            found = _services(request).chat.config(public_key) if KEY_PATTERN.fullmatch(public_key) else None
        except WidgetUnavailable:
            deny_request(request, "widget_unavailable", 503, "The chat is unavailable.")
        if found is None:
            deny_request(request, "widget_not_found", 404, "This chat is not available.")
        return found

    @router.post("/api/v1/public/widget/{public_key}/session", response_model=SessionToken)
    def start_session(public_key: str, body: SessionStart, request: Request) -> SessionToken:
        services = _services(request)
        if not KEY_PATTERN.fullmatch(public_key):
            deny_request(request, "widget_not_found", 404, "This chat is not available.")
        _limit(request, (starts, body.visitor))
        if not turnstile_secret() and services.verify_visitor is verify_turnstile:
            deny_request(request, "widget_configuration", 503, "The chat is unavailable.")
        if not services.verify_visitor(body.turnstile_token):
            deny_request(request, "widget_visitor_check", 403, "Please confirm you are not a robot and try again.")
        try:
            status, token = services.chat.start(public_key, body.origin.casefold())
        except WidgetUnavailable:
            deny_request(request, "widget_unavailable", 503, "The chat is unavailable.")
        if status == "origin":
            deny_request(request, "widget_origin", 403, "This chat is not allowed on this website.")
        if status != "started":
            deny_request(request, "widget_not_found", 404, "This chat is not available.")
        return SessionToken(token=token)

    @router.post("/api/v1/public/widget/session/message", response_model=ChatReply)
    def send_message(body: VisitorMessage, request: Request) -> ChatReply | StreamingResponse:
        session = session_hash(body.token)
        message = " ".join(body.message.split())
        if not message:
            deny_request(request, "widget_invalid", 422, "Write a message first.")
        _limit(request, (session_sends, session), (sends, body.visitor))
        services = _services(request)

        def answer() -> ChatReply:
            return answer_visitor(services.chat, session, message, business_date(), services.model)

        if wants_stream(request):
            return stream_reply(answer)
        try:
            return answer()
        except WidgetUnavailable:
            deny_request(request, "widget_unavailable", 503, "The chat is unavailable.")

    @router.post("/api/v1/public/widget/session/messages", response_model=MessageList)
    def read_messages(body: MessagesQuery, request: Request) -> MessageList:
        session = session_hash(body.token)
        _limit(request, (reads, session))
        try:
            messages = _services(request).chat.messages(session, body.after)
        except WidgetUnavailable:
            deny_request(request, "widget_unavailable", 503, "The chat is unavailable.")
        if messages is None:
            deny_request(request, "widget_session_expired", 404, "This chat has ended. Start a new one.")
        return messages

    return router
