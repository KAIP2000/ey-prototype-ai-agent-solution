"use client";

import { useEffect, useMemo, useState } from "react";

type SkillConfig = {
  enabled: boolean; description: string; trigger_patterns: string[];
  prompt_template: string; allowed_tools: string[];
};
type ToolConfig = {
  enabled: boolean; timeout_seconds: number; defaults: Record<string, unknown>;
  skills: string[];
};
type RuntimeConfig = {
  prompts: { global_system: string; skill_templates: Record<string, string> };
  model: {
    provider: "gemini"; enabled: boolean; model: string; temperature: number;
    max_output_tokens: number; secret_ref: string | null;
  };
  skills: Record<string, SkillConfig>;
  mcp_servers: Record<string, {
    enabled: boolean; url: string; timeout_seconds: number; secret_ref: string | null;
  }>;
  tools: Record<string, ToolConfig>;
};
type Version = {
  id: number; version: number;
  status: "active" | "draft" | "submitted" | "eligible" | "failed" | "superseded";
  revision: number; parent_version_id?: number | null;
  configuration: RuntimeConfig; created_by: string; created_at: string; updated_at: string;
};
type Evaluation = {
  id: number; status: "queued" | "running" | "passed" | "failed" | "error";
  results?: {
    passed?: boolean; quality_passed?: boolean; latency_passed?: boolean;
    latency_delta_percent?: number; baseline_median_ms?: number;
    candidate_median_ms?: number; checks?: Array<{
      name: string; passed: boolean; median_ms?: number; detail?: string;
    }>; detail?: string;
  } | null;
};
type Candidate = {
  candidate: Version; baseline: Version;
  diff: { changed_sections: string[]; changes: Array<{ path: string; before: unknown; after: unknown }> };
  evaluation?: Evaluation | null;
};
type HumanActionEvent = {
  approval_id: number;
  skill_name: "customer_outreach_approval" | "escalation_approval";
  kind: "customer_outreach" | "escalation";
  action: "approve" | "reject" | "request_changes";
  outcome: "email_sent" | "escalation_initiated" | "rejected" | "changes_requested";
  customer_id: number; customer_name: string; requested_by: string; acted_by: string;
  occurred_at: string; recipient?: string | null; subject?: string | null;
  risk_level?: string | null;
};
type Overview = {
  active_version: Version; secret_refs: string[]; pending_candidates: number; evaluation_pass_rate: number;
  latest_latency_delta_percent?: number | null; runtime_errors: number;
  skill_usage: Array<{ skill_name: string; executions: number; average_duration_ms: number }>;
  human_actions: {
    totals: {
      emails_sent: number; escalations_initiated: number;
      rejected: number; changes_requested: number;
    };
    recent: HumanActionEvent[];
  };
  recent_audit: Array<Record<string, unknown>>;
  recent_promotions: Array<Record<string, unknown>>;
};
type QualityOverview = {
  total_evaluations: number; total_cases: number; active_baseline?: string | null;
  router_accuracy: number; skill_accuracy: number; mcp_accuracy: number;
  agent_accuracy?: number | null; agent_run_id?: number | null; agent_status?: string | null;
  dataset_count: number; flagged_responses: number; average_duration_ms: number;
  langsmith_status: string; warnings: string[];
};
type QualityRun = {
  id: number; run_type: string; status: string; layers: string[];
  summary?: Record<string, unknown> | null; created_by: string; created_at: string;
  results?: Array<Record<string, unknown>>;
};
type EvalDataset = {
  id: number; name: string; kind: string; description: string; version: number;
  entry_count: number; archived: boolean; langsmith_status: string; updated_at: string;
  entries?: Array<Record<string, unknown>>;
};
type EvalTrace = {
  id: number; trace_id: string; actor: string; prompt: string; response: Record<string, unknown>;
  router_decision: Record<string, unknown>; skill_name?: string; trajectory: string[];
  citations: string[]; duration_ms?: number; created_at: string;
};
type EvalFlag = {
  id: number; trace_id: string; prompt: string; response: Record<string, unknown>;
  user_name: string; reason: string; status: string; created_at: string;
};

