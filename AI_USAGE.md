# AI Usage During Development

This document records how AI-assisted tools were used while designing, implementing,
testing, and documenting OneView. AI assistance accelerated development, but generated
output was treated as a draft: changes were reviewed against the assessment brief,
inspected in the repository, and verified before being accepted.

All AI-generated suggestions were treated as advisory. Final responsibility for design
decisions, implementation, testing, and documentation remained with the author.
Generated code and text were reviewed, modified where necessary, and validated against
the assessment requirements before inclusion.

## Tools used

### OpenAI Codex

Codex was used as a collaborative engineering agent across the repository. Its main uses
were:

- inspecting the existing Python, TypeScript, SQL, Docker, and Keycloak configuration;
- mapping the assessment requirements to concrete implementation evidence and gaps;
- proposing implementation plans before larger changes;
- creating and revising backend, frontend, evaluation, and documentation changes;
- reviewing authorization boundaries, MCP integration, LLM routing, and data flows;
- running targeted checks and the backend test suite;
- identifying inconsistencies between implementation claims and actual code; and
- maintaining the README, architecture diagrams, and evaluator guidance.

Codex Plan mode was used for multi-step work. A typical iteration was:

1. inspect the relevant implementation and tests;
2. define a short plan with one active step at a time;
3. implement the smallest coherent change;
4. run targeted validation;
5. inspect failures or unexpected behavior;
6. revise the implementation and documentation; and
7. run broader regression checks before completing the task.

This staged approach was particularly useful for LLM-driven tool selection, RBAC
documentation, evaluation coverage, and architecture changes because each affected
multiple security and runtime boundaries.

### Cursor

Cursor was used as the day-to-day code editor and in-editor AI assistant. It supported:

- repository navigation and cross-file search;
- incremental Python and TypeScript implementation;
- quick explanations of unfamiliar code paths;
- refactoring repetitive UI and API code;
- resolving type and import errors close to the edited lines;
- reviewing diffs while changes were still small; and
- iterating on the Next.js interface and styling with rapid visual feedback.

Cursor suggestions were not accepted blindly. Relevant call sites, schemas, role
policies, and tests were checked before edits were retained.

### Gemini

Gemini is the application's runtime inference provider rather than the primary
development assistant. A Gemini API key created through Google AI Studio was used under
the available free tier for prototype inference. The free tier has model, regional, and
rate-limit constraints, so availability and quota should be checked before a demo.

At runtime Gemini:

- receives the enabled workflow descriptions and their bounded tool catalogs;
- returns a schema-constrained workflow decision and typed arguments;
- helps select the correct reusable Skill for the user's request; and
- optionally polishes a response only after grounded MCP data has been collected.

Gemini does not receive PostgreSQL credentials, execute SQL, or decide authorization.
The application validates its structured output, the Skill restricts the available tool
path, and the policy gateway independently checks the authenticated user's role.
Gemini is therefore constrained to workflow selection and natural-language reasoning,
while security-sensitive operations remain under deterministic application control.

Official references:

