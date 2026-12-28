import {
  ArrowRight, BadgeCheck, Ban, Bot, Check, ChevronDown, Clock3, Database, Languages, Lock, MessageCircle,
  MessagesSquare, Search, Send, ShieldCheck, Smartphone, Sparkles, TrendingUp, Users, Wallet, Workflow, X, type LucideIcon,
} from "lucide-react";

import { CUSTOMER_SIGN_UP } from "@/lib/customer-area";
import type { LandingCopy, Lang } from "@/lib/landing-copy";
import { ThemeToggle } from "../shell/ThemeToggle";
import { LangToggle } from "./LangToggle";

const SIGN_UP = "/auth/login?screen_hint=signup&returnTo=/start";
const SIGN_IN = "/auth/login?returnTo=/start";
const STEP_ICONS: LucideIcon[] = [MessagesSquare, Search, BadgeCheck];
const GROUP_ICONS: LucideIcon[] = [TrendingUp, Workflow, Users];
const LOCAL_ICONS: LucideIcon[] = [Languages, Clock3, Wallet, MessageCircle];
const TRUST_ICONS: LucideIcon[] = [ShieldCheck, Database, Ban, Send];

function Brand() {
  return <a className="landing-brand" href="/"><span className="brand-mark" aria-hidden="true">B</span><span>BizPilot</span></a>;
}

/** A static picture of the product, built in HTML so it stays sharp and translatable. Marked as an example. */
function DemoCard({ copy }: { copy: LandingCopy["demo"] }) {
  return <figure className="demo-card" aria-label={copy.label}>
    <figcaption className="demo-label"><Sparkles size={13} aria-hidden="true" />{copy.label}</figcaption>
    <div className="demo-bubble user">{copy.question}</div>
    <div className="demo-bubble agent">
      <strong>{copy.answerTitle}</strong>
      <ul>{copy.lines.map(line => <li key={line}>{line}</li>)}</ul>
      <div className="demo-proposal">
        <span className="demo-proposal-title"><ShieldCheck size={14} aria-hidden="true" />{copy.proposal}</span>
        <span className="demo-actions" aria-hidden="true">
          <span className="demo-approve"><Check size={13} />{copy.approve}</span>
          <span className="demo-reject"><X size={13} />{copy.reject}</span>
        </span>
      </div>
      <small><Bot size={12} aria-hidden="true" />{copy.by}</small>
    </div>
  </figure>;
}

