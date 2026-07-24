"use client";

import Keycloak from "keycloak-js";
import { FormEvent, useEffect, useMemo, useState } from "react";
import DevDashboard from "./dev-dashboard";

type Me = { username: string; roles: string[]; allowed_actions: string[] };
type Approval = {
  id: number; kind: "customer_outreach" | "escalation"; customer_id: number;
  created_by: string; payload: Record<string, unknown>;
  status: "pending" | "approved" | "rejected" | "changes_requested";
  reviewed_by?: string | null; review_note?: string | null;
};
type Chat = {
  answer: string; citations: string[]; tool_calls: string[]; trace_id: string;
  skill_name?: string | null; structured_result?: Record<string, unknown> | null;
  execution_id?: number | null; duration_ms?: number | null; approval?: Approval | null;
};
type Workspace = "sales" | "support" | "operations";
type ApprovalAction = "approve" | "reject" | "request_changes" | "edit";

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
  sales: { label: "Sales workspace", title: "Customer context for every conversation.", description: "See account health, open issues, and the context needed to move relationships forward.", prompts: ["Show the Customer 360 view for Client X", "Update issue #2 to resolved with note: Customer confirmed recovery", "Create a next action for issue #2: Schedule the RCA review"] },
  support: { label: "Support workspace", title: "Resolve the right issue, faster.", description: "Bring customer context, issue history, and AI-guided next steps into every support interaction.", prompts: ["Triage issue #2", "Update issue #2 to in progress with note: Investigation is continuing", "Create a next action for issue #2: Schedule the RCA review"] },
  operations: { label: "Operations workspace", title: "Turn operational signals into action.", description: "Coordinate customer health, incidents, and follow-through across the business from one shared view.", prompts: ["Update issue #2 to in progress with note: Executive response is coordinated", "Create a next action for issue #2: Schedule the RCA review", "Create an escalation approval plan for Client X"] }
};

async function apiErrorMessage(response: Response): Promise<string> {
  const fallback = "OneView could not complete that request.";
  const body = await response.text();
  if (!body) return fallback;

  try {
    const payload: unknown = JSON.parse(body);
    if (typeof payload === "object" && payload !== null && "detail" in payload) {
      const detail = payload.detail;
      if (typeof detail === "string" && detail.trim()) return detail;
      if (Array.isArray(detail)) {
        const messages = detail
          .map((item) => typeof item === "object" && item !== null && "msg" in item && typeof item.msg === "string" ? item.msg : null)
          .filter((message): message is string => Boolean(message));
        if (messages.length) return messages.join(" ");
      }
    }
    if (typeof payload === "object" && payload !== null && "message" in payload && typeof payload.message === "string" && payload.message.trim()) return payload.message;
  } catch {
    if (!body.trimStart().startsWith("<")) return body.trim();
  }

  return fallback;
}

function BrandMark() { return <div className="brand-mark" aria-hidden="true"><i /><i /><i /></div>; }