- [Gemini API key guide](https://ai.google.dev/gemini-api/docs/api-key)
- [Gemini API pricing and free-tier limits](https://ai.google.dev/gemini-api/docs/pricing)

## How development was iterated

Development was organized into small, reviewable slices rather than one large generated
change:

1. **Requirement mapping:** Compare the brief with the repository and record covered,
   partial, and missing requirements.
2. **Architecture:** Establish Keycloak authentication, dual RBAC enforcement, MCP as the
   data-tool boundary, PostgreSQL durability, and Redis session memory.
3. **Agent behavior:** Implement reusable Skills, grounded outputs, citations, and
   schema-constrained Gemini workflow selection.
4. **Human control:** Add durable approval workflows and role-scoped review actions.
5. **Evaluation and observability:** Add seeded scenarios, execution records, trace IDs,
   latency measurements, feedback, and the Admin evaluation workspace.
6. **Frontend:** Iterate on role workspaces, assistant results, approval states, execution
   details, and the Admin control plane.
7. **Hardening and documentation:** Test failure paths, verify role boundaries, clarify
   trade-offs, and align documentation with the final implementation.

When an AI suggestion exposed a mismatch—for example, claiming agentic tool selection
while the code still used regex routing—the implementation was changed and new tests were
added to ensure the documented behaviour matched the deployed system.

## Testing AI-generated output

AI-generated code and documentation were checked at several levels.

Verification activities included:

- manual code review;
- execution of backend and frontend tests;
- validation of RBAC restrictions using seeded users;
- inspection of MCP responses and audit logs;
- comparison of implementation behaviour against the assessment brief; and
- end-to-end testing of approval and evaluation workflows.

### Automated tests

- Backend unit and API tests covered schemas, authentication claims, policies, memory,
  Skills, chat behavior, approvals, evaluation, and the runtime control plane.
- Tests asserted the role matrix at both the API and tool-gateway boundaries.
- LLM-routing tests used controlled model doubles to prove that a model decision can
  select a workflow without a matching regex trigger.
- Negative tests confirmed that an enabled model cannot silently fall back when the
  provider or API key is unavailable.
- Model output naming an unknown or disabled workflow was rejected.
- Grounding checks required citations and expected tool trajectories.

The complete backend suite was run in the project container after the LLM-routing change,
with 45 tests passing.

### UI testing

- The sign-in and role-workspace flows were exercised using the imported Keycloak demo
  users.
- Assistant loading, successful response, structured result, approval, and error states
  were checked.
- Execution details were inspected for selected Skill, tool calls, citations, duration,
  and trace ID.
- Admin-only control-plane navigation, candidate submission, evaluation status, traces,
  and audit activity were reviewed.
- Layout and styling were iterated using browser-sized visual checks, including the
  landing-page preview included in the README.

### Security testing

- Requests without a bearer token and requests with invalid tokens were expected to fail.
- Sales, Support, Operations, and Admin accounts were tested against allowed and denied
  prompts.
- Write authorization was checked at both FastAPI dependencies and the tool gateway so an
  LLM decision could not bypass policy.
- Unknown tools and model-invented workflows were denied.
- Skill allowlists prevented a selected workflow from invoking unrelated MCP tools.
- Credentials and common secret fields were redacted before execution data was stored.
- PostgreSQL access remained inside parameterized MCP operations; the LLM had no direct
  database access.
- Provider and telemetry failures were tested so they did not silently weaken routing or
  corrupt successful grounded operations.

### Manual and end-to-end testing

- `docker compose config` was used to validate the Compose topology.
- The stack health endpoint and individual service readiness were checked.
- Representative read, issue-update, next-action, health, triage, escalation, outreach,
  and approval prompts were run manually.
- Responses were compared with seeded PostgreSQL records and inspected for citations and
  tool calls.
- Redis follow-up behavior was checked by referring to the same customer in a subsequent
  turn.
- Role changes were tested by signing out and repeating the same prompt with a different
  demo identity.
- Documentation commands, links, diagrams, and screenshot assets were checked from the
  repository layout.

## Human review and responsibility

AI tools did not replace engineering judgment. Final responsibility remained with the
developer. In particular:

- authorization policy was defined in code rather than delegated to an LLM;
- database writes were bounded by typed endpoints and MCP tools;
- generated changes were reviewed for scope, correctness, and unintended side effects;
- tests were used as evidence, not as proof that every production risk was eliminated;
- no API keys or passwords beyond documented local demo credentials were added to source
  control; and
- known prototype trade-offs are documented in the README.

## Limitations of the AI-assisted process

- Model output is probabilistic, so production evaluation should include more natural
  language variation and adversarial prompts.
- Free-tier Gemini quotas may interrupt demonstrations or evaluation runs.
- Automated tests use controlled fixtures and cannot replace production data validation.
- UI and manual testing cover representative paths, not every browser or accessibility
  scenario.
- Keycloak runs in development mode and the outreach “sent” state is simulated.
- AI review can miss defects; independent human review remains necessary for production.