export function Landing({ lang, copy }: { lang: Lang; copy: LandingCopy }) {
  return <div className={`landing lang-${lang}`} lang={lang}>
    <a className="skip-link" href="#landing-main">{lang === "bn" ? "মূল অংশে যান" : "Skip to content"}</a>
    <header className="landing-nav">
      <Brand />
      <nav aria-label={lang === "bn" ? "পাতার অংশ" : "Page sections"} className="landing-links">
        <a href="#how">{copy.nav.how}</a><a href="#agents">{copy.nav.agents}</a><a href="#safety">{copy.nav.safety}</a><a href="#faq">{copy.nav.faq}</a>
      </nav>
      <div className="landing-nav-actions">
        <LangToggle lang={lang} label={copy.nav.language} />
        <ThemeToggle />
        <a className="ghost-button landing-signin" href={SIGN_IN}>{copy.nav.signIn}</a>
        <a className="primary-button small" href={SIGN_UP}>{copy.nav.start}</a>
      </div>
    </header>

    <main id="landing-main" tabIndex={-1}>
      <section className="hero" aria-labelledby="hero-title">
        <div className="hero-glow" aria-hidden="true" />
        <div className="hero-text">
          <span className="hero-eyebrow"><Sparkles size={14} aria-hidden="true" />{copy.hero.eyebrow}</span>
          <h1 id="hero-title">{copy.hero.title} <span className="hero-accent">{copy.hero.accent}</span></h1>
          <p className="hero-sub">{copy.hero.sub}</p>
          <div className="hero-ctas">
            <a className="primary-button large" href={SIGN_UP}>{copy.hero.primary}<ArrowRight size={18} aria-hidden="true" /></a>
            <a className="secondary-button large" href={SIGN_IN}>{copy.hero.secondary}</a>
          </div>
          <p className="hero-note"><Smartphone size={15} aria-hidden="true" />{copy.hero.note}</p>
          <p className="hero-customer">{copy.hero.customer} <a href={CUSTOMER_SIGN_UP}>{copy.hero.customerLink}</a></p>
        </div>
        <DemoCard copy={copy.demo} />
      </section>

      <section id="how" className="landing-section" aria-labelledby="how-title">
        <h2 id="how-title">{copy.steps.title}</h2>
        <p className="section-sub">{copy.steps.sub}</p>
        <ol className="how-steps">
          {copy.steps.items.map((step, i) => {
            const Icon = STEP_ICONS[i];
            return <li key={step.title} className="how-step">
              <span className="step-number" aria-hidden="true">{i + 1}</span>
              <span className="step-icon" aria-hidden="true"><Icon size={22} /></span>
              <h3>{step.title}</h3>
              <p>{step.body}</p>
            </li>;
          })}
        </ol>
      </section>

      <section id="agents" className="landing-section" aria-labelledby="agents-title">
        <h2 id="agents-title">{copy.agents.title}</h2>
        <p className="section-sub">{copy.agents.sub}</p>
        <div className="team-grid">
          {copy.agents.groups.map((group, i) => {
            const Icon = GROUP_ICONS[i];
            return <article key={group.name} className={`team-card t${i}`}>
              <span className="team-icon" aria-hidden="true"><Icon size={22} /></span>
              <h3>{group.name}</h3>
              <p>{group.blurb}</p>
              <ul className="team-agents">{group.items.map(name => <li key={name} lang="en">{name}</li>)}</ul>
            </article>;
          })}
        </div>
        <p className="team-note"><Lock size={14} aria-hidden="true" />{copy.agents.draftsOnly}</p>
      </section>

      <section className="landing-section local" aria-labelledby="local-title">
        <h2 id="local-title">{copy.local.title}</h2>
        <p className="section-sub">{copy.local.sub}</p>
        <div className="feature-grid">
          {copy.local.items.map((item, i) => {
            const Icon = LOCAL_ICONS[i];
            return <div key={item.title} className="feature"><span className="feature-icon" aria-hidden="true"><Icon size={20} /></span><h3>{item.title}</h3><p>{item.body}</p></div>;
          })}
        </div>
      </section>

      <section id="safety" className="landing-section trust" aria-labelledby="trust-title">
        <h2 id="trust-title">{copy.trust.title}</h2>
        <ul className="trust-grid">
          {copy.trust.items.map((item, i) => {
            const Icon = TRUST_ICONS[i];
            return <li key={item.title}><span className="trust-icon" aria-hidden="true"><Icon size={20} /></span><div><h3>{item.title}</h3><p>{item.body}</p></div></li>;
          })}
        </ul>
      </section>

      <section id="faq" className="landing-section faq" aria-labelledby="faq-title">
        <h2 id="faq-title">{copy.faq.title}</h2>
        <div className="faq-list">
          {copy.faq.items.map(item => <details key={item.q}>
            <summary>{item.q}<ChevronDown size={18} aria-hidden="true" /></summary>
            <p>{item.a}</p>
          </details>)}
        </div>
      </section>

      <section className="landing-cta" aria-labelledby="cta-title">
        <h2 id="cta-title">{copy.cta.title}</h2>
        <p>{copy.cta.sub}</p>
        <a className="primary-button large on-dark" href={SIGN_UP}>{copy.cta.button}<ArrowRight size={18} aria-hidden="true" /></a>
      </section>
    </main>

    <footer className="landing-footer">
      <Brand />
      <p>{copy.footer.line}</p>
      <a href={SIGN_IN}>{copy.nav.signIn}</a>
    </footer>
  </div>;
}