const apiUrl = process.env.NEXT_PUBLIC_API_URL ?? "http://localhost:8000";
export default function DevDashboard({
  username, token, logout,
}: {
  username: string; token: () => Promise<string>; logout: () => void;
}) {
  const [overview, setOverview] = useState<Overview | null>(null);
  const [versions, setVersions] = useState<Version[]>([]);
  const [candidate, setCandidate] = useState<Candidate | null>(null);
  const [draft, setDraft] = useState<RuntimeConfig | null>(null);
  const [tab, setTab] = useState<"prompts" | "skills" | "mcp" | "tools">("prompts");
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");

  async function request<T>(path: string, init?: RequestInit): Promise<T> {
    const accessToken = await token();
    const response = await fetch(`${apiUrl}${path}`, {
      ...init,
      headers: {
        "Content-Type": "application/json",
        Authorization: `Bearer ${accessToken}`,
        ...init?.headers,
      },
    });
    if (!response.ok) {
      const body = await response.json().catch(() => ({}));
      const detail = typeof body.detail === "string"
        ? body.detail
        : Array.isArray(body.detail)
          ? body.detail.map((item: { msg?: string }) => item.msg).filter(Boolean).join("; ")
          : "";
      throw new Error(detail || `Dev control request failed (${response.status}).`);
    }
    if (response.status === 204) return undefined as T;
    if ((response.headers.get("content-type") ?? "").includes("application/json")) {
      return response.json();
    }
    return response.text() as Promise<T>;
  }

  async function loadOverview() {
    const [nextOverview, nextVersions] = await Promise.all([
      request<Overview>("/api/dev/overview"),
      request<Version[]>("/api/dev/versions"),
    ]);
    setOverview(nextOverview);
    setVersions(nextVersions);
  }

  useEffect(() => {
    loadOverview().catch((reason) => setError(reason instanceof Error ? reason.message : "Unable to load dev dashboard."));
  }, []);

  const dirty = candidate && draft
    ? JSON.stringify(candidate.candidate.configuration) !== JSON.stringify(draft)
    : false;

  async function createCandidate() {
    setBusy("create"); setError(""); setNotice("");
    try {
      const detail = await request<Candidate>("/api/dev/candidates", {
        method: "POST", body: JSON.stringify({}),
      });
      setCandidate(detail); setDraft(detail.candidate.configuration);
      setNotice(`Draft v${detail.candidate.version} created from the active configuration.`);
      await loadOverview();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to create a draft.");
    } finally { setBusy(""); }
  }

  async function openCandidate(candidateId: number) {
    setBusy("open"); setError(""); setNotice("");
    try {
      const detail = await request<Candidate>(`/api/dev/candidates/${candidateId}`);
      setCandidate(detail); setDraft(detail.candidate.configuration);
      setNotice(`Opened candidate v${detail.candidate.version}.`);
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to open the candidate.");
    } finally { setBusy(""); }
  }

  async function saveCandidate() {
    if (!candidate || !draft) return;
    setBusy("save"); setError(""); setNotice("");
    try {
      const detail = await request<Candidate>(`/api/dev/candidates/${candidate.candidate.id}`, {
        method: "PATCH",
        body: JSON.stringify({ revision: candidate.candidate.revision, configuration: draft }),
      });
      setCandidate(detail); setDraft(detail.candidate.configuration);
      setNotice("Draft saved. No regression run was triggered.");
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to save the draft.");
    } finally { setBusy(""); }
  }

  async function pollEvaluation(evaluationId: number) {
    for (let attempt = 0; attempt < 120; attempt += 1) {
      const evaluation = await request<Evaluation>(`/api/dev/evaluations/${evaluationId}`);
      setCandidate((current) => current ? { ...current, evaluation } : current);
      if (["passed", "failed", "error"].includes(evaluation.status)) {
        if (candidate) {
          const refreshed = await request<Candidate>(`/api/dev/candidates/${candidate.candidate.id}`);
          setCandidate(refreshed); setDraft(refreshed.candidate.configuration);
        }
        await loadOverview();
        return;
      }
      await new Promise((resolve) => window.setTimeout(resolve, 1500));
    }
    throw new Error("The regression run is still pending. Refresh to continue monitoring it.");
  }

  async function submitCandidate() {
    if (!candidate || dirty) return;
    setBusy("submit"); setError(""); setNotice("");
    try {
      const evaluation = await request<Evaluation>(
        `/api/dev/candidates/${candidate.candidate.id}/submit`, { method: "POST" },
      );
      setCandidate({ ...candidate, evaluation });
      setNotice("Candidate locked. The isolated regression gate is running.");
      if (["queued", "running"].includes(evaluation.status)) {
        await pollEvaluation(evaluation.id);
      } else {
        const refreshed = await request<Candidate>(`/api/dev/candidates/${candidate.candidate.id}`);
        setCandidate(refreshed); setDraft(refreshed.candidate.configuration);
        await loadOverview();
      }
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to submit the candidate.");
    } finally { setBusy(""); }
  }

  async function promoteCandidate() {
    if (!candidate) return;
    setBusy("promote"); setError(""); setNotice("");
    try {
      await request(`/api/dev/candidates/${candidate.candidate.id}/promote`, { method: "POST" });
      setNotice(`Version ${candidate.candidate.version} is active for the next request.`);
      setCandidate(null); setDraft(null);
      await loadOverview();
    } catch (reason) {
      setError(reason instanceof Error ? reason.message : "Unable to promote the candidate.");
    } finally { setBusy(""); }
  }

  function updateDraft(recipe: (copy: RuntimeConfig) => void) {
    if (!draft || candidate?.candidate.status !== "draft") return;
    const copy = structuredClone(draft);
    recipe(copy);
    setDraft(copy);
  }

  if (!overview) {
    return <main className="loading-screen"><p>{error || "Opening the OneView dev control plane…"}</p></main>;
  }

  const evaluation = candidate?.evaluation;
  const editable = candidate?.candidate.status === "draft";
  return <main className="app-shell dev-shell">
    <header className="app-header">
      <a className="brand" href="/dashboard/operations"><span className="dev-brand-icon">DV</span><span>OneView Dev</span></a>
      <div className="header-actions"><span className="workspace-tag">Admin control plane</span><span className="user-name">{username}</span><button className="text-button" onClick={logout}>Sign out</button></div>
    </header>
    <div className="app-layout">
      <aside>
        <p className="eyebrow">DEV WORKSPACE</p>
        <a className="nav-active" href="#overview">Quality overview</a>
        <a href="#configuration">Runtime configuration</a>
        <a href="#regression">Regression gate</a>
        <a href="#human-actions">Human actions</a>
        <a href="#evaluations">Evaluations</a>
        <a href="#router-evals">Router</a>
        <a href="#skill-evals">Skills</a>
        <a href="#mcp-evals">MCP</a>
        <a href="#agent-evals">Agent acceptance</a>
        <a href="#baselines">Baselines</a>
        <a href="#datasets">Datasets</a>
        <a href="#traces">Traces</a>
        <a href="#flagged">Flagged responses</a>
        <a href="#history">Version history</a>
        <a href="/dashboard/operations">← Operations workspace</a>
        <div className="aside-footer">Guarded delivery<br /><span>Every change is evaluated</span></div>
      </aside>
      <section className="dev-workspace">
        <section id="overview" className="dev-hero">
          <div><p className="eyebrow">QUALITY + OPERATIONS</p><h1>Change the agent.<br /><em>Keep the standard.</em></h1><p>Version prompts, models, skills, MCP servers, and tools—then prove every bundle before it reaches a customer request.</p></div>
          <button className="primary-dev-action" disabled={Boolean(busy) || Boolean(candidate)} onClick={createCandidate}>{busy === "create" ? "Creating…" : "Create candidate"}</button>
        </section>
        <div className="dev-metrics">
          <Metric label="ACTIVE VERSION" value={`v${overview.active_version.version}`} note={`Promoted ${new Date(overview.active_version.updated_at).toLocaleDateString()}`} />
          <Metric label="PENDING" value={String(overview.pending_candidates)} note="Draft, evaluating, or eligible" />
          <Metric label="EVAL PASS RATE" value={`${overview.evaluation_pass_rate.toFixed(0)}%`} note="Completed regression runs" />
          <Metric label="LATEST LATENCY Δ" value={overview.latest_latency_delta_percent == null ? "—" : `${overview.latest_latency_delta_percent > 0 ? "+" : ""}${overview.latest_latency_delta_percent.toFixed(1)}%`} note="Gate limit is +10%" />
          <Metric label="RUNTIME ERRORS" value={String(overview.runtime_errors)} note="Last seven days" />
        </div>

        <section id="configuration" className="dev-panel">
          <header className="dev-panel-header">
            <div><p className="eyebrow">VERSIONED BUNDLE</p><h2>{candidate ? `Candidate v${candidate.candidate.version}` : "No candidate open"}</h2><p>{candidate ? `Status: ${candidate.candidate.status} · revision ${candidate.candidate.revision} · ${candidate.diff.changes.length} change(s)` : "Clone the active version to begin a coordinated configuration change."}</p></div>
            {candidate && <div className="panel-status-actions"><span className={`gate-status ${candidate.candidate.status}`}>{candidate.candidate.status}</span><button className="text-button" onClick={() => { setCandidate(null); setDraft(null); }}>Close</button></div>}
          </header>
          {candidate && draft ? <>
            <div className="config-tabs" role="tablist">
              {(["prompts", "skills", "mcp", "tools"] as const).map((item) => <button key={item} className={tab === item ? "active" : ""} onClick={() => setTab(item)}>{item === "mcp" ? "MCP servers" : item}</button>)}
            </div>
            <div className="config-editor">
              {tab === "prompts" && <PromptModelEditor config={draft} editable={editable} update={updateDraft} secretRefs={overview.secret_refs} />}
              {tab === "skills" && <SkillsEditor config={draft} editable={editable} update={updateDraft} />}
              {tab === "mcp" && <McpEditor config={draft} editable={editable} update={updateDraft} secretRefs={overview.secret_refs} />}
              {tab === "tools" && <ToolsEditor config={draft} editable={editable} update={updateDraft} />}
            </div>
            <div className="candidate-actions">
              <div><b>{dirty ? "Unsaved changes" : "Draft matches saved revision"}</b><small>Saving does not run regression. Submitting locks the entire bundle.</small></div>
              <button className="secondary-dev-action" disabled={!editable || !dirty || Boolean(busy)} onClick={saveCandidate}>{busy === "save" ? "Saving…" : "Save draft"}</button>
              <button className="primary-dev-action" disabled={!editable || dirty || Boolean(busy)} onClick={submitCandidate}>{busy === "submit" ? "Running…" : "Submit to regression"}</button>
            </div>
          </> : <div className="dev-empty"><span>01</span><h3>Start from a known-good version</h3><p>A candidate is a complete snapshot, so coordinated changes are evaluated together and promoted atomically.</p></div>}
        </section>

        {candidate && <section id="regression" className="dev-panel gate-panel">
          <header className="dev-panel-header"><div><p className="eyebrow">REGRESSION GATE</p><h2>{evaluation ? `Run #${evaluation.id}` : "Not submitted"}</h2><p>Correctness must remain exact and median latency must stay within 10% of the active baseline.</p></div>{evaluation && <span className={`gate-status ${evaluation.status}`}>{evaluation.status}</span>}</header>
          {evaluation?.results ? <EvaluationResults evaluation={evaluation} /> : <div className="dev-empty compact"><p>{evaluation ? "The worker is running isolated seeded scenarios." : "Save the draft, then submit it to trigger the gate."}</p></div>}
          <div className="diff-block">
            <h3>Configuration diff</h3>
            {candidate.diff.changes.length ? candidate.diff.changes.map((change) => <div className="diff-row" key={change.path}><code>{change.path}</code><span>{summarize(change.before)} → {summarize(change.after)}</span></div>) : <p>No changes from the baseline.</p>}
          </div>
          {candidate.candidate.status === "eligible" && <div className="promotion-callout"><div><b>Eligible for promotion</b><p>All required checks passed. Activation is still a deliberate admin action.</p></div><button className="primary-dev-action" disabled={Boolean(busy)} onClick={promoteCandidate}>{busy === "promote" ? "Promoting…" : "Promote version"}</button></div>}
        </section>}

        <section id="human-actions" className="dev-panel human-actions-panel">
          <header className="dev-panel-header">
            <div><p className="eyebrow">ALL-TIME OUTCOMES</p><h2>Human action activity</h2><p>Completed decisions from customer outreach and escalation approval skills.</p></div>
          </header>
          <div className="human-action-metrics">
            <Metric label="EMAILS SENT" value={String(overview.human_actions.totals.emails_sent)} note="Approved outreach" />
            <Metric label="ESCALATIONS INITIATED" value={String(overview.human_actions.totals.escalations_initiated)} note="Approved escalation plans" />
            <Metric label="REJECTED" value={String(overview.human_actions.totals.rejected)} note="Closed by a reviewer" />
            <Metric label="CHANGES REQUESTED" value={String(overview.human_actions.totals.changes_requested)} note="Revision decisions" />
          </div>
          <div className="human-action-table">
            <div className="human-action-row heading"><span>Outcome</span><span>Customer</span><span>Context</span><span>Human actor</span><span>When</span></div>
            {overview.human_actions.recent.length ? overview.human_actions.recent.map((item, index) => <div className="human-action-row" key={`${item.approval_id}-${item.occurred_at}-${index}`}>
              <span><i className={`human-outcome ${item.outcome}`} />{humanActionLabel(item.outcome)}<small>Request #{item.approval_id}</small></span>
              <span><b>{item.customer_name}</b><small>Requested by {item.requested_by}</small></span>
              <span>{humanActionContext(item)}</span>
              <span>{item.acted_by}</span>
              <span>{new Date(item.occurred_at).toLocaleString()}</span>
            </div>) : <p className="human-action-empty">No human decisions have been completed yet.</p>}
          </div>
        </section>

        <div className="dev-two-column">
          <section className="dev-panel"><header className="dev-panel-header"><div><p className="eyebrow">7-DAY ACTIVITY</p><h2>Skill operations</h2></div></header><div className="usage-list">{overview.skill_usage.length ? overview.skill_usage.map((item) => <div key={item.skill_name}><code>{item.skill_name}</code><span>{item.executions} runs</span><b>{item.average_duration_ms ?? 0} ms avg</b></div>) : <p>No recent skill executions.</p>}</div></section>
          <section className="dev-panel"><header className="dev-panel-header"><div><p className="eyebrow">AUDIT TRAIL</p><h2>Recent control activity</h2></div></header><div className="audit-list">{overview.recent_audit.length ? overview.recent_audit.slice(0, 8).map((item, index) => <div key={index}><b>{String(item.action)}</b><span>{String(item.actor)} · {String(item.resource)}</span></div>) : <p>No recent audit activity.</p>}</div></section>
        </div>
        <QualityCenter request={request} notify={setNotice} fail={setError} />
        <section id="history" className="dev-panel">
          <header className="dev-panel-header"><div><p className="eyebrow">IMMUTABLE HISTORY</p><h2>Configuration versions</h2></div></header>
          <div className="version-table"><div className="version-row heading"><span>Version</span><span>Status</span><span>Author</span><span>Updated</span></div>{versions.map((version) => <div className="version-row" key={version.id}>{version.status !== "active" && version.status !== "superseded" ? <button className="version-link" disabled={Boolean(busy)} onClick={() => openCandidate(version.id)}>v{version.version}</button> : <b>v{version.version}</b>}<span><i className={`version-dot ${version.status}`} />{version.status}</span><span>{version.created_by}</span><span>{new Date(version.updated_at).toLocaleString()}</span></div>)}</div>
        </section>
        {(error || notice) && <div className={`dev-toast ${error ? "error-toast" : ""}`} role="status"><span>{error ? "!" : "✓"}</span><p>{error || notice}</p><button onClick={() => { setError(""); setNotice(""); }}>×</button></div>}
      </section>
    </div>
  </main>;
}