export default function OneViewApp() {
  const [me, setMe] = useState<Me | null>(null);
  const [ready, setReady] = useState(false);
  const [message, setMessage] = useState("Show open issues for Client X");
  const [customerContext, setCustomerContext] = useState("Client X");
  const [chat, setChat] = useState<Chat | null>(null);
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [approvalAction, setApprovalAction] = useState<ApprovalAction | null>(null);
  const [feedbackNotice, setFeedbackNotice] = useState("");
  const isDevPath = typeof window !== "undefined" && window.location.pathname === "/dashboard/dev";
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
    if (isDevPath && me?.roles.includes("admin")) return;
    const destination = `/dashboard/${workspace}`;
    if (!pathWorkspace) window.location.replace(destination);
  }, [ready, workspace, pathWorkspace, isDevPath, me]);

  async function loadMe() {
    await keycloak.updateToken(30);
    const response = await fetch(`${apiUrl}/api/me`, { headers: { Authorization: `Bearer ${keycloak.token}` } });
    if (!response.ok) throw new Error("Unable to load your OneView profile.");
    setMe(await response.json());
  }
  async function login() { await keycloak.login({ redirectUri: window.location.origin }); }
  async function logout() { await keycloak.logout({ redirectUri: window.location.origin }); }
  async function accessToken(): Promise<string> {
    await keycloak.updateToken(30);
    if (!keycloak.token) throw new Error("Your session has expired.");
    return keycloak.token;
  }
  async function submit(event: FormEvent) {
    event.preventDefault(); if (!me) return;
    setLoading(true); setError(""); setChat(null);
    try {
      await keycloak.updateToken(30);
      const response = await fetch(`${apiUrl}/api/chat`, { method: "POST", headers: { "Content-Type": "application/json", Authorization: `Bearer ${keycloak.token}` }, body: JSON.stringify({ session_id: crypto.randomUUID(), message, customer_context: customerContext || undefined }) });
      if (!response.ok) throw new Error(await apiErrorMessage(response));
      setChat(await response.json());
    } catch (reason) { setError(reason instanceof Error ? reason.message : "OneView could not complete that request."); }
    finally { setLoading(false); }
  }
  async function transitionApproval(action: ApprovalAction, options?: { reviewNote?: string; payload?: Record<string, unknown> }): Promise<boolean> {
    if (!chat?.approval) return false;
    setApprovalAction(action); setError("");
    try {
      await keycloak.updateToken(30);
      const response = await fetch(`${apiUrl}/api/approvals/${chat.approval.id}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${keycloak.token}` },
        body: JSON.stringify({ action, review_note: options?.reviewNote, payload: options?.payload })
      });
      if (!response.ok) throw new Error(await apiErrorMessage(response));
      const approval = await response.json() as Approval;
      setChat((current) => current ? {
        ...current,
        approval,
        structured_result: current.structured_result ? { ...current.structured_result, approval } : current.structured_result
      } : current);
      return true;
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to update approval.");
      return false;
    } finally { setApprovalAction(null); }
  }
  async function submitFeedback(rating: "up" | "down" | "flag") {
    if (!chat) return;
    const reason = rating === "flag"
      ? window.prompt("What was wrong with this response?")?.trim() ?? ""
      : "";
    if (rating === "flag" && !reason) return;
    setError(""); setFeedbackNotice("");
    try {
      const response = await fetch(`${apiUrl}/api/feedback/${encodeURIComponent(chat.trace_id)}`, {
        method: "POST",
        headers: { "Content-Type": "application/json", Authorization: `Bearer ${await accessToken()}` },
        body: JSON.stringify({ rating, reason }),
      });
      if (!response.ok) throw new Error(await apiErrorMessage(response));
      setFeedbackNotice(rating === "up" ? "Thanks for the feedback." : "Sent to the admin Evaluation Center.");
    } catch (reasonValue) {
      setError(reasonValue instanceof Error ? reasonValue.message : "Unable to save feedback.");
    }
  }

  if (!ready) return <main className="loading-screen"><BrandMark /><p>Opening OneView…</p></main>;
  if (!me) return <Landing login={login} error={error} />;
  if (!workspace) return <main className="loading-screen"><BrandMark /><h1>OneView access unavailable</h1><p>Your account does not have an assigned OneView workspace. Please contact ACME Operations.</p><button onClick={logout}>Sign out</button></main>;
  if (isDevPath && me.roles.includes("admin")) return <DevDashboard username={me.username} token={accessToken} logout={logout} />;
  if (isDevPath) return <main className="loading-screen"><BrandMark /><h1>Redirecting to your workspace…</h1></main>;
  if (pathWorkspace && pathWorkspace !== workspace) return <main className="loading-screen"><BrandMark /><h1>Redirecting to your workspace…</h1></main>;
  return <WorkspaceView workspace={workspace} me={me} message={message} setMessage={setMessage} customerContext={customerContext} setCustomerContext={setCustomerContext} chat={chat} loading={loading} approvalAction={approvalAction} error={error} feedbackNotice={feedbackNotice} submit={submit} submitFeedback={submitFeedback} transitionApproval={transitionApproval} logout={logout} />;
}

