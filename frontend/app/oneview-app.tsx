"use client";

import Keycloak from "keycloak-js";
import { FormEvent, useEffect, useMemo, useState } from "react";

type Me = { username: string; roles: string[]; allowed_actions: string[] };
type Chat = { answer: string; citations: string[]; tool_calls: string[]; trace_id: string };
type Workspace = "sales" | "support" | "operations";

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const keycloak = new Keycloak({
  url: process.env.NEXT_PUBLIC_KEYCLOAK_URL ?? "http://localhost:8080",
  realm: process.env.NEXT_PUBLIC_KEYCLOAK_REALM ?? "acme",
  clientId: process.env.NEXT_PUBLIC_KEYCLOAK_CLIENT_ID ?? "acme-frontend"
});

const workspaceFor = (roles: string[]): Workspace | null => {
  if (roles.includes("operations_user") || roles.includes("admin")) return "operations";
  if (roles.includes("support_user")) return "support";
  if (roles.includes("sales_user")) return "sales";
  return null;
};

const workspaceCopy: Record<Workspace, { label: string; title: string; description: string; prompts: string[] }> = {
  sales: { label: "Sales workspace", title: "Customer context for every conversation.", description: "See account health, open issues, and the context needed to move relationships forward.", prompts: ["Summarize Client X account health", "Show open issues for Client X", "What should I cover in my next customer check-in?"] },
  support: { label: "Support workspace", title: "Resolve the right issue, faster.", description: "Bring customer context, issue history, and AI-guided next steps into every support interaction.", prompts: ["Show open issues for Client X", "Summarize the latest status for Client X", "Recommend the next action for this case"] },
  operations: { label: "Operations workspace", title: "Turn operational signals into action.", description: "Coordinate customer health, incidents, and follow-through across the business from one shared view.", prompts: ["Show customer issues that need attention", "Summarize the latest status for Client X", "Recommend the next operational action"] }
};

function BrandMark() { return <div className="brand-mark" aria-hidden="true"><i /><i /><i /></div>; }

