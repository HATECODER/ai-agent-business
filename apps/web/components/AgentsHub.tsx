import type { AgentCard, AgentGroup } from "@/lib/agent-types";
import { GROUP_LABELS, STATUS_LABELS } from "@/lib/agent-types";
import { Bot, CheckCircle2, Clock, ShieldCheck } from "lucide-react";

import { accountFor } from "@/lib/ui-prefs";
import { AppShell } from "./shell/AppShell";
import { MetricCard } from "./ui/EmptyState";
import { Notice, StateNotice } from "./ui/Notice";
import { PageHeader } from "./ui/PageHeader";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  agents: AgentCard[];
}

const GROUPS: AgentGroup[] = ["growth", "operations", "finance_people"];

export function AgentsHub({ workspaceName, roleLabel, state, agents }: Props) {
  const live = agents.filter(agent => agent.status !== "planned").length;
  return <AppShell active="agents" workspaceName={workspaceName} roleLabel={roleLabel} account={accountFor(state)}>
      <PageHeader icon={Bot} eyebrow="AI business team" title="Your AI Agents"
        description="Each agent answers in English, বাংলা or Banglish from your own business data. Every change waits for your approval." />
      {state === "signed_out" && <Notice tone="warning" title="Sign in required">Sign in to open your agents. <a href="/auth/login">Sign in</a></Notice>}
      {state === "denied" && <StateNotice state="denied" subject="agents" title="Agents" denied="Your account does not have access to this workspace." />}
      {(state === "unavailable" || state === "configuration") && <Notice tone="error" title="Agents unavailable">The BizPilot service could not be reached. Try again in a minute.</Notice>}
      {state === "ready" && <section className="metric-grid" aria-label="Agents summary">
        <MetricCard label="Agents ready" value={live} icon={CheckCircle2} tone="brand" />
        <MetricCard label="Coming soon" value={agents.length - live} icon={Clock} />
        <MetricCard label="Changes without approval" value={0} icon={ShieldCheck} hint="Every change waits for you" />
      </section>}
      {GROUPS.map(group => {
        const items = agents.filter(agent => agent.group === group);
        if (!items.length) return null;
        return <section key={group} className="agent-group">
          <h2>{GROUP_LABELS[group].en} <span className="bn">· {GROUP_LABELS[group].bn}</span></h2>
          <div className="agent-grid">
            {items.map(agent => {
              const body = <>
                <div className="agent-card-top"><strong>{agent.name_en}</strong><span className={`status-pill ${agent.status}`}>{STATUS_LABELS[agent.status]}</span></div>
                <span className="bn">{agent.name_bn}</span>
                <p>{agent.description}</p>
                {agent.status === "planned"
                  ? <small>Needs: {agent.data_needed}</small>
                  : !agent.available ? <small>Not available for your role.</small>
                  : agent.examples[0] ? <small>Try: “{agent.examples[0]}”</small> : null}
              </>;
              return agent.available
                ? <a key={agent.id} className="agent-card" href={`/agents/${agent.id}`}>{body}</a>
                : <div key={agent.id} className="agent-card locked" aria-disabled="true">{body}</div>;
            })}
          </div>
        </section>;
      })}
  </AppShell>;
}