function Landing({ login, error }: { login: () => void; error: string }) {
  return <main className="landing"><nav><div className="brand"><BrandMark /><span>OneView</span></div><span className="company">ACME <b>Operations</b></span></nav><section className="hero"><p className="eyebrow">THE OPERATIONAL INTELLIGENCE PLATFORM</p><h1>One view.<br /><em>Every customer.</em><br />Every action.</h1><p className="hero-copy">OneView brings customer accounts, live issues, and AI-guided next actions into one intelligent workspace for ACME teams.</p><button className="login-button" onClick={login}>Sign in to OneView <span>→</span></button>{error && <p className="error">{error}</p>}<p className="secure-note">Secure access for ACME Operations employees</p></section><section className="pillars"><div><span>01</span><h2>Unified visibility</h2><p>Customer data, issues, contracts, and account health in one place.</p></div><div><span>02</span><h2>AI intelligence</h2><p>Ask naturally. Get grounded summaries and recommended actions.</p></div><div><span>03</span><h2>Built for action</h2><p>A shared operational view for Sales, Support, and Operations.</p></div></section><footer><span>Built by ACME&apos;s Forward Deployed Engineering team</span><span>© ACME Operations</span></footer></main>;
}

function WorkspaceView(props: { workspace: Workspace; me: Me; message: string; setMessage: (value: string) => void; customerContext: string; setCustomerContext: (value: string) => void; chat: Chat | null; loading: boolean; approvalAction: ApprovalAction | null; error: string; feedbackNotice: string; submit: (event: FormEvent) => void; submitFeedback: (rating: "up" | "down" | "flag") => Promise<void>; transitionApproval: (action: ApprovalAction, options?: { reviewNote?: string; payload?: Record<string, unknown> }) => Promise<boolean>; logout: () => void }) {
  const { workspace, me, message, setMessage, customerContext, setCustomerContext, chat, loading, approvalAction, error, feedbackNotice, submit, submitFeedback, transitionApproval, logout } = props;
  const copy = workspaceCopy[workspace];
  const roleLabel = useMemo(() => copy.label, [copy.label]);
  return <main className="app-shell"><header className="app-header"><a className="brand" href={`/dashboard/${workspace}`}><BrandMark /><span>OneView</span></a><div className="header-actions">{me.roles.includes("admin") && <a className="dev-header-link" href="/dashboard/dev">Dev control</a>}<span className="workspace-tag">{roleLabel}</span><span className="user-name">{me.username}</span><button className="text-button" onClick={logout}>Sign out</button></div></header><div className="app-layout"><aside><p className="eyebrow">YOUR WORKSPACE</p><a className="nav-active" href={`/dashboard/${workspace}`}>Overview</a><a href="#assistant">AI Assistant</a><a href="#activity">Customer activity</a>{me.roles.includes("admin") && <a href="/dashboard/dev">Dev control plane</a>}<div className="aside-footer">ACME Operations<br /><span>Operational intelligence</span></div></aside><section className="workspace"><p className="eyebrow">{copy.label}</p><h1>{copy.title}</h1><p className="workspace-copy">{copy.description}</p><div className="stat-grid"><article><span>LIVE VIEW</span><strong>Customer intelligence</strong><p>Account context and customer health, ready when you need it.</p></article><article><span>AI READY</span><strong>Ask OneView</strong><p>Summaries and recommended next actions grounded in your data.</p></article><article><span>ROLE ACCESS</span><strong>{me.allowed_actions.length} capabilities</strong><p>Permissions are managed through your ACME identity.</p></article></div><section id="assistant" className="assistant-panel"><div><p className="eyebrow">ONEVIEW AI ASSISTANT</p><h2>What can I help you move forward?</h2></div><form onSubmit={submit}><label>Customer context<input value={customerContext} onChange={(event) => setCustomerContext(event.target.value)} /></label><label>Ask OneView<textarea value={message} onChange={(event) => setMessage(event.target.value)} rows={4} /></label><div className="prompt-row">{copy.prompts.map((prompt) => <button type="button" className="prompt" key={prompt} onClick={() => setMessage(prompt)}>{prompt}</button>)}</div><button disabled={loading}>{loading ? "Working…" : "Ask OneView →"}</button></form>{error && <p className="error" role="alert">{error}</p>}{chat && <article id="activity" className="answer"><p className="eyebrow">RESPONSE</p><pre>{chat.answer}</pre>{chat.structured_result && <StructuredResult result={chat.structured_result} />}{chat.approval && <ApprovalPanel approval={chat.approval} canEdit={chat.approval.created_by === me.username || me.roles.includes("admin")} canReview={me.allowed_actions.includes("review_approval")} activeAction={approvalAction} transition={transitionApproval} />}{chat.execution_id && <details><summary>Execution history and request details</summary><p>Status: <b>Successful</b></p><p>Skill: <code>{chat.skill_name}</code></p><p>Execution: <code>#{chat.execution_id}</code> · {chat.duration_ms ?? 0} ms</p><p>LangSmith trace: <code>{chat.trace_id}</code></p><p>Tools: {chat.tool_calls.join(", ") || "None"}</p><p>Citations: {chat.citations.join(", ") || "None"}</p></details>}{!me.roles.includes("admin") && <div className="response-feedback"><span>Was this response useful?</span><button aria-label="Helpful response" onClick={() => submitFeedback("up")}>👍</button><button aria-label="Unhelpful response" onClick={() => submitFeedback("down")}>👎</button><button onClick={() => submitFeedback("flag")}>Flag response</button>{feedbackNotice && <small>{feedbackNotice}</small>}</div>}</article>}</section></section></div></main>;
}

function StructuredResult({ result }: { result: Record<string, unknown> }) {
  const score = typeof result.score === "number" ? result.score : null;
  const classification = typeof result.classification === "string" ? result.classification : null;
  const factors = Array.isArray(result.factors) ? result.factors as Array<Record<string, unknown>> : [];
  if (score !== null) return <section className="structured-card"><div className={`health-score ${classification ?? ""}`}><strong>{score}</strong><span>/100 · {classification}</span></div>{factors.length > 0 && <ul>{factors.map((factor, index) => <li key={index}><span>{String(factor.detail ?? factor.factor)}</span><b>-{String(factor.penalty)}</b></li>)}</ul>}</section>;
  if (typeof result.risk_level === "string" && typeof result.recommended_next_action === "string") {
    const missing = Array.isArray(result.missing_information) ? result.missing_information.map(String) : [];
    return <section className="structured-card escalation-result">
      <div><span>RISK LEVEL</span><strong className={`risk-value ${result.risk_level}`}>{result.risk_level}</strong></div>
      <div><span>RECOMMENDED NEXT ACTION</span><p>{result.recommended_next_action}</p></div>
      <div><span>MISSING INFORMATION</span><p>{missing.length ? missing.join(", ") : "None"}</p></div>
    </section>;
  }
  return <details className="structured-card"><summary>Structured skill result</summary><pre>{JSON.stringify(result, null, 2)}</pre></details>;
}

function ApprovalPanel({ approval, canEdit, canReview, activeAction, transition }: { approval: Approval; canEdit: boolean; canReview: boolean; activeAction: ApprovalAction | null; transition: (action: ApprovalAction, options?: { reviewNote?: string; payload?: Record<string, unknown> }) => Promise<boolean> }) {
  const [draft, setDraft] = useState<Record<string, unknown>>(approval.payload);
  const [reviewNote, setReviewNote] = useState("");
  const [localError, setLocalError] = useState("");
  const isFinal = approval.status === "approved" || approval.status === "rejected";
  const isBusy = activeAction !== null;
  const canDecide = canReview || canEdit;
  const hasChanges = JSON.stringify(draft) !== JSON.stringify(approval.payload);
  const needsRevision = approval.status === "changes_requested";

  useEffect(() => {
    setDraft(approval.payload);
    setReviewNote("");
    setLocalError("");
  }, [approval]);

  function updateField(key: string, value: unknown) {
    setDraft((current) => ({ ...current, [key]: value }));
  }

  function validateDraft(): boolean {
    if (approval.kind === "customer_outreach") {
      if (!String(draft.to ?? "").trim() || !String(draft.subject ?? "").trim() || !String(draft.body ?? "").trim()) {
        setLocalError("Recipient, subject, and message are required before saving.");
        return false;
      }
    }
    if (approval.kind === "escalation") {
      const plan = Array.isArray(draft.plan) ? draft.plan.filter((item) => String(item).trim()) : [];
      if (!plan.length) {
        setLocalError("Add at least one escalation action before saving.");
        return false;
      }
    }
    setLocalError("");
    return true;
  }

  async function saveDraft() {
    if (!validateDraft()) return;
    await transition("edit", { payload: draft });
  }

  async function decide(action: "approve" | "reject" | "request_changes") {
    if (action !== "approve" && !reviewNote.trim()) {
      setLocalError("Add a reviewer note so the requester knows what to do next.");
      return;
    }
    setLocalError("");
    const succeeded = await transition(action, { reviewNote: reviewNote.trim() || undefined });
    if (succeeded) setReviewNote("");
  }

  const step = approval.status === "pending" ? 2 : approval.status === "changes_requested" ? 1 : 3;
  const guidance = approval.status === "pending"
    ? canDecide
      ? { title: "Review and decide", detail: "Check the content below, make any necessary edits, then approve it or return clear feedback." }
      : { title: "Waiting for human review", detail: canEdit ? "You can improve and save the draft while an Operations or Admin reviewer prepares a decision." : "An Operations or Admin reviewer must make the final decision." }
    : needsRevision
      ? { title: "Update and resubmit", detail: canEdit ? "Address the reviewer feedback, save the revised draft, and it will return to review." : "The content owner must address the reviewer feedback and resubmit this request." }
      : approval.status === "approved"
        ? approval.kind === "customer_outreach"
          ? { title: "Final decision: Approved", detail: String(approval.payload.delivery_message ?? "Email sent to the customer.") }
          : { title: "Final decision: Approved", detail: String(approval.payload.execution_message ?? "Escalation initiated.") }
        : { title: "Request closed", detail: "This request was rejected. Create a new proposal if the work should continue." };
  return <section className="approval-card" aria-labelledby={`approval-${approval.id}-title`}>
    <header className="approval-header">
      <div><p className="eyebrow">HUMAN-IN-THE-LOOP WORKSPACE</p><h3 id={`approval-${approval.id}-title`}>{approval.kind === "customer_outreach" ? "Customer outreach review" : "Escalation plan review"}</h3><p>Request #{approval.id} · Created by {approval.created_by}</p></div>
      <span className={`approval-status ${approval.status}`}>{approval.status.replaceAll("_", " ")}</span>
    </header>

    <ol className="approval-progress" aria-label="Approval progress">
      <li className={step >= 1 ? "complete" : ""}><span>1</span><div><b>Prepare</b><small>{needsRevision ? "Revision required" : "Draft ready"}</small></div></li>
      <li className={step >= 2 ? "complete" : ""}><span>2</span><div><b>Human review</b><small>{approval.status === "pending" ? "Decision required" : "Review captured"}</small></div></li>
      <li className={step >= 3 ? `complete ${approval.status}` : ""}><span>3</span><div><b>Final decision</b><small>{isFinal ? approval.status : "Not decided"}</small></div></li>
    </ol>

    {approval.review_note && <div className="review-note-banner"><span aria-hidden="true">!</span><div><b>Reviewer feedback</b><p>{approval.review_note}</p>{approval.reviewed_by && <small>From {approval.reviewed_by}</small>}</div></div>}

    <div className="approval-guidance">
      <b>{guidance.title}</b>
      <p>{guidance.detail}</p>
    </div>
    {approval.status === "approved" && <div className="completion-banner" role="status">
      <span aria-hidden="true">✓</span>
      <div><b>{approval.kind === "customer_outreach" ? "Email sent" : "Escalation initiated"}</b><p>{String(approval.payload.completed_at ? `Completed ${new Date(String(approval.payload.completed_at)).toLocaleString()}` : "The approved action is complete.")}</p></div>
    </div>}

    <div className="approval-editor">
      {approval.kind === "customer_outreach"
        ? <OutreachEditor draft={draft} disabled={!canEdit || isFinal || isBusy} update={updateField} />
        : <EscalationEditor draft={draft} disabled={!canEdit || isFinal || isBusy} update={updateField} />}
    </div>

    {localError && <p className="approval-error" role="alert">{localError}</p>}

    {!isFinal && <div className="approval-control-grid">
      <div className="draft-controls">
        <div><b>Content owner</b><p>{canEdit ? hasChanges ? "You have unsaved changes." : needsRevision ? "Revise the content above and resubmit." : "Edit the content above when needed." : "Only the request creator or an admin can edit this content."}</p></div>
        {canEdit && <button type="button" className="secondary-action" disabled={isBusy || (!hasChanges && !needsRevision)} onClick={saveDraft}>{activeAction === "edit" ? "Saving…" : needsRevision ? "Save & resubmit" : "Save changes"}</button>}
      </div>
      {canDecide && approval.status === "pending" && <div className="review-controls">
        <label htmlFor={`review-note-${approval.id}`}>Reviewer note <span>{reviewNote.length}/4000</span><textarea id={`review-note-${approval.id}`} rows={3} maxLength={4000} value={reviewNote} disabled={isBusy} onChange={(event) => setReviewNote(event.target.value)} placeholder="Optional for approval; required when requesting changes or rejecting." /></label>
        <div className="decision-actions">
          <button type="button" className="approve-action" disabled={isBusy || hasChanges} onClick={() => decide("approve")}>{activeAction === "approve" ? "Approving…" : "Approve"}</button>
          <button type="button" className="changes-action" disabled={isBusy || hasChanges} onClick={() => decide("request_changes")}>{activeAction === "request_changes" ? "Sending…" : "Request changes"}</button>
          <button type="button" className="reject-action" disabled={isBusy || hasChanges} onClick={() => decide("reject")}>{activeAction === "reject" ? "Rejecting…" : "Reject"}</button>
        </div>
        {hasChanges && <small className="save-first-note">Save your edits before making a decision.</small>}
      </div>}
    </div>}
  </section>;
}

function OutreachEditor({ draft, disabled, update }: { draft: Record<string, unknown>; disabled: boolean; update: (key: string, value: unknown) => void }) {
  const polishedBody = typeof draft.polished_body === "string" ? draft.polished_body : "";
  return <div className="outreach-editor">
    <div className="editor-section-heading"><div><span>MESSAGE DETAILS</span><h4>Edit customer communication</h4></div>{polishedBody && polishedBody !== String(draft.body ?? "") && <button type="button" disabled={disabled} onClick={() => update("body", polishedBody)}>Use AI-polished version</button>}</div>
    <div className="editor-row">
      <label>Recipient<input type="email" value={String(draft.to ?? "")} disabled={disabled} onChange={(event) => update("to", event.target.value)} placeholder="customer@example.com" /></label>
      <label>Topic<input value={String(draft.topic ?? "")} disabled={disabled} onChange={(event) => update("topic", event.target.value)} /></label>
    </div>
    <label>Subject<input value={String(draft.subject ?? "")} disabled={disabled} onChange={(event) => update("subject", event.target.value)} /></label>
    <label>Message<textarea rows={9} value={String(draft.body ?? "")} disabled={disabled} onChange={(event) => update("body", event.target.value)} /></label>
  </div>;
}

function EscalationEditor({ draft, disabled, update }: { draft: Record<string, unknown>; disabled: boolean; update: (key: string, value: unknown) => void }) {
  const plan = Array.isArray(draft.plan) ? draft.plan.map(String) : [];
  const issueIds = Array.isArray(draft.active_issue_ids) ? draft.active_issue_ids.map(String).join(", ") : "None";
  const latestUpdates = Array.isArray(draft.latest_updates) ? draft.latest_updates.map(String) : [];

  function updatePlan(index: number, value: string) {
    update("plan", plan.map((item, itemIndex) => itemIndex === index ? value : item));
  }
  function removePlanItem(index: number) {
    update("plan", plan.filter((_, itemIndex) => itemIndex !== index));
  }
  return <div className="escalation-editor">
    <div className="editor-section-heading"><div><span>ESCALATION DETAILS</span><h4>Review risk and proposed actions</h4></div><label className="risk-field">Risk level<select value={String(draft.risk_level ?? "medium")} disabled={disabled} onChange={(event) => update("risk_level", event.target.value)}><option value="low">Low</option><option value="medium">Medium</option><option value="high">High</option><option value="critical">Critical</option></select></label></div>
    <div className="context-grid"><div><span>ARR</span><b>${Number(draft.arr_usd ?? 0).toLocaleString()}</b></div><div><span>ACTIVE ISSUES</span><b>{issueIds}</b></div></div>
    <fieldset disabled={disabled}><legend>Proposed escalation plan</legend><div className="plan-list">{plan.map((item, index) => <div className="plan-item" key={index}><span>{index + 1}</span><textarea rows={2} value={item} onChange={(event) => updatePlan(index, event.target.value)} aria-label={`Escalation action ${index + 1}`} /><button type="button" onClick={() => removePlanItem(index)} aria-label={`Remove escalation action ${index + 1}`}>Remove</button></div>)}</div><button type="button" className="add-plan-action" onClick={() => update("plan", [...plan, ""])}>+ Add action</button></fieldset>
    {latestUpdates.length > 0 && <details className="issue-context"><summary>Issue context used by the agent</summary><ul>{latestUpdates.map((item, index) => <li key={index}>{item}</li>)}</ul></details>}
  </div>;
}
