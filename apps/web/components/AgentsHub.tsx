import type { AgentCard, AgentGroup } from "@/lib/agent-types";
import { GROUP_LABELS, STATUS_LABELS } from "@/lib/agent-types";
import { AppSidebar } from "./AppSidebar";

interface Props {
  workspaceName: string;
  roleLabel: string;
  state: "configuration" | "signed_out" | "denied" | "unavailable" | "ready";
  agents: AgentCard[];
}

const GROUPS: AgentGroup[] = ["growth", "operations", "finance_people"];

export function AgentsHub({ workspaceName, roleLabel, state, agents }: Props) {
  const live = agents.filter(agent => agent.status !== "planned").length;
  return <div className="app-shell">
    <AppSidebar active="agents" workspaceName={workspaceName} roleLabel={roleLabel} />
    <main className="main-content">
      <header className="page-header">
        <div>
          <span className="eyebrow">AI business team</span>
          <h1>Your AI Agents</h1>
          <p>Each agent answers in English, বাংলা or Banglish from your own business data. Every change waits for your approval.</p>
        </div>
        {state === "ready" && <a className="secondary-button" href="/auth/logout">Sign out</a>}
      </header>
      {state === "signed_out" && <section className="notice warning"><strong>Sign in required</strong><span>Sign in to open your agents. <a href="/auth/login">Sign in</a></span></section>}
      {state === "denied" && <section className="notice warning"><strong>Access denied</strong><span>Your account does not have access to this workspace. <a href="/start">Choose another workspace</a></span></section>}
      {(state === "unavailable" || state === "configuration") && <section className="notice error"><strong>Agents unavailable</strong><span>The BizPilot service could not be reached. Try again in a minute.</span></section>}
      {state === "ready" && <section className="metric-grid">
        <div className="metric-card"><span>Agents ready</span><strong>{live}</strong></div>
        <div className="metric-card"><span>Coming soon</span><strong>{agents.length - live}</strong></div>
        <div className="metric-card"><span>Changes without approval</span><strong>0</strong></div>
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
    </main>
  </div>;
}
