"use client";

import { useMemo, useState } from "react";
import { ArrowRight, Lock, Search } from "lucide-react";

import type { AgentCard, AgentGroup } from "@/lib/agent-types";
import { GROUP_LABELS, STATUS_LABELS } from "@/lib/agent-types";
import { EmptyState } from "../ui/EmptyState";
import { agentIcon } from "./agentIcons";

const GROUPS: AgentGroup[] = ["growth", "revenue", "operations", "finance_people"];
type Filter = "all" | AgentGroup;

function matches(agent: AgentCard, query: string): boolean {
  if (!query) return true;
  const haystack = [agent.name_en, agent.name_bn, agent.description, ...agent.examples].join(" ").toLowerCase();
  return query.toLowerCase().split(/\s+/u).every(word => haystack.includes(word));
}

/** Searchable, filterable agent cards grouped by team. */
export function AgentDirectory({ agents }: { agents: AgentCard[] }) {
  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<Filter>("all");
  const visible = useMemo(() => agents.filter(agent => (filter === "all" || agent.group === filter) && matches(agent, query.trim())), [agents, filter, query]);

  return <>
    <div className="filters agent-toolbar">
      <label className="search-field">
        <span className="sr-only">Search agents</span>
        <input type="search" value={query} onChange={event => setQuery(event.target.value)} placeholder="Search agents: stock, invoice, post…" />
      </label>
      <div className="segmented" role="group" aria-label="Filter by team">
        {(["all", ...GROUPS] as Filter[]).map(value => <button key={value} type="button" aria-pressed={filter === value} onClick={() => setFilter(value)}>
          {value === "all" ? "All" : GROUP_LABELS[value].en}
        </button>)}
      </div>
    </div>
    {visible.length === 0 && <div className="panel"><EmptyState icon={Search} title="No agent matches">Try another word, or ask the Assistant: it picks the right agent for you.</EmptyState></div>}
    {GROUPS.map(group => {
      const items = visible.filter(agent => agent.group === group);
      if (!items.length) return null;
      return <section key={group} className="agent-group" aria-labelledby={`group-${group}`}>
        <h2 id={`group-${group}`}>{GROUP_LABELS[group].en} <span className="bn">· {GROUP_LABELS[group].bn}</span></h2>
        <div className="agent-grid">
          {items.map((agent, index) => {
            const Icon = agentIcon(agent.id);
            const body = <>
              <div className="agent-card-top">
                <span className={`agent-icon g-${agent.group}`} aria-hidden="true"><Icon size={20} /></span>
                <span className={`status-pill ${agent.status}`}>{STATUS_LABELS[agent.status]}</span>
              </div>
              <strong>{agent.name_en}</strong>
              <span className="bn">{agent.name_bn}</span>
              <p>{agent.description}</p>
              {agent.status === "planned"
                ? <small>Needs: {agent.data_needed}</small>
                : !agent.available ? <small><Lock size={12} aria-hidden="true" /> Not available for your role.</small>
                : agent.examples[0] ? <small className="agent-try">Try: “{agent.examples[0]}”</small> : null}
              {agent.available && <span className="agent-open" aria-hidden="true">Open<ArrowRight size={14} /></span>}
            </>;
            const delay = `d${Math.min(index, 8)}`;
            return agent.available
              ? <a key={agent.id} className={`agent-card ${delay}`} href={`/agents/${agent.id}`}>{body}</a>
              : <div key={agent.id} className={`agent-card locked ${delay}`} aria-disabled="true">{body}</div>;
          })}
        </div>
      </section>;
    })}
  </>;
}
