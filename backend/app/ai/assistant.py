"""BizPilot Assistant: one chat box that hands each question to the right agent.

A short routing call picks one agent from those the caller may open; that agent then
answers with its own instructions and tools (``run_agent``), so numbers still come only
from verified tools and writes are still proposals. Refusals happen before any model
call. A routing answer that names no allowed agent falls back to a safe default.
"""

import json
import logging
import re
from datetime import date
from typing import Any

from backend.app.agents.registry import AgentSpec, visible_agents
from backend.app.agents.tools import AgentServices
from backend.app.ai.model import ChatModel, ChatRequest, ModelUnavailable
from backend.app.ai.policy import RunLimits, blocked_action
from backend.app.ai.runtime import AgentReply, AgentRunFailed, build_context, clean_history, run_agent
from backend.app.authorization import TenantAuthority

LOGGER = logging.getLogger("bizpilot.agents")

ASSISTANT_ID = "assistant"
FALLBACK_AGENT = "employee_assistant"
ROUTER_TURNS = 4
ROUTER_TURN_CHARS = 400

ROUTER_PROMPT = """You route a shop owner's message to exactly one BizPilot agent.
Pick the agent whose job best fits the message. For a follow-up such as "and last week?"
or "make it shorter", pick the agent that handled the previous turn.

Agents:
{agents}

Reply with JSON only, no other text: {{"agent": "<agent id>"}}"""


def routable_agents(authority: TenantAuthority) -> list[AgentSpec]:
    """Agents this caller may open, in hub order; routing never reaches any other."""
    return [agent for agent, available in visible_agents(authority) if available]


def _default(options: list[AgentSpec]) -> AgentSpec:
    return next((a for a in options if a.id == FALLBACK_AGENT), options[0])


def pick_agent(text: str, options: list[AgentSpec]) -> AgentSpec | None:
    """The agent named in the router's reply, or None. Never one outside ``options``."""
    by_id = {agent.id: agent for agent in options}
    try:
        value = json.loads(text.strip().strip("`").removeprefix("json").strip())
        chosen = by_id.get(str(value.get("agent", "")).strip()) if isinstance(value, dict) else None
        if chosen:
            return chosen
    except (ValueError, AttributeError):
        pass
    # Lenient: the first allowed id mentioned anywhere in the reply.
    hits = [(m.start(), by_id[m.group()]) for m in re.finditer(r"[a-z_]{2,40}", text.casefold())
            if m.group() in by_id]
    return min(hits, key=lambda hit: hit[0])[1] if hits else None


def route(message: str, history: list[dict[str, Any]] | None, authority: TenantAuthority,
          model: ChatModel) -> AgentSpec:
    options = routable_agents(authority)
    if not options:
        raise AgentRunFailed("Your role cannot use any BizPilot agent.")
    if len(options) == 1:
        return options[0]
    agents = "\n".join(f"- {a.id}: {a.name_en}. {a.description}" for a in options)
    recent = [{**turn, "content": turn["content"][:ROUTER_TURN_CHARS]}
              for turn in clean_history(history)[-ROUTER_TURNS:]]
    request = ChatRequest(
        messages=[{"role": "system", "content": ROUTER_PROMPT.format(agents=agents)},
                  *recent, {"role": "user", "content": message}],
        max_output_tokens=60, timeout_seconds=10,
    )
    try:
        reply = model.complete(request)
    except ModelUnavailable as error:
        LOGGER.warning("Model call failed: %s %s", error, getattr(error, "detail", ""))
        if str(error) == "RateLimitError":
            raise AgentRunFailed("The AI usage limit was reached. Please wait a minute and try again.") from None
        raise AgentRunFailed("The AI service is unavailable right now. Please try again.") from None
    return pick_agent(reply.content or "", options) or _default(options)


def run_assistant(*, message: str, history: list[dict[str, Any]] | None,
                  authority: TenantAuthority, reference_date: date, services: AgentServices,
                  model: ChatModel, limits: RunLimits) -> AgentReply:
    """Route, then answer with the chosen agent. ``reply.agent_id`` names that agent."""
    if blocked_action(message):
        options = routable_agents(authority)
        if not options:
            raise AgentRunFailed("Your role cannot use any BizPilot agent.")
        spec = _default(options)  # run_agent refuses before any model call
    else:
        spec = route(message, history, authority, model)
    context = build_context(authority, spec.id, reference_date, services)
    return run_agent(spec=spec, message=message, history=history, context=context,
                     model=model, limits=limits)