function Metric({ label, value, note }: { label: string; value: string; note: string }) {
  return <article><span>{label}</span><strong>{value}</strong><p>{note}</p></article>;
}

function humanActionLabel(outcome: HumanActionEvent["outcome"]) {
  return {
    email_sent: "Email sent",
    escalation_initiated: "Escalation initiated",
    rejected: "Rejected",
    changes_requested: "Changes requested",
  }[outcome];
}

function humanActionContext(item: HumanActionEvent) {
  if (item.kind === "customer_outreach") {
    return <><b>{item.subject || "Customer outreach"}</b><small>{item.recipient || "Recipient unavailable"}</small></>;
  }
  return <><b>Escalation plan</b><small>{item.risk_level ? `${item.risk_level} risk` : "Risk unavailable"}</small></>;
}

function QualityCenter({
  request, notify, fail,
}: {
  request: <T>(path: string, init?: RequestInit) => Promise<T>;
  notify: (message: string) => void; fail: (message: string) => void;
}) {
  const [quality, setQuality] = useState<QualityOverview | null>(null);
  const [runs, setRuns] = useState<QualityRun[]>([]);
  const [datasets, setDatasets] = useState<EvalDataset[]>([]);
  const [traces, setTraces] = useState<EvalTrace[]>([]);
  const [flags, setFlags] = useState<EvalFlag[]>([]);
  const [baselines, setBaselines] = useState<Array<Record<string, unknown>>>([]);
  const [selectedRun, setSelectedRun] = useState<QualityRun | null>(null);
  const [selectedDataset, setSelectedDataset] = useState<EvalDataset | null>(null);
  const [entryInputs, setEntryInputs] = useState('{"message": ""}');
  const [entryExpected, setEntryExpected] = useState("{}");
  const [newDatasetName, setNewDatasetName] = useState("");
  const [newDatasetKind, setNewDatasetKind] = useState("router");
  const [importContent, setImportContent] = useState("");
  const [importFormat, setImportFormat] = useState<"json" | "csv">("json");
  const [busy, setBusy] = useState("");

  async function load() {
    const [nextQuality, nextRuns, nextDatasets, nextTraces, nextFlags, nextBaselines] = await Promise.all([
      request<QualityOverview>("/api/dev/evaluations/summary/overview"),
      request<QualityRun[]>("/api/dev/evaluations/runs"),
      request<EvalDataset[]>("/api/dev/evaluations/datasets"),
      request<EvalTrace[]>("/api/dev/evaluations/traces"),
      request<EvalFlag[]>("/api/dev/evaluations/flags"),
      request<Array<Record<string, unknown>>>("/api/dev/evaluations/baselines"),
    ]);
    setQuality(nextQuality); setRuns(nextRuns); setDatasets(nextDatasets);
    setTraces(nextTraces); setFlags(nextFlags); setBaselines(nextBaselines);
    setSelectedRun(
      nextRuns.length
        ? await request<QualityRun>(`/api/dev/evaluations/runs/${nextRuns[0].id}`)
        : null,
    );
  }

  useEffect(() => { load().catch((reason) => fail(reason instanceof Error ? reason.message : "Unable to load Evaluation Center.")); }, []);

  async function runEvaluation() {
    setBusy("run");
    try {
      const completed = await request<QualityRun>("/api/dev/evaluations/runs", {
        method: "POST", body: JSON.stringify({ layers: ["router", "skill", "mcp"] }),
      });
      await load();
      if (completed.status === "error") {
        throw new Error(String(completed.summary?.detail ?? "Evaluation execution failed."));
      }
      notify(
        completed.status === "passed"
          ? "The 180-case evaluation passed."
          : "The evaluation completed with deterministic failures.",
      );
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Evaluation failed."); }
    finally { setBusy(""); }
  }

  async function runAgentEvaluation() {
    setBusy("agent");
    try {
      const completed = await request<QualityRun>("/api/dev/evaluations/runs", {
        method: "POST", body: JSON.stringify({ layers: ["agent"] }),
      });
      await load();
      if (completed.status === "error") {
        throw new Error(String(completed.summary?.detail ?? "Agent acceptance execution failed."));
      }
      notify(
        completed.status === "passed"
          ? "The five-case Gemini agent acceptance evaluation passed."
          : "Agent acceptance completed with failures. Inspect expected and actual results.",
      );
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Agent acceptance failed."); }
    finally { setBusy(""); }
  }

  async function inspectRun(runId: number) {
    try { setSelectedRun(await request<QualityRun>(`/api/dev/evaluations/runs/${runId}`)); }
    catch (reason) { fail(reason instanceof Error ? reason.message : "Unable to open run."); }
  }

  async function inspectDataset(datasetId: number) {
    try { setSelectedDataset(await request<EvalDataset>(`/api/dev/evaluations/datasets/${datasetId}`)); }
    catch (reason) { fail(reason instanceof Error ? reason.message : "Unable to open dataset."); }
  }

  async function createDataset() {
    if (!newDatasetName.trim()) return;
    try {
      await request("/api/dev/evaluations/datasets", {
        method: "POST", body: JSON.stringify({
          name: newDatasetName.trim(), kind: newDatasetKind, description: "Admin-created evaluation dataset",
        }),
      });
      setNewDatasetName(""); notify("Dataset created."); await load();
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Unable to create dataset."); }
  }

  async function addEntry() {
    if (!selectedDataset) return;
    try {
      await request(`/api/dev/evaluations/datasets/${selectedDataset.id}/entries`, {
        method: "POST", body: JSON.stringify({
          inputs: JSON.parse(entryInputs), expected: JSON.parse(entryExpected),
          metadata: { source: "admin" },
        }),
      });
      notify("Dataset entry added as a new version.");
      await inspectDataset(selectedDataset.id); await load();
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Entry JSON is invalid."); }
  }

  async function syncDatasets() {
    setBusy("sync");
    try {
      const result = await request<{ status: string }>("/api/dev/evaluations/sync", { method: "POST" });
      notify(`LangSmith sync: ${result.status}.`); await load();
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Sync failed."); }
    finally { setBusy(""); }
  }

  async function pullDataset() {
    if (!selectedDataset) return;
    try {
      const result = await request<{ status: string; imported: number }>(
        `/api/dev/evaluations/datasets/${selectedDataset.id}/pull`, { method: "POST" },
      );
      notify(`LangSmith pull: ${result.status}; ${result.imported} imported.`);
      await inspectDataset(selectedDataset.id); await load();
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Pull failed."); }
  }

  async function importDataset() {
    if (!selectedDataset || !importContent.trim()) return;
    try {
      const result = await request<{ imported: number }>(
        `/api/dev/evaluations/datasets/${selectedDataset.id}/import`,
        { method: "POST", body: JSON.stringify({ format: importFormat, content: importContent }) },
      );
      setImportContent(""); notify(`${result.imported} entries imported.`);
      await inspectDataset(selectedDataset.id); await load();
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Import failed."); }
  }

  async function exportDataset(format: "json" | "csv") {
    if (!selectedDataset) return;
    try {
      const payload = await request<unknown>(
        `/api/dev/evaluations/datasets/${selectedDataset.id}/export?format=${format}`,
      );
      const text = typeof payload === "string" ? payload : JSON.stringify(payload, null, 2);
      const url = URL.createObjectURL(new Blob([text], { type: format === "csv" ? "text/csv" : "application/json" }));
      const anchor = document.createElement("a");
      anchor.href = url; anchor.download = `${selectedDataset.name}.${format}`; anchor.click();
      URL.revokeObjectURL(url);
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Export failed."); }
  }

  async function archiveDataset() {
    if (!selectedDataset || !window.confirm(`Archive ${selectedDataset.name}?`)) return;
    try {
      await request(`/api/dev/evaluations/datasets/${selectedDataset.id}`, { method: "DELETE" });
      setSelectedDataset(null); notify("Dataset archived; its history remains recoverable."); await load();
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Archive failed."); }
  }

  async function dismissFlag(flagId: number) {
    try {
      await request(`/api/dev/evaluations/flags/${flagId}/dismiss`, { method: "POST" });
      notify("Flag dismissed."); await load();
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Unable to dismiss flag."); }
  }

  async function replay(traceId: string) {
    setBusy(traceId);
    try {
      await request(`/api/dev/evaluations/traces/${traceId}/replay`, { method: "POST" });
      notify("Trace replay completed against disposable fixtures.");
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Replay failed."); }
    finally { setBusy(""); }
  }

  async function addTrace(traceId: string, datasetId: number) {
    try {
      await request(`/api/dev/evaluations/traces/${traceId}/dataset`, {
        method: "POST", body: JSON.stringify({
          dataset_id: datasetId, expected: {}, metadata: { curated_by_admin: true },
        }),
      });
      notify("Trace added to the selected dataset."); await load();
    } catch (reason) { fail(reason instanceof Error ? reason.message : "Unable to add trace."); }
  }

  const layerRows = (layer: string) =>
    (selectedRun?.results ?? []).filter((row) => row.layer === layer);

  return <>
    <section id="evaluations" className="dev-panel">
      <header className="dev-panel-header"><div><p className="eyebrow">EVALUATION CENTER</p><h2>Agent quality baseline</h2><p>Deterministic Router, trajectory, output, and MCP contracts plus a real-Gemini agent acceptance layer.</p></div><div className="trace-actions"><button className="secondary-dev-action" disabled={Boolean(busy)} onClick={runAgentEvaluation}>{busy === "agent" ? "Running 5 agent cases…" : "Run agent acceptance"}</button><button className="primary-dev-action" disabled={Boolean(busy)} onClick={runEvaluation}>{busy === "run" ? "Running 180 cases…" : "Run deterministic evaluation"}</button></div></header>
      {quality ? <><div className="quality-metrics">
        <Metric label="BASELINE" value={quality.active_baseline ?? "Pending"} note={`${quality.total_cases} baseline cases · ${quality.total_evaluations} runs`} />
        <Metric label="ROUTER" value={`${quality.router_accuracy.toFixed(1)}%`} note="2-point warning threshold" />
        <Metric label="SKILLS" value={`${quality.skill_accuracy.toFixed(1)}%`} note="3-point warning threshold" />
        <Metric label="MCP" value={`${quality.mcp_accuracy.toFixed(1)}%`} note="1-point warning threshold" />
        <Metric label="AGENT" value={quality.agent_accuracy == null ? "Not run" : `${quality.agent_accuracy.toFixed(1)}%`} note={quality.agent_run_id ? `Gemini run #${quality.agent_run_id} · ${quality.agent_status}` : "5 configured-Gemini cases"} />
        <Metric label="LANGSMITH" value={quality.langsmith_status} note={`${quality.dataset_count} local datasets`} />
        <Metric label="FLAGS" value={String(quality.flagged_responses)} note={`${quality.average_duration_ms.toFixed(1)} ms average`} />
      </div>{quality.warnings.map((warning) => <p className="quality-warning" key={warning}>{warning}</p>)}</> : <div className="dev-empty compact"><p>Loading evaluation metrics…</p></div>}
      {selectedRun?.status === "error" && <p className="quality-warning">Run #{selectedRun.id} stopped after {String(selectedRun.summary?.total_cases ?? 0)} cases: {String(selectedRun.summary?.detail ?? "Evaluation execution failed.")}</p>}
      <div className="eval-data-table"><div className="eval-data-row heading"><span>Run</span><span>Type</span><span>Status</span><span>Cases</span><span>Created</span></div>{runs.map((run) => <button className="eval-data-row" key={run.id} onClick={() => inspectRun(run.id)}><b>#{run.id}</b><span>{run.run_type}</span><span className={`gate-status ${run.status}`}>{run.status}</span><span>{String(run.summary?.total_cases ?? "—")}</span><span>{new Date(run.created_at).toLocaleString()}</span></button>)}</div>
    </section>

    {(["router", "skill", "mcp", "agent"] as const).map((layer) => <section id={`${layer}-evals`} className="dev-panel" key={layer}>
      <header className="dev-panel-header"><div><p className="eyebrow">{layer.toUpperCase()} EVALUATION</p><h2>{layer === "router" ? "Selection + arguments" : layer === "skill" ? "Trajectory + output" : layer === "mcp" ? "Tool contracts" : "Configured Gemini acceptance"}</h2><p>{layer === "agent" ? "Five questions exercise real Gemini selection, grounded fixture facts, the role matrix, and next-action reasonableness." : "Select a historical run above to inspect expected and actual case results."}</p></div><span className="gate-status">{layerRows(layer).length} cases</span></header>
      <div className="case-list">{layerRows(layer).slice(0, 70).map((row, index) => <details key={String(row.id ?? index)}><summary><span className={row.status === "passed" ? "check-pass" : "check-fail"}>{row.status === "passed" ? "✓" : "×"}</span><code>{String((row.entry_metadata as Record<string, unknown> | undefined)?.skill_name ?? (row.entry_metadata as Record<string, unknown> | undefined)?.tool_name ?? (row.entry_metadata as Record<string, unknown> | undefined)?.case ?? `case-${index + 1}`)}</code><b>{Number(row.score ?? 0).toFixed(2)}</b><span>{Number(row.duration_ms ?? 0).toFixed(1)} ms</span></summary><pre>{JSON.stringify({ expected: row.expected, actual: row.actual, metrics: row.metrics }, null, 2)}</pre></details>)}</div>
    </section>)}

    <section id="baselines" className="dev-panel">
      <header className="dev-panel-header"><div><p className="eyebrow">BASELINES</p><h2>Known-good quality</h2><p>The first successful startup run creates v1.0.0; later passing runs can be promoted.</p></div></header>
      <div className="baseline-list">{baselines.map((baseline) => <div key={String(baseline.id)}><b>{String(baseline.version)}</b><span className={`gate-status ${baseline.active ? "active" : ""}`}>{baseline.active ? "active" : "historical"}</span><span>Run #{String(baseline.run_id)}</span><small>{new Date(String(baseline.created_at)).toLocaleString()}</small></div>)}</div>
    </section>

    <section id="datasets" className="dev-panel">
      <header className="dev-panel-header"><div><p className="eyebrow">DATASETS</p><h2>Versioned evaluation evidence</h2><p>PostgreSQL is authoritative; LangSmith synchronization is explicit and retryable.</p></div><button className="secondary-dev-action" disabled={Boolean(busy)} onClick={syncDatasets}>{busy === "sync" ? "Syncing…" : "Sync to LangSmith"}</button></header>
      <div className="dataset-create"><input value={newDatasetName} placeholder="Dataset name" onChange={(event) => setNewDatasetName(event.target.value)} /><select value={newDatasetKind} onChange={(event) => setNewDatasetKind(event.target.value)}><option value="router">Router</option><option value="skill">Skill</option><option value="mcp">MCP</option><option value="agent">Agent</option><option value="flagged">Flagged</option></select><button onClick={createDataset}>Create dataset</button></div>
      <div className="dataset-grid">{datasets.map((dataset) => <button key={dataset.id} onClick={() => inspectDataset(dataset.id)} className={selectedDataset?.id === dataset.id ? "active" : ""}><span>{dataset.kind}</span><b>{dataset.name}</b><small>{dataset.entry_count} entries · v{dataset.version} · {dataset.langsmith_status}</small></button>)}</div>
      {selectedDataset && <div className="dataset-editor"><div><h3>{selectedDataset.name}</h3><p>{selectedDataset.entries?.length ?? 0} current entries</p><div className="trace-actions"><button onClick={pullDataset}>Pull latest</button><button onClick={() => exportDataset("json")}>Export JSON</button><button onClick={() => exportDataset("csv")}>Export CSV</button><button className="danger-lite" onClick={archiveDataset}>Archive</button></div></div><label>Inputs JSON<textarea rows={5} value={entryInputs} onChange={(event) => setEntryInputs(event.target.value)} /></label><label>Expected JSON<textarea rows={5} value={entryExpected} onChange={(event) => setEntryExpected(event.target.value)} /></label><button className="primary-dev-action" onClick={addEntry}>Add versioned entry</button><label className="dataset-import">Import JSON or CSV<select value={importFormat} onChange={(event) => setImportFormat(event.target.value as "json" | "csv")}><option value="json">JSON</option><option value="csv">CSV</option></select><textarea rows={4} value={importContent} onChange={(event) => setImportContent(event.target.value)} placeholder={importFormat === "json" ? '[{"inputs":{},"expected":{},"metadata":{}}]' : "inputs,expected,metadata"} /><button onClick={importDataset}>Import entries</button></label><div className="dataset-entry-list">{selectedDataset.entries?.slice(0, 12).map((entry) => <details key={String(entry.id)}><summary><code>{String(entry.stable_id)}</code></summary><pre>{JSON.stringify({ inputs: entry.inputs, expected: entry.expected, metadata: entry.metadata }, null, 2)}</pre></details>)}</div></div>}
    </section>

    <section id="traces" className="dev-panel">
      <header className="dev-panel-header"><div><p className="eyebrow">30-DAY TRACE STORE</p><h2>Production messages</h2><p>Sanitized prompts, routing decisions, outputs, citations, and trajectories.</p></div><span className="gate-status">{traces.length} traces</span></header>
      <div className="trace-list">{traces.map((trace) => <details key={trace.trace_id}><summary><div><b>{trace.prompt}</b><small>{trace.actor} · {trace.skill_name ?? "fallback"} · {new Date(trace.created_at).toLocaleString()}</small></div><code>{trace.trace_id.slice(0, 18)}…</code></summary><pre>{JSON.stringify({ router: trace.router_decision, trajectory: trace.trajectory, citations: trace.citations, response: trace.response }, null, 2)}</pre><div className="trace-actions"><button disabled={busy === trace.trace_id} onClick={() => replay(trace.trace_id)}>Replay safely</button>{datasets.filter((dataset) => dataset.kind !== "flagged").map((dataset) => <button key={dataset.id} onClick={() => addTrace(trace.trace_id, dataset.id)}>Add to {dataset.kind}</button>)}</div></details>)}</div>
    </section>

    <section id="flagged" className="dev-panel">
      <header className="dev-panel-header"><div><p className="eyebrow">FLAGGED RESPONSES</p><h2>Human feedback queue</h2><p>Convert real production failures into regression evidence.</p></div><span className="gate-status running">{flags.filter((flag) => flag.status === "open").length} open</span></header>
      <div className="flag-list">{flags.map((flag) => <article key={flag.id}><header><div><b>{flag.prompt}</b><small>{flag.user_name} · {new Date(flag.created_at).toLocaleString()}</small></div><span className={`gate-status ${flag.status === "open" ? "running" : "passed"}`}>{flag.status}</span></header><p>{flag.reason || "No reason supplied."}</p><pre>{JSON.stringify(flag.response, null, 2)}</pre>{flag.status === "open" && <div className="trace-actions">{datasets.filter((dataset) => dataset.kind !== "flagged").map((dataset) => <button key={dataset.id} onClick={() => addTrace(flag.trace_id, dataset.id)}>Add to {dataset.kind}</button>)}<button className="danger-lite" onClick={() => dismissFlag(flag.id)}>Dismiss</button></div>}</article>)}</div>
    </section>
  </>;
}

function PromptModelEditor({ config, editable, update, secretRefs }: EditorProps & { secretRefs: string[] }) {
  return <div className="editor-stack">
    <div className="editor-heading"><span>01</span><div><h3>System prompt</h3><p>Applied before the selected skill prompt whenever generative output is enabled.</p></div></div>
    <label>Global system instructions<textarea disabled={!editable} rows={6} value={config.prompts.global_system} onChange={(event) => update((copy) => { copy.prompts.global_system = event.target.value; })} /></label>
    <div className="editor-heading"><span>02</span><div><h3>Gemini model</h3><p>Secret values stay in deployment configuration; this version stores only an alias.</p></div></div>
    <div className="form-grid">
      <label className="toggle-label"><input type="checkbox" disabled={!editable} checked={config.model.enabled} onChange={(event) => update((copy) => { copy.model.enabled = event.target.checked; })} />Enable generative responses</label>
      <label>Model<input disabled={!editable} value={config.model.model} onChange={(event) => update((copy) => { copy.model.model = event.target.value; })} /></label>
      <label>Temperature<input type="number" min="0" max="2" step=".1" disabled={!editable} value={config.model.temperature} onChange={(event) => update((copy) => { copy.model.temperature = Number(event.target.value); })} /></label>
      <label>Max output tokens<input type="number" min="64" disabled={!editable} value={config.model.max_output_tokens} onChange={(event) => update((copy) => { copy.model.max_output_tokens = Number(event.target.value); })} /></label>
      <label>Secret reference<select disabled={!editable} value={config.model.secret_ref ?? ""} onChange={(event) => update((copy) => { copy.model.secret_ref = event.target.value || null; })}><option value="">None</option>{secretRefs.map((value) => <option key={value} value={value}>{value}</option>)}</select></label>
    </div>
  </div>;
}

type EditorProps = { config: RuntimeConfig; editable: boolean; update: (recipe: (copy: RuntimeConfig) => void) => void };

function SkillsEditor({ config, editable, update }: EditorProps) {
  return <div className="entity-list">{Object.entries(config.skills).map(([name, skill]) => <details key={name} open={name === "customer_health_check"}><summary><span><i className={`version-dot ${skill.enabled ? "active" : "failed"}`} /><code>{name}</code></span><b>{skill.allowed_tools.length} tools</b></summary><div className="entity-editor">
    <label className="toggle-label"><input type="checkbox" disabled={!editable} checked={skill.enabled} onChange={(event) => update((copy) => { copy.skills[name].enabled = event.target.checked; })} />Enabled</label>
    <label>Description<input disabled={!editable} value={skill.description} onChange={(event) => update((copy) => { copy.skills[name].description = event.target.value; })} /></label>
    <label>Trigger patterns<textarea disabled={!editable} rows={3} value={skill.trigger_patterns.join("\n")} onChange={(event) => update((copy) => { copy.skills[name].trigger_patterns = event.target.value.split("\n").filter(Boolean); })} /><small>One case-insensitive regular expression per line.</small></label>
    <label>Grounded prompt template<textarea disabled={!editable} rows={5} value={skill.prompt_template} onChange={(event) => update((copy) => { copy.skills[name].prompt_template = event.target.value; })} /><small>Use {"{result}"} where the grounded JSON should be inserted.</small></label>
    <label>Allowed tools<textarea disabled={!editable} rows={3} value={skill.allowed_tools.join("\n")} onChange={(event) => update((copy) => { copy.skills[name].allowed_tools = event.target.value.split("\n").filter(Boolean); })} /></label>
  </div></details>)}</div>;
}

function McpEditor({ config, editable, update, secretRefs }: EditorProps & { secretRefs: string[] }) {
  return <div className="entity-list">{Object.entries(config.mcp_servers).map(([name, server]) => <div className="entity-editor standalone" key={name}><div className="editor-heading"><span>MC</span><div><h3>{name}</h3><p>Candidate endpoints are contract-checked before promotion.</p></div></div><div className="form-grid"><label className="toggle-label"><input type="checkbox" disabled={!editable} checked={server.enabled} onChange={(event) => update((copy) => { copy.mcp_servers[name].enabled = event.target.checked; })} />Enabled</label><label className="wide-field">Streamable HTTP URL<input disabled={!editable} value={server.url} onChange={(event) => update((copy) => { copy.mcp_servers[name].url = event.target.value; })} /></label><label>Timeout seconds<input type="number" min="1" max="120" disabled={!editable} value={server.timeout_seconds} onChange={(event) => update((copy) => { copy.mcp_servers[name].timeout_seconds = Number(event.target.value); })} /></label><label>Secret reference<select disabled={!editable} value={server.secret_ref ?? ""} onChange={(event) => update((copy) => { copy.mcp_servers[name].secret_ref = event.target.value || null; })}><option value="">None</option>{secretRefs.map((value) => <option key={value} value={value}>{value}</option>)}</select></label></div></div>)}</div>;
}

function ToolsEditor({ config, editable, update }: EditorProps) {
  return <div className="tool-table"><div className="tool-row heading"><span>Tool</span><span>Enabled</span><span>Timeout</span><span>Skills</span></div>{Object.entries(config.tools).map(([name, tool]) => <div className="tool-row" key={name}><code>{name}</code><label className="switch"><input type="checkbox" aria-label={`Enable ${name}`} disabled={!editable || name.startsWith("skill_execution.")} checked={tool.enabled} onChange={(event) => update((copy) => { copy.tools[name].enabled = event.target.checked; })} /><span /></label><label><input type="number" min="1" max="120" disabled={!editable} value={tool.timeout_seconds} onChange={(event) => update((copy) => { copy.tools[name].timeout_seconds = Number(event.target.value); })} /></label><span>{tool.skills.join(", ") || "Runtime service"}</span></div>)}</div>;
}

function EvaluationResults({ evaluation }: { evaluation: Evaluation }) {
  const result = evaluation.results!;
  return <div className="eval-results"><div className="eval-summary"><article><span>QUALITY</span><strong className={result.quality_passed ? "pass-text" : "fail-text"}>{result.quality_passed ? "PASS" : "FAIL"}</strong></article><article><span>LATENCY</span><strong className={result.latency_passed ? "pass-text" : "fail-text"}>{result.latency_delta_percent == null ? "—" : `${result.latency_delta_percent > 0 ? "+" : ""}${result.latency_delta_percent}%`}</strong></article><article><span>BASELINE</span><strong>{result.baseline_median_ms ?? "—"} ms</strong></article><article><span>CANDIDATE</span><strong>{result.candidate_median_ms ?? "—"} ms</strong></article></div><div className="check-list">{result.checks?.map((check) => <div key={check.name}><span className={check.passed ? "check-pass" : "check-fail"}>{check.passed ? "✓" : "×"}</span><code>{check.name}</code><span>{check.median_ms == null ? check.detail : `${check.median_ms} ms`}</span></div>) ?? <p>{result.detail}</p>}</div></div>;
}

function summarize(value: unknown): string {
  const serialized = typeof value === "string" ? value : JSON.stringify(value);
  if (!serialized) return "∅";
  return serialized.length > 80 ? `${serialized.slice(0, 77)}…` : serialized;
}