export default function OneViewApp() {
  const [me, setMe] = useState<Me | null>(null);
  const [ready, setReady] = useState(false);
  const [message, setMessage] = useState("Show open issues for Client X");
  const [customerContext, setCustomerContext] = useState("Client X");
  const [chat, setChat] = useState<Chat | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const pathWorkspace = typeof window === "undefined" ? null : window.location.pathname.match(/^\/dashboard\/(sales|support|operations)/)?.[1] as Workspace | undefined;
  const workspace = me ? workspaceFor(me.roles) : null;

  useEffect(() => {
    keycloak.init({ onLoad: "check-sso", pkceMethod: "S256", silentCheckSsoRedirectUri: `${window.location.origin}/silent-check-sso.html` })
      .then(async (authenticated) => { if (authenticated) await loadMe(); })
      .catch(() => setError("Unable to initialize secure sign-in."))
      .finally(() => setReady(true));
  }, []);

  useEffect(() => {
    if (!ready || !workspace) return;
    const destination = `/dashboard/${workspace}`;
    if (!pathWorkspace) window.location.replace(destination);
  }, [ready, workspace, pathWorkspace]);

  async function loadMe() {
    await keycloak.updateToken(30);
    const response = await fetch(`${apiUrl}/api/me`, { headers: { Authorization: `Bearer ${keycloak.token}` } });
    if (!response.ok) throw new Error("Unable to load your OneView profile.");
    setMe(await response.json());
  }
  async function login() { await keycloak.login({ redirectUri: window.location.origin }); }
  async function logout() { await keycloak.logout({ redirectUri: window.location.origin }); }
  async function submit(event: FormEvent) {
    event.preventDefault(); if (!me) return;
    setLoading(true); setError("");
    try {
      await keycloak.updateToken(30);
      const response = await fetch(`${apiUrl}/api/chat`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${keycloak.token}` }, body: JSON.stringify({ session_id: crypto.randomUUID(), message, customer_context: customerContext || undefined }) });
      if (!response.ok) throw new Error((await response.json()).detail || "OneView could not complete that request.");
      setChat(await response.json());
    } catch (reason) { setError(reason instanceof Error ? reason.message : "OneView could not complete that request."); }
    finally { setLoading(false); }
  }

  if (!ready) return <main className="loading-screen"><BrandMark /><p>Opening OneView…</p></main>;
  if (!me) return <Landing login={login} error={error} />;
  if (!workspace) return <main className="loading-screen"><BrandMark /><h1>OneView access unavailable</h1><p>Your account does not have an assigned OneView workspace. Please contact ACME Operations.</p><button onClick={logout}>Sign out</button></main>;
  if (pathWorkspace && pathWorkspace !== workspace) return <main className="loading-screen"><BrandMark /><h1>Redirecting to your workspace…</h1></main>;
  return <WorkspaceView workspace={workspace} me={me} message={message} setMessage={setMessage} customerContext={customerContext} setCustomerContext={setCustomerContext} chat={chat} loading={loading} error={error} submit={submit} logout={logout} />;
}

function Landing({ login, error }: { login: () => void; error: string }) {
  return <main className="landing"><nav><div className="brand"><BrandMark /><span>OneView</span></div><span className="company">ACME <b>Operations</b></span></nav><section className="hero"><p className="eyebrow">THE OPERATIONAL INTELLIGENCE PLATFORM</p><h1>One view.<br /><em>Every customer.</em><br />Every action.</h1><p className="hero-copy">OneView brings customer accounts, live issues, and AI-guided next actions into one intelligent workspace for ACME teams.</p><button className="login-button" onClick={login}>Sign in to OneView <span>→</span></button>{error && <p className="error">{error}</p>}<p className="secure-note">Secure access for ACME Operations employees</p></section><section className="pillars"><div><span>01</span><h2>Unified visibility</h2><p>Customer data, issues, contracts, and account health in one place.</p></div><div><span>02</span><h2>AI intelligence</h2><p>Ask naturally. Get grounded summaries and recommended actions.</p></div><div><span>03</span><h2>Built for action</h2><p>A shared operational view for Sales, Support, and Operations.</p></div></section><footer><span>Built by ACME&apos;s Forward Deployed Engineering team</span><span>© ACME Operations</span></footer></main>;
}

function WorkspaceView(props: { workspace: Workspace; me: Me; message: string; setMessage: (value: string) => void; customerContext: string; setCustomerContext: (value: string) => void; chat: Chat | null; loading: boolean; error: string; submit: (event: FormEvent) => void; logout: () => void }) {
  const { workspace, me, message, setMessage, customerContext, setCustomerContext, chat, loading, error, submit, logout } = props;
  const copy = workspaceCopy[workspace];
  const roleLabel = useMemo(() => copy.label, [copy.label]);
  return <main className="app-shell"><header className="app-header"><a className="brand" href={`/dashboard/${workspace}`}><BrandMark /><span>OneView</span></a><div className="header-actions"><span className="workspace-tag">{roleLabel}</span><span className="user-name">{me.username}</span><button className="text-button" onClick={logout}>Sign out</button></div></header><div className="app-layout"><aside><p className="eyebrow">YOUR WORKSPACE</p><a className="nav-active" href={`/dashboard/${workspace}`}>Overview</a><a href="#assistant">AI Assistant</a><a href="#activity">Customer activity</a><div className="aside-footer">ACME Operations<br /><span>Operational intelligence</span></div></aside><section className="workspace"><p className="eyebrow">{copy.label}</p><h1>{copy.title}</h1><p className="workspace-copy">{copy.description}</p><div className="stat-grid"><article><span>LIVE VIEW</span><strong>Customer intelligence</strong><p>Account context and customer health, ready when you need it.</p></article><article><span>AI READY</span><strong>Ask OneView</strong><p>Summaries and recommended next actions grounded in your data.</p></article><article><span>ROLE ACCESS</span><strong>{me.allowed_actions.length} capabilities</strong><p>Permissions are managed through your ACME identity.</p></article></div><section id="assistant" className="assistant-panel"><div><p className="eyebrow">ONEVIEW AI ASSISTANT</p><h2>What can I help you move forward?</h2></div><form onSubmit={submit}><label>Customer context<input value={customerContext} onChange={(event) => setCustomerContext(event.target.value)} /></label><label>Ask OneView<textarea value={message} onChange={(event) => setMessage(event.target.value)} rows={4} /></label><div className="prompt-row">{copy.prompts.map((prompt) => <button type="button" className="prompt" key={prompt} onClick={() => setMessage(prompt)}>{prompt}</button>)}</div><button disabled={loading}>{loading ? "Working…" : "Ask OneView →"}</button></form>{error && <p className="error">{error}</p>}{chat && <article id="activity" className="answer"><p className="eyebrow">RESPONSE</p><pre>{chat.answer}</pre><details><summary>Sources and request details</summary><p>Trace: <code>{chat.trace_id}</code></p><p>Citations: {chat.citations.join(", ") || "None"}</p></details></article>}</section></section></div></main>;
}
