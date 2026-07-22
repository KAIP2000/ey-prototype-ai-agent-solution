"use client";

import Keycloak from "keycloak-js";
import { FormEvent, useEffect, useMemo, useState } from "react";

type Me = { username: string; roles: string[]; allowed_actions: string[] };
type Chat = { answer: string; citations: string[]; tool_calls: string[]; trace_id: string; allowed_actions: string[] };

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
const keycloak = new Keycloak({
  url: process.env.NEXT_PUBLIC_KEYCLOAK_URL ?? "http://localhost:8080",
  realm: process.env.NEXT_PUBLIC_KEYCLOAK_REALM ?? "acme",
  clientId: process.env.NEXT_PUBLIC_KEYCLOAK_CLIENT_ID ?? "acme-frontend"
});

export default function Home() {
  const [me, setMe] = useState<Me | null>(null);
  const [message, setMessage] = useState("Show open issues for Client X");
  const [customerContext, setCustomerContext] = useState("Client X");
  const [chat, setChat] = useState<Chat | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  useEffect(() => {
    keycloak.init({ onLoad: "check-sso", pkceMethod: "S256", silentCheckSsoRedirectUri: `${window.location.origin}/silent-check-sso.html` })
      .then(async (authenticated) => { if (authenticated) await loadMe(); })
      .catch(() => setError("Unable to initialize Keycloak."));
  }, []);

  const roleLabel = useMemo(() => me?.roles.join(", ") || "not signed in", [me]);

  async function loadMe() {
    await keycloak.updateToken(30);
    const response = await fetch(`${apiUrl}/api/me`, { headers: { Authorization: `Bearer ${keycloak.token}` } });
    if (!response.ok) throw new Error("Unable to load profile");
    setMe(await response.json());
  }

  async function login() { await keycloak.login({ redirectUri: window.location.href }); }
  async function logout() { await keycloak.logout({ redirectUri: window.location.origin }); }

  async function submit(event: FormEvent) {
    event.preventDefault();
    if (!me) return;
    setLoading(true); setError("");
    try {
      await keycloak.updateToken(30);
      const response = await fetch(`${apiUrl}/api/chat`, {
        method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${keycloak.token}` },
        body: JSON.stringify({ session_id: crypto.randomUUID(), message, customer_context: customerContext || undefined })
      });
      if (!response.ok) throw new Error((await response.json()).detail || "Chat request failed");
      setChat(await response.json());
    } catch (reason) { setError(reason instanceof Error ? reason.message : "Chat request failed"); }
    finally { setLoading(false); }
  }

  return <main>
    <header><div><p className="eyebrow">ACME / CUSTOMER OPERATIONS</p><h1>Agentic Assistant</h1></div><div className="identity"><span className="badge">{roleLabel}</span>{me ? <button onClick={logout}>Log out</button> : <button onClick={login}>Log in</button>}</div></header>
    {!me ? <section className="card"><h2>Secure customer assistance</h2><p>Log in with a Keycloak demo account to access customer data and role-appropriate actions.</p><p className="hint">Demo accounts: sales.demo / demo-sales, support.demo / demo-support, admin.demo / demo-admin</p></section> : <div className="grid">
      <section className="card"><h2>Ask Acme</h2><form onSubmit={submit}><label>Customer context<input value={customerContext} onChange={(e) => setCustomerContext(e.target.value)} /></label><label>Request<textarea value={message} onChange={(e) => setMessage(e.target.value)} rows={6} /></label><button disabled={loading}>{loading ? "Working…" : "Send"}</button></form>{error && <p className="error">{error}</p>}<p className="hint">Allowed actions: {me.allowed_actions.join(", ")}</p></section>
      <section className="card answer"><h2>Answer</h2>{chat ? <><pre>{chat.answer}</pre><details><summary>Trace & citations</summary><p>Trace: <code>{chat.trace_id}</code></p><p>Citations: {chat.citations.join(", ") || "None"}</p><p>Tools: {chat.tool_calls.join(", ") || "None"}</p></details></> : <p className="hint">Your grounded response will appear here.</p>}</section>
    </div>}
  </main>;
}

